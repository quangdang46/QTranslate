#!/usr/bin/env python3
"""P1 scope split: global vs local hotkeys must not be conflated.

- HOTKEY_NAMES stays the 17 native keys (pinned by
  regress_hotkey_option_keys against the recovered binary).
- Port-added globals live in HOTKEY_GLOBAL_EXTRA_NAMES and ACTIONS.
- Port-added locals live in HOTKEY_LOCAL_NAMES and LOCAL_ACTIONS;
  install() must never register them (a global registration plus the
  window shortcut would fire twice).
- Presets cover all 29 names; load() backfills the new keys for
  upgraders from the preset their native 17 already identify as.
- Local shortcuts are built from the stored dwords and rebuild when
  a binding changes.

Headless except for the MainWindow build (offscreen Qt).
"""
import faulthandler
import os
import sys
import tempfile

# Native crash must leave a traceback + the last flushed check, not
# a bare rc=-11 (mac CI): ck() flushes, faulthandler dumps stacks.
faulthandler.enable()

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# Force (not setdefault): a CI preset of cocoa/windows would build
# real native windows/tray for MainWindow+QtApp and segfault before
# the verdict (mac rc=-11); this suite only needs offscreen Qt and
# never installs a native hotkey backend.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

FAIL = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if cond:
        print("  ok", name, flush=True)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail, flush=True)


from qtranslate import config as C  # noqa: E402

_saved = C.DEFAULT_PATH
_fd, _tmp = tempfile.mkstemp(suffix=".json")
os.close(_fd)
C.DEFAULT_PATH = _tmp

# --- the name lists ---------------------------------------------------
ck("native HOTKEY_NAMES still exactly 17",
   len(C.HOTKEY_NAMES) == 17 and len(set(C.HOTKEY_NAMES)) == 17,
   str(C.HOTKEY_NAMES))
ck("3 port-added global names",
   C.HOTKEY_GLOBAL_EXTRA_NAMES == [
       "HotKeyShowImages", "HotKeyReplaceWithRewrite",
       "HotKeyReplaceWithSummary"])
ck("9 port-added local names",
   len(C.HOTKEY_LOCAL_NAMES) == 9
   and len(set(C.HOTKEY_LOCAL_NAMES)) == 9,
   str(C.HOTKEY_LOCAL_NAMES))
ck("ALL_HOTKEY_NAMES is 29, disjoint, no duplicates",
   len(C.ALL_HOTKEY_NAMES) == 29
   and len(set(C.ALL_HOTKEY_NAMES)) == 29
   and not (set(C.HOTKEY_NAMES)
            & (set(C.HOTKEY_GLOBAL_EXTRA_NAMES)
               | set(C.HOTKEY_LOCAL_NAMES))))

# --- presets cover everything, no collisions --------------------------
for kind in ("LEGACY", "MODERN"):
    vals = C.hotkey_preset_values(kind)
    ck("%s covers all 29 names" % kind,
       sorted(vals) == sorted(C.ALL_HOTKEY_NAMES))
    nz = [v for v in vals.values() if v]
    ck("%s has no duplicate chords" % kind,
       len(set(nz)) == len(nz), str(vals))
ck("writing actions unbound in both presets",
   C.hotkey_preset_values("LEGACY")["HotKeyReplaceWithRewrite"] == 0
   and C.hotkey_preset_values("MODERN")["HotKeyReplaceWithSummary"] == 0)
ck("MODERN SHOW_IMAGES avoids the MODERN popup chord",
   C.hotkey_preset_values("MODERN")["HotKeyShowImages"] == 0x649
   and C.hotkey_preset_values("MODERN")["HotKeyPopupWindow"] == 0x651)
ck("MODERN document action avoids the MODERN dictionary chord",
   C.hotkey_preset_values("MODERN")["HotKeyTranslateDocument"] == 0x646
   and C.hotkey_preset_values("MODERN")["HotKeyDictionary"] == 0x644)

