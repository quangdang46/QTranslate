"""The dictionary window on PySide6.

Every number here was MEASURED off ``docs/review/native_screens/2132.png``:
the geometry in ``qtranslate-pyside6-spec.md`` section 6, and the fonts,
the colours and the icon positions measured off the same capture. The
coordinates are the ones in the native capture; ``Base.ORIGIN`` says
where that capture's client area starts and ``put()`` converts them.

The behaviour is the port's: the same core (``qtranslate.registry``)
does the looking up, the same settings are persisted. This module is the
VIEW; it owns no dictionary logic of its own.
"""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton,
                               QTextEdit, QWidget)

from qtranslate_style import ACCENT, BORDER, DIM

from .context_menus import build as build_menu
from .widgets import (Base, button, combo, field, icon, label, panel, put,
                      rect, vline)

# The dictionary services, in native's strip order, with the icon each
# one draws. The names are the port's own (``config.DICT_DISPLAY``); the
# icons were recovered from the installer payload and are pixel-identical
# to the ones native draws.
DICT_ICONS = {
    "Google Search": "google-search",
    "WordReference": "wordreference",
    "Babylon Dictionary": "babylon",
    "Wikipedia": "wikipedia",
    "Multitran": "multitran",
    "ImTranslator": "imtranslator",
    "Reverso": "reverso",
    "Urban Dictionary": "urban",
    "ABBYY Lingvo Live": "lingvo",
    "youdao": "youdao",
    "Oxford Learner Dictionary": "oxford",
}

# B5: the strip's DEFAULT cell decides the lookup outcome. Google
# Search is first in DictionariesOrder but returns nothing for a plain
# word behind the Google anti-bot block; Oxford Learner answers in
# ~2 s, so it is the default whenever it is enabled.
_PREFERRED_DEFAULT_DICT = "Oxford Learner Dictionary"

# The strip's cell: 42 pixels at native's own 11 services, of which 1
# is the divider that separates it from the cell before, 3 the gap, 16
# the icon and 22 the label. At a different service count the cell
# width is COMPUTED (see _cell_width) so the strip always ends before
# the scrollbar: at 42px fixed, cell 11 ran under the scrollbar and the
# last cells were cut (the operator's screenshot 2166).
CELL = 42
STRIP_Y, STRIP_H = 307, 22
STRIP_X = 3


def _enabled_dict_ids(cfg=None):
    """The ``DictionariesOrder`` ids minus ``DisabledDictionaries``.

    This is the consumption side of the Services page's dictionary
    checkboxes: ``qt/options/services.py::_toggle_dict`` writes the
    disabled set into Options.json and nothing else reads it. Both the
    strip (``DictionaryWindow._services``) and the lookup fan-out
    (``DictionaryWindow.do_search``) go through here, so a dictionary
    unchecked on the Services page leaves the strip AND stops being
    queried. A missing ``DictionariesOrder`` falls back to the default
    order; an explicitly emptied one stays empty (the user removed
    every row).
    """
    from qtranslate import config as _C
    try:
        if cfg is None:
            cfg = _C.load() or {}
        order = cfg.get("DictionariesOrder")
        if order is None:
            order = _C.DEFAULT_DICTIONARIES_ORDER
        disabled = set(cfg.get("DisabledDictionaries") or [])
        return [i for i in order if i not in disabled]
    except Exception:
        return list(_C.DEFAULT_DICTIONARIES_ORDER)


class _Cell(QFrame):
    """One cell of the service strip; clicking it selects that
    dictionary."""

    def __init__(self, window):
        super().__init__()
        self.window = window

    def mousePressEvent(self, event):
        self.window.select(self)


