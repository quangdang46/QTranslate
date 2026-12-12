"""Key synthesis — port of `FUN_0043BD5C` (row: SendInput synth).

Native: Ctrl-down → key-down → `Sleep(0x20)` → key-up → Ctrl-up, via a
zeroed `tagINPUT` + `SendInput(1, &input, 0x1C)` (IAT `0x50D504`). The
port uses the `keyboard` package on Windows; this module wraps
`send`/`write` so the call sites are testable (the backend is injectable)
and report honestly instead of raising when the library is absent.

Two hard rules learned on macOS (2026-10-28):

- NEVER ``import keyboard`` directly. On macOS the import ABORTS the
  process inside CoreFoundation (SIGABRT, ``__CFDataValidateRange``) —
  a ``try`` cannot catch it. The only door is
  ``platforms.keyboard_module()``, which returns ``None`` off Windows.
- On macOS the synthesis goes through ``qtranslate.macos_input``
  (CoreGraphics CGEvent), which needs the Accessibility grant and
  reports False honestly when it is missing.
- On Linux the synthesis goes through ``qtranslate.linux_x11``
  (XTest via python-xlib), with an ``xdotool key`` fallback when
  python-xlib is absent and False when neither exists.
"""
from __future__ import annotations


def _backend_module(backend=None):
    """The key backend: an injected fake, ``keyboard_module()``, or None."""
    if backend is not None:
        return backend
    try:
        from qtranslate.platforms import keyboard_module
        return keyboard_module()
    except Exception:
        return None


def _xdotool_send(combo) -> bool:
    """``xdotool key`` fallback for a Linux box without python-xlib.

    False when xdotool is not installed or the key press fails -- the
    caller then reports the copy as refused rather than pretending
    it went out.
    """
    try:
        import shutil
        import subprocess
        if not shutil.which("xdotool"):
            return False
        proc = subprocess.run(["xdotool", "key", combo],
                              capture_output=True, timeout=5)
        return proc.returncode == 0
    except Exception:
        return False


def _xdotool_type(text) -> bool:
    """``xdotool type`` fallback (the Alt+W retype consumer)."""
    try:
        import shutil
        import subprocess
        if not shutil.which("xdotool"):
            return False
        proc = subprocess.run(["xdotool", "type", "--", text],
                              capture_output=True, timeout=10)
        return proc.returncode == 0
    except Exception:
        return False


def send(combo, backend=None):
    """Synthesize a combo like ``ctrl+c``; True when delivered.

    ``backend`` defaults to the platform backend (``keyboard`` on
    Windows, CoreGraphics on macOS, XTest on Linux). On macOS the
    combo's primary modifier is delivered as Command -- see
    ``macos_input``'s docstring.
    """
    kb = _backend_module(backend)
    if kb is not None:
        try:
            kb.send(combo)
            return True
        except Exception:
            return False
    try:
        import sys
        if sys.platform == "darwin":
            from qtranslate import macos_input
            return macos_input.send(combo)
        if sys.platform.startswith("linux"):
            # keyboard_module() already tried the X11 backend above;
            # reaching here means python-xlib is absent, so xdotool
            # is the only remaining synthesizer.
            from qtranslate import linux_x11
            if linux_x11.send(combo):
                return True
            return _xdotool_send(combo)
    except Exception:
        pass
    return False


def write_text(text, backend=None, limit=2000):
    """Retype text (the `TaskConvertTextLayout` retype engine consumer);
    True when delivered.

    ``limit`` is the per-call chunk size, NOT a truncation cap: longer
    text is typed in sequential chunks. The old ``text[:limit]``
    silently dropped everything past 2000 chars over the user's
    selection.
    """
    text = text or ""
    if not text:
        kb = _backend_module(backend)
        if kb is not None:
            try:
                kb.write("")
            except Exception:
                return False
        return True
    limit = max(1, int(limit or 2000))
    chunks = [text[i:i + limit] for i in range(0, len(text), limit)]
    kb = _backend_module(backend)
    for chunk in chunks:
        if kb is not None:
            try:
                kb.write(chunk)
                continue
            except Exception:
                return False
        try:
            import sys
            if sys.platform == "darwin":
                from qtranslate import macos_input
                if not macos_input.type_text(chunk):
                    return False
                continue
            if sys.platform.startswith("linux"):
                from qtranslate import linux_x11
                if linux_x11.type_text(chunk):
                    continue
                if not _xdotool_type(chunk):
                    return False
                continue
        except Exception:
            return False
        return False
    return True
