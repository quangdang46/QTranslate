"""Regression: UI/UX behavioral wave (issues #9-#17).

  B1 (#9)  _clipboard_text must not call pyperclip while a QApplication
           exists -- xclip deadlocks the UI thread when this app owns
           the clipboard. Pinned by making pyperclip.paste() raise and
           asserting the Qt clipboard still answers.
  B2 (#10) instant-translate skips the default help text; an instant
           failure never paints the failure string into the output
           pane; a failure string is never persisted/restored as the
           greeting.
  B3 (#11) a fallback provider is named in the status bar instead of
           letting the UI impersonate the requested service.
  B4 (#12) the popup is wide enough for its own translation: the
           36-char "Chào buổi sáng, hôm nay bạn thế nào?" fits on one
           visual line.
  B5 (#13) the dictionary defaults to Oxford Learner Dictionary.
  B7 (#15) Services page: dictionary buttons end above the
           "Service presets" label (no overlap).
  B8 (#16) set_target_by_name resyncs the target combo.
  B9 (#17) the main-window nav menu mirrors the tray-only toggles.

Offscreen Qt only; no network. Config is isolated to a temp file
BEFORE any config load (see AGENTS.md).
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qtranslate.config as C  # noqa: E402

_tmp = tempfile.mktemp(suffix=".json")
C.DEFAULT_PATH = _tmp

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


try:
    from PySide6.QtWidgets import QApplication, QLabel
    _qapp = QApplication.instance() or QApplication([])
    from qtranslate.qt.app import QtApp
    from qtranslate.qt.main_window import MainWindow, default_source_text
    from qtranslate.core import Result

    app = QtApp([])
    app.win = MainWindow(app)
    win = app.win
    win.show()

    # --- B1: Qt clipboard answers without touching pyperclip ---------
    _qapp.clipboard().setText("freeze-test-text")

    class _BlockingPyperclip:
        @staticmethod
        def paste():
            raise AssertionError("pyperclip.paste() must not run "
                                 "on the UI thread while Qt owns the "
                                 "clipboard")

        @staticmethod
        def copy(s):
            raise AssertionError("pyperclip.copy() must not run here")

    _orig = sys.modules.get("pyperclip")
    sys.modules["pyperclip"] = _BlockingPyperclip
    try:
        ck("B1 _clipboard_text reads the Qt clipboard",
           app._clipboard_text() == "freeze-test-text",
           repr(app._clipboard_text()))
    finally:
        if _orig is not None:
            sys.modules["pyperclip"] = _orig
        else:
            sys.modules.pop("pyperclip", None)

    # --- B2: help text is never instant-translated -------------------
    calls = []
    app._start_translation = lambda text, done, **kw: calls.append(text)
    win._instant_enabled = lambda: True
    win.src.setPlainText(default_source_text())
    win._instant_translate()
    ck("B2 instant-translate skips the default help text",
       calls == [], repr(calls))
    win.src.setPlainText("hello world")
    win._instant_translate()
    ck("B2 instant-translate still fires for real input",
       calls == ["hello world"], repr(calls))

    # --- B2: an instant failure does not paint the error string ------
    win.src.setPlainText("hello")
    win.out.setPlainText("")
    failing = Result("", "No data returned (timeout while sending data.)",
                     "google", (), 0,
                     "no provider answered (timeout)")
    ck("B2 fixture result is really not ok", not failing.ok, repr(failing))
    win._instant_done("hello", failing)
    ck("B2 instant failure leaves the output pane alone",
       "No data returned" not in win.out.toPlainText(),
       repr(win.out.toPlainText()))
    ck("B2 instant failure is reported in the status bar",
       "Translation failed" in win.statusbar.latest_text(),
       repr(win.statusbar.latest_text()))

    # --- B2: a fresh window greets with an empty pane -----------------
    win2 = MainWindow(app)
    ck("B2 a fresh main window starts with an empty output pane",
       win2.out.toPlainText() == "",
       repr(win2.out.toPlainText()))

    # --- B2: a failure string is never persisted or restored ---------
    win.src.setPlainText("hello")
    win.out.setPlainText("No data returned (timeout while sending data.)")
    app._persist_contents()
    cfg = json.load(open(_tmp, encoding="utf-8"))
    ck("B2 failure text is not persisted as EditTranslation",
       cfg.get("Contents", {}).get("EditTranslation") == "",
       repr(cfg.get("Contents", {}).get("EditTranslation")))
    cfg.setdefault("Contents", {})["EditTranslation"] = (
        "No data returned (timeout while sending data.)")
    cfg["Contents"]["EditSource"] = "hello"
    C.save(cfg)
    win.out.setPlainText("")
    app._restore_contents()
    ck("B2 persisted failure text is not restored as the greeting",
       "No data returned" not in win.out.toPlainText(),
       repr(win.out.toPlainText()))

    # --- B3: fallback provider is named ------------------------------
    app.service = "mymemory"
    app.source, app.target = "en", "vi"
    win.src.setPlainText("hello")
    res = Result("google", "Xin chào", "mymemory", (), 1, "")
    app._show_main_result("hello", res)
    msg = win.statusbar.latest_text()
    ck("B3 status bar names the real provider (Google)",
       "Google" in msg, repr(msg))
    ck("B3 status bar names the failed requested provider",
       "MyMemory" in msg, repr(msg))
    ck("B3 the translation itself still renders",
       "Xin chào" in win.out.toPlainText(), repr(win.out.toPlainText()))

    # --- B8: target combo follows the model --------------------------
    app.set_target_by_name("French")
    ck("B8 model target is fr", app.target == "fr", repr(app.target))
    ck("B8 target combo shows French, not the stale language",
       win.cmb_tgt.currentText() == "French",
       repr(win.cmb_tgt.currentText()))

    # --- B4: popup fits its own translation --------------------------
    from qtranslate.qt.popup import PopupWindow
    pop = PopupWindow(app)
    pop.set_text("Good morning, how are you today?",
                 "Chào buổi sáng, hôm nay bạn thế nào?",
                 "Auto to Vietnamese (Google)")
    try:
        lines = pop.lbl_text.document().lineCount()
    except Exception:
        lines = -1
    ck("B4 the 36-char translation fits on one visual line",
       lines == 1, "lines=%r width=%r" % (lines, pop.width()))
    from PySide6.QtGui import QFontMetrics
    need = (QFontMetrics(pop.lbl_text.font()).horizontalAdvance(
                "Chào buổi sáng, hôm nay bạn thế nào?")
            + pop._text_margin() + 2 * 3 + 2)
    ck("B4 popup width covers the measured text width",
       pop.width() >= need, "width=%r need=%r" % (pop.width(), need))

    # --- B5: dictionary defaults to Oxford ----------------------------
    from qtranslate.qt.dictionary import DictionaryWindow
    d = DictionaryWindow(app)
    ck("B5 dictionary defaults to Oxford Learner Dictionary",
       d.selected_service() == "Oxford Learner Dictionary",
       repr(d.selected_service()))

    # --- B7: Services page has no overlap -----------------------------
    app.open_options("Services")
    dlg = app._opts
    preset_labels = [w for w in dlg.findChildren(QLabel)
                     if w.text() == "Service presets"]
    ck("B7 Services page has a Service presets label",
       len(preset_labels) == 1, "found=%d" % len(preset_labels))
    if preset_labels:
        ck("B7 dictionary buttons end above the presets label",
           dlg.btn_add.geometry().bottom()
           <= preset_labels[0].geometry().top()
           and dlg.btn_remove.geometry().bottom()
           <= preset_labels[0].geometry().top(),
           "add bottom=%r remove bottom=%r label top=%r"
           % (dlg.btn_add.geometry().bottom(),
              dlg.btn_remove.geometry().bottom(),
              preset_labels[0].geometry().top()))

    # --- B9: nav menu mirrors the tray-only toggles -------------------
    menu = win._build_nav_menu()
    texts = [a.text() for a in menu.actions()]
    ck("B9 nav menu has Enable global hotkeys",
       "Enable global hotkeys" in texts, repr(texts))
    ck("B9 nav menu has Mouse mode enabled",
       "Mouse mode enabled" in texts, repr(texts))

    # --- B11: toggle-on persists BEFORE install() runs ----------------
    import qtranslate.qt.hotkeys as _HK
    seen_cfg = {}

    def _fake_install(a):
        seen_cfg["EnableHotKeys"] = (
            (C.load() or {}).get("HotKeys", {}).get("EnableHotKeys"))
        return ["HotKeyPopupWindow=ctrl+q"]

    _orig_install, _orig_uninstall = _HK.install, _HK.uninstall
    _HK.install, _HK.uninstall = _fake_install, lambda: None
    try:
        cfg0 = C.load() or {}
        cfg0.setdefault("HotKeys", {})["EnableHotKeys"] = False
        C.save(cfg0)
        app.set_hotkeys_enabled(True)
        ck("B11 install() sees EnableHotKeys=True already stored",
           seen_cfg.get("EnableHotKeys") is True,
           repr(seen_cfg))
        ck("B11 the bound list is kept",
           app.hotkeys == ["HotKeyPopupWindow=ctrl+q"], repr(app.hotkeys))
    finally:
        _HK.install, _HK.uninstall = _orig_install, _orig_uninstall

    # --- B12: open_ocr keeps the picker alive -------------------------
    app.open_ocr()
    picker = getattr(app, "_picker", None)
    ck("B12 open_ocr keeps the RegionPicker referenced",
       picker is not None and picker.__class__.__name__ == "RegionPicker",
       repr(type(picker)))
    if picker is not None:
        ck("B12 the picker is visible", picker.isVisible())
        picker._cancel()
        app.qapp.processEvents()
        ck("B12 cancelling clears the kept reference",
           getattr(app, "_picker", None) is None)

    # --- B13: the OCR grab is deferred past the overlay hide ----------
    from qtranslate.qt.ocr_pick import RegionPicker
    from PySide6.QtCore import QEventLoop, QTimer
    # NB: not ``calls`` -- B2's instant-translate stub closes over that
    # name, and its debounce timer can fire during B13's event loop.
    grab_calls = []
    p2 = RegionPicker(lambda r: None,
                      actions={"Translate":
                               lambda r: grab_calls.append(r)})
    p2.show()
    app.qapp.processEvents()
    p2._run_action("Translate", __import__("PySide6.QtCore",
                                           fromlist=["QRect"]).QRect(0, 0, 50, 50))
    ck("B13 the action does NOT grab synchronously after hide()",
       grab_calls == [], repr(grab_calls))
    # Poll for the deferred action instead of sleeping a fixed 400 ms:
    # the product delay is 200 ms (_GRAB_DELAY_MS), but on a loaded
    # offscreen CI runner the timer can fire well past any fixed
    # budget, which made this check flaky. Wait until the state we
    # assert actually arrives, bounded by a generous deadline so a
    # genuinely broken deferral still fails (with the wait reported).
    import time as _t13
    _t0 = _t13.monotonic()
    _loop = QEventLoop()
    _poll = QTimer()
    _poll.setInterval(10)
    _poll.timeout.connect(lambda: _loop.quit() if grab_calls else None)
    _deadline = QTimer()
    _deadline.setSingleShot(True)
    _deadline.timeout.connect(_loop.quit)
    _poll.start()
    _deadline.start(10000)
    _loop.exec()
    _poll.stop()
    _deadline.stop()
    _waited = _t13.monotonic() - _t0
    if _waited > 0.4:
        print("B13 note: deferred action took %.2fs (> old fixed "
              "400 ms budget); poll absorbed the CI delay" % _waited)
    ck("B13 the action runs after the hide/repaint delay",
       len(grab_calls) == 1,
       "grab_calls=%r waited=%.2fs" % (grab_calls, _waited))
    p2.close()
    p2.deleteLater()
    app.qapp.processEvents()

    # --- Double-Ctrl: the Linux backend now has a raw-key feed --------
    from qtranslate import linux_x11
    ck("Double-Ctrl linux_x11 exposes hook()",
       callable(getattr(linux_x11, "hook", None)))
    from qtranslate.qt.hotkeys import DoubleCtrlDetector
    det = DoubleCtrlDetector()
    import time as _time
    det.on_control_pressed()
    fired = det.on_control_released(_time.monotonic() * 1000.0, True)
    ck("Double-Ctrl detector: a lone tap does not fire", not fired)

    # --- Image tile click opens a preview ------------------------------
    from qtranslate.qt.image_search import ImageSearchDialog, _Tile
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    dlg = ImageSearchDialog(app, term="")
    tile = _Tile(dlg.grid_host, {
        "title": "Test cat", "thumbnail": "", "url": "https://example.invalid/full.jpg",
        "source": "https://example.invalid/page", "attribution": "A",
        "license": "CC-BY"})
    ev = QMouseEvent(QEvent.MouseButtonPress, QPointF(5, 5),
                     Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    tile.mousePressEvent(ev)
    prev = getattr(dlg, "_preview", None)
    ck("Tile click opens a preview dialog",
       prev is not None and prev.isVisible(), repr(prev))
    if prev is not None:
        ck("Tile preview shows the tile title",
           prev.windowTitle() == "Test cat", repr(prev.windowTitle()))
        prev.close()

    # --- Update check: 404 means "no releases yet", not an error ------
    import urllib.error as _UE
    import qtranslate.common as _common
    import qtranslate.update_check as _UC
    _orig_open = _common.http_open

    def _raise_404(req, opener=None):
        raise _UE.HTTPError(req.full_url, 404, "Not Found", {}, None)

    _common.http_open = _raise_404
    try:
        res404 = _UC.check_for_update()
    finally:
        _common.http_open = _orig_open
    ck("Update 404 reports status no-releases, not error",
       res404.get("status") == "no-releases", repr(res404))

    # --- B5 (core): a dead single service fans out in search() --------
    from qtranslate import dictionary_search as _DS
    from qtranslate import registry as _RG
    _orig_dicts, _orig_ext = _RG.DICTS, getattr(_RG, "DICT_EXT", {})
    _RG.DICTS = {}
    _RG.DICT_EXT = {
        "dead": lambda w, dsl, tgt: "",
        "alive": lambda w, dsl, tgt: "definition of %s" % w,
    }
    try:
        cards, _s = _DS.search("hello", services=["dead"])
        ck("B5 search() fans out when the single service is empty",
           [c[0] for c in cards] == ["alive"], repr(cards))
        cards2, _s2 = _DS.search("hello", services=["dead", "alive"])
        ck("B5 search() with two services asks both, no extra fan-out",
           [c[0] for c in cards2] == ["alive"], repr(cards2))
    finally:
        _RG.DICTS, _RG.DICT_EXT = _orig_dicts, _orig_ext

    # --- B6: start_qt names the Linux system deps on import failure ---
    _start = open(os.path.join(ROOT, "start_qt.py"), encoding="utf-8").read()
    ck("B6 start_qt points at install-linux-deps.sh",
       "tools/install-linux-deps.sh" in _start)
    ck("B6 install-linux-deps.sh exists and lists libxkbcommon-x11-0",
       os.path.exists(os.path.join(ROOT, "tools",
                                   "install-linux-deps.sh"))
       and "libxkbcommon-x11-0" in open(
           os.path.join(ROOT, "tools", "install-linux-deps.sh"),
           encoding="utf-8").read())
    _readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    ck("B6 README no longer claims Ctrl+Q is unimplemented on Linux",
       "not yet implemented on Linux" not in _readme)
    ck("B6 README states the Wayland limitation",
       "Wayland is not supported" in _readme)

except Exception as exc:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    fails.append("suite blew up -- %r" % (exc,))

if fails:
    print("FAIL %d/%d" % (len(fails), n[0]))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_uiux_behavioral: all checks ok (%d assertions)" % n[0])
