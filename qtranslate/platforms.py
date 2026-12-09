"""Platform interfaces + Windows adapter — Slice 4 (approved 2026-10-15).

Per ``ARCHITECTURE.md`` §4: Core talks to Clipboard/Hotkey/Capture/Audio/
Window/Paths/SpeechInput through these interfaces, never through
concrete Windows calls. The Windows adapter wraps current behavior;
any other platform reports capabilities honestly as unavailable until
a real adapter exists.

tkinter-free (pinned by ``tests/regress_platforms.py``).
"""
from __future__ import annotations


class Capability:
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    NEEDS_PERMISSION = "needs-permission"


class Clipboard:
    def read_text(self):
        raise NotImplementedError

    def write_text(self, text):
        raise NotImplementedError

    def sequence(self):
        """Monotonic change counter (native: GetClipboardSequenceNumber)."""
        raise NotImplementedError


class Hotkey:
    def add(self, spec, callback):
        raise NotImplementedError

    def remove(self, spec):
        raise NotImplementedError


class Capture:
    def grab_region(self, box):
        raise NotImplementedError


class Audio:
    def play_text(self, text, lang, slow=False):
        raise NotImplementedError


class Window:
    def flash(self, hwnd=None):
        raise NotImplementedError


class Paths:
    def app_data(self):
        raise NotImplementedError

    def extensions_dir(self):
        raise NotImplementedError


def app_data_dir() -> str:
    """The per-user data directory (D16).

    Windows: ``%APPDATA%\\QTranslate``. Everywhere else:
    ``~/.config/QTranslate``.

    The native keeps its ``Options.json`` in the Windows location; the
    port keeps the same shape everywhere, so its settings file does not
    land in the CURRENT WORKING DIRECTORY. It used to: ``%APPDATA%`` is
    empty off Windows, ``os.path.join("", "QTranslate", "Options.json")``
    is a RELATIVE path, and on macOS -- where the filesystem is
    case-insensitive -- that resolved to ``qtranslate/Options.json``
    *inside the package directory*.
    """
    import os
    base = os.environ.get("APPDATA", "")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "QTranslate")


class SpeechInput:
    def recognize_once(self, lang):
        raise NotImplementedError


class WindowsAdapter:
    """Current Windows behavior behind the interfaces."""

    clipboard = Capability.AVAILABLE
    hotkey = Capability.AVAILABLE
    capture = Capability.AVAILABLE
    audio = Capability.AVAILABLE
    window = Capability.AVAILABLE
    paths = Capability.AVAILABLE
    speech = Capability.NEEDS_PERMISSION  # SAPI/COM recognizer

    def read_text(self):
        try:
            import pyperclip
            return pyperclip.paste() or ""
        except Exception:
            return ""

    def write_text(self, text):
        try:
            import pyperclip
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def sequence(self):
        try:
            import ctypes
            return int(ctypes.windll.user32.GetClipboardSequenceNumber())
        except Exception:
            return -1

    def app_data(self):
        """Per-user app-data dir (D16): ``%APPDATA%/QTranslate``."""
        return app_data_dir()

    def extensions_dir(self):
        """Where QTranslate looks for user extensions (D16).

        Never the install directory: extensions survive app updates and
        need no admin rights. Discovery is fail-open (see ``extensions``).
        """
        import os
        return os.path.join(self.app_data(), "extensions")

    def capability(self, name):
        return getattr(self, name, Capability.UNAVAILABLE)


class MacOSAdapter:
    """The platform pieces that need no Win32: clipboard, paths.

    The Win32-only halves (the low-level mouse hook, the clipboard
    sequence counter, SAPI speech) stay unavailable honestly on macOS.

    ``hotkey`` stays UNAVAILABLE on purpose: this flag is what
    ``keyboard_module()`` reads, and importing ``keyboard`` on macOS
    ABORTS the process inside CoreFoundation (macOS 26, measured
    2026-10-28). The macOS front end does not use that package at all --
    it registers through Carbon (``qtranslate.macos_hotkeys``), which
    needs no Accessibility permission and cannot take the app down.
    """

    clipboard = Capability.AVAILABLE
    paths = Capability.AVAILABLE

    def read_text(self):
        try:
            import pyperclip
            return pyperclip.paste() or ""
        except Exception:
            return ""

    def write_text(self, text):
        try:
            import pyperclip
            pyperclip.copy(text)
            return True
        except Exception:
            return False

    def app_data(self):
        """macOS's own location, NOT ``app_data_dir()``.

        ``app_data_dir`` reads ``%APPDATA%`` first, which is set on
        Windows -- so calling it from this adapter returned the WINDOWS
        path. On a Mac that is invisible, but the adapter is also the
        only way a non-Windows host is tested here, and a test that
        asserts a Windows path on a "macOS" adapter proves nothing. The
        home directory is what macOS has.
        """
        import os
        return os.path.join(os.path.expanduser("~"), ".config", "QTranslate")

    def extensions_dir(self):
        """``~/.config/QTranslate/extensions``."""
        import os
        return os.path.join(self.app_data(), "extensions")

    def capability(self, name):
        return getattr(self, name, Capability.UNAVAILABLE)


