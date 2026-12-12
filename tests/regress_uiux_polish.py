"""Regression: P1 UI/UX polish (issue #34).

Pins the screenshot-audit fixes: Options footer clearance on the
grown Services/Appearance pages, swatch/% labels inside the client,
readable service/dictionary strip labels with tooltips, help-text
shortcuts matching config.py, document-dialog size/validity, empty
states, swap feedback, and the P2 label/search wins.

Offscreen Qt only; config isolated to a temp file BEFORE any load.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import qtranslate.config as C  # noqa: E402

C.DEFAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="qt-polish-"),
                              "Options.json")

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

    app = QtApp([])
    app.win = MainWindow(app)
    win = app.win
    win.show()
    _qapp.processEvents()

    # --- help text shortcuts match config ---------------------------
    help_text = default_source_text()
    ck("help clear is Ctrl+Shift+X", "Ctrl+Shift+X => Clear" in help_text)
    ck("help dictionary is Ctrl+D", "Ctrl+D => Show dictionary" in help_text)
    ck("help has no stale Ctrl+N", "Ctrl+N" not in help_text)
    ck("config doc clear chord", "Ctrl+Shift+X" in C.DEFAULT_HOTKEY_DOC)
    ck("config doc dictionary chord", "Ctrl+D" in C.DEFAULT_HOTKEY_DOC)

    # --- pane gutter reserves icon strip ----------------------------
    ck("src viewport bottom gutter",
       win.src.viewportMargins().bottom() >= 20,
       str(win.src.viewportMargins().bottom()))
    ck("out viewport bottom gutter",
       win.out.viewportMargins().bottom() >= 20)

    # --- strip labels elided, tooltip full --------------------------
    for b, _ico, lab, _has in win._strip_cells:
        ck("strip tooltip names service", bool(b.toolTip()))
        ck("strip label fits cell",
           lab.fontMetrics().horizontalAdvance(lab.text())
           <= lab.width() + 2, lab.text())

    # --- swap feedback ----------------------------------------------
    win.out.setPlainText("")
    app.source, app.target = "auto", "vi"
    app._detected_src = ""
    app.on_swap()
    ck("swap empty gives feedback",
       "Nothing to swap" in win.statusbar.latest_text(),
       win.statusbar.latest_text())
    win.out.setPlainText("xin chào")
    app.on_swap()
    ck("swap auto-undetected gives feedback",
       "Auto-Detect" in win.statusbar.latest_text(),
       win.statusbar.latest_text())

    # --- Options pages: footer below content ------------------------
    from qtranslate.qt.options.base import OptionsBase
    for page in ("Services", "Appearance", "Comparison", "Internet",
                 "Updates", "Basics", "Advanced"):
        dlg = OptionsBase(app)
        dlg._show_page(page)
        dlg.show()
        _qapp.processEvents()
        btns = [w for w in dlg.findChildren(object)
                if type(w).__name__ == "QPushButton"
                and w.text() in ("OK", "Cancel", "Apply")]
        ck(page + " footer buttons exist", len(btns) == 3, str(len(btns)))
        if btns:
            top = min(b.geometry().top() for b in btns)
            # No non-footer widget may cross into the footer band.
            cross = []
            for w in dlg.findChildren(object):
                if w in btns or not hasattr(w, "geometry"):
                    continue
                try:
                    if not w.isVisible() or w.parent() is not dlg:
                        continue
                except Exception:
                    continue
                g = w.geometry()
                if g.top() < top and g.bottom() > top + 2 \
                        and g.left() > 148:
                    cross.append((type(w).__name__,
                                  getattr(w, "text", lambda: "")(),
                                  g.top(), g.bottom(), top))
            ck(page + " content clears footer", not cross, repr(cross[:3]))
        if page == "Appearance":
            texts = [w.text() for w in dlg.findChildren(QLabel)]
            ck("appearance % label short",
               any(t.startswith("% (after") for t in texts), repr(texts))
            for w in dlg.findChildren(QLabel):
                if w.text().startswith("%"):
                    ck("% label inside client",
                       w.geometry().right() <= dlg.width(),
                       str(w.geometry()))
        if page == "Internet":
            from PySide6.QtWidgets import QLineEdit
            ph = [w.placeholderText() for w in dlg.findChildren(QLineEdit)]
            ck("proxy placeholders labelled",
               "Proxy host" in ph and "Port" in ph, repr(ph))
        if page == "Updates":
            texts = [w.text() for w in dlg.findChildren(QLabel)]
            ck("updates empty-state guidance",
               any("No update check" in t for t in texts), repr(texts))
        if page == "Basics":
            from PySide6.QtWidgets import QCheckBox
            texts = [w.text() for w in dlg.findChildren(QCheckBox)]
            if sys.platform != "win32":
                ck("startup label not Windows on this platform",
                   "Start with Windows" not in texts, repr(texts))
        if page == "Advanced":
            from PySide6.QtWidgets import QComboBox
            vals = []
            for w in dlg.findChildren(QComboBox):
                vals += [w.itemText(i) for i in range(w.count())]
            ck("default browser first-class, no IE default",
               "Default browser" in vals
               and "Internet Explorer" not in vals, repr(vals[:6]))
        dlg._cfg_committed = True
        dlg.close()

    # --- options search names the page ------------------------------
    dlg = OptionsBase(app)
    dlg.show()
    dlg._on_search("hotkey")
    items = [dlg._search_results.item(i).text()
             for i in range(dlg._search_results.count())]
    ck("search hits exist", bool(items))
    ck("search hits name their page",
       all(" — " in t for t in items), repr(items[:3]))
    dlg._cfg_committed = True
    dlg.close()

    # --- dictionary window ------------------------------------------
    app.open_dictionary()
    dw = app._dict
    dw.show()
    _qapp.processEvents()
    ck("dictionary wider than native clip", dw.width() >= 600,
       str(dw.width()))
    ck("dictionary search placeholder",
       "press Enter" in dw.inp.placeholderText())
    ck("dictionary empty-state placeholder",
       "No lookup yet" in dw.out.placeholderText())
    for cell in dw.strip:
        ck("dict tab tooltip full name", bool(cell.toolTip()))
    labs = [w for w in dw.findChildren(QLabel)
            if w.toolTip() and w.text()]
    ck("dict tab labels elided not initial-only",
       all(not t.text().endswith("...")
           or len(t.text()) > 4 for t in labs),
       repr([t.text() for t in labs]))
    dw.close()

    # --- history empty state ----------------------------------------
    app.history = []
    app.open_history()
    hw = app._hist
    hw.show()
    _qapp.processEvents()
    ck("history search placeholder",
       "Search" in hw.inp.placeholderText())
    texts = [w.text() for w in hw.findChildren(QLabel)]
    ck("history empty-state guidance",
       any("No translations yet" in t for t in texts), repr(texts))
    hw.close()

    # --- document dialog --------------------------------------------
    from qtranslate.qt.document_dialog import DocumentTranslationDialog
    doc = DocumentTranslationDialog(app)
    ck("document dialog minimum size",
       doc.minimumWidth() >= 560 and doc.minimumHeight() >= 260,
       "%dx%d" % (doc.minimumWidth(), doc.minimumHeight()))
    ck("document translate disabled initially",
       not doc.primary.isEnabled())
    ck("document placeholders visible",
       "input" in doc.in_field.placeholderText()
       and "output" in doc.out_field.placeholderText())
    tmp = tempfile.mkdtemp(prefix="qt-doc-")
    src = os.path.join(tmp, "in.txt")
    with open(src, "w", encoding="utf-8") as fh:
        fh.write("hello")
    doc.open_with(src)
    ck("document translate enabled with valid pair",
       doc.primary.isEnabled(), doc.status.text())
    doc._output = src
    ck("document same in/out refused", not doc._refresh_validity())
    doc._output = os.path.join(tmp, "nope", "out.txt")
    ck("document missing output folder refused",
       not doc._refresh_validity())
    doc.close()
    win.close()
except Exception as exc:  # noqa: BLE001
    import traceback
    traceback.print_exc()
    fails.append("exception: %r" % exc)

print("regress_uiux_polish: %d checks, %d failures" % (n[0], len(fails)))
for f in fails:
    print("FAIL", f)
raise SystemExit(1 if fails else 0)
