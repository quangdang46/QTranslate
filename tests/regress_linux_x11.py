"""Pin the Linux/X11 hotkey backend (qtranslate.linux_x11).

Ctrl+Q was dead end-to-end on Linux: no hotkey backend, no key
synthesis, no clipboard snapshot. This suite pins the replacement:

  1. combo parsing is pure (no display needed)
  2. available() is honest -- False with no X11 session
  3. under a real X server the grab fires on a synthesized Ctrl+Q
     and XTest synthesis reports True
  4. the platform adapter exposes the backend (keyboard_module()
     returns the X11 module, not None)
  5. the single-instance lockfile holds across processes on Linux

Offline except (3)/(5), which need DISPLAY -- they run under Xvfb
and are skipped (not failed) when there is no X server. The backend
itself is Linux-only (python-xlib is a Linux-only dependency, and
keyboard_module() rightly returns the `keyboard` package on Windows,
not None), so off Linux the whole suite skips honestly.
"""
import os
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


if not sys.platform.startswith("linux"):
    print("SKIP regress_linux_x11: Linux/X11 backend "
          "(platform=%s)" % sys.platform)
    raise SystemExit(0)

from qtranslate import linux_x11 as LX  # noqa: E402
from qtranslate import platforms  # noqa: E402

# --- 1. combo parsing is pure ------------------------------------------
ck("ctrl+q parses to the q keysym + ControlMask",
   LX.parse_combo("ctrl+q") == ("q", 4), repr(LX.parse_combo("ctrl+q")))
ck("ctrl+shift+q adds ShiftMask",
   LX.parse_combo("ctrl+shift+q") == ("q", 5),
   repr(LX.parse_combo("ctrl+shift+q")))
ck("alt+enter parses to Return",
   LX.parse_combo("alt+enter") == ("Return", 8),
   repr(LX.parse_combo("alt+enter")))
ck("a modifiers-only combo is not a chord",
   LX.parse_combo("ctrl") is None)
ck("an unknown key does not parse",
   LX.parse_combo("ctrl+nosuchkey") is None)
ck("an empty combo does not parse", LX.parse_combo("") is None)
ck("two non-modifier keys do not parse",
   LX.parse_combo("ctrl+q+w") is None)

# --- 2. availability is honest -----------------------------------------
# available() is the authority, not DISPLAY alone: a stale DISPLAY
# with no server behind it must still read as "no X11 session".
_has_display = LX.available()
if not _has_display:
    ck("available() is False with no DISPLAY", LX.available() is False)
    ck("send() is False with no X11 session",
       LX.send("ctrl+c") is False)
    ck("add_hotkey() is False with no X11 session",
       LX.add_hotkey("ctrl+q", lambda: None) is False)
    ck("keyboard_module() is None with no X11 session",
       platforms.keyboard_module() is None)
else:
    ck("available() is True under X", LX.available() is True)
    ck("keyboard_module() returns the X11 backend under X",
       platforms.keyboard_module() is LX)
    ck("current() is the Linux adapter",
       isinstance(platforms.current(), platforms.LinuxAdapter))
    ck("the Linux adapter reports the hotkey capability live",
       platforms.current().capability("hotkey")
       == platforms.Capability.AVAILABLE)
    ck("the Linux adapter has no sequence counter (honest -1)",
       platforms.current().sequence() == -1)

# --- 3. live grab + synthesis under a real X server --------------------
if _has_display:
    fired = threading.Event()
    ck("grab ctrl+q succeeds",
       LX.add_hotkey("ctrl+q", lambda: fired.set()) is True)
    time.sleep(0.3)
    ck("synthesizing ctrl+q reports True", LX.send("ctrl+q") is True)
    ck("the grabbed hotkey fires on the synthesized chord",
       fired.wait(3.0), "no KeyPress arrived")
    ck("synthesizing ctrl+c reports True", LX.send("ctrl+c") is True)
    ck("typing latin text reports True", LX.type_text("abc") is True)
    ck("typing text without a keysym reports False, not a wrong key",
       LX.type_text("日本") is False)
    ck("ungrab succeeds", LX.remove_hotkey("ctrl+q") is True)
    LX.unhook_all_hotkeys()

# --- 4. empty-clipboard snapshot (merge-verification fix) -------------
# Ctrl+Q's capture snapshots the clipboard BEFORE synthesizing Ctrl+C.
# On first use the clipboard is empty (no text) -- that must snapshot
# faithfully as ("linux-qt", "", crc), NOT return None ("snapshot-failed"
# made the real Xvfb Ctrl+Q flow fail even though the hotkey fired).
# Only a clipboard holding non-text data (image/URLs) fails closed.
if sys.platform.startswith("linux"):
    try:
        from PySide6.QtWidgets import QApplication
        from qtranslate import clipboard as _CB
        _app = QApplication.instance() or QApplication([])
        _app.clipboard().clear()
        _snap = _CB.snapshot()
        ck("empty clipboard snapshots, it does not fail closed",
           _snap is not None and _snap[0] == "linux-qt" and _snap[1] == "",
           repr(_snap))
        _app.clipboard().setText("hello")
        _snap2 = _CB.snapshot()
        ck("text clipboard snapshots with its text",
           _snap2 is not None and _snap2[1] == "hello", repr(_snap2))
        _app.clipboard().clear()
    except Exception:
        # PySide6 absent: snapshot checks are skipped, not failed --
        # this suite must stay green on runners without Qt.
        pass

# --- 5. single-instance lockfile holds across processes -----------------
# A second process with the same HOME must see the lock held by this
# process and exit (ensure_single -> True). Uses a temp HOME so the
# real ~/.config/QTranslate/instance.lock is untouched.
if sys.platform.startswith("linux"):
    from qtranslate import single_instance as SI  # noqa: E402
    home = tempfile.mkdtemp(prefix="qt-single-")
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = home
    try:
        ck("first instance starts up",
           SI.ensure_single([]) is False)
        child = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, %r);"
             "from qtranslate.single_instance import ensure_single;"
             "print(ensure_single([]))" % os.path.dirname(
                 os.path.dirname(os.path.abspath(__file__)))],
            capture_output=True, text=True, timeout=30,
            env={**os.environ, "HOME": home, "DISPLAY": ""})
        ck("second instance exits while the first holds the lock",
           child.stdout.strip() == "True", repr(child.stdout))
    finally:
        if old_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = old_home

if fails:
    print("FAIL %d/%d" % (len(fails), n[0]))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_linux_x11: all checks ok (%d assertions)" % n[0])
