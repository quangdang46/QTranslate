#!/usr/bin/env python3
"""P1 RTL groundwork: direction follows the chosen UI language.

locale.ui_is_rtl() reads the UI pack's LanguageCode (region suffix
stripped); QtApp pins QApplication's layout direction to it at
startup. Only layout-managed dialogs flip -- the absolute-positioned
main window and Options pages are NOT mirrored (tracked follow-up);
Arabic/Hebrew CONTENT already renders RTL via Qt's bidi algorithm
with zero code.

Offscreen Qt. The config path is isolated to a temp file BEFORE any
config load, per AGENTS.md.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

FAIL = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if cond:
        print("  ok", name)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail)


from qtranslate import config as C  # noqa: E402

_saved = C.DEFAULT_PATH
_fd, _tmp = tempfile.mkstemp(suffix=".json")
os.close(_fd)
C.DEFAULT_PATH = _tmp


def _set_locale(name):
    cfg = C.default_config()
    cfg.setdefault("General", {})["LocaleFoderName"] = name
    C.save(cfg)


from qtranslate import locale as L  # noqa: E402

_set_locale("English")
ck("English is LTR", L.ui_is_rtl() is False)
_set_locale("Arabic")
ck("Arabic is RTL", L.ui_is_rtl() is True)
_set_locale("Farsi")
ck("Farsi (fa-ir) is RTL", L.ui_is_rtl() is True)
_set_locale("Hebrew")
ck("Hebrew (iw) is RTL", L.ui_is_rtl() is True)
_set_locale("Vietnamese")
ck("Vietnamese is LTR", L.ui_is_rtl() is False)
_set_locale("NoSuchLanguage")
ck("unknown pack falls back to English (LTR)",
   L.ui_is_rtl() is False)

from PySide6.QtWidgets import QApplication  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from qtranslate.qt.app import QtApp  # noqa: E402

_set_locale("Arabic")
app = QtApp([])
ck("QApplication direction is RightToLeft under Arabic",
   QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft,
   str(QApplication.layoutDirection()))
_set_locale("English")
app2 = QtApp([])
ck("QApplication direction is LeftToRight under English",
   QApplication.layoutDirection() == Qt.LayoutDirection.LeftToRight,
   str(QApplication.layoutDirection()))

C.DEFAULT_PATH = _saved
if FAIL:
    print("FAIL %d/%d" % (len(FAIL), n[0]))
    for f in FAIL:
        print("  -", f)
    raise SystemExit(1)
print("regress_rtl_direction: all checks ok (%d assertions)" % n[0])
