"""Clipboard helpers — port of the native clipboard primitives.

- `FUN_0043BE56` = clipboard WRITE: `OpenClipboard` → `EmptyClipboard` →
  `SetClipboardData(CF_UNICODETEXT=0xD)`.
- `FUN_0043BF30` = clipboard SEQUENCE poll: `GetClipboardSequenceNumber`
  (the Ctrl+C+C engine uses it to prove the copy landed).

The port uses `pyperclip` for plain-text read/write (equivalent to
CF_UNICODETEXT) and platform APIs for everything richer. Snapshot /
restore preserve EVERY format the platform exposes (Windows clipboard
formats, macOS pasteboard types, Qt ``QMimeData`` formats on
Linux/macOS-without-PyObjC) — never just the text — and fail closed
(``snapshot()`` → None) when a format cannot be captured faithfully,
rather than destroying content that cannot be put back.

Restore never overwrites a NEWER user copy: it only puts the snapshot
back while the clipboard still holds content that is provably ours —
the snapshot itself (copy never landed), the captured copy the caller
reported via :func:`note_own_clipboard`, or our own last
:func:`write_text`. Anything else is treated as the user's newer copy
and left untouched (that preservation IS the successful outcome, so
``restore`` returns True for it). Detection uses the platform
generation counter where one exists (Windows sequence number, macOS
``changeCount``) and a full multi-format content signature elsewhere;
identical re-copies are indistinguishable from the original content
and restoring over them is content-neutral.

Qt clipboard access is marshaled to the UI thread: ``QClipboard`` is
not thread-safe, and selection capture runs on a worker. A worker call
is queued to the application thread and awaited with a bounded
timeout; on timeout the queued call is cancelled before it can run,
so a late clipboard mutation never lands after failure was reported.
"""
from __future__ import annotations

import hashlib
import threading
import time

CF_UNICODETEXT = 0xD  # 13, the format FUN_0043BE56 writes

# How long a worker thread waits for the UI thread to service a Qt
# clipboard call before reporting honest failure (and cancelling the
# queued call). Generous for a busy UI, bounded so a UI thread blocked
# waiting on the worker can never deadlock the capture forever.
_QT_CALL_TIMEOUT_S = 3.0

# restore() sentinel: the clipboard holds a newer user copy, so the
# snapshot was deliberately NOT put back. Mapped to True by restore()
# (preserving the user's copy is the correct outcome), kept distinct
# internally so the state bookkeeping can tell it from a real restore.
_RESTORE_SKIPPED = object()


class ClipboardBusyError(RuntimeError):
    """The clipboard stayed busy (another process holds it open) past the
    bounded open retries. The ONLY retryable restore failure -- every
    other restore failure is permanent. Selection capture retries this
    up to its attempt bound, exactly like .tmp's IllegalStateException
    branch in ``SelectionCapture.restoreWithRetry``."""


class _BackendMissing(Exception):
    """The platform's rich clipboard backend is not installed (e.g.
    PyObjC on macOS). Distinct from an incomplete snapshot: a missing
    backend may fall back to the Qt mime snapshot, an incomplete one
    must fail closed."""


# --- restore-guard state -------------------------------------------------
#
# snapshot() registers what it captured (content signature + generation
# counter); note_own_clipboard() registers the intermediate content
# that is OURS (the synthetic copy); write_text() registers our own
# plain-text writes. restore() compares the live clipboard against
# those records and refuses to overwrite anything else. The registry
# is keyed by id(token) and holds a strong reference so an id can
# never be recycled under a live entry; it is capped because tokens
# are normally restored within milliseconds and a leaked entry must
# not accumulate.

_STATE_LOCK = threading.RLock()
_SNAPSHOT_STATE = {}          # id(token) -> state dict (insertion ordered)
_SNAPSHOT_STATE_CAP = 16
_LAST_OWN_WRITE = None        # {"text": str, "seq": int} or None
# Strict event ordering for own-write vs snapshot. Wall/monotonic
# timestamps are NOT enough: Windows' monotonic clock ticks at
# ~15.6 ms, so a write made BEFORE a snapshot can carry the same
# timestamp as the snapshot and be mistaken for intermediate content
# written after it -- restore then overwrites a user's identical
# re-copy (win32 CI: "restore preserves user copy matching a stale
# own write"). A process-local counter orders events exactly.
_EVENT_ORDER = [0]


def _next_order():
    with _STATE_LOCK:
        _EVENT_ORDER[0] += 1
        return _EVENT_ORDER[0]


def _register_snapshot(token, sig, seq, text):
    with _STATE_LOCK:
        _SNAPSHOT_STATE[id(token)] = {
            "token": token, "snapshot_sig": sig, "snapshot_seq": seq,
            "snapshot_text": text, "at": time.monotonic(),
            "order": _next_order(),
            "expected_sig": None,
            "expected_seq": None, "expected_text": None,
        }
        while len(_SNAPSHOT_STATE) > _SNAPSHOT_STATE_CAP:
            _SNAPSHOT_STATE.pop(next(iter(_SNAPSHOT_STATE)))


def _state_for(token):
    with _STATE_LOCK:
        state = _SNAPSHOT_STATE.get(id(token))
        if state is not None and state["token"] is token:
            return state
    return None


