"""Regression (issue #33 P0 UI): dark-theme pane contrast, main-window
elastic resize, popup long-text height.

1. Theme120/121 rendered pane text black-on-black: the app stylesheet
   followed the theme but the panes' widget-level stylesheets pinned
   the config swatch black. Every shipped theme (and the default)
   must now give pane text >= 3:1 contrast on the pane background,
   including after a LIVE theme switch on an existing window.
2. The main window was resizable but every child stayed pinned at
   the measured 514x391 layout, leaving a void at 1100x750. Content
   must stretch: panes/combos/strip fill the width, panes split the
   extra height, status bar docks at the bottom, and shrinking back
   to the minimum restores the design geometry.
3. A long popup translation clipped its last line mid-glyph behind
   the provider strip (document margin not counted in the body
   height). The body must fit the wrapped document, cap at a sane
   maximum, and scroll beyond it. The popup stays button-less.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

fail = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fail.append(name + (" -- " + detail if detail else ""))


from qtranslate import config  # noqa: E402

config.DEFAULT_PATH = os.path.join(tempfile.mkdtemp(), "Options.json")

from qtranslate import theme as T  # noqa: E402
from qtranslate.qt.app import QtApp  # noqa: E402
from qtranslate.qt.main_window import MainWindow  # noqa: E402
from qtranslate.qt.popup import PopupWindow  # noqa: E402
from qtranslate_style import _ratio, active_palette  # noqa: E402

app = QtApp([])
win = MainWindow(app)
app.win = win
win.show()
app.qapp.processEvents()

# ------------------------------------------------------------- themes
for name in [""] + T.list_themes():
    app.apply_theme(name)
    app.qapp.processEvents()
    pal = active_palette()
    label = name or "default"
    ck("%s: pane text contrasts pane bg" % label,
       _ratio(win._mw_text, win._mw_pane_bg) >= 3.0,
       "text=%s bg=%s ratio=%.2f" % (
           win._mw_text, win._mw_pane_bg,
           _ratio(win._mw_text, win._mw_pane_bg)))
    ck("%s: window text contrasts face" % label,
       _ratio(pal["text"], pal["face"]) >= 3.0)
    ck("%s: button text contrasts button face" % label,
       _ratio(pal["btn_text"], pal["btn_bot"]) >= 3.0)
    ck("%s: pane stylesheet carries theme colours" % label,
       win._mw_text in win.src.styleSheet()
       and win._mw_pane_bg in win.src.styleSheet()
       and win._mw_text in win.out.styleSheet(),
       win.src.styleSheet()[:100])
    ck("%s: status bar follows theme" % label,
       pal["face"] in win.statusbar.styleSheet(),
       win.statusbar.styleSheet())

# Live switch dark -> light -> dark on the same window.
app.apply_theme("Theme120")
ck("live switch to Theme120 recolours panes",
   _ratio(win._mw_text, win._mw_pane_bg) >= 3.0
   and win._mw_text != "#000000", win._mw_text)
app.apply_theme("")
ck("live switch back to default restores dark text",
   _ratio(win._mw_text, win._mw_pane_bg) >= 3.0)

# ------------------------------------------------------------- resize
app.apply_theme("")
win.resize(514, 391 + win._sb_extra)
app.qapp.processEvents()
design_src = win.src.geometry()
ck("minimum size keeps design pane", design_src.width() >= 500
   and design_src.height() == 150, str(design_src))

win.resize(1100, 750)
app.qapp.processEvents()
ck("large: source pane stretches wide", win.src.width() > 1000,
   str(win.src.geometry()))
ck("large: source pane stretches tall", win.src.height() > 280,
   str(win.src.geometry()))
ck("large: result pane stretches", win.result_box.width() > 1000
   and win.result_box.height() > 280, str(win.result_box.geometry()))
ck("large: result below source, no overlap",
   win.result_box.y() >= win.src.y() + win.src.height())
ck("large: combos stretch", win.cmb_src.width() > 300
   and win.cmb_tgt.width() > 300,
   "%s %s" % (win.cmb_src.geometry(), win.cmb_tgt.geometry()))
ck("large: translate button at right edge",
   win.btn_go.x() + win.btn_go.width() >= 1090,
   str(win.btn_go.geometry()))
ck("large: nav menu at right edge",
   win.btn_nav.x() >= 1050, str(win.btn_nav.geometry()))
strip = win.tabs
ck("large: strip spans width",
   strip[0].x() <= 6
   and max(b.x() + b.width() for b in strip) >= 1090,
   "%s .. %s" % (strip[0].geometry(), strip[-1].geometry()))
ck("large: strip above status bar, no void",
   win.statusbar.y() - max(b.y() + b.height() for b in strip) <= 8,
   "strip y=%d status y=%d" % (strip[0].y(), win.statusbar.y()))
ck("large: status bar full width at bottom",
   win.statusbar.width() > 1000
   and win.statusbar.y() + win.statusbar.height() >= 745,
   str(win.statusbar.geometry()))

win.resize(514, 391 + win._sb_extra)
app.qapp.processEvents()
ck("shrink back restores design pane",
   win.src.geometry() == design_src,
   "%s vs %s" % (win.src.geometry(), design_src))
ck("minimum size preserved",
   win.minimumWidth() == 514
   and win.minimumHeight() == 391 + win._sb_extra,
   "%sx%s" % (win.minimumWidth(), win.minimumHeight()))

# -------------------------------------------------------------- popup
pop = PopupWindow(app)
long_text = ("Một câu nguồn rất dài để tiếp tục kiểm tra hành vi "
             "xuống dòng của popup trong cửa sổ nổi này, thêm nhiều "
             "chữ nữa để chắc chắn nó phải xuống dòng thứ hai và "
             "thứ ba, rồi còn thêm nữa cho dài hẳn ra.")
pop.set_text("src", long_text, "en → vi")
pop.show()
app.qapp.processEvents()
doc = pop.lbl_text.document()
doc.setTextWidth(pop.lbl_text.width() - 2 * doc.documentMargin())
ck("popup long: body fits wrapped document",
   pop.lbl_text.height() >= doc.size().height(),
   "body=%d doc=%.0f" % (pop.lbl_text.height(), doc.size().height()))
ck("popup long: strip below body, no clipping overlap",
   pop._strip.y() >= pop.lbl_text.y() + pop.lbl_text.height(),
   "strip y=%d body bottom=%d" % (
       pop._strip.y(), pop.lbl_text.y() + pop.lbl_text.height()))
short_h = pop.height()
pop.set_text("src", "Xin chào", "en → vi")
app.qapp.processEvents()
ck("popup short shrinks", pop.height() < short_h,
   "%d !< %d" % (pop.height(), short_h))

huge = " ".join(["từ"] * 4000)
pop.set_text("src", huge, "en → vi")
app.qapp.processEvents()
ck("popup huge: height capped sane", pop.height() <= 700,
   "h=%d" % pop.height())
ck("popup huge: body scrolls",
   pop.lbl_text.verticalScrollBar().maximum() > 0,
   "max=%d" % pop.lbl_text.verticalScrollBar().maximum())

src = open(os.path.join(ROOT, "qtranslate", "qt", "popup.py"),
           encoding="utf-8").read()
ck("popup stays button-less", "QPush" + "Button" not in src)

pop.close()
win.close()
app.qapp.processEvents()

if fail:
    print("FAIL %d/%d" % (len(fail), n[0]))
    for f in fail:
        print(" -", f)
    raise SystemExit(1)
print("OK %d/%d" % (n[0], n[0]))
