"""The History window (native DLG 178) on PySide6.

The geometry is measured off ``docs/review/native_screens/2133.png`` (the
real QTranslate 6.10.0 history window, 476x320, client area 474x288 at
``(1, 31)``):

  * a search field across the top, x 4..471, y 34..55, with a small
    clear button at its right end (x 456..465, y 40..49);
  * a white list panel under it, x 4..471, y 60..287, in which each
    entry is a FACE-coloured header row (a star and the source text)
    with the translation on an indented white row under it;
  * the bottom row: Clear, Save as..., the star toggle, and OK.

Right-clicking an entry opens native's own history-item menu I6
(FUN_004287B6, builder FUN_00404055 LoadMenuW): Open, Copy text, Copy
translation, Delete, Listen to text. Each handler is the same operation
the window (or the app) already performs elsewhere, so no new semantics
are invented -- only the menu entry point.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu

from qtranslate_style import FACE

from .widgets import Base, button, icon, label, panel, put, rect

# The menu's labels come from the shipped locale packs (menu 3, the
# history item menu) with native's strings as the fallback for an
# untranslated id.
HIST_MENU = (("open", "Open", 10),
             ("copy_src", "Copy text", 15),
             ("copy_tr", "Copy translation", 20),
             ("delete", "Delete", 30),
             ("listen", "Listen", 40))

# One entry's vertical footprint: the FACE header row (star + source)
# and the white row under it (service icon + translation). 30px put the
# translation ON TOP of the next entry's header; 34 gives both rows air.
ROW_PITCH = 34


def menu_text(pack, menu_id, idx, default) -> str:
    try:
        from qtranslate.locale import menu_labels
        for k, v in menu_labels(pack, menu_id):
            if isinstance(k, int) and k == idx:
                return v
    except Exception:
        pass
    return default


class HistoryWindow(Base):
    """The History window: the search field, the list, the bottom row."""

    ORIGIN, SIZE = (1, 31), (474, 288)

    def __init__(self, app):
        super().__init__()
        self.app = app
        try:
            from qtranslate.locale import ui_caption
            self.setWindowTitle(ui_caption(3, "History"))
        except Exception:
            self.setWindowTitle("History")
        self._sel = -1
        self._build()

    def _build(self):
        # The search field, and the small clear button at its right.
        # Native's field FILTERS the list as you type; the port drew the
        # box but never connected it, so search did nothing.
        self.inp = self._field()
        self.inp.textChanged.connect(lambda _t: self._fill())
        self.btn_clear_search = button(self, 456, 40, 10, "")
        self.btn_clear_search.setObjectName("flat")
        self.btn_clear_search.clicked.connect(
            lambda: self.inp.setText(""))

        # The list panel. Custom context menu: the I6 entry menu.
        self.list = panel(self, 4, 60, 468, 228)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(
            self._entry_menu_requested)
        self._fill()

        # The bottom row.
        self.btn_clear = button(self, 5, 294, 71, "Clear", 21)
        self.btn_save = button(self, 84, 294, 107, "Save as...", 21)
        self.btn_star = button(self, 199, 294, 19, "", 21)
        self.btn_ok = button(self, 399, 294, 71, "OK", 21)

        self.btn_ok.clicked.connect(self.close)
        self.btn_clear.clicked.connect(self._clear)
        self.btn_save.clicked.connect(self._save_as)
        self.btn_star.clicked.connect(self._toggle_favorite)
        # Clicking a row selects it -- the star button acts on the
        # selection, the way native's does.
        self._rows_mouse = None

    # ------------------------------------------------------- the I6 menu
    def _entry_menu_requested(self, gpos):
        """Right-click in the list.

        On an ENTRY: native's I6 menu (menu id 6), with the five entries
        enabled only on a row that exists. On EMPTY space: native's
        window menu (menu id 9) -- Clear history, Show services pane,
        Exact search, Options. They are two different native menus and
        the port showed only the first, so menu 9 had no host at all.
        """
        try:
            y = self._rows.mapFromGlobal(gpos).y()
        except Exception:
            return
        idx = self._entry_at(y)
        visible = getattr(self, "_visible", None) or []
        if not (0 <= idx < len(visible)):
            self._window_menu(gpos)
            return
        real = visible[idx][0]
        if not (0 <= real < len(self.app.history)):
            self._window_menu(gpos)
            return
        self._sel = real
        ent = list(self.app.history)[real]
        m = QMenu(self)
        try:
            from qtranslate.locale import ui_pack
            pack = ui_pack()
        except Exception:
            pack = {}
        ops = {"open": self._open_entry, "copy_tr": self._copy_tr,
               "copy_src": self._copy_src, "listen": self._listen,
               "delete": self._delete}
        for key, default, mid in HIST_MENU:
            text = menu_text(pack, 3, mid, default)
            act = QAction(text, m)
            act.setEnabled(ent is not None)
            act.triggered.connect(lambda _c=False, k=key, i=real, e=ent:
                                  ops[k](i, e))
            m.addAction(act)
        # The history item menu is native's menu id 6 (ui_slots
        # "history_ctx").
        from .widgets import extension_menu_entries
        entries = extension_menu_entries(self, self.app, "history_ctx")
        if entries:
            m.addSeparator()
        for label, contrib in entries:
            act = QAction(label, m)
            act.triggered.connect(
                lambda _c=False, f=contrib: self.app.run_ui_contribution(f))
            m.addAction(act)
        m.exec(gpos)

    # the five operations (each is the same op elsewhere in the window)
    def _open_entry(self, idx, ent):
        """Open = native's load_sel: the entry lands in the main window
        the same way a history-nav step does -- service, language pair
        and BOTH panes, with the nav cursor parked on it so Back/Forward
        continue from there instead of a stale index."""
        try:
            app = self.app
            if getattr(app, "win", None) is None:
                return
            # Snapshot the live panes before stepping away, exactly as
            # _nav_history does, so stepping forward returns here.
            if getattr(app, "_nav_idx", len(app.history)) == len(app.history):
                app._nav_live = app._live_snapshot()
            app._nav_idx = idx
            app._show_history_entry(ent)
            try:
                app.win.show()
                app.win.raise_()
                app.win.activateWindow()
            except Exception:
                pass
        except Exception:
            pass

    def _copy(self, text):
        try:
            from PySide6.QtWidgets import QApplication as _QA
            _QA.clipboard().setText((text or "").strip())
        except Exception:
            pass

    def _copy_src(self, idx, ent):
        self._copy(ent[1])

    def _copy_tr(self, idx, ent):
        self._copy(ent[2])

    def _delete(self, idx, ent):
        try:
            del self.app.history[idx]
            self._fill()
            # history.save_history_items keeps the favorite slot and
            # the language pair ([:6]); both writers persist the full
            # 6-slot entry now.
            from qtranslate import history as _hist
            _hist.save_history_items(self.app.history)
        except Exception:
            pass

    def _listen(self, idx, ent):
        """Listen to text" speaks the entry's SOURCE text.

        The language is the one the entry recorded for the source
        (slot 4 of the 6-slot entry; older short entries pass "" and
        ``app._speak`` detects). Routing through ``app._speak`` also
        gets its detect->target fallback, the EnableSlowerListening
        read inside ``player.play_text`` and the single playback
        thread -- the old private ``_speak`` spawned a second thread
        and spoke source text with the TARGET voice (the same bug
        class the TTS audit fixed in ``app._speak``).
        """
        try:
            src_text = ent[1] if len(ent) > 1 else ""
            src_lang = ent[4] if len(ent) > 4 else ""
            speak = getattr(self.app, "_speak", None)
            if speak is not None:
                speak(src_text, src_lang)
        except Exception:
            pass
    # ------------------------------------------------------------ the rest

    def _entry_at(self, y):
        """The history index at the list's ``y`` -- ``_fill``'s own
        arithmetic (one row per ROW_PITCH inside the scrolled container),
        so the menu targets the row the user right-clicked. -1 past the
        last."""
        ranges = getattr(self, "_row_ranges", None)
        if ranges:
            # ExpandHistoryItems mode: rows have per-entry heights, so
            # the fixed-pitch arithmetic cannot locate them -- ``_fill``
            # recorded each row's y-range instead.
            try:
                yi = int(y)
            except Exception:
                return -1
            for y0, y1, vidx in ranges:
                if y0 <= yi < y1:
                    return vidx
            return -1
        try:
            idx = (int(y) - 6) // ROW_PITCH
        except Exception:
            return -1
        if idx < 0:
            return -1
        visible = getattr(self, "_visible", None) or []
        return idx if idx < len(visible) else -1

    def _field(self):
        from PySide6.QtWidgets import QLineEdit
        e = QLineEdit()
        e.setPlaceholderText("Search history…")
        e.setStyleSheet("QLineEdit{background:#fff;border:none;}")
        put(self, e, 4, 34, 467, 21)
        return e

    def _fill(self):
        """The list: one header row per entry, with its translation
        under it, inside a SCROLL AREA.

        The rows used to be painted straight onto the list panel at a
        30px pitch: twelve entries needed 360px in a 228px panel, so
        everything past the sixth ran out of the panel's bottom and
        landed on top of the next row and the buttons -- the operator's
        screenshot 2165. The rows now live in a container inside a
        QScrollArea: the panel never overflows, longer histories scroll,
        and ``_entry_at`` reads the container's own coordinates so the
        right-click menu tracks the row under the cursor even scrolled.
        """
        from PySide6.QtWidgets import QScrollArea, QWidget
        old = getattr(self, "_scroll", None)
        if old is not None:
            old.takeWidget()
            old.deleteLater()
        self._rows = QWidget()
        self._rows.setStyleSheet("background:#ffffff;")
        # The search field filters the list; _visible keeps the row ->
        # history-index map so menus and the star act on the REAL entry
        # even while a filter hides the rows before it.
        query = ""
        try:
            query = (self.inp.text() or "").strip().lower()
        except Exception:
            pass
        visible = []
        for hi, entry in enumerate(self.app.history):
            if query and query not in " ".join(
                    str(p) for p in entry[:3]).lower():
                continue
            visible.append((hi, entry))
        self._visible = visible
        if not visible:
            from PySide6.QtWidgets import QLabel as _QL
            msg = ("No history matches your search. "
                   "Clear the search to see every entry."
                   if query else
                   "No translations yet. Translate something in the "
                   "main window and it will appear here.")
            empty = _QL(msg, self._rows)
            empty.setWordWrap(True)
            empty.setStyleSheet("color:#777777;background:transparent;")
            empty.setGeometry(24, 40, 414, 48)
            empty.show()
        try:
            from qtranslate import config as _cfg
            expand = _cfg.expand_history_items()
        except Exception:
            expand = False
        y = 6
        self._row_ranges = []
        for vidx, (_hi, entry) in enumerate(visible):
            service, src, res = entry[:3]
            fav = len(entry) > 3 and entry[3]
            row_y0 = y
            if expand:
                # General.ExpandHistoryItems: the entry grows to show
                # its FULL text, word-wrapped, instead of the 60-char
                # single-line elision (the native file's own flag).
                from PySide6.QtGui import QFontMetrics
                from PySide6.QtCore import QRect
                fm = QFontMetrics(self.font())
                def _h(t):
                    r = fm.boundingRect(
                        QRect(0, 0, 420, 100000), Qt.TextWordWrap,
                        str(t))
                    return max(16, r.height() + 6)
                sh, rh = _h(src), _h(res)
                pitch = sh + rh + 14
                rect(self._rows, 0, y - 1, 462, pitch - 2, FACE,
                     "histrow")
                icon(self._rows, 3, y + 1, "ui_icons",
                     "star" if fav else "star_off")
                s_lab = label(self._rows, 26, y + 4, "", bold=True,
                              w=430)
                s_lab.setText(str(src))
                s_lab.setWordWrap(True)
                s_lab.setFixedHeight(sh)
                s_lab.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                icon(self._rows, 22, y + sh + 8, "service_icons", service)
                r_lab = label(self._rows, 46, y + sh + 12, "", w=420)
                r_lab.setText(str(res))
                r_lab.setWordWrap(True)
                r_lab.setFixedHeight(rh)
                r_lab.setAlignment(Qt.AlignLeft | Qt.AlignTop)
                y += pitch
                self._row_ranges.append((row_y0, y, vidx))
                continue
            # Native 2133: the header row is a light band (star + BOLD
            # source), the translation sits on WHITE under it, indented
            # -- not a grey band across the whole entry. The star is the
            # favourite mark: filled when the entry is starred.
            rect(self._rows, 0, y - 1, 462, 16, FACE, "histrow")
            icon(self._rows, 3, y + 1, "ui_icons",
                 "star" if fav else "star_off")
            label(self._rows, 26, y + 6, str(src)[:60], bold=True)
            icon(self._rows, 22, y + 17, "service_icons", service)
            label(self._rows, 46, y + 22, str(res)[:60])
            y += ROW_PITCH
            self._row_ranges.append((row_y0, y, vidx))
        self._rows.setFixedSize(462, max(228, y + 6))
        self._scroll = QScrollArea(self.list)
        self._scroll.setStyleSheet(
            "QScrollArea{background:#fff;border:none;}"
            "QScrollBar{background:#f0f0f0;width:14px;}")
        self._scroll.setWidget(self._rows)
        self._scroll.setGeometry(2, 2, 463, 224)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # A click on a row selects it -- the star button acts on the
        # selection, the way native's does. The handler lives on _rows
        # (the scrolled widget), so the y is already in row coordinates.
        self._rows.mousePressEvent = self._row_clicked

    def _clear(self):
        self.app.history = []
        self._fill()
        from qtranslate import history as _hist
        _hist.save_history_items(self.app.history)

    def _save_as(self):
        """Native's Save as: export the history through the port's own
        exporters (history.py ports Csv.js/Html.js/Json.js/Txt.js)."""
        try:
            from PySide6.QtWidgets import QFileDialog
            from qtranslate import history as _hist
        except Exception:
            return
        items = []
        for ent in self.app.history:
            service, src, res = ent[:3]
            # The exporters take native's 5-slot item
            # (service, src, src_lang, tr, tr_lang); the port's entries
            # carry the pair in slots 4/5, persisted by _save_history.
            # Short legacy entries still export with empty langs.
            sl = ent[4] if len(ent) > 4 else ""
            tl = ent[5] if len(ent) > 5 else ""
            items.append((service, src, sl, res, tl))
        if not items:
            return
        path, _flt = QFileDialog.getSaveFileName(
            self, "Save history", "history.csv",
            "CSV files (*.csv);;HTML files (*.html);;JSON files (*.json);;"
            "Text files (*.txt)")
        if not path:
            return
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else "csv"
        try:
            if ext in ("html", "htm"):
                text = _hist.html_export(items)
            elif ext == "json":
                text = _hist.json_export(items)
            elif ext == "txt":
                text = _hist.txt_export(items)
            else:
                text = _hist.csv_export(items)
                if not path.lower().endswith(".csv"):
                    path += ".csv"
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
        except Exception:
            pass

    def _toggle_favorite(self):
        """The bottom-row star: mark/unmark the selected entry. The flag
        rides in the entry's 4th slot -- consumers read ``entry[:3]``,
        so older 3-slot entries stay valid."""
        try:
            idx = self._sel
            if not (0 <= idx < len(self.app.history)):
                return
            ent = list(self.app.history[idx])
            fav = bool(len(ent) > 3 and ent[3])
            while len(ent) < 4:
                ent.append(False)
            ent[3] = not fav
            self.app.history[idx] = ent
            self._fill()
            # Persist through the fav-aware writer (both writers keep
            # the full 6-slot entry now).
            from qtranslate import history as _hist
            _hist.save_history_items(self.app.history)
        except Exception:
            pass

    def _row_clicked(self, event):
        """Select the clicked row (the star button's target). ``event``
        arrives in ``_rows`` coordinates, which is what ``_entry_at``
        reads."""
        try:
            idx = self._entry_at(event.pos().y())
            visible = getattr(self, "_visible", None) or []
            if 0 <= idx < len(visible):
                # No _fill() here: rebuilding _rows would delete the
                # widget that is dispatching this very event.
                self._sel = visible[idx][0]
                return
        except Exception:
            pass
        try:
            super(type(self._rows), self._rows).mousePressEvent(event)
        except Exception:
            pass

    # ------------------------------------------------- native's menu 9
    def _window_menu(self, gpos=None):
        """Native's window menu (id 9), shown on empty list space.

        Clear history is the window's own Clear; Show services pane,
        Exact search and Options are the native entries, with the two
        settings-backed ones writing the same keys the Settings pages
        write so the menu is not a decorative copy.
        """
        from .context_menus import build as build_menu
        m = build_menu(self, self.app, "history_menu", 9, [
            (10, "Clear history", self._clear_and_reload),
            (20, "Show services pane", self._toggle_services_pane),
            (30, "Exact search", self._toggle_exact_search),
            (40, "Options", lambda: self.app.open_options("Advanced")),
        ])
        m.exec(gpos if gpos is not None else self.mapToGlobal(
            self.list.rect().center()))

    def _clear_and_reload(self):
        self._clear()
        self.app.history = []

    def _toggle_services_pane(self):
        """Flip native's ShowServicesPane setting and apply it."""
        try:
            from qtranslate import config as _C
            cfg = _C.load() or {}
            general = cfg.setdefault("General", {})
            general["ShowServicesPane"] = not bool(
                general.get("ShowServicesPane", True))
            _C.save(cfg)
            win = getattr(self.app, "win", None)
            if win is not None and hasattr(win, "apply_pane_visibility"):
                win.apply_pane_visibility()
        except Exception:
            pass

    def _toggle_exact_search(self):
        """Flip native's DictionaryExactSearch setting."""
        try:
            from qtranslate import config as _C
            cfg = _C.load() or {}
            cfg["DictionaryExactSearch"] = not bool(
                cfg.get("DictionaryExactSearch", True))
            _C.save(cfg)
        except Exception:
            pass