def _entries_sig(entries):
    """Order-independent content signature of ``[(key, bytes), ...]``."""
    return tuple(sorted(
        (key, hashlib.sha256(bytes(data)).hexdigest())
        for key, data in entries))


def _valid_seq(seq):
    return seq if isinstance(seq, int) and seq >= 0 else None


# --- plain-text read/write ------------------------------------------------

def write_text(text) -> bool:
    """Write text to the clipboard; True on success (native FUN_0043BE56).

    pyperclip first: this is also called from worker threads
    (``selection`` restore), where touching the Qt clipboard would be
    thread-unsafe. Writing via xclip cannot deadlock -- it takes
    ownership, it never waits on the current owner. The Qt fallback is
    marshaled to the UI thread (see ``_qt_call``). UI-thread callers
    that need a read use ``read_text_qt()`` instead (B1).

    A successful write is registered as OUR content, so a later
    ``restore()`` can tell it apart from a newer user copy.
    """
    text = "" if text is None else str(text)
    ok = False
    try:
        import pyperclip
        pyperclip.copy(text)
        ok = True
    except Exception:
        def _write(cb):
            cb.setText(text)
            return True
        ok, _ = _qt_call(_write)
    if ok:
        global _LAST_OWN_WRITE
        with _STATE_LOCK:
            _LAST_OWN_WRITE = {"text": text,
                               "seq": _valid_seq(sequence()),
                               "at": time.monotonic(),
                               "order": _next_order()}
    return bool(ok)


def read_text() -> str:
    """Read the clipboard as text; "" when unavailable/empty.

    pyperclip first: this is called from worker threads (the
    ``selection`` capture poll), where touching the Qt clipboard would
    be thread-unsafe -- and from a worker it cannot deadlock, because
    the UI thread stays free to serve the X11 selection request. The
    Qt fallback is marshaled to the UI thread. UI-thread callers must
    use ``read_text_qt()`` instead (B1).
    """
    try:
        import pyperclip
        return pyperclip.paste() or ""
    except Exception:
        pass
    return read_text_qt()


def read_text_qt() -> str:
    """Read the clipboard as text via Qt; "" if unavailable.

    The running app's Qt clipboard, same-process (no subprocess, no
    round-trip to an external owner), so it cannot deadlock the way
    ``pyperclip.paste()`` does when this app itself owns the clipboard:
    xclip waits for the selection owner to answer, and when the owner
    IS this app on the blocked UI thread the whole app freezes (B1:
    ``_clipboard_text`` hotkey paths). Safe from any thread: off the
    UI thread the read is marshaled onto it. Returns "" (not None)
    when there is no QApplication -- callers then fall back to
    ``read_text()``.
    """
    ok, value = _qt_call(lambda cb: cb.text() or "")
    return value if ok and value else ""


def _qt_clipboard():
    """The running app's ``QClipboard``, or None without a QApplication.

    Lazy import: this module is core and must stay importable where
    PySide6 is absent (headless tests, the ``keyboard``-only paths).
    Always called on the UI thread by ``_qt_call`` (or directly by
    UI-thread code); tests may substitute a fake clipboard here.
    """
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return None
        return app.clipboard()
    except Exception:
        return None


_INVOKER_CLASS = None


def _invoker_class():
    """A QObject whose ``run`` slot executes a callable on its thread.

    Built lazily: defining it needs PySide6, which this core module
    must not require at import time.
    """
    global _INVOKER_CLASS
    if _INVOKER_CLASS is None:
        from PySide6.QtCore import QObject, Slot

        class _Invoker(QObject):
            def __init__(self, fn):
                super().__init__()
                self._fn = fn
                self.result = (False, None)
                self.done = threading.Event()
                self.lock = threading.Lock()
                self.cancelled = False
                self.started = False

            @Slot()
            def run(self):
                with self.lock:
                    if self.cancelled:
                        self.done.set()
                        return
                    self.started = True
                try:
                    self.result = (True, self._fn())
                except Exception:
                    self.result = (False, None)
                finally:
                    self.done.set()

        _INVOKER_CLASS = _Invoker
    return _INVOKER_CLASS


def _qt_call(fn):
    """Run ``fn(clipboard)`` on the Qt UI thread; ``(ok, value)``.

    Direct when already on the UI thread (or when there is no
    QApplication but a clipboard seam exists -- the test fake).
    Otherwise the call is queued to the application thread and awaited
    for ``_QT_CALL_TIMEOUT_S``. On timeout the queued call is
    cancelled under a lock, so it can never execute after failure was
    reported; if it had already started, we wait for it to finish
    rather than report failure for a mutation that is landing.
    ``ok`` is False when there is no Qt clipboard, the call raised,
    or it timed out -- callers report that honestly instead of
    touching ``QClipboard`` from the wrong thread.
    """
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
    except Exception:
        app = None
    if app is None:
        cb = _qt_clipboard()
        if cb is None:
            return (False, None)
        try:
            return (True, fn(cb))
        except Exception:
            return (False, None)
    try:
        from PySide6.QtCore import QThread
        on_ui = QThread.currentThread() is app.thread()
    except Exception:
        on_ui = False
    if on_ui:
        cb = _qt_clipboard()
        if cb is None:
            return (False, None)
        try:
            return (True, fn(cb))
        except Exception:
            return (False, None)
    # Worker thread: marshal. The invoker is moved to the UI thread
    # and invoked queued; ``_qt_clipboard`` is resolved inside the
    # slot so even obtaining the QClipboard happens on the UI thread.
    try:
        from PySide6.QtCore import QMetaObject, Qt
        invoker = _invoker_class()(lambda: fn(_qt_clipboard()))
        invoker.moveToThread(app.thread())
        QMetaObject.invokeMethod(invoker, "run",
                                 Qt.ConnectionType.QueuedConnection)
    except Exception:
        return (False, None)
    if not invoker.done.wait(_QT_CALL_TIMEOUT_S):
        with invoker.lock:
            if not invoker.started:
                invoker.cancelled = True
                _discard_invoker(invoker)
                return (False, None)
        # Already running on the UI thread: its result is the truth.
        invoker.done.wait()
    _discard_invoker(invoker)
    return invoker.result