class LinuxAdapter:
    """The platform pieces that work on Linux/X11: clipboard via
    ``clipboard`` (pyperclip, Qt fallback), paths, and the global
    hotkey + key synthesis through ``qtranslate.linux_x11``
    (XGrabKey/XTest via python-xlib).

    ``hotkey`` is dynamic: the X11 session may be absent (Wayland,
    headless), so ``capability("hotkey")`` probes ``linux_x11``
    instead of trusting the class attribute. ``sequence`` has no X11
    counterpart -- the clipboard change monitor there is the content
    signature (``clipboard.signature``), exactly like upstream's
    ``SignatureClipboardChangeMonitor`` off Windows.
    """

    clipboard = Capability.AVAILABLE
    hotkey = Capability.AVAILABLE
    paths = Capability.AVAILABLE

    def read_text(self):
        try:
            from qtranslate import clipboard as _cb
            return _cb.read_text()
        except Exception:
            return ""

    def write_text(self, text):
        try:
            from qtranslate import clipboard as _cb
            return bool(_cb.write_text(text))
        except Exception:
            return False

    def sequence(self):
        # No X11 clipboard generation counter exists; -1 is the
        # "counter unavailable" signal the capture poll already
        # understands (it falls back to the content signature).
        return -1

    def app_data(self):
        """``~/.config/QTranslate`` (same as macOS)."""
        import os
        return os.path.join(os.path.expanduser("~"), ".config", "QTranslate")

    def extensions_dir(self):
        """``~/.config/QTranslate/extensions``."""
        import os
        return os.path.join(self.app_data(), "extensions")

    def capability(self, name):
        if name == "hotkey":
            try:
                from qtranslate import linux_x11
                return (Capability.AVAILABLE if linux_x11.available()
                        else Capability.UNAVAILABLE)
            except Exception:
                return Capability.UNAVAILABLE
        return getattr(self, name, Capability.UNAVAILABLE)


class UnavailableAdapter:
    """Honest fallback: every capability reports unavailable."""

    def __getattr__(self, name):
        if name == "capability":
            return lambda _n: Capability.UNAVAILABLE
        raise NotImplementedError("unavailable on this platform: %s" % name)


def current():
    """The adapter for this machine."""
    try:
        import sys
        if sys.platform == "win32":
            return WindowsAdapter()
        if sys.platform == "darwin":
            return MacOSAdapter()
        if sys.platform.startswith("linux"):
            return LinuxAdapter()
    except Exception:
        pass
    return UnavailableAdapter()


def keyboard_module():
    """The key backend, or ``None`` where it cannot work.

    Windows: the ``keyboard`` package. Linux: ``qtranslate.linux_x11``
    (XGrabKey/XTest) when an X11 session is reachable -- it exposes
    the same ``add_hotkey`` / ``unhook_all_hotkeys`` / ``send`` /
    ``is_pressed`` surface the callers use, so ``hotkeys.install()``
    and ``sendkeys.send`` work unchanged. macOS: None -- importing
    ``keyboard`` there ABORTS the process (SIGABRT inside
    CoreFoundation) when the Accessibility permission has not been
    granted, so a caller that imports it "inside a try" does not get
    an exception -- it gets a dead process. The platform adapter
    already reports the global-hotkey hook as unavailable off Windows,
    so that is what decides, and nothing imports the package where it
    cannot run.

    The package is a pure-python wrapper over the Win32 keyboard hook
    on Windows and over the macOS event tap on macOS; the mouse hook
    and the clipboard sequence counter are the other Win32-only pieces.
    """
    import sys
    if sys.platform.startswith("linux"):
        try:
            from qtranslate import linux_x11
        except Exception:
            return None
        return linux_x11 if linux_x11.available() else None
    if current().capability("hotkey") != Capability.AVAILABLE:
        return None
    try:
        import keyboard
    except Exception:
        return None
    return keyboard
