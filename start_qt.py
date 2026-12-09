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

missing = []
try:
    import PySide6  # noqa: F401
except Exception:
    missing.append("PySide6")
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