def _discard_invoker(invoker):
    try:
        from PySide6.QtCore import QMetaObject, Qt
        QMetaObject.invokeMethod(invoker, "deleteLater",
                                 Qt.ConnectionType.QueuedConnection)
    except Exception:
        pass


def sequence() -> int:
    """Monotonic clipboard change counter (native FUN_0043BF30); -1 if
    the platform counter is unavailable.

    Windows: ``GetClipboardSequenceNumber``. macOS: NSPasteboard's
    ``changeCount`` — the same "did the pasteboard change" signal,
    reached through libobjc so no PyObjC dependency is added.
    """
    try:
        import sys
        if sys.platform == "darwin":
            return _darwin_change_count()
        if sys.platform != "win32":
            return -1
        import ctypes
        fn = ctypes.windll.user32.GetClipboardSequenceNumber
        # The API returns a DWORD -- UNSIGNED 32-bit. ctypes' default
        # c_int restype reads values above 2^31 as NEGATIVE, which the
        # capture poll would mistake for a counter blink (``now < 0``)
        # and never see the wrap as a change. c_uint32 keeps the whole
        # range positive so mark/check compare as plain unsigned
        # integers, matching .tmp WindowsClipboardChangeMonitor whose
        # tokens only ever compare for inequality.
        fn.restype = ctypes.c_uint32
        fn.argtypes = []
        seq = int(fn())
        # The API returns 0 on failure; upstream mark() maps 0 to
        # "unavailable" -- a zero token would compare unequal to almost
        # anything and fabricate changes.
        return seq if seq else -1
    except Exception:
        return -1


def signature():
    """Cheap content signature of the clipboard, for change detection.

    .tmp ``SystemClipboard.signature`` / ``SignatureClipboardChangeMonitor``:
    the fallback change monitor on platforms WITHOUT a generation
    counter. Where a Qt application is running on Linux the signature
    covers every ``QMimeData`` format (names + per-format hashes, the
    image included), so a rich-text re-copy with identical plain text
    still registers -- and a failed Qt read returns None ("not a
    change", never a confirmed one) instead of silently switching to
    a different signature domain mid-poll. Without Qt it hashes the
    pyperclip text, upstream's "most changes are seen, identical
    re-copy is not" contract.
    """
    import sys
    if sys.platform.startswith("linux"):
        try:
            from PySide6.QtWidgets import QApplication
            has_app = QApplication.instance() is not None
        except Exception:
            has_app = False
        if has_app:
            ok, sig = _qt_call(
                lambda cb: _qt_mime_state(cb)[0] if cb is not None
                else None)
            return sig if ok else None
    try:
        import pyperclip
        import zlib
        text = pyperclip.paste()
    except Exception:
        text = None
        ok, value = _qt_call(
            lambda cb: cb.text() if cb is not None else None)
        if ok:
            text = value
    if text is None:
        return None
    import zlib
    return zlib.crc32(str(text).encode("utf-8", "replace"))


# --- snapshot / restore ---------------------------------------------------

def snapshot():
    """Capture the clipboard's full contents for later restore.

    .tmp's ``SelectionCapture`` snapshots before synthesizing Copy and
    restores afterwards, so a translation trigger never clobbers what
    the user had copied (an image, a file, rich text -- not just a
    string). This returns an opaque token for ``restore()``, or None
    where a faithful snapshot is not possible; callers treat None as
    "do not restore" (and fail closed before copying) rather than
    risk destroying content they cannot put back.

    Windows: every clipboard format's raw HGLOBAL bytes. macOS: every
    pasteboard item/type via PyObjC when installed; without PyObjC
    the Qt ``QMimeData`` snapshot is the fallback (the app is a Qt
    app, so rich formats survive), and with neither, None -- an
    honest "limited" instead of a text-only snapshot that would
    silently destroy rich content. Linux/other: the Qt mime snapshot,
    marshaled to the UI thread. A format that cannot be read back
    (delayed-render owner gone, promised pasteboard type with no
    data, image that will not serialize) makes the whole snapshot
    None: partial snapshots are never claimed as faithful.
    """
    try:
        import sys
        seq_before = _valid_seq(sequence())
        if sys.platform == "darwin":
            try:
                token = _darwin_snapshot()
                kind = "darwin"
            except _BackendMissing:
                token = _qt_snapshot("qt-mime")
                kind = "qt"
        elif sys.platform == "win32":
            token = _win_snapshot()
            kind = "win"
        elif sys.platform.startswith("linux"):
            token = _qt_snapshot("linux-qt")
            kind = "qt"
        else:
            token = _qt_snapshot("qt-mime")
            kind = "qt"
        if token is None:
            return None
        seq_after = _valid_seq(sequence())
        # Only trust the generation counter when it stood still across
        # the read; a moved counter means the snapshot may straddle a
        # user copy and its generation is unprovable.
        seq = seq_before if seq_before == seq_after else None
        sig, text = _token_sig_text(token, kind)
        _register_snapshot(token, sig, seq, text)
        return token
    except Exception:
        return None


