"""One-shot launcher: the PySide6 front end.

This starts the PySide6 front end, the parity port whose windows are
drawn on the geometry measured off the native QTranslate 6.10.0. (The
old tkinter front end, ``start_app.py``, was retired on 2026-10-22 and
no longer exists.)

Usage (from the repo root):
  python -I start_qt.py [service] [target_lang] [theme]
  uv run --with PySide6 --with keyboard --with pyperclip -- python -I start_qt.py google vi

Checks the Python version and the runtime deps first and tells you
exactly what to install.
"""
import os
import sys

if sys.version_info < (3, 10):
    print("QTranslate needs Python 3.10 or newer -- you have %d.%d.%d."
          % sys.version_info[:3])
    print("Install Python 3.10+ (https://www.python.org/downloads/) and "
          "retry.")
    raise SystemExit(1)

# Script-relative, not cwd-relative: launching from another directory
# used to fail importing `qtranslate.qt.app`.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Crash capture before importing PySide6 or the app, so an import
# failure is recorded too (include_qt=False: Qt is not imported yet;
# app.main() re-installs idempotently with the Qt message handler).
# Installing the hook does NOT consume/delete a previous crash
# report -- that happens in app.main(), after the single-instance
# check below has passed.
try:
    from qtranslate import crash as _crash
    _crash.install_crash_hook(include_qt=False)
except Exception:
    pass

# Single-instance before dependency imports / extension loading /
# crash-report deletion: a second launch activates the running copy
# and exits without side effects. app.main() checks again (the
# guard recognises its own first check). Skipped for --selftest,
# which must run even while the app is up, and on import.
if __name__ == "__main__" and "--selftest" not in sys.argv[1:]:
    try:
        from qtranslate import single_instance as _single
        if _single.ensure_single(sys.argv[1:]):
            print("another QTranslate instance is already running "
                  "(activated it)")
            raise SystemExit(0)
    except SystemExit:
        raise
    except Exception:
        pass

missing = []
_linux_lib_hint = ""
try:
    import PySide6  # noqa: F401
except Exception as exc:
    missing.append("PySide6")
    # B6: on stock Linux the import dies on a missing SYSTEM library
    # (libEGL.so.1, libxcb-cursor, libxkbcommon-x11) with a bare
    # ImportError -- name the fix instead of a traceback.
    if sys.platform.startswith("linux"):
        _linux_lib_hint = (
            "  PySide6 failed to import (%s).\n"
            "  On Debian/Ubuntu this is usually a missing system "
            "library, not a pip problem:\n"
            "    sudo bash tools/install-linux-deps.sh\n"
            "  (or: sudo apt install libegl1 libgl1 libxkbcommon0 "
            "libxkbcommon-x11-0 libxcb-cursor0 libdbus-1-3 xclip)\n"
            % exc)
# `keyboard` aborts the process on macOS Cocoa (not a catchable ImportError),
# so only import it where the app actually uses global hotkeys: Windows.
if sys.platform == "win32":
    try:
        import keyboard  # noqa: F401
    except Exception:
        missing.append("keyboard")
try:
    import pyperclip  # noqa: F401
except Exception:
    missing.append("pyperclip")

if missing:
    print("Missing: " + ", ".join(missing))
    if _linux_lib_hint:
        print(_linux_lib_hint, end="")
    print("Install with:  pip install -r requirements.txt")
    print("  (or just the missing ones:  pip install %s)"
          % " ".join(missing))
    print("Or run zero-install:")
    print("  uv run --with PySide6 --with keyboard --with pyperclip -- "
          "python -I start_qt.py")
    raise SystemExit(1)

from qtranslate.qt.app import main

if __name__ == "__main__":
    main()
