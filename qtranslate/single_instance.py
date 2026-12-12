"""Single-instance guard — port of `FUN_00435175` (row A2).

Native (decompiled 2026-10-15): if the command line does NOT contain
``allow-multiple-instances``, find the existing window by class
``QTranslate_ApplicationWindow``; when found, ``PostMessage(hwnd,
WM_COMMAND=0x111, 0x8009)`` to activate it and return 1 (caller exits
without starting a second copy).

The port mirrors this: ``ensure_single(argv)`` returns ``True`` when the
caller should exit (an existing instance was activated), ``False`` when
startup may continue. ``find_window``/``activate``/``argv_has_flag`` are
injectable so the logic is testable headless; macOS and Linux use an
flock'd lockfile in ``~/.config/QTranslate/instance.lock`` instead of
a window lookup, and Linux additionally tries to raise the first
copy's window over X11.

The tk UI registers the class name through the root window title; the
exact HWND discovery uses ``FindWindowW`` with the same class string the
native binary uses.
"""
from __future__ import annotations

import sys

WINDOW_CLASS = "QTranslate_ApplicationWindow"
ACTIVATE_COMMAND = 0x8009
WM_COMMAND = 0x111
MULTI_FLAG = "allow-multiple-instances"


def _window_is_this_app(hwnd) -> bool:
    """True when ``hwnd``'s owning process is this app's own runtime.

    The caption fallback in ``_default_find`` matches ANY top-level window
    titled "QTranslate" -- including the *native* Swing install
    (``C:\\Program Files (x86)\\QTranslate\\QTranslate.exe``), which carries
    the same title. Without this check the port refused to start whenever
    the native app was running (found live 2026-12-04: launch printed
    "another QTranslate instance is already running" with only the native
    exe up). Own runtime = the same executable image (frozen bundle) or a
    python interpreter (script mode, any venv). A foreign ``QTranslate.exe``
    is not us.
    """
    try:
        import ctypes
        import os
        u = ctypes.windll.user32
        k = ctypes.windll.kernel32
        pid = ctypes.c_ulong(0)
        u.GetWindowThreadProcessId.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        u.GetWindowThreadProcessId.restype = ctypes.c_ulong
        if not u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) or not pid.value:
            return True  # cannot prove foreign -> keep old behaviour
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int,
                                  ctypes.c_ulong]
        h = k.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
        if not h:
            return True
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(len(buf))
            k.QueryFullProcessImageNameW.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong,
                ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
            k.QueryFullProcessImageNameW.restype = ctypes.c_int
            if not k.QueryFullProcessImageNameW(h, 0, buf,
                                                ctypes.byref(size)):
                return True
            owner = os.path.normcase(os.path.normpath(buf.value))
        finally:
            k.CloseHandle.argtypes = [ctypes.c_void_p]
            k.CloseHandle(h)
        me = os.path.normcase(os.path.normpath(sys.executable or ""))
        base = os.path.basename(owner)
        return owner == me or base.startswith("python")
    except Exception:
        return True


def _default_find():
    try:
        from ctypes import windll as _wd
        hwnd = _wd.user32.FindWindowW(WINDOW_CLASS, None)
        if not hwnd:
            # The Qt port's window is a QWidget: its Win32 class is Qt's
            # own ("Qt6QWindowIcon" etc.), never WINDOW_CLASS, so the
            # native lookup alone can NEVER find it -- single-instance
            # silently allowed every second copy (found live 2026-11-08).
            # The caption is "QTranslate" in every shipped locale pack,
            # so the title is the honest fallback handle.
            hwnd = _wd.user32.FindWindowW(None, "QTranslate")
        hwnd = int(hwnd or 0)
        # EITHER lookup can hit the *native* Swing install: it registers
        # WINDOW_CLASS itself and its main window carries the "QTranslate"
        # caption. Only a window owned by this app's own runtime counts
        # (see _window_is_this_app; found live 2026-12-04).
        if hwnd and not _window_is_this_app(hwnd):
            return 0
        return hwnd
    except Exception:
        return 0