def note_own_clipboard(token, text=None) -> bool:
    """Record that the clipboard's CURRENT content is ours.

    Selection capture calls this after the synthetic copy lands and
    its text is read, before ``restore()``: it pins the intermediate
    content (full signature + generation counter) that restore is
    allowed to overwrite. Without it, restore only overwrites the
    snapshot itself or our own ``write_text`` -- any other content is
    assumed to be the user's newer copy and preserved. ``text`` is
    the captured text, kept as a weaker fallback for when the current
    content cannot be signatured. No-op (False) for a token this
    module did not snapshot.
    """
    state = _state_for(token)
    if state is None:
        return False
    seq_before = _valid_seq(sequence())
    if seq_before is not None and seq_before == _valid_seq(sequence()):
        # A generation counter pins the intermediate content exactly;
        # no need to read (and hash) every format of a possibly large
        # captured copy. The text stays as the fallback if the
        # counter is unreadable by restore time.
        state["expected_sig"] = None
        state["expected_seq"] = seq_before
        state["expected_text"] = None if text is None else str(text)
        return True
    sig, _text, _plain = _current_state(token)
    seq_after = _valid_seq(sequence())
    state["expected_sig"] = sig
    state["expected_seq"] = (seq_before if seq_before == seq_after
                             else None)
    state["expected_text"] = None if text is None else str(text)
    return True


def restore(token, expected_text=None) -> bool:
    """Put a ``snapshot()`` token back -- unless the user copied since.

    True when the snapshot was restored OR when the clipboard holds a
    newer user copy that was deliberately preserved (overwriting it
    would destroy the user's content; leaving it is the correct
    outcome, and selection capture must not suppress its dispatch
    over it). False on a PERMANENT failure, and raises
    :class:`ClipboardBusyError` when the clipboard stayed busy past
    the bounded open retries -- the one failure a caller may retry
    (.tmp ``SelectionCapture.restoreWithRetry`` retries busy up to 3
    attempts and fails fast on anything else).

    ``expected_text`` optionally names intermediate content of ours
    (the captured copy) for callers that did not use
    :func:`note_own_clipboard`; the noted signature/counter, when
    present, is the stronger check and takes precedence.
    """
    if token is None:
        return False
    guard = _build_guard(token, expected_text)
    try:
        import sys
        if _is_qt_token(token):
            result = _qt_restore(token, guard)
        elif sys.platform == "darwin":
            result = _darwin_restore(token, guard)
        elif sys.platform == "win32":
            result = _win_restore(token, guard)
        else:
            return False
    except ClipboardBusyError:
        raise
    except Exception:
        return False
    if result is _RESTORE_SKIPPED:
        return True
    if result:
        state = _state_for(token)
        if state is not None:
            # The clipboard now holds the snapshot again: a repeat
            # restore of the same token stays provably ours.
            state["expected_sig"] = state["snapshot_sig"]
            state["expected_seq"] = _valid_seq(sequence())
            state["expected_text"] = state["snapshot_text"]
    return bool(result)


def _is_qt_token(token):
    return (isinstance(token, tuple) and len(token) >= 3
            and token[0] in ("linux-qt", "qt-mime"))


def _token_sig_text(token, kind=None):
    """``(signature, plain_text)`` derivable from a token alone."""
    try:
        if _is_qt_token(token):
            entries = list(token[3]) if len(token) > 3 else []
            if len(token) > 4 and token[4]:
                entries.append(("application/x-qt-image", token[4]))
            if len(token) > 3:
                return _entries_sig(entries), token[1]
            # Legacy 3-tuple: text only, no format signature.
            return None, token[1]
        import sys
        if kind == "win" or (kind is None and sys.platform == "win32"):
            return _entries_sig(token), _win_entries_text(token)
        if kind == "darwin" or (kind is None
                                and sys.platform == "darwin"):
            flat = [(t, bytes(d)) for item in token for t, d in item]
            return _entries_sig(flat), _darwin_entries_text(token)
    except Exception:
        pass
    return None, None