class DictionaryWindow(Base):
    """The dictionary window: the language row, the result area and the
    strip of dictionary services along the bottom."""

    ORIGIN, SIZE = (1, 31), (620, 301)

    def __init__(self, app):
        super().__init__()
        self.app = app
        try:
            from qtranslate.locale import ui_caption
            self.setWindowTitle(ui_caption(5, "Dictionary"))
        except Exception:
            self.setWindowTitle("Dictionary")
        self._build()

    # ---------------------------------------------------------------- build
    def _build(self):
        app = self.app
        # ---- the top row (capture y 31..55) ----------------------------
        # The language combo, the white box that holds the two navigation
        # arrows on the left and the search and history buttons on the
        # right, and the ':' menu.
        self.cmb_lang = combo(self, 4, 35, 170, "English", 19,
                              values=app.source_names())
        # Native's combo puts its text eight pixels inside the frame, not
        # the five the shared stylesheet gives every other combo.
        self.cmb_lang.setStyleSheet("QComboBox{padding-left:7px;}")
        panel(self, 179, 34, 429, 22, "navbox")
        self.btn_prev = button(self, 184, 38, 14, "")
        self.btn_next = button(self, 198, 38, 14, "")
        for b in (self.btn_prev, self.btn_next):
            b.setStyleSheet("QPushButton{border:none;background:transparent;}")
        # The < > pair walks the session's search history, the way the
        # arrows beside a find field do: each step fills the field and
        # re-runs the lookup.
        self._queries = []
        self._qpos = -1
        self.btn_prev.clicked.connect(lambda: self._step_query(-1))
        self.btn_next.clicked.connect(lambda: self._step_query(1))
        for x, arrow in ((185, "◀"), (199, "▶")):
            lab = label(self, x, 45, arrow, color=DIM)
            lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        # The search field: native's row is [language v] [<][>] [field]
        # [magnifier] [clock] [menu], and the white box the field sits
        # in is the navbox panel drawn above.
        self.inp = field(self, 216, 36, 330, 18, "")
        self.inp.setPlaceholderText("Type a word and press Enter")
        self.inp.returnPressed.connect(self.do_search)
        self.lbl_search = icon(self, 552, 37, "ui_icons", "search")
        self.lbl_search.mousePressEvent = self._search_clicked
        icon(self, 574, 37, "ui_icons", "history")
        self.btn_menu = button(self, 598, 37, 16, "")
        self.btn_menu.setObjectName("flat")
        self.btn_menu.clicked.connect(self.show_header_menu)
        icon(self, 598, 37, "ui_icons", "menu")

        # ---- the result area (capture y 56..306) ------------------------
        # Native leaves it empty, and it is the window's own face colour
        # -- not a white pane -- with the scrollbar down its right side.
        vline(self, 591, 56, 306)
        rect(self, 603, 56, 6, 250, "#f9f9f9", "sbtrack")
        label(self, 606, 55, "⌃", color=DIM)
        label(self, 606, 248, "⌄", color=DIM)
        self.out = QTextEdit()
        self.out.setAcceptRichText(True)
        self.out.setFrameShape(QTextEdit.NoFrame)
        self.out.setReadOnly(True)
        self.out.setStyleSheet("QTextEdit{background:transparent;border:none;}")
        put(self, self.out, 1, 56, 590, 250)
        self.out.setPlaceholderText(
            "No lookup yet. Type a word above and press Enter; "
            "results from the dictionary selected below appear here.")
        # The window's client geometry for the result pane, with and
        # without the chip strip: while chips are up they take the top
        # 22px of the result area and the pane shrinks to make room.
        # (put() coordinates are screenshot coordinates; these are the
        # client-space setGeometry() tuples.)
        self._out_full = (0, 25, 590, 250)
        self._out_chips = (0, 47, 590, 228)
        self._chip_active = ""

        # ---- the word-chip strip (.tmp DictionaryChipController) --------
        # Multi-word input ("alpha, beta gamma") becomes one clickable
        # chip per word; clicking a chip looks THAT word up. Hidden
        # until a multi-word search needs it.
        self.chip_strip = put(self, QWidget(), 1, 56, 590, 20)
        chip_lay = QHBoxLayout(self.chip_strip)
        chip_lay.setContentsMargins(0, 0, 0, 0)
        chip_lay.setSpacing(4)
        chip_lay.addStretch(1)
        self.chip_strip.hide()

        # ---- the service strip (capture y 307..328) ---------------------
        self.strip = []
        self._strip_parts = []
        self._build_strip()

    # ------------------------------------------------------------- helpers
    def _services(self):
        """The ENABLED dictionary services, in the order the port keeps
        them.

        ``DictionariesOrder`` minus ``DisabledDictionaries``: the
        Services page's dictionary checkboxes write that set
        (``options/services.py::_toggle_dict``) and this is where it is
        read -- before this, the strip ignored the checkboxes entirely
        (the Services-page audit, H1).
        """
        from qtranslate import config
        from qtranslate import registry as _RG
        ids = _enabled_dict_ids()
        names = [config.DICT_DISPLAY.get(i, "") for i in ids
                 if i in config.DICT_DISPLAY]
        # Extension dictionaries (``api.register_dictionary``) have no
        # numeric id, so they append after the native strip -- the same
        # rule the translate strip uses for id-less providers. Their
        # cell shows the registry key as the display name.
        names += [k for k in getattr(_RG, "DICT_EXT", {})
                  if k not in names]
        return names

    def _build_strip(self):
        """(Re)build the service strip cells at the current count.

        Native 2132: the strip runs the FULL window width -- the last
        cell stretches to the right edge, it does not stop before the
        result pane's scrollbar (which sits above the strip, not
        beside it). Even width from the count, the last one takes the
        remainder. Shared by ``_build`` and ``_remove_dictionary`` so a
        removal lays the strip out exactly like a fresh open.
        """
        services = self._services()
        n = max(1, len(services))
        cell_w = (self.SIZE[0] - 1 - STRIP_X) // n
        for i, name in enumerate(services):
            w = cell_w + (self.SIZE[0] - 1 - STRIP_X - cell_w * n
                          if i == n - 1 else 0)
            self.strip.append(self._strip_cell(i, name, w))
        # B5: the default cell decides the outcome -- Google Search
        # (first in DictionariesOrder) returns nothing for a plain word
        # behind the Google anti-bot block, while Oxford Learner
        # answers in ~2s. Prefer Oxford when it is enabled; otherwise
        # keep the first cell.
        default = self.strip[0] if self.strip else None
        for cell in self.strip:
            if cell.property("display") == _PREFERRED_DEFAULT_DICT:
                default = cell
                break
        self.select(default)

    def _clear_strip(self):
        """Delete every widget a strip cell owns.

        A cell is not one widget: ``_strip_cell`` also puts a divider
        ``vline``, the service ``icon`` and the name ``lab`` directly on
        the window, so clearing ``self.strip`` alone would orphan them
        on screen (found by the remove-dictionary path).
        """
        for w in self._strip_parts:
            w.setParent(None)
            w.deleteLater()
        self._strip_parts = []
        self.strip = []

    def _strip_cell(self, i, name, cell_w=CELL):
        """One cell of the bottom strip: a divider, the service's own
        icon, and its name cut to the first letter and an ellipsis."""
        x = STRIP_X + cell_w * i
        cell = _Cell(self)
        cell.setObjectName("cell")
        cell.setProperty("service", DICT_ICONS.get(name, ""))
        cell.setProperty("display", name)
        cell.setStyleSheet("QFrame#cell{background:#dadada;border:none;}")
        put(self, cell, x + 1, STRIP_Y + 1, cell_w - 1, STRIP_H - 2)
        self._strip_parts += [cell, vline(self, x, STRIP_Y,
                                          STRIP_Y + STRIP_H)]
        self._strip_parts.append(
            icon(self, x + 3, STRIP_Y + 3, "dict_icons",
                 DICT_ICONS.get(name, "")))
        from PySide6.QtGui import QFont as _QF, QFontMetrics as _QFM
        _f = _QF(self.font()); _f.setPixelSize(11)
        lab = QLabel(_QFM(_f).elidedText(
            name, Qt.ElideRight, max(12, cell_w - 26)))
        lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lab.setStyleSheet("QLabel{background:transparent;color:#000000;}")
        lab.setFixedSize(max(12, cell_w - 24), 16)
        lab.setToolTip(name)
        cell.setToolTip(name)
        lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        put(self, lab, x + 22, STRIP_Y + 3, max(12, cell_w - 24), 16)
        self._strip_parts.append(lab)
        return cell

    # ------------------------------------------------------------ behaviour
    def select(self, cell):
        """Make one cell the selected dictionary.

        Native 2132: the SELECTED cell is the light one (white against
        the grey strip), not the darker -- the port had it inverted.
        """
        for other in self.strip:
            other.setStyleSheet("QFrame#cell{background:#dadada;border:none;}")
        if cell is None:
            return
        cell.setStyleSheet("QFrame#cell{background:#ffffff;border:none;}")
        self.service = cell.property("service")
        self.service_display = cell.property("display")

    # ------------------------------------------------------------ the search
    def _search_clicked(self, _e=None):
        self.do_search()

    def selected_service(self):
        """The display name of the selected strip cell."""
        return getattr(self, "service_display", "")

    def do_search(self):
        """Look the field's word up, the way native's magnifier does.

        The lookup is Core (``qtranslate.dictionary_search``): it
        resolves the dictionary language, asks the selected service and
        renders the cards. It runs on a worker thread -- the services
        are network calls -- and the answer comes back on the UI
        thread.
        """
        word = self.inp.text().strip()
        if not word:
            return
        # .tmp DictionaryPanel.triggerLookup: a multi-word field becomes
        # a chip per word and the FIRST word is looked up; the field
        # keeps the whole input. A single word (or one that parses to a
        # single chip word) searches as before, with no chips.
        from qtranslate import dictionary_search as _DS
        words = _DS.parse_words(word)
        if len(words) > 1:
            self._show_chips(words)
            self._chip_active = words[0]
            self._paint_chips()
            self._lookup(words[0])
        else:
            self._clear_chips()
            self._lookup(word)

    def _lookup(self, word):
        """Run the dictionary lookup for ``word`` (the body of the old
        ``do_search``): history append, service selection, worker
        thread."""
        # A fresh (non-history) search appends to the walk list; stepping
        # with < > re-enters do_search with _qpos already set, so those
        # re-queries do not append duplicates.
        if self._qpos < 0 or \
                self._qpos >= len(self._queries) or \
                self._queries[self._qpos] != word:
            self._queries.append(word)
            self._qpos = len(self._queries) - 1
        from qtranslate import dictionary_search as DS
        try:
            from qtranslate import config as _C
            cfg = _C.load() or {}
            exact = bool(cfg.get("DictionaryExactSearch", True))
        except Exception:
            cfg, exact = {}, True
        # The selected cell wins; if it is not in the ENABLED set (the
        # Services page unchecked it since this window was built) fall
        # back to every enabled dictionary. Passing an explicit list --
        # never None -- keeps dictionary_search.search() from fanning
        # out to registry.DICTS and reviving the disabled ones.
        from qtranslate import config as _C
        from qtranslate import registry as _RG
        enabled = [_C.DICT_DISPLAY.get(i) for i in _enabled_dict_ids(cfg)]
        enabled = [n for n in enabled if n]
        # Extension dictionary keys double as their display names (the
        # strip cell shows the key), so they join the eligible set here
        # the same way _services() appends them to the strip.
        enabled += [k for k in getattr(_RG, "DICT_EXT", {})
                    if k not in enabled]
        sel = self.selected_service()
        services = [sel] if sel in enabled else list(enabled)
        target = getattr(self.app, "target", "en")
        self.out.setPlainText("querying %d dictionaries..."
                              % len(services))

        # .tmp LookupSessions.DictionaryLookupSession: a new search
        # cancels the previous one's delivery -- a slow earlier query
        # must never overwrite a newer result.
        self._search_gen = getattr(self, "_search_gen", 0) + 1
        gen = self._search_gen

        def work():
            try:
                cards, summary = DS.search(word, exact=exact,
                                           services=services, target=target,
                                           cfg=cfg)
            except Exception as exc:            # noqa: BLE001
                cards, summary = [], "[error] %s" % exc
            # B5: the single-service fan-out now lives in
            # dictionary_search.search() itself -- a lone service that
            # returns nothing retries the remaining enabled ones there,
            # so this window makes exactly one search call per lookup.
            html = DS.render(cards, word) if cards else ""

            def _show():
                if gen != getattr(self, "_search_gen", 0):
                    return
                if html:
                    self.out.setHtml(html)
                else:
                    self.out.setPlainText(summary)
            self.app._on_ui(_show)

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------- chips
    def _show_chips(self, words):
        """One chip per word of a multi-word search (.tmp ``setup()``)."""
        lay = self.chip_strip.layout()
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        lay.addStretch(1)
        for i, word in enumerate(words):
            if i:
                lay.addSpacing(4)
            lay.addWidget(self._chip_button(word))
        self.chip_strip.show()
        self.out.setGeometry(*self._out_chips)

    def _clear_chips(self):
        lay = self.chip_strip.layout()
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        lay.addStretch(1)
        self._chip_active = ""
        self.chip_strip.hide()
        self.out.setGeometry(*self._out_full)

    def _chip_button(self, word):
        """One chip: a small button that looks ``word`` up on click
        (.tmp's JToggleButton, minus the toggle -- the port keeps a
        plain click)."""
        b = QPushButton(word)
        b.setObjectName("dictchip")
        b.setCursor(Qt.PointingHandCursor)
        b.setFocusPolicy(Qt.NoFocus)
        b.setFixedHeight(18)
        b.setFixedWidth(b.fontMetrics().horizontalAdvance(word) + 18)
        b.setStyleSheet(
            "QPushButton#dictchip{background:#f5f5f5;"
            "border:1px solid %s;border-radius:8px;padding:0 8px;}"
            "QPushButton#dictchip:hover{background:#e8e8e8;}"
            "QPushButton#dictchip[selected=\"true\"]{"
            "background:#e5f1fb;border-color:%s;}" % (BORDER, ACCENT))
        b.setProperty("selected", "false")
        b.clicked.connect(lambda _=False, w=word: self._chip_lookup(w))
        return b

    def _chip_lookup(self, word):
        """A chip click: the field takes the word and THAT word alone is
        looked up; the strip stays up so the other chips remain
        clickable (.tmp's ``onWordSelected``)."""
        self.inp.setText(word)
        self._chip_active = word
        self._paint_chips()
        self._lookup(word)

    def _paint_chips(self):
        """Mark the chip for the word the last lookup asked for."""
        for b in self.chip_strip.findChildren(QPushButton):
            on = b.text() == self._chip_active
            if b.property("selected") != ("true" if on else "false"):
                b.setProperty("selected", "true" if on else "false")
                b.style().unpolish(b)
                b.style().polish(b)

    def _step_query(self, delta):
        """Walk the search history with the < > buttons."""
        try:
            if not self._queries:
                return
            if self._qpos < 0:
                self._qpos = len(self._queries) - 1 if delta > 0 else 0
            else:
                self._qpos = max(0, min(len(self._queries) - 1,
                                        self._qpos + delta))
            word = self._queries[self._qpos]
            self.inp.setText(word)
            self.do_search()
        except Exception:
            pass

    def lookup(self, word, src="auto", tgt="en"):
        """Look ``word`` up with the selected dictionary and show it."""
        from qtranslate import registry
        fn = registry.DICTS.get(self.service)
        if not fn or not word:
            return ""
        try:
            res = fn(word, src, tgt)
        except Exception:
            return ""
        text = getattr(res, "text", res) or ""
        self.out.setPlainText(str(text))
        return str(text)

    # ------------------------------------------------------------ the ':' menu
    def show_header_menu(self):
        """Native's menu 7: the dictionary window's own ':' button menu.

        It has exactly one item -- "Show Full History" -- which opens
        the History window, because that is what the native menu carries.
        """
        m = build_menu(
            self, self.app, "dict_header", 7,
            [(10, "Show Full History", self.app.open_history)])
        m.exec(self.btn_menu.mapToGlobal(
            self.btn_menu.rect().bottomLeft()))

    # ------------------------------------------------- the strip's row menu
    def show_strip_menu(self, gpos=None):
        """Native's menu 8: the dictionary strip's own row menu.

        "Show info" reports what the selected cell IS; "Remove
        dictionary" takes it out of ``DictionariesOrder``, which is the
        same setting the Services page writes. Native puts this menu on
        the active strip row, which is why it hangs off the strip rather
        than the window.
        """
        m = build_menu(self, self.app, "dict_header", 8, [
            (10, "Show info", self._show_info),
            (20, "Remove dictionary", self._remove_dictionary),
        ])
        anchor = self.strip[0] if self.strip else self.btn_menu
        m.exec(gpos if gpos is not None else anchor.mapToGlobal(
            anchor.rect().bottomLeft()))

    def _selected_id(self):
        """The ``DictionariesOrder`` id of the selected cell."""
        name = self.selected_service()
        for did, display in self.app._core()[0].DICT_DISPLAY.items():
            if display == name:
                return did
        return None

    def _show_info(self):
        from PySide6.QtWidgets import QMessageBox
        name = self.selected_service() or "(none selected)"
        QMessageBox.information(self, "Dictionary", name)

    def _remove_dictionary(self):
        """Drop the selected cell from ``DictionariesOrder``."""
        did = self._selected_id()
        if did is None:
            return
        try:
            from qtranslate import config as _C
            cfg = _C.load() or {}
            order = cfg.get("DictionariesOrder")
            if order is None:
                order = list(_C.DEFAULT_DICTIONARIES_ORDER)
            cfg["DictionariesOrder"] = [i for i in order if i != did]
            _C.save(cfg)
        except Exception:
            return
        # Rebuild the strip so the removed cell disappears now, not at
        # the next start -- through the same layout _build uses, and
        # clearing every widget a cell owns (dividers/icons/labels are
        # window children, not cell children).
        self._clear_strip()
        self._build_strip()

    # -------------------------------------------------- right-click the strip
    def contextMenuEvent(self, event):          # noqa: N802 (Qt name)
        pos = event.pos()
        if pos.y() >= STRIP_Y:
            self.show_strip_menu(event.globalPos())
            return
        super().contextMenuEvent(event)