# --- backfill on load --------------------------------------------------
cfg = C.default_config()
hk = cfg["HotKeys"]
# Simulate a file written before the port-added bindings existed: the
# native 17 keys are intact (LEGACY), only the 12 new keys are absent.
for name in C.HOTKEY_GLOBAL_EXTRA_NAMES + C.HOTKEY_LOCAL_NAMES:
    hk.pop(name, None)
C.save(cfg)
back = C.load()["HotKeys"]
ck("load() backfills missing new keys from the LEGACY file",
   back.get("HotKeyShowImages") == 0x651
   and back.get("HotKeyTranslate") == 0x20D
   and back.get("HotKeySwapLanguages") == 0x653,
   str({k: back.get(k) for k in C.ALL_HOTKEY_NAMES}))
ck("backfill never overwrites an existing binding",
   back.get("HotKeyPopupWindow") == 0x251)

cfg = C.default_config()
cfg["HotKeys"] = C.apply_hotkey_preset(cfg["HotKeys"], "MODERN")
for name in C.HOTKEY_GLOBAL_EXTRA_NAMES + C.HOTKEY_LOCAL_NAMES:
    cfg["HotKeys"].pop(name, None)
C.save(cfg)
back = C.load()["HotKeys"]
ck("load() backfills a MODERN file with MODERN values",
   back.get("HotKeyShowImages") == 0x649
   and back.get("HotKeyTranslateDocument") == 0x646,
   str(back.get("HotKeyShowImages")))

cfg = C.default_config()
cfg["HotKeys"]["HotKeyDictionary"] = 0x245  # one hand edit -> CUSTOM
for name in C.HOTKEY_GLOBAL_EXTRA_NAMES + C.HOTKEY_LOCAL_NAMES:
    cfg["HotKeys"].pop(name, None)
C.save(cfg)
back = C.load()["HotKeys"]
ck("load() backfills a CUSTOM file with unbound (0)",
   all(back.get(name, -1) == 0 for name in
       C.HOTKEY_GLOBAL_EXTRA_NAMES + C.HOTKEY_LOCAL_NAMES))
ck("the hand-edited file still identifies CUSTOM after backfill",
   C.hotkey_preset_kind(C.load()["HotKeys"]) == "CUSTOM")

# --- dword -> QKeySequence ----------------------------------------------
ck("hotkey_qt_sequence Ctrl+Shift+S",
   C.hotkey_qt_sequence(0x653) == "Ctrl+Shift+S",
   C.hotkey_qt_sequence(0x653))
ck("hotkey_qt_sequence Ctrl+,",
   C.hotkey_qt_sequence(0x2BC) == "Ctrl+,",
   C.hotkey_qt_sequence(0x2BC))
ck("hotkey_qt_sequence Alt+1",
   C.hotkey_qt_sequence(0x131) == "Alt+1",
   C.hotkey_qt_sequence(0x131))
ck("hotkey_qt_sequence Ctrl+Return",
   C.hotkey_qt_sequence(0x20D) == "Ctrl+Return",
   C.hotkey_qt_sequence(0x20D))
ck("hotkey_qt_sequence Ctrl+L",
   C.hotkey_qt_sequence(0x24C) == "Ctrl+L",
   C.hotkey_qt_sequence(0x24C))
ck("hotkey_qt_sequence unbound/double-only is empty",
   C.hotkey_qt_sequence(0) == "" and C.hotkey_qt_sequence(0x8000) == "")

# --- install() never sees the local table -------------------------------
from _view_src import view_source  # noqa: E402
src = view_source()
_install = src.split("def install(", 1)[1].split("def uninstall", 1)[0]
ck("install() iterates ACTIONS only",
   "ACTIONS.items()" in _install
   and "LOCAL_ACTIONS" not in _install)