def _build_guard(token, expected_text):
    """What restore is allowed to overwrite, from all our records."""
    state = _state_for(token)
    sig, text = _token_sig_text(token)
    guard = {
        "sigs": set(), "seqs": set(), "expected_seq": None,
        "expected_text": None, "own_text": None, "legacy_text": None,
    }
    if sig is not None:
        guard["sigs"].add(sig)
    elif text is not None:
        # No format signature derivable (legacy text token): only a
        # plain-text clipboard holding that same text is provably the
        # snapshot, never a rich one that happens to share the text.
        guard["legacy_text"] = text
    if state is not None:
        if state["snapshot_sig"] is not None:
            guard["sigs"].add(state["snapshot_sig"])
        if state["snapshot_seq"] is not None:
            guard["seqs"].add(state["snapshot_seq"])
        if state["expected_sig"] is not None:
            guard["sigs"].add(state["expected_sig"])
        if state["expected_seq"] is not None:
            guard["seqs"].add(state["expected_seq"])
            guard["expected_seq"] = state["expected_seq"]
        if state["expected_text"] is not None \
                and state["expected_sig"] is None:
            # Weaker fallback, only when no signature could be pinned:
            # the captured text itself identifies our intermediate
            # content (which may legitimately be rich). A pinned
            # generation counter still outranks it in _guard_allows,
            # so a newer user copy of the same text is preserved.
            guard["expected_text"] = state["expected_text"]
    if expected_text is not None and guard["expected_text"] is None \
            and not (state is not None
                     and state["expected_sig"] is not None):
        guard["expected_text"] = str(expected_text)
    with _STATE_LOCK:
        own = _LAST_OWN_WRITE
    # Only a write made AFTER this snapshot can be the intermediate
    # content restore is allowed to overwrite. An older own write
    # whose text the user happens to re-copy later is the user's
    # newer copy, not ours.
    if own is not None and state is not None and _own_after(own, state):
        guard["own_text"] = own["text"]
        if own["seq"] is not None:
            guard["seqs"].add(own["seq"])
    return guard


def _own_after(own, state):
    """True iff our last write provably happened after the snapshot.

    Exact event counter when both records carry one; the timestamp
    fallback (records injected without an order) must be STRICTLY
    later -- equality is the stale-write ambiguity, never proof.
    """
    own_order = own.get("order")
    state_order = state.get("order")
    if isinstance(own_order, int) and isinstance(state_order, int):
        return own_order > state_order
    return own.get("at", 0) > state.get("at", 0)


def _guard_allows(guard, sig, text, plain_only, seq):
    """True iff the live clipboard is provably ours / unchanged.

    ``sig``/``text``/``seq`` may be None when unreadable; unreadable
    is never proof, so it never allows an overwrite by itself.
    """
    if guard is None:
        return True
    seq = _valid_seq(seq)
    if seq is not None and seq in guard["seqs"]:
        return True
    if seq is not None and guard["expected_seq"] is not None:
        # A generation counter newer than the copy we pinned is a
        # user copy even when its content happens to match ours.
        return False
    if sig is not None and sig in guard["sigs"]:
        return True
    if guard["expected_text"] is not None and text is not None \
            and text == guard["expected_text"]:
        return True
    if plain_only and text is not None:
        if guard["own_text"] is not None and text == guard["own_text"]:
            return True
        if guard["legacy_text"] is not None \
                and text == guard["legacy_text"]:
            return True
    return False


def _current_state(token):
    """``(sig, text, plain_only)`` of the live clipboard for a token's
    platform; sig/text None when unreadable. Raises
    ClipboardBusyError for a busy Windows clipboard."""
    import sys
    try:
        if _is_qt_token(token):
            ok, value = _qt_call(
                lambda cb: _qt_mime_state(cb) if cb is not None
                else (None, None, False))
            return value if ok else (None, None, False)
        if sys.platform == "darwin":
            current = _darwin_snapshot()
            if current is None:
                return (None, _darwin_current_text(), False)
            flat = [(t, bytes(d)) for item in current for t, d in item]
            return (_entries_sig(flat), _darwin_entries_text(current),
                    _darwin_plain_only(current))
        if sys.platform == "win32":
            entries, complete = _win_current_entries()
            if entries is None:
                raise ClipboardBusyError("clipboard busy")
            return (_entries_sig(entries) if complete else None,
                    _win_entries_text(entries),
                    _win_plain_only(entries))
    except ClipboardBusyError:
        raise
    except Exception:
        pass
    return (None, None, False)


# --- Qt mime snapshot/restore (Linux; macOS/other fallback) --------------
#
# Token: (kind, text, crc32-of-text, entries, image_png) where entries
# is a tuple of (format, bytes) for every QMimeData format. The image
# is carried as PNG bytes beside the entries because Qt reports
# "application/x-qt-image" in formats() but data() for it is empty --
# the pixels live in imageData(). text/crc keep the historical token
# shape (regress_linux_x11 pins token[0]/token[1]); the crc is the
# same text hash signature() used before formats were covered.

_QT_PLAIN_FORMATS = frozenset({"text/plain", "text/plain;charset=utf-8"})


def _qt_mime_entries(mime):
    """``(entries, image_png, text)`` for a QMimeData, or None when a
    format cannot be captured faithfully."""
    if mime is None:
        return ((), None, "")
    entries = []
    image_png = None
    for fmt in mime.formats() or []:
        if fmt == "application/x-qt-image":
            continue  # pixels come from imageData(), below
        try:
            data = bytes(mime.data(fmt))
        except Exception:
            return None
        entries.append((fmt, data))
    if mime.hasImage():
        image_png = _image_to_png(mime.imageData())
        if not image_png:
            return None
    if mime.hasColor():
        have = dict(entries).get("application/x-color")
        if not have:
            # Qt normally exposes the color as #AARRGGBB bytes; if a
            # platform mime omits it, synthesize that exact form.
            try:
                color = mime.colorData()
                argb = "#%02x%02x%02x%02x" % (
                    color.alpha(), color.red(), color.green(),
                    color.blue())
                entries = [(f, d) for f, d in entries
                           if f != "application/x-color"]
                entries.append(("application/x-color",
                                argb.encode("ascii")))
            except Exception:
                return None
    if mime.hasUrls() and not dict(entries).get("text/uri-list"):
        return None
    text = mime.text() if mime.hasText() else ""
    return (tuple(entries), image_png, text or "")


