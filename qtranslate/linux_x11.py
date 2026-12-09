"""Linux/X11 backend: global hotkeys (XGrabKey) + key synthesis (XTest).

The port had no Linux hotkey backend at all: ``platforms.current()``
returned ``UnavailableAdapter`` off Windows/macOS, ``hotkeys.install()``
returned ``[]``, ``sendkeys.send`` returned ``False``, and
``clipboard.snapshot`` returned ``None`` -- so Ctrl+Q was a silent
no-op on Linux (REPORT-parity-code.md §2.3). This module supplies the
missing pieces on X11, using ``python-xlib`` (pure Python, optional
dependency: ``python-xlib; sys_platform == "linux"`` in
requirements.txt). Wayland has no equivalent global-grab API, so on a
Wayland session ``available()`` is False and every entry point reports
honestly instead of pretending to work.

Design, in the port's house style (lazy imports, honest False/None):

- One shared X connection owns the grabs; a single listener thread
  runs ``next_event`` on it and dispatches ``KeyPress`` to the
  registered callback. Grab/ungrab requests are sent to that thread
  through a command queue (python-xlib connections are not safe to
  drive from two threads at once), with a bounded wait for the result.
- The grab is exclusive (``owner_events=False``): the hotkey chord
  never leaks to the foreground app -- the ``suppress=True`` semantics
  the ``keyboard`` backend gives on Windows.
- Lock modifiers (Caps Lock / Num Lock) are grabbed as extra variants
  so Ctrl+Q still fires with Num Lock on.
- Key synthesis goes through a SEPARATE short-lived connection
  (XTestFakeInput); it needs no grab state.
- ``is_pressed`` answers modifier state from the pointer mask and
  other keys from the keymap, so selection capture can neutralise
  held modifiers on Linux the way it does on Windows.
- ``hook`` is the ``keyboard`` package's raw key feed, implemented
  on XRecord: the only way to see raw Control edges system-wide on
  X11, which the Double-Ctrl gesture rides on. The record context
  lives on its own connection in its own thread; teardown shuts the
  socket down (the enable loop holds the display lock while blocked
  reading, so no other request can be sent on it).
- ``activate_window`` is the single-instance "raise the first copy"
  half: find a top-level window by title and map/raise it.
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time

# X modifier masks for the combo parser (config.hotkey_combo emits
# "ctrl+shift+q" style strings; "windows" is the Super key).
_MOD_NAMES = {
    "ctrl": "ControlMask",
    "control": "ControlMask",
    "shift": "ShiftMask",
    "alt": "Mod1Mask",
    "windows": "Mod4Mask",
    "meta": "Mod4Mask",
    "super": "Mod4Mask",
    "cmd": "Mod4Mask",
}

# Named non-modifier keys -> X keysym names.
_KEY_NAMES = {
    "enter": "Return",
    "return": "Return",
    "esc": "Escape",
    "escape": "Escape",
    "tab": "Tab",
    "space": "space",
    "backspace": "BackSpace",
    "delete": "Delete",
    "insert": "Insert",
    "pageup": "Prior",
    "pagedown": "Next",
    "home": "Home",
    "end": "End",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
}

# Symbols that need Shift held to type (XTest typing only).
_SHIFT_SYMBOLS = set("~!@#$%^&*()_+{}|:\"<>?")


def parse_combo(combo):
    """``"ctrl+shift+q"`` -> ``(keysym_name, modifier_mask)`` or None.

    Pure (no display needed): the modifier masks come from Xlib's
    constants, imported lazily. Returns None for an empty combo, a
    modifiers-only combo (e.g. bare "ctrl"), or an unknown key.
    """
    if not combo:
        return None
    try:
        from Xlib import X as _X
    except Exception:
        return None
    parts = [p.strip().lower() for p in str(combo).split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    key = None
    for part in parts:
        mask_name = _MOD_NAMES.get(part)
        if mask_name is not None:
            mods |= getattr(_X, mask_name)
        elif key is None:
            key = part
        else:
            return None  # two non-modifier keys: not a chord
    if key is None:
        return None
    if len(key) == 1:
        keysym = key
    elif key in _KEY_NAMES:
        keysym = _KEY_NAMES[key]
    elif key.startswith("f") and key[1:].isdigit() \
            and 1 <= int(key[1:]) <= 12:
        keysym = key.upper()
    else:
        return None
    return keysym, mods


def _keysym_to_keycode(display, keysym_name):
    """Keycode for a keysym name, via ``keysym_to_keycode`` (0 = none)."""
    try:
        from Xlib import XK
        keysym = XK.string_to_keysym(keysym_name)
        if not keysym:
            return 0
        return int(display.keysym_to_keycode(keysym) or 0)
    except Exception:
        return 0


def _open_display(retries=3):
    """Open an X connection, retrying transient resets.

    A freshly started X server (xvfb-run returns once the socket
    exists) resets the odd first connection with ECONNRESET; a
    single-shot open made the whole backend flake at startup
    (measured: the grab server's first Display() failed ~1 run in 4
    under Xvfb while a retry immediately succeeded). Three attempts
    100 ms apart cost nothing on a healthy server.
    """
    from Xlib import display as _d
    last = None
    for attempt in range(max(1, retries)):
        try:
            return _d.Display()
        except (ConnectionError, OSError) as exc:
            last = exc
            if attempt + 1 < max(1, retries):
                time.sleep(0.1)
    raise last


_AVAILABLE = None


def available() -> bool:
    """True when an X11 session is reachable with python-xlib.

    False on Wayland (no DISPLAY, or the display is not X11), when
    python-xlib is not installed, or when the display cannot be
    opened. Cached: the answer cannot change without a new session.
    """
    global _AVAILABLE
    if _AVAILABLE is not None:
        return _AVAILABLE
    ok = False
    if sys.platform.startswith("linux") and os.environ.get("DISPLAY"):
        try:
            conn = _open_display()
            conn.close()
            ok = True
        except Exception:
            ok = False
    _AVAILABLE = ok
    return ok


# ------------------------------------------------------------- grab thread
#
# The listener thread owns the grab connection: grabs, ungrabs and the
# event loop all run on it, driven by a command queue so no other
# thread touches the connection.

class _GrabServer:
    def __init__(self):
        self.display = _open_display()
        self.root = self.display.screen().root
        self.commands = queue.Queue()
        self.registry = {}  # (keycode, mods) -> callback
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop,
                                       name="qtranslate-x11-grab",
                                       daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _lock_masks(self, mods):
        from Xlib import X as _X
        return (mods, mods | _X.LockMask, mods | _X.Mod2Mask,
                mods | _X.LockMask | _X.Mod2Mask)

    def _do_grab(self, keycode, mods):
        from Xlib import X as _X
        for mask in self._lock_masks(mods):
            self.root.grab_key(keycode, mask, True,
                               _X.GrabModeAsync, _X.GrabModeAsync)
        self.display.sync()

    def _do_ungrab(self, keycode, mods):
        from Xlib import X as _X
        for mask in self._lock_masks(mods):
            try:
                self.root.ungrab_key(keycode, mask)
            except Exception:
                pass
        try:
            self.display.sync()
        except Exception:
            pass

    def _loop(self):
        import select
        from Xlib import X as _X
        disp = self.display
        fd = disp.fileno()
        # Masks that must be ignored when matching a pressed chord:
        # Caps Lock / Num Lock do not change what the chord is.
        lock_bits = _X.LockMask | _X.Mod2Mask
        chord_bits = (_X.ShiftMask | _X.ControlMask | _X.Mod1Mask
                      | _X.Mod2Mask | _X.Mod3Mask | _X.Mod4Mask
                      | _X.Mod5Mask)
        while not self.stop.is_set():
            try:
                r, _w, _x = select.select([fd], [], [], 0.2)
            except Exception:
                r = []
            if r:
                try:
                    while disp.pending_events():
                        ev = disp.next_event()
                        if ev.type != _X.KeyPress:
                            continue  # MappingNotify etc. are not keys
                        state = int(getattr(ev, "state", 0)) & chord_bits
                        state &= ~lock_bits
                        for (kc, mods), cb in list(self.registry.items()):
                            if ev.detail == kc and state == mods:
                                try:
                                    cb()
                                except Exception:
                                    pass
                except Exception:
                    pass
            while True:
                try:
                    cmd = self.commands.get_nowait()
                except queue.Empty:
                    break
                try:
                    kind, arg, done = cmd
                    if kind == "grab":
                        keycode, mods, cb = arg
                        self._do_grab(keycode, mods)
                        self.registry[(keycode, mods)] = cb
                        done.set()
                    elif kind == "ungrab":
                        keycode, mods = arg
                        self._do_ungrab(keycode, mods)
                        self.registry.pop((keycode, mods), None)
                        done.set()
                except Exception:
                    try:
                        done.set()
                    except Exception:
                        pass

    def submit(self, kind, arg, timeout=2.0) -> bool:
        done = threading.Event()
        try:
            self.commands.put((kind, arg, done))
        except Exception:
            return False
        return bool(done.wait(timeout))


_SERVER = None
_SERVER_LOCK = threading.Lock()


def _server():
    """The shared grab server, started on first use, or None."""
    global _SERVER
    if _SERVER is not None and _SERVER.thread.is_alive():
        return _SERVER
    with _SERVER_LOCK:
        if _SERVER is not None and _SERVER.thread.is_alive():
            return _SERVER
        try:
            _SERVER = _GrabServer().start()
        except Exception:
            _SERVER = None
        return _SERVER


def add_hotkey(combo, callback, suppress=False) -> bool:
    """Grab ``combo`` (e.g. ``"ctrl+q"``) globally; True when live.

    ``suppress`` is accepted for source-compatibility with the
    ``keyboard`` package's ``add_hotkey`` (``hotkeys.py`` probes the
    signature): an XGrabKey is exclusive by construction, so the chord
    never leaks to the foreground app either way. Returns False when
    there is no X11 session, the combo does not parse, or the grab
    fails (e.g. another client already grabbed it).
    """
    parsed = parse_combo(combo)
    if parsed is None or not callable(callback):
        return False
    keysym, mods = parsed
    srv = _server()
    if srv is None:
        return False
    try:
        keycode = _keysym_to_keycode(srv.display, keysym)
    except Exception:
        return False
    if not keycode:
        return False
    try:
        return srv.submit("grab", (keycode, mods, callback))
    except Exception:
        return False


def remove_hotkey(combo) -> bool:
    """Release a combo grabbed by :func:`add_hotkey`."""
    parsed = parse_combo(combo)
    if parsed is None:
        return False
    keysym, mods = parsed
    srv = _server()
    if srv is None:
        return False
    try:
        keycode = _keysym_to_keycode(srv.display, keysym)
    except Exception:
        return False
    if not keycode:
        return False
    try:
        return srv.submit("ungrab", (keycode, mods))
    except Exception:
        return False


def unhook_all_hotkeys() -> None:
    """Release every grab and stop the listener thread."""
    global _SERVER
    srv = _SERVER
    _SERVER = None
    if srv is None:
        return
    try:
        for (keycode, mods) in list(srv.registry.keys()):
            try:
                srv.submit("ungrab", (keycode, mods), timeout=1.0)
            except Exception:
                pass
    except Exception:
        pass
    try:
        srv.stop.set()
    except Exception:
        pass


# ------------------------------------------------------- raw key feed (hook)
class _HookEvent:
    """One observed key edge, in the shape ``hotkeys._cb`` expects:
    ``.name`` (``"ctrl"`` for either Control key, ``"key"`` otherwise)
    and ``.event_type`` (``"down"`` / ``"up"``)."""

    __slots__ = ("name", "event_type")

    def __init__(self, name, event_type):
        self.name = name
        self.event_type = event_type


def hook(callback):
    """Register a global key observer (XRecord); return a remove().

    The ``keyboard`` package's ``hook()`` contract that
    ``qt/hotkeys.py``'s Double-Ctrl feed expects: ``hook(cb)`` starts
    observing immediately and returns a remove() callable; the
    callback gets objects with ``.name`` and ``.event_type``. XRecord
    is the only way to see raw Control edges system-wide on X11 --
    XGrabKey reports completed chords only -- so this is what the
    Double-Ctrl gesture rides on.

    The record context lives on a DEDICATED display connection in its
    own thread: ``record_enable_context`` blocks reading replies, and
    while it does the connection's lock is held, so no other request
    (not even RecordDisableContext, and not close()) can be sent on
    it. Teardown therefore shuts the socket down, which python-xlib
    turns into ConnectionClosedError in the reader thread (proven
    live under Xvfb: the thread exits within a second of shutdown).

    Raises RuntimeError when XRecord is unavailable or the context
    does not start streaming within 2 s -- a feed that silently
    never fires is worse than an honestly unbound gesture.
    """
    import socket as _socket
    from Xlib import X as _X
    from Xlib.ext import record as _record
    from Xlib.protocol import rq as _rq

    try:
        disp = _open_display()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("cannot open X display: %s" % exc)
    if not disp.has_extension("RECORD"):
        try:
            disp.close()
        except Exception:
            pass
        raise RuntimeError("XRecord extension is not available")
    ctx = disp.record_create_context(
        0, [_record.AllClients],
        [{"core_requests": (0, 0), "core_replies": (0, 0),
          "ext_requests": (0, 0, 0, 0), "ext_replies": (0, 0, 0, 0),
          "delivered_events": (0, 0),
          "device_events": (_X.KeyPress, _X.KeyRelease),
          "errors": (0, 0), "client_started": False,
          "client_died": False}])
    ready = threading.Event()
    stopped = threading.Event()

    def _handler(reply):
        if reply.category == _record.StartOfData:
            ready.set()
        if reply.category != _record.FromServer:
            return
        data = reply.data
        try:
            while data:
                # parse_binary_value wants the LOW-level protocol
                # display (which owns event_classes), not the
                # high-level Display.
                event, data = _rq.EventField(None).parse_binary_value(
                    data, disp.display, None, None)
                if event.type == _X.KeyPress:
                    etype = "down"
                elif event.type == _X.KeyRelease:
                    etype = "up"
                else:
                    continue
                try:
                    keysym = disp.keycode_to_keysym(event.detail, 0)
                except Exception:
                    keysym = 0
                # keysym_to_string() has no entry for the Control keys
                # in this python-xlib; compare the value directly
                # (0xffe3 Control_L, 0xffe4 Control_R).
                name = "ctrl" if keysym in (0xFFE3, 0xFFE4) else "key"
                try:
                    callback(_HookEvent(name, etype))
                except Exception:
                    pass
        except Exception:
            pass

    def _run():
        try:
            disp.record_enable_context(ctx, _handler)
        except Exception:
            pass
        finally:
            stopped.set()
            try:
                disp.close()
            except Exception:
                pass

    def remove():
        try:
            disp.display.socket.shutdown(_socket.SHUT_RDWR)
        except Exception:
            pass
        stopped.wait(2.0)
        try:
            disp.close()
        except Exception:
            pass

    thread = threading.Thread(target=_run,
                              name="qtranslate-xrecord",
                              daemon=True)
    thread.start()
    if not ready.wait(2.0):
        remove()
        raise RuntimeError("XRecord context did not start streaming")
    return remove


# ------------------------------------------------------------ key synthesis
def _xtest_key(display, keycode, press: bool):
    from Xlib import X as _X
    from Xlib.ext import xtest
    xtest.fake_input(display, _X.KeyPress if press else _X.KeyRelease,
                     keycode)


def send(combo, backend=None) -> bool:
    """Synthesize ``combo`` (e.g. ``"ctrl+c"``) via XTest; True when sent.

    Presses the modifiers, taps the key, releases the modifiers --
    the native's Ctrl-down / key / Sleep(0x20) / key-up / Ctrl-up
    shape. ``backend`` is accepted for source-compatibility with
    ``sendkeys.send`` and ignored. False with no X11 session, an
    unparsable combo, or a missing keycode.
    """
    parsed = parse_combo(combo)
    if parsed is None:
        return False
    keysym, mods = parsed
    try:
        from Xlib import X as _X
        disp = _open_display()
    except Exception:
        return False
    try:
        keycode = _keysym_to_keycode(disp, keysym)
        if not keycode:
            return False
        # The modifier keycodes, in press order.
        mod_keys = []
        if mods & _X.ControlMask:
            mod_keys.append(_keysym_to_keycode(disp, "Control_L"))
        if mods & _X.ShiftMask:
            mod_keys.append(_keysym_to_keycode(disp, "Shift_L"))
        if mods & _X.Mod1Mask:
            mod_keys.append(_keysym_to_keycode(disp, "Alt_L"))
        if mods & _X.Mod4Mask:
            mod_keys.append(_keysym_to_keycode(disp, "Super_L"))
        if any(not kc for kc in mod_keys):
            return False
        for kc in mod_keys:
            _xtest_key(disp, kc, True)
        disp.sync()
        time.sleep(0.02)
        _xtest_key(disp, keycode, True)
        disp.sync()
        time.sleep(0.02)
        _xtest_key(disp, keycode, False)
        for kc in reversed(mod_keys):
            _xtest_key(disp, kc, False)
        disp.sync()
        return True
    except Exception:
        return False
    finally:
        try:
            disp.close()
        except Exception:
            pass


def type_text(text) -> bool:
    """Retype ``text`` via XTest; True only when every char was typed.

    Latin letters/digits/punctuation map through the keysym table;
    anything without a keysym (e.g. CJK) returns False rather than
    typing a wrong key. This is the Alt+W replace-selection consumer.
    """
    if not text:
        return True
    try:
        from Xlib import X as _X
        disp = _open_display()
    except Exception:
        return False
    try:
        shift_kc = _keysym_to_keycode(disp, "Shift_L")
        for ch in text:
            if ch == "\n":
                kc = _keysym_to_keycode(disp, "Return")
                shifted = False
            else:
                kc = _keysym_to_keycode(disp, ch)
                shifted = ch.isupper() or ch in _SHIFT_SYMBOLS
            if not kc:
                return False
            if shifted and shift_kc:
                _xtest_key(disp, shift_kc, True)
            _xtest_key(disp, kc, True)
            _xtest_key(disp, kc, False)
            if shifted and shift_kc:
                _xtest_key(disp, shift_kc, False)
        disp.sync()
        return True
    except Exception:
        return False
    finally:
        try:
            disp.close()
        except Exception:
            pass


# ------------------------------------------------------------ key state
def is_pressed(name) -> bool:
    """True when ``name`` (``"shift"``, ``"alt"``, ``"ctrl"``, ``"q"``,
    ...) is currently down. Modifier names read the pointer mask;
    other keys read the keymap. False with no X11 session."""
    if not name:
        return False
    try:
        from Xlib import X as _X
        disp = _open_display()
    except Exception:
        return False
    try:
        key = str(name).strip().lower()
        if key in ("ctrl", "control", "left ctrl", "right ctrl"):
            mask = _X.ControlMask
        elif key in ("shift", "left shift", "right shift"):
            mask = _X.ShiftMask
        elif key in ("alt", "left alt", "right alt"):
            mask = _X.Mod1Mask
        elif key in ("windows", "meta", "super", "left windows",
                    "right windows"):
            mask = _X.Mod4Mask
        else:
            parsed = parse_combo(key)
            if parsed is None:
                return False
            keycode = _keysym_to_keycode(disp, parsed[0])
            if not keycode:
                return False
            keys = disp.query_keymap()
            byte = keys[keycode // 8]
            return bool(byte & (1 << (keycode % 8)))
        # query_pointer() returns a dict; "mask" is the modifier state.
        state = int(disp.query_pointer().get("mask", 0))
        return bool(state & mask)
    except Exception:
        return False
    finally:
        try:
            disp.close()
        except Exception:
            pass


def modifiers_held() -> bool:
    """True when a modifier that would corrupt a synthetic Ctrl+C is
    held: Shift, Alt, or Super. Ctrl itself is the copy chord's own
    modifier and is exempt, exactly like ``selection.py``'s Windows
    list."""
    try:
        from Xlib import X as _X
        disp = _open_display()
    except Exception:
        return False
    try:
        state = int(disp.query_pointer()["mask"])
        return bool(state & (_X.ShiftMask | _X.Mod1Mask | _X.Mod4Mask))
    except Exception:
        return False
    finally:
        try:
            disp.close()
        except Exception:
            pass


# ------------------------------------------------- single-instance activation
def activate_window(title="QTranslate") -> bool:
    """Map + raise the top-level window titled ``title``; best effort.

    The single-instance lockfile (``single_instance._flock_single``)
    only proves a first copy exists -- this is the "activate it" half
    on Linux. False when there is no X11 session or no such window.
    """
    try:
        from Xlib import X as _X
        disp = _open_display()
    except Exception:
        return False
    try:
        root = disp.screen().root

        def _walk(win, depth=0):
            if depth > 8:
                return None
            try:
                if win.get_wm_name() == title:
                    return win
            except Exception:
                pass
            try:
                children = win.query_tree().children or []
            except Exception:
                children = []
            for child in children:
                found = _walk(child, depth + 1)
                if found is not None:
                    return found
            return None

        target = _walk(root)
        if target is None:
            return False
        target.map()
        target.configure(stack_mode=_X.Above)
        try:
            target.set_input_focus(_X.RevertToParent, _X.CurrentTime)
        except Exception:
            pass
        disp.sync()
        return True
    except Exception:
        return False
    finally:
        try:
            disp.close()
        except Exception:
            pass
