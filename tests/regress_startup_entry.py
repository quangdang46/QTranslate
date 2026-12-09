"""Pin start-with-Windows (row G) via an injectable winreg double.

The UI wiring (Options Basics page) reads ``startup_entry()`` and calls
the returned setter on toggle; this suite proves the logic against a
fake registry: read reports presence, set(True) writes the executable
path under HKCU ...\\Run\\QTranslate, set(False) deletes it. A missing
winreg honestly reports (False, no-op).

Offline: no real registry touched, no window.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeReg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_SET_VALUE = 1
    REG_SZ = 1

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.opens = 0
        self.closes = 0

    # The port only calls OpenKey/QueryValueEx/SetValueEx/DeleteValue/
    # CloseKey.
    def OpenKey(self, _root, _path, _reserved=0, _access=0):
        self.opens += 1
        return ("key", _path)

    def CloseKey(self, _key):
        self.closes += 1

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1

    def SetValueEx(self, _key, name, _reserved, _typ, value):
        self.values[name] = value

    def DeleteValue(self, _key, name):
        try:
            del self.values[name]
        except KeyError:
            raise FileNotFoundError(name)


fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


import qtranslate.startup as A

# --- absent entry ------------------------------------------------------
fr = _FakeReg()
present, setter = A.startup_entry(winreg_mod=fr,
                                  executable="C:\\app\\qtranslate.exe")
ck("absent entry reports False", present is False)
setter(True)
ck("set(True) writes the executable path",
   fr.values.get("QTranslate") == '"C:\\app\\qtranslate.exe"',
   str(fr.values))

# --- present entry, then toggle off ------------------------------------
present2, setter2 = A.startup_entry(winreg_mod=fr,
                                    executable="C:\\app\\qtranslate.exe")
ck("present entry reports True", present2 is True)
setter2(False)
ck("set(False) deletes the value", "QTranslate" not in fr.values)

# --- deleting an absent value does not raise ---------------------------
try:
    setter2(False)
    ck("set(False) on absent value is silent", True)
except Exception as e:
    ck("set(False) on absent value is silent", False, repr(e))

# --- direct unit check of the toggle contract --------------------------
# set(True) then set(False) returns to absent; the toggle is symmetric.
fr2 = _FakeReg()
_, w = A.startup_entry(winreg_mod=fr2, executable="x")
w(True)
w(False)
ck("toggle on then off returns to absent", "QTranslate" not in fr2.values)

# --- every opened key handle is closed ---------------------------------
# winreg handles are finite OS resources; the port must CloseKey each
# OpenKey result (read probe + each write), not leak one per toggle.
fr3 = _FakeReg()
_, w3 = A.startup_entry(winreg_mod=fr3, executable="x")
w3(True)
w3(False)
ck("every opened registry key is closed",
   fr3.opens > 0 and fr3.opens == fr3.closes,
   "opens=%d closes=%d" % (fr3.opens, fr3.closes))

# --- the command line is a runnable command, not a bare exe ------------
# A source checkout must register `python -I start_qt.py`, not bare
# sys.executable (which would open a REPL at login); the bundle exe is
# quoted so `C:\Program Files` paths survive. Mirrors _darwin_command.
cmd = A._windows_command(None)
ck("source checkout registers interpreter + start_qt.py",
   'start_qt.py' in cmd and ' -I ' in cmd, cmd)
ck("command is quoted", cmd.startswith('"') and cmd.count('"') >= 2, cmd)
frozen_cmd = A._windows_command("D:\\Apps\\QTranslate.exe")
ck("bundle exe registers itself, quoted",
   frozen_cmd == '"D:\\Apps\\QTranslate.exe"', frozen_cmd)

# --- Linux XDG autostart (wave C) -------------------------------------
# On Linux there is no winreg and no LaunchAgent: startup_entry() must
# answer with the ~/.config/autostart/qtranslate.desktop entry. The
# real home is never touched -- _linux_desktop_path is pointed at a
# temp dir for the duration of these checks.
if sys.platform.startswith("linux"):
    import tempfile
    _tmp = tempfile.mkdtemp(prefix="qtranslate-autostart-")
    _orig_path = A._linux_desktop_path
    A._linux_desktop_path = lambda: os.path.join(_tmp, "qtranslate.desktop")
    try:
        present_l, setter_l = A.startup_entry()
        ck("linux autostart absent reports False", present_l is False)
        setter_l(True)
        _desk = os.path.join(_tmp, "qtranslate.desktop")
        ck("set(True) writes the .desktop file", os.path.exists(_desk))
        _text = open(_desk, encoding="utf-8").read() if os.path.exists(
            _desk) else ""
        ck(".desktop has the XDG header and Exec line",
           _text.startswith("[Desktop Entry]\n") and "Exec=" in _text,
           _text)
        ck("source checkout Exec runs start_qt.py under the interpreter",
           "start_qt.py" in _text and "-I" in _text, _text)
        present_l2, setter_l2 = A.startup_entry()
        ck("linux autostart present reports True", present_l2 is True)
        setter_l2(False)
        ck("set(False) removes the .desktop file",
           not os.path.exists(_desk))
        # Frozen bundle: the Exec line is the bundle binary itself.
        _present_f, _setter_f = A._linux_entry(
            executable="/opt/QTranslate/QTranslate")
        _setter_f(True)
        _text_f = open(_desk, encoding="utf-8").read()
        ck("frozen bundle Exec is the bundle binary",
           "Exec=/opt/QTranslate/QTranslate" in _text_f, _text_f)
        _setter_f(False)
    finally:
        A._linux_desktop_path = _orig_path

if fails:
    print("FAIL %d" % len(fails))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_startup_entry: all checks ok (%d assertions)" % n[0])