def _default_activate(hwnd):
    try:
        from ctypes import windll as _wd
        u = _wd.user32
        # Native posts WM_COMMAND 0x8009 and its own wndproc activates
        # itself. Qt's wndproc ignores the command, so restore +
        # foreground the HWND directly (best effort -- SetForeground-
        # Window can lose the foreground lock cross-process, but the
        # window still comes back).
        u.ShowWindow(hwnd, 9)          # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        u.BringWindowToTop(hwnd)
        return bool(u.PostMessageW(hwnd, WM_COMMAND,
                                   ACTIVATE_COMMAND, 0))
    except Exception:
        return False


_DARWIN_LOCK_FD = None
# Set once the DEFAULT check has passed in this process: the launcher
# (start_qt.py) checks before importing PySide6 and app.main() checks
# again, and the second check must recognise *itself* -- re-flocking
# the lockfile from the same process fails (flock is per open-file
# description), which would make the app refuse to start because of
# its own first check. Injected find/activate doubles (tests) bypass
# the cache entirely.
_DEFAULT_SINGLE_OK = False


def _darwin_single() -> bool:
    """macOS single-instance: an flock'd lockfile in the config dir.

    Returns True when another copy holds the lock (this launch must
    exit). The descriptor stays open for the process's life; the lock
    releases when the process dies, so a crashed copy never wedges the
    next launch.
    """
    return _flock_single()


def _flock_single() -> bool:
    """Single-instance via an flock'd lockfile in the config dir.

    Shared by macOS and Linux (``~/.config/QTranslate/instance.lock``).
    Returns True when another copy holds the lock (this launch must
    exit). The descriptor stays open for the process's life; the lock
    releases when the process dies, so a crashed copy never wedges the
    next launch.
    """
    global _DARWIN_LOCK_FD
    try:
        import fcntl
        import os
        d = os.path.expanduser("~/.config/QTranslate")
        os.makedirs(d, exist_ok=True)
        fd = os.open(os.path.join(d, "instance.lock"),
                     os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return True
        _DARWIN_LOCK_FD = fd
        return False
    except Exception:
        return False


def ensure_single(argv=None, find_window=None, activate=None):
    """``True`` = another instance was activated; caller must exit.

    ``argv`` carries the command line (checked for the multi-instance
    flag); ``find_window``/``activate`` default to the Win32 calls and
    are fakeable in tests.
    """
    global _DEFAULT_SINGLE_OK
    args = list(argv) if argv is not None else []
    # Exact token (optionally dashed), not a substring: a service or
    # file argument merely CONTAINING the flag text must not disable
    # the guard.
    if any(str(a).lstrip("-") == MULTI_FLAG for a in args):
        return False
    if find_window is None and activate is None and _DEFAULT_SINGLE_OK:
        return False
    if find_window is None and (sys.platform == "darwin"
                                or sys.platform.startswith("linux")):
        # The flock lockfile is the single-instance guard on macOS and
        # Linux alike (Windows keeps the FindWindowW path below). On
        # Linux a second launch also tries to raise the first copy's
        # window via X11 -- best effort, the exit is what matters.
        if not _flock_single():
            _DEFAULT_SINGLE_OK = True
            return False
        if sys.platform.startswith("linux"):
            try:
                from qtranslate import linux_x11
                linux_x11.activate_window("QTranslate")
            except Exception:
                pass
        return True
    find = find_window if find_window is not None else _default_find
    act = activate if activate is not None else _default_activate
    try:
        hwnd = find()
    except Exception:
        hwnd = 0
    if not hwnd:
        if find_window is None and activate is None:
            _DEFAULT_SINGLE_OK = True
        return False
    try:
        act(hwnd)
    except Exception:
        pass
    return True