def _image_to_png(image):
    try:
        from PySide6.QtCore import QBuffer, QIODevice
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        if not image.save(buf, "PNG"):
            return None
        data = bytes(buf.data())
        return data or None
    except Exception:
        return None


def _qt_mime_state(cb):
    """``(sig, text, plain_only)`` of the live Qt clipboard."""
    mime = cb.mimeData()
    if mime is None:
        return (_entries_sig(()), "", True)
    captured = _qt_mime_entries(mime)
    if captured is None:
        return (None, mime.text() if mime.hasText() else None, False)
    entries, image_png, text = captured
    sig_entries = list(entries)
    if image_png:
        sig_entries.append(("application/x-qt-image", image_png))
    plain_only = (image_png is None and all(
        fmt in _QT_PLAIN_FORMATS for fmt, _ in entries))
    return (_entries_sig(sig_entries), text, plain_only)


def _qt_snapshot(kind):
    import zlib

    def _snap(cb):
        if cb is None:
            return None
        captured = _qt_mime_entries(cb.mimeData())
        if captured is None:
            return None
        entries, image_png, text = captured
        return (kind, text,
                zlib.crc32(text.encode("utf-8", "replace")),
                entries, image_png)

    ok, token = _qt_call(_snap)
    return token if ok else None


def _linux_snapshot():
    return _qt_snapshot("linux-qt")


def _qt_restore(token, guard=None):
    """Put a Qt token back, guard-checked on the UI thread so the
    check and the write cannot be split by another Qt clipboard
    change. Returns True/False/_RESTORE_SKIPPED."""
    try:
        _kind, text, _sig = token[0], token[1], token[2]
        entries = token[3] if len(token) > 3 else None
        image_png = token[4] if len(token) > 4 else None
    except Exception:
        return False

    def _restore(cb):
        if cb is None:
            return False
        if guard is not None:
            sig, cur_text, plain_only = _qt_mime_state(cb)
            if not _guard_allows(guard, sig, cur_text, plain_only,
                                 sequence()):
                return _RESTORE_SKIPPED
        if entries is None:
            # Legacy text-only token.
            cb.setText(text or "")
            return True
        if not entries and not image_png:
            cb.clear()
            return True
        from PySide6.QtCore import QByteArray, QMimeData
        mime = QMimeData()
        for fmt, data in entries:
            mime.setData(fmt, QByteArray(bytes(data)))
        if image_png:
            from PySide6.QtGui import QImage
            image = QImage.fromData(QByteArray(bytes(image_png)),
                                    "PNG")
            if image.isNull():
                return False
            mime.setImageData(image)
        cb.setMimeData(mime)
        # Verify rather than claim: a platform mime backend that
        # dropped a format must be reported, not papered over.
        after = _qt_mime_entries(cb.mimeData())
        if after is None:
            return False
        after_entries, after_image, _ = after
        if dict(after_entries) != dict(entries):
            return False
        if bool(image_png) != bool(after_image):
            return False
        return True

    ok, result = _qt_call(_restore)
    return result if ok else False


def _linux_restore(token, guard=None):
    return _qt_restore(token, guard)


# --- macOS snapshot/restore (PyObjC when present) --------------------------

def _darwin_snapshot():
    """``[[(type, data), ...], ...]`` via PyObjC; None when a declared
    type has no readable data (promised/lazy types we cannot put
    back). Raises _BackendMissing without PyObjC."""
    try:
        import AppKit
    except Exception as exc:
        raise _BackendMissing("PyObjC/AppKit unavailable") from exc
    pb = AppKit.NSPasteboard.generalPasteboard()
    items = pb.pasteboardItems()
    if not items:
        # No items but declared types: content we cannot capture.
        try:
            if pb.types():
                return None
        except Exception:
            pass
        return []
    snap = []
    for item in items:
        entries = []
        for pbtype in item.types() or []:
            data = item.dataForType_(pbtype)
            if data is None:
                # A promised type with no data: restoring without it
                # would silently destroy it. Fail closed.
                return None
            entries.append((pbtype, data))
        snap.append(entries)
    return snap


def _darwin_entries_text(snap):
    for entries in snap or []:
        for pbtype, data in entries:
            if pbtype in ("public.utf8-plain-text",
                          "public.plain-text", "NSStringPboardType"):
                try:
                    return bytes(data).decode("utf-8", "replace")
                except Exception:
                    return None
    return "" if not snap else None


def _darwin_plain_only(snap):
    plain = {"public.utf8-plain-text", "public.plain-text",
             "NSStringPboardType"}
    return all(pbtype in plain for entries in snap or []
               for pbtype, _ in entries)


def _darwin_current_text():
    try:
        import AppKit
        pb = AppKit.NSPasteboard.generalPasteboard()
        value = pb.stringForType_("public.utf8-plain-text")
        return None if value is None else str(value)
    except Exception:
        return None


def _darwin_build_items(AppKit, snap):
    """Pasteboard items for a snapshot, or None if any type refuses
    its data -- checked BEFORE clearContents so a failed build never
    destroys the live clipboard."""
    objects = []
    for entries in snap or []:
        item = AppKit.NSPasteboardItem.alloc().init()
        for pbtype, data in entries:
            if not item.setData_forType_(data, pbtype):
                return None
        objects.append(item)
    return objects