# --- the tables ----------------------------------------------------------
from qtranslate.qt import hotkeys as HK  # noqa: E402
ck("ACTIONS covers globals only",
   set(HK.ACTIONS) == set(C.HOTKEY_NAMES)
   | set(C.HOTKEY_GLOBAL_EXTRA_NAMES))
ck("LOCAL_ACTIONS covers locals only",
   set(HK.LOCAL_ACTIONS) == set(C.HOTKEY_LOCAL_NAMES))
for _name, _method in list(HK.ACTIONS.items()) + list(
        HK.LOCAL_ACTIONS.items()):
    ck("handler %s exists on QtApp" % _method,
       hasattr(__import__("qtranslate.qt.app", fromlist=["QtApp"]).QtApp,
               _method), _method)

# --- local shortcuts live (offscreen Qt) ---------------------------------
from PySide6.QtWidgets import QApplication  # noqa: E402
_qapp = QApplication.instance() or QApplication([])

from PySide6.QtGui import QShortcut  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from qtranslate.qt.app import QtApp  # noqa: E402
from qtranslate.qt.main_window import MainWindow  # noqa: E402

cfg = C.default_config()
C.save(cfg)
app = QtApp([])
fired = []
app.on_go = lambda: fired.append("go")
app.on_swap = lambda: fired.append("swap")
app.open_options = lambda page="": fired.append("opts")
app.open_document_translation = lambda path=None: fired.append("doc")
win = MainWindow(app)
win.show()
_qapp.processEvents()

scs = {}
for sc in win.findChildren(QShortcut):
    scs[str(sc.key().toString())] = sc
for key in ("Ctrl+Return", "Ctrl+Enter", "Ctrl+,", "Ctrl+Shift+S",
            "Ctrl+Shift+X", "Ctrl+L", "Ctrl+Shift+D",
            "Alt+1", "Alt+2", "Alt+3"):
    ck("local shortcut %s built from config" % key, key in scs,
       "keys: %s" % sorted(scs))
for key in ("Ctrl+Return", "Ctrl+Enter", "Ctrl+Shift+S", "Alt+1"):
    ck("%s window-scoped" % key,
       scs[key].context() == Qt.ShortcutContext.WindowShortcut)

# VK_RETURN is one key on Windows but Qt splits it: the Translate chord
# must fire on BOTH the main Return key and the numpad Enter. The old
# hardcoded "Ctrl+Enter" shortcut fired on neither (verified live).
from PySide6.QtTest import QTest  # noqa: E402
win.activateWindow()
_qapp.processEvents()
fired.clear()
QTest.keyClick(win, Qt.Key_Return, Qt.ControlModifier)
_qapp.processEvents()
ck("Ctrl+Return (main key) fires Translate", "go" in fired, repr(fired))
fired.clear()
QTest.keyClick(win, Qt.Key_Enter, Qt.ControlModifier)
_qapp.processEvents()
ck("Ctrl+Enter (numpad) fires Translate", "go" in fired, repr(fired))

# Rebind one local action and rebuild: old chord gone, new chord live.
cfg = C.load()
cfg["HotKeys"]["HotKeySwapLanguages"] = 0x65A  # Ctrl+Shift+Z
C.save(cfg)
win._rebuild_local_shortcuts()
_qapp.processEvents()
scs = {}
for sc in win.findChildren(QShortcut):
    scs[str(sc.key().toString())] = sc
ck("rebind: Ctrl+Shift+Z appears", "Ctrl+Shift+Z" in scs,
   "keys: %s" % sorted(scs))
ck("rebind: Ctrl+Shift+S is gone", "Ctrl+Shift+S" not in scs,
   "keys: %s" % sorted(scs))

# Unbind one local action: no shortcut at all.
cfg = C.load()
cfg["HotKeys"]["HotKeyClearInput"] = 0
C.save(cfg)
win._rebuild_local_shortcuts()
_qapp.processEvents()
scs = {}
for sc in win.findChildren(QShortcut):
    scs[str(sc.key().toString())] = sc
