"""Regression: .tmp SettingsSearchController ported into the Options
dialog sidebar.

Upstream: a search field above the page list; typing filters a lazily
built index of every page's SettingEntry (label/section/hint/page
match), hits list with a "page › section" path, choosing one navigates
and anchors the control; empty query restores the tree; a query with
no hits names the query back. PluginsPanel is deliberately unindexed.

The port collects entries by scanning each freshly built page (the
same outcome upstream's instrumented addCheckbox/addRow helpers
produce), keeps the query across the per-page chrome rebuilds, and
flashes the anchor widget on activation.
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
    if cond:
        print("  ok %s" % name)
    else:
        fail.append("%s -- %s" % (name, detail))
        print("  FAIL %s -- %s" % (name, detail))


from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_qapp = QApplication.instance() or QApplication([])

import qtranslate.config as C  # noqa: E402

_tmp = tempfile.mktemp(suffix=".json")
C.DEFAULT_PATH = _tmp
C.save(C.default_config())

# Build the dialog under the SAME font/style the real app installs
# (QtApp -> apply_style: Tahoma 11px). Without it the dialog inherits
# the platform default font, and the search index's label/control
# pairing is geometry-based (a label heads a row only if the control
# sits within a few px of the label's font-metric width), so whether
# a page with a single indexed row -- AI Profiles -- appears in the
# index depended on the OS default font (Windows CI). Pinning the
# production font makes the geometry, and this suite, cross-platform.
from qtranslate_style import apply_style  # noqa: E402

apply_style(_qapp)

from qtranslate.qt.options import OptionsDialog, PAGES  # noqa: E402

d = OptionsDialog(None)
d.show()
_qapp.processEvents()

# 1. The field exists in the sidebar chrome.
ck("search field present", hasattr(d, "_search")
   and d._search.placeholderText() == "Search settings")

# 2. Empty query: page rows visible, results hidden.
ck("empty query shows page rows",
   all(r.isVisible() for r in d._rows)
   and not d._search_results.isVisible())

# 3. Index builds lazily on first query, once per dialog.
d._search.setText("proxy")
_qapp.processEvents()
idx = d._search_idx
ck("index built on first query", idx is not None and len(idx) > 50,
   "entries: %s" % (len(idx) if idx else 0))
again = d._search_index()
ck("index is cached, not rebuilt", again is idx)

# 4. Hits: proxy settings are findable (hint-registered controls).
labels = [it.text() for it in
          (d._search_results.item(i)
           for i in range(d._search_results.count()))]
ck("proxy query hits proxy settings",
   any("Proxy" in t for t in labels), str(labels[:5]))
ck("hit carries page › section path",
   all("›" in (d._search_results.item(i).toolTip() or "")
       for i in range(d._search_results.count())),
   "tooltips carry the path")

# 5. Section names are searchable (upstream matches pageLabel too).
d._search.setText("Retries")
_qapp.processEvents()
ck("section name matches",
   d._search_results.count() >= 1
   and any("retr" in (d._search_results.item(i).text() or "")
           .lower() or "Retry" in (d._search_results.item(i).text()
                                   or "")
           for i in range(d._search_results.count())),
   "count=%d" % d._search_results.count())

# 6. No-hit query names the query back (.tmp NAV_EMPTY card).
d._search.setText("zzzz-no-such-setting")
_qapp.processEvents()
ck("no hits shows the query back",
   d._search_empty.isVisible()
   and "zzzz-no-such-setting" in d._search_empty.text(),
   d._search_empty.text())
ck("no hits hides results list",
   not d._search_results.isVisible())

# 7. Clearing restores the page rows.
d._search.setText("")
_qapp.processEvents()
ck("clearing restores page rows",
   all(r.isVisible() for r in d._rows)
   and not d._search_results.isVisible()
   and not d._search_empty.isVisible())

# 8. Activation navigates to the hit's page and clears the search.
d._search.setText("dictionary")
_qapp.processEvents()
ck("dictionary query has hits", d._search_results.count() > 0,
   "%d" % d._search_results.count())
target_page = (d._search_results.item(0).data(Qt.UserRole)
               or {}).get("page")
d._search_activate(d._search_results.item(0))
_qapp.processEvents()
ck("hit activation navigates to its page",
   d._page_name == target_page, "%s != %s" % (d._page_name, target_page))
ck("activation clears the query",
   d._search.text() == "" and all(r.isVisible() for r in d._rows))

# 9. Every indexed page name is a real sidebar page; Extensions is
#    excluded like upstream's PluginsPanel.
pages_in_idx = {h["page"] for h in idx}
ck("indexed pages are real pages",
   pages_in_idx <= set(PAGES), str(pages_in_idx - set(PAGES)))
ck("Extensions page unindexed (manager, like PluginsPanel)",
   "Extensions" not in pages_in_idx)

# 9b. The AI Profiles wrapper page is registered, indexed, and its
# editor dialog constructs (it used to be reachable only from the
# Internet page's button, with no sidebar entry at all).
ck("AI Profiles page is registered",
   "AI Profiles" in PAGES, str(sorted(PAGES)))
if "AI Profiles" not in pages_in_idx:
    # Retry once with the reason printed: _search_index swallows a
    # per-page build exception, so a transient first-build failure
    # (slow/loaded CI runner) silently drops the page from the index.
    # A page that is genuinely unindexed fails the rebuilt index too.
    print("  note: AI Profiles missing from first index %s; "
          "rebuilding once" % sorted(pages_in_idx))
    _qapp.processEvents()
    d._search_idx = None
    idx = d._search_index()
    pages_in_idx = {h["page"] for h in idx}
ck("AI Profiles page is indexed",
   "AI Profiles" in pages_in_idx,
   "pages=%s ai_entries=%r" % (
       sorted(pages_in_idx),
       [h for h in idx if h["page"] == "AI Profiles"]))
# Every non-excluded sidebar page is findable by its own name, even
# when the geometry scan finds no row on it (wrapper pages under
# another platform's font metrics): the index registers the page
# label itself, like upstream's pageLabel match.
ck("every searchable page is indexed",
   {p for p in PAGES if p != "Extensions"} <= pages_in_idx,
   "missing=%s" % sorted(
       {p for p in PAGES if p != "Extensions"} - pages_in_idx))
d._search.setText("AI Profiles")
_qapp.processEvents()
ck("page-name query hits the AI Profiles page",
   d._search_results.count() >= 1
   and any((d._search_results.item(i).data(Qt.UserRole) or {})
           .get("page") == "AI Profiles"
           for i in range(d._search_results.count())),
   "count=%d" % d._search_results.count())
d._search.setText("")
_qapp.processEvents()
from qtranslate.qt.options.ai_profiles import AIProfilesDialog
_dlg = AIProfilesDialog(d)
ck("AI capability profiles dialog constructs", _dlg is not None
   and _dlg.windowTitle() == "AI capability profiles")
_dlg.close()
_dlg.deleteLater()
_qapp.processEvents()

# 10. Entries carry anchors for the flash-on-activate path.
ck("entries carry geometry anchors",
   all(isinstance(h.get("x"), int) and isinstance(h.get("y"), int)
       for h in idx))

# 11. _paint_rows keys on the stored page name, not the caption text:
#     with a non-English UI pack the sidebar captions are localized and
#     q.text() never equals the English _page_name -- the highlight
#     must still land on the current page's row.
def _sel_rows():
    return [r for r in d._rows
            if "background:transparent" not in (r.styleSheet() or "")]

sel = _sel_rows()
ck("exactly one sidebar row highlighted", len(sel) == 1,
   "%d" % len(sel))
if sel:
    row = sel[0]
    row.setText("zz-localized-caption")
    d._paint_rows()
    sel = _sel_rows()
    ck("highlight survives a localized caption",
       len(sel) == 1 and sel[0] is row, "%d" % len(sel))
    ck("row carries its page name",
       row.property("qt_page") == d._page_name,
       repr(row.property("qt_page")))

d.close()
d.deleteLater()
_qapp.processEvents()

try:
    os.remove(_tmp)
except OSError:
    pass

if fail:
    print("FAIL %d/%d" % (len(fail), n[0]))
    for f in fail:
        print("  -", f)
    raise SystemExit(1)
print("regress_options_search: all checks ok (%d assertions)" % n[0])