def _darwin_restore(snap, guard=None):
    try:
        import AppKit
    except Exception:
        # The token came from PyObjC but the backend is gone: report
        # failure honestly instead of a text-only imitation restore.
        return False
    pb = AppKit.NSPasteboard.generalPasteboard()
    if guard is not None:
        sig, text, plain_only = _current_state(snap)
        if not _guard_allows(guard, sig, text, plain_only, sequence()):
            return _RESTORE_SKIPPED
    objects = _darwin_build_items(AppKit, snap)
    if objects is None:
        return False
    # Keep a rollback copy: if writeObjects fails after the clear,
    # the clipboard would otherwise be left empty and the failure
    # would have destroyed the user's content on top of reporting it.
    current = _darwin_snapshot()
    pb.clearContents()
    if not objects:
        return True
    if pb.writeObjects_(objects):
        return True
    if current:
        rollback = _darwin_build_items(AppKit, current)
        if rollback:
            pb.clearContents()
            pb.writeObjects_(rollback)
    return False


def _darwin_change_count() -> int:
    """``NSPasteboard.generalPasteboard.changeCount`` via raw libobjc.

    objc_msgSend is variadic, so each call site pins its own restype:
    ``generalPasteboard`` returns an object pointer, ``changeCount``
    returns NSInteger (a long). -1 on any failure — the caller treats
    that as "counter unavailable" and takes the bounded single-read
    path, exactly like the Windows fallback.
    """
    import ctypes
    # NSPasteboard lives in AppKit; without loading the framework
    # objc_getClass cannot resolve the class name.
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    lib.objc_getClass.restype = ctypes.c_void_p
    lib.objc_getClass.argtypes = [ctypes.c_char_p]
    lib.sel_registerName.restype = ctypes.c_void_p
    lib.sel_registerName.argtypes = [ctypes.c_char_p]
    msg = lib.objc_msgSend
    cls = lib.objc_getClass(b"NSPasteboard")
    if not cls:
        return -1
    msg.restype = ctypes.c_void_p
    msg.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    pb = msg(cls, lib.sel_registerName(b"generalPasteboard"))
    if not pb:
        return -1
    msg.restype = ctypes.c_long
    msg.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    return int(msg(pb, lib.sel_registerName(b"changeCount")))


# --- Windows snapshot/restore (pure ctypes, no pywin32 dependency) ------
#
# pywin32 is only an OPTIONAL extra in this project (``win32app.py`` is a
# standalone RE view); ``requirements.txt`` does not carry it, so the
# snapshot uses the Win32 clipboard API directly. A token is a list of
# ``(format, bytes)`` pairs -- the raw contents behind every HGLOBAL the
# clipboard currently offers. Byte copies are taken while the clipboard
# is open, so the handles never outlive ``CloseClipboard``; restore
# re-allocs a movable HGLOBAL per format and hands ownership to
# ``SetClipboardData`` (which frees it on success, so failures must
# ``GlobalFree`` explicitly).

_GMEM_MOVEABLE = 0x0002
_WIN_OPEN_RETRIES = 10
_WIN_OPEN_RETRY_S = 0.01

# Formats whose handle is NOT an HGLOBAL (HBITMAP / HPALETTE /
# HENHMETAFILE / owner-display): copying "bytes" behind them and
# handing an HGLOBAL back to SetClipboardData would corrupt the
# clipboard. CF_BITMAP/CF_PALETTE are synthesized by Windows from
# CF_DIB/CF_DIBV5, so when a DIB is captured they need no entry of
# their own; without a capturable counterpart the snapshot is
# incomplete and fails closed.
_WIN_NON_HGLOBAL = frozenset({2, 3, 9, 14, 0x80, 0x81, 0x82, 0x83, 0x84})
_WIN_SYNTHESIZED_FROM = {2: (8, 17), 9: (8, 17)}  # BITMAP/PALETTE <- DIB
_WIN_PLAIN_FORMATS = frozenset({1, 7, 13, 16})    # TEXT/OEM/UNICODE/LOCALE