ck("unbind: Ctrl+Shift+X is gone", "Ctrl+Shift+X" not in scs,
   "keys: %s" % sorted(scs))
ck("unbind leaves the other locals alone",
   "Ctrl+Enter" in scs and "Alt+1" in scs)

# The new global handlers exist and are safe to call with no selection.
for _method in ("hotkey_show_images", "hotkey_replace_with_rewrite",
                "hotkey_replace_with_summary"):
    try:
        getattr(app, _method)()
        ck("%s callable with no selection" % _method, True)
    except Exception as exc:  # noqa: BLE001
        ck("%s callable with no selection" % _method, False, repr(exc))
_qapp.processEvents()

# The Hotkeys Options page lists all 29 rows in two groups.
from qtranslate.qt.options.hotkeys import (  # noqa: E402
    HotkeysPage, ROWS, GROUPS)
ck("Options page has 29 rows", len(ROWS) == 29, str(len(ROWS)))
ck("Options page groups are Global(20) + Local(9)",
   [len(rows) for _t, rows in GROUPS] == [20, 9],
   str([(t, len(r)) for t, r in GROUPS]))
page = HotkeysPage(None)
_qapp.processEvents()
ck("page builds all 29 hotkey cells",
   len(page._hk_labels) == 29, str(len(page._hk_labels)))
ck("page shows the LEGACY defaults for the new rows",
   page._hk_labels["HotKeyShowImages"].text() == "Ctrl + Shift + Q"
   and page._hk_labels["HotKeyTranslate"].text() == "Ctrl + Enter"
   and page._hk_labels["HotKeyReplaceWithRewrite"].text() == "(none)",
   str({k: page._hk_labels[k].text() for k in
        ("HotKeyShowImages", "HotKeyTranslate",
         "HotKeyReplaceWithRewrite")}))
# Verdict BEFORE any teardown. On macOS CI the crash (rc=-11) came
# after the last check but before the verdict print: it was inside
# the teardown itself (close/deleteLater/processEvents delivering
# queued _on_ui callbacks from the still-running hotkey capture
# threads into dying widgets), so the os._exit below it never ran.
# Every check is done here; nothing after this point can change the
# result, so print + flush first.
C.DEFAULT_PATH = _saved
_code = 1 if FAIL else 0
if FAIL:
    print("FAIL %d/%d" % (len(FAIL), n[0]), flush=True)
    for f in FAIL:
        print("  -", f, flush=True)
else:
    print("regress_hotkey_scope_split: all checks ok (%d assertions)"
          % n[0], flush=True)
sys.stdout.flush()
sys.stderr.flush()
if sys.platform in ("darwin", "win32"):
    # All checks ran and the verdict is flushed; skip Qt teardown
    # and interpreter finalization entirely (rc=-11 mac / access
    # violation win). Unlike regress_app_reliability_e2e, this
    # suite leaves hotkey capture threads in flight, so draining
    # the event loop during teardown is itself the crash site.
    os._exit(_code)
# Linux: proper Qt teardown (mirrors regress_app_reliability_e2e):
# let in-flight workers land, stop timers, close + deleteLater +
# DeferredDelete delivery, then quit and drain once more.
try:
    from PySide6.QtCore import QEvent, QTimer
    app.wait_for_translation(timeout=2.0)
    _timer = getattr(app, "_spell_timer", None)
    if _timer is not None:
        _timer.stop()
    for _t in _qapp.findChildren(QTimer):
        _t.stop()
    page.close()
    page.deleteLater()
    win.close()
    win.deleteLater()
    for _w in list(_qapp.topLevelWidgets()):
        _w.close()
        _w.deleteLater()
    _qapp.processEvents()
    _qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    _qapp.quit()
    _qapp.processEvents()
    _qapp.sendPostedEvents(None, QEvent.DeferredDelete)
except Exception:  # noqa: BLE001
    pass
raise SystemExit(_code)