def _win32_apis():
    """``(user32, kernel32)`` with clipboard prototypes pinned, or raise."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    return user32, kernel32


def _win_open(user32, retries=_WIN_OPEN_RETRIES):
    """``OpenClipboard`` with a bounded retry -- another app holding the
    clipboard is transient, so a single-shot open would spuriously fail
    the whole capture."""
    import time
    for _ in range(max(1, retries)):
        if user32.OpenClipboard(None):
            return True
        time.sleep(_WIN_OPEN_RETRY_S)
    return False


def _win_open_empty(user32, retries=_WIN_OPEN_RETRIES):
    """``OpenClipboard`` + ``EmptyClipboard`` with reopen-on-failure.

    Windows occasionally answers ``OpenClipboard`` with success but
    then fails ``EmptyClipboard`` with ERROR_CLIPBOARD_NOT_OPEN when
    calls land in quick succession (the open did not take). Retrying
    ``EmptyClipboard`` inside the same open cannot help, so the whole
    open+empty pair is retried -- verified live: a tight
    open/empty/close loop fails every second call until the pair is
    retried, and 8/8 succeed with this shape. Kept for
    tests/verify_win_clipboard.py; _win_restore inlines the same
    retry around its guard check.
    """
    import time
    for _ in range(max(1, retries)):
        if not user32.OpenClipboard(None):
            time.sleep(_WIN_OPEN_RETRY_S)
            continue
        if user32.EmptyClipboard():
            return True
        user32.CloseClipboard()
        time.sleep(_WIN_OPEN_RETRY_S)
    return False


def _win_format_bytes(kernel32, user32, fmt):
    """The bytes behind one clipboard format's HGLOBAL, or None when the
    format cannot be read right now (e.g. a delayed-render owner that
    declines to render)."""
    import ctypes
    handle = user32.GetClipboardData(fmt)
    if not handle:
        return None
    size = int(kernel32.GlobalSize(handle) or 0)
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr, size) if size else b""
    finally:
        kernel32.GlobalUnlock(handle)


def _win_read_entries(user32, kernel32):
    """``(entries, complete)`` for the OPEN clipboard.

    ``complete`` is False when any offered format could not be
    captured faithfully (unreadable delayed-render format, or a
    non-HGLOBAL format with no capturable synthesized counterpart):
    such a snapshot must fail closed, never restore partially.
    """
    formats = []
    fmt = 0
    while True:
        fmt = int(user32.EnumClipboardFormats(fmt) or 0)
        if not fmt:
            break
        formats.append(fmt)
    entries = []
    complete = True
    for fmt in formats:
        if fmt in _WIN_NON_HGLOBAL:
            counterparts = _WIN_SYNTHESIZED_FROM.get(fmt, ())
            if any(c in formats for c in counterparts):
                continue  # Windows regenerates it from the DIB
            complete = False
            continue
        try:
            data = _win_format_bytes(kernel32, user32, fmt)
        except Exception:
            data = None
        if data is None:
            complete = False
        else:
            entries.append((fmt, data))
    return entries, complete


def _win_current_entries():
    """``(entries, complete)`` of the live clipboard; entries None when
    the clipboard could not be opened (busy)."""
    user32, kernel32 = _win32_apis()
    if not _win_open(user32):
        return None, False
    try:
        return _win_read_entries(user32, kernel32)
    finally:
        user32.CloseClipboard()


def _win_entries_text(entries):
    for fmt, data in entries or []:
        if fmt == CF_UNICODETEXT:
            try:
                return bytes(data).decode("utf-16-le", "replace") \
                    .rstrip("\x00")
            except Exception:
                return None
    return "" if not entries else None


def _win_plain_only(entries):
    return all(fmt in _WIN_PLAIN_FORMATS for fmt, _ in entries or [])


def _win_snapshot():
    """``[(format, bytes)]`` for every clipboard format, or None when
    any format cannot be captured faithfully."""
    user32, kernel32 = _win32_apis()
    if not _win_open(user32):
        return None
    try:
        entries, complete = _win_read_entries(user32, kernel32)
        return entries if complete else None
    finally:
        user32.CloseClipboard()


def _win_restore(token, guard=None):
    """Rebuild the clipboard from a ``_win_snapshot`` token.

    The guard is checked while the clipboard is OPEN and before it is
    emptied, so a newer user copy cannot slip between check and
    write. Empty token (the clipboard was empty at snapshot time)
    still clears the current contents -- that IS the faithful
    restore. Returns True/False/_RESTORE_SKIPPED; raises
    ClipboardBusyError when the clipboard stayed locked past the
    bounded open retries. A partial format failure is reported
    honestly (False) rather than retried blindly.
    """
    import ctypes
    import time
    user32, kernel32 = _win32_apis()
    for _attempt in range(_WIN_OPEN_RETRIES):
        if not user32.OpenClipboard(None):
            time.sleep(_WIN_OPEN_RETRY_S)
            continue
        try:
            if guard is not None:
                entries, complete = _win_read_entries(user32, kernel32)
                if not _guard_allows(
                        guard,
                        _entries_sig(entries) if complete else None,
                        _win_entries_text(entries),
                        _win_plain_only(entries), sequence()):
                    return _RESTORE_SKIPPED
            if not user32.EmptyClipboard():
                # ERROR_CLIPBOARD_NOT_OPEN quirk: the open did not
                # take. Close and retry the whole open+check+empty
                # pair (verified live in the previous implementation).
                user32.CloseClipboard()
                time.sleep(_WIN_OPEN_RETRY_S)
                continue
            ok = True
            for fmt, data in token or []:
                # GlobalAlloc(0) is invalid; a zero-length payload
                # still needs a real (1-byte) movable block.
                handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE,
                                              max(1, len(data)))
                if not handle:
                    ok = False
                    continue
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    kernel32.GlobalFree(handle)
                    ok = False
                    continue
                try:
                    if data:
                        ctypes.memmove(ptr, data, len(data))
                finally:
                    kernel32.GlobalUnlock(handle)
                if not user32.SetClipboardData(int(fmt), handle):
                    # SetClipboardData owns the handle on success only.
                    kernel32.GlobalFree(handle)
                    ok = False
            return ok
        finally:
            # CloseClipboard after a failed EmptyClipboard retry is a
            # harmless no-op second close on Windows; the success and
            # skip paths close exactly the open they hold.
            try:
                user32.CloseClipboard()
            except Exception:
                pass
    raise ClipboardBusyError("clipboard still busy after open retries")
