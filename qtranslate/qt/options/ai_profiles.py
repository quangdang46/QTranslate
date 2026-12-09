"""Per-capability AI profile overrides -- the port of the ai-services
plugin's settings surface that has no native Options page.

The Default profile lives on the Internet page's "AI Translate" group;
this dialog edits the six ``Ai<Cap>*`` override blocks
(``services/ai_translate._profile_for``): each capability either uses
Default or overrides any subset of preset / base URL / model /
temperature / max tokens / custom headers / API key. Blank fields
inherit, ``-1`` temperature and ``<1`` max tokens inherit -- exactly
the Kotlin ``ifBlank``/sentinel semantics.

Writes follow the page's own rule: every non-key field is checked
against ALL profiles via ``ai_translate.validate_settings`` before it
is persisted (an invalid edit reverts instead of saving a partial
state); API keys go to secrets.json ``ai.<capability>ApiKey`` like
upstream's SecretStore, never Options.json.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton,
                               QVBoxLayout, QWidget)

from .base import OptionsBase, button, combo, hline, label, panel, put
from ..widgets import HEADING, HEADING_LINE
from qtranslate_style import DIM

# AiCapability order from AiProfiles.kt / AIPlugin.validateSettings.
CAPS = [("translation", "Translation"), ("rewrite", "Rewrite"),
        ("summarization", "Summarization"), ("spellCheck", "Spell Check"),
        ("dictionary", "Dictionary"), ("vision", "Vision")]

_PRESET_VALUES = ["", "openrouter", "openai", "local", "custom"]


def _ck(cap):
    """``spellCheck`` -> ``AiSpellCheck`` (the General-key prefix)."""
    return "Ai" + cap[:1].upper() + cap[1:]


def _secret_key(cap):
    return "ai." + cap + "ApiKey"


class AIProfilesDialog(QDialog):
    """Edit the six capability override profiles."""

    _tested = Signal(object)      # validate_all result -> GUI thread

    def __init__(self, parent=None, capability=None):
        super().__init__(parent)
        self.setWindowTitle("AI capability profiles")
        self.resize(560, 420)
        self._status = QLabel("", self)
        self._status.setStyleSheet("color:#a33;")
        self._status.setWordWrap(True)

        top = QHBoxLayout()
        top.addWidget(QLabel("Capability:", self))
        self._cap_box = QComboBox(self)
        for cap, label in CAPS:
            self._cap_box.addItem(label, cap)
        if capability is not None:
            for i, (cap, _label) in enumerate(CAPS):
                if cap == capability:
                    self._cap_box.setCurrentIndex(i)
                    break
        self._cap_box.currentIndexChanged.connect(self._reload)
        top.addWidget(self._cap_box, 1)
        self._use_default = QCheckBox("Use Default profile", self)
        self._use_default.toggled.connect(self._apply_enabled)
        self._use_default.toggled.connect(lambda _on: self._commit_all())
        top.addWidget(self._use_default)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        self._preset = QComboBox(self)
        self._preset.addItems(_PRESET_VALUES)
        self._base = QLineEdit(self)
        self._key = QLineEdit(self)
        self._key.setEchoMode(QLineEdit.Password)
        self._model = QLineEdit(self)
        self._temp = QLineEdit(self)
        self._tokens = QLineEdit(self)
        self._headers = QLineEdit(self)
        for w in (self._base, self._key, self._model,
                  self._temp, self._tokens, self._headers):
            w.editingFinished.connect(self._commit_all)
        self._preset.activated.connect(lambda _i: self._commit_all())
        form.addRow("Preset:", self._preset)
        form.addRow("Base URL:", self._base)
        form.addRow("API key:", self._key)
        form.addRow("Model:", self._model)
        form.addRow("Temperature (-1 = inherit):", self._temp)
        form.addRow("Max tokens (<1 = inherit):", self._tokens)
        form.addRow("Custom headers (JSON):", self._headers)

        mid = QWidget(self)
        mid.setLayout(form)
        test_btn = QPushButton("Test all profiles", self)
        test_btn.clicked.connect(self._test_all)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(mid)
        lay.addWidget(test_btn)
        lay.addWidget(self._status)
        lay.addWidget(buttons)
        self._tested.connect(self._test_done)
        self._reload(0)

    # ------------------------------------------------------------ data
    def _general(self):
        try:
            from qtranslate import config as _C
            return (_C.load() or {}).get("General", {}) or {}
        except Exception:
            return {}

    def _cap(self):
        return self._cap_box.currentData()

    def _stored(self, cap, key):
        return self._general().get(_ck(cap) + key)

    def _reload(self, _i):
        """Repopulate the form for the selected capability."""
        cap = self._cap()
        block = self._block_signals(True)
        try:
            self._use_default.setChecked(self._use_default_val(cap))
            self._preset.setCurrentText(
                str(self._stored(cap, "Preset") or ""))
            self._base.setText(str(self._stored(cap, "BaseUrl") or ""))
            self._model.setText(str(self._stored(cap, "Model") or ""))
            self._temp.setText(self._num_str(
                self._stored(cap, "Temperature"), "-1"))
            self._tokens.setText(self._num_str(
                self._stored(cap, "MaxTokens"), "-1"))
            self._headers.setText(
                str(self._stored(cap, "CustomHeaders") or ""))
            self._key.setText("")   # secrets are write-only here
            self._status.setText("")
            self._apply_ph(cap)
        finally:
            self._block_signals(False)
        self._apply_enabled()

    def _block_signals(self, on):
        for w in (self._use_default, self._preset, self._base, self._key,
                  self._model, self._temp, self._tokens, self._headers):
            w.blockSignals(on)
        return on

    @staticmethod
    def _num_str(v, default):
        if v is None or v == "":
            return default
        try:
            f = float(v)
            return str(int(f)) if f == int(f) else str(f)
        except (TypeError, ValueError):
            return str(v)

    @staticmethod
    def _use_default_val(cap):
        try:
            from qtranslate.services import ai_translate as _AI
            return _AI._use_default(_AI._load_general(), cap)
        except Exception:
            return True

    def _apply_ph(self, cap):
        """Placeholders show the inherited (resolved) values so a blank
        field reads as 'inherits Default', not 'empty'."""
        try:
            from qtranslate.services import ai_translate as _AI
            s = _AI._settings(cap)
        except Exception:
            s = {}
        self._base.setPlaceholderText(str(s.get("base_url") or ""))
        self._model.setPlaceholderText(str(s.get("model") or ""))
        self._temp.setPlaceholderText(
            str(s.get("temperature")
                if s.get("temperature") is not None else "-1"))
        self._tokens.setPlaceholderText(
            str(s.get("max_tokens")
                if s.get("max_tokens") is not None else "-1"))
        self._headers.setPlaceholderText(
            str(s.get("custom_headers") or ""))
        self._key.setPlaceholderText(
            "set" if s.get("api_key") else "inherit / none")

    def _apply_enabled(self):
        on = not self._use_default.isChecked()
        for w in (self._preset, self._base, self._key, self._model,
                  self._temp, self._tokens, self._headers):
            w.setEnabled(on)

    # ------------------------------------------------------------ write
    def _commit_all(self):
        """Persist every dirty field of the current capability, each
        validated against ALL profiles before it lands."""
        cap = self._cap()
        try:
            from qtranslate import config as _C
            from qtranslate.services import ai_translate as _AI
            cfg = _C.load() or {}
            g = cfg.setdefault("General", {})
            dirty = False
            ck = _ck(cap)

            def _put(key, text):
                nonlocal dirty
                old = g.get(key)
                new = text if text != "" else None
                if key.endswith("UseDefault"):
                    new = bool(text)
                if old == new or (old is None and new is None):
                    return True
                cand = dict(g)
                cand[key] = new if new is not None else ""
                trial = dict(cfg)
                trial["General"] = cand
                err = _AI.validate_settings(trial)
                if err:
                    self._status.setText(err)
                    return False
                g[key] = new if new is not None else ""
                dirty = True
                return True

            if not _put(ck + "UseDefault",
                        self._use_default.isChecked()):
                self._reload(0)
                return
            for key, w in (("Preset", self._preset),
                           ("BaseUrl", self._base),
                           ("Model", self._model),
                           ("Temperature", self._temp),
                           ("MaxTokens", self._tokens),
                           ("CustomHeaders", self._headers)):
                text = w.currentText() if isinstance(w, QComboBox) \
                    else w.text()
                if not _put(ck + key, text):
                    self._reload(0)
                    return
            if dirty:
                _C.save(cfg)
            self._status.setText("")
            # The API key is a secret: write-only, validated by nothing
            # upstream checks (keys are never part of validateSettings).
            key_text = self._key.text()
            if key_text != "":
                from qtranslate import secrets as _Sec
                try:
                    from qtranslate import config as _C2
                    _p = _Sec.path_for(_C2.DEFAULT_PATH)
                    if key_text.strip():
                        _Sec.set(_secret_key(cap), key_text.strip(),
                                 path=_p)
                    else:
                        _Sec.delete(_secret_key(cap), path=_p)
                except Exception:
                    pass
                self._key.setText("")
        except Exception as exc:                        # noqa: BLE001
            self._status.setText(str(exc))

    def _test_all(self):
        """Port of validateAllDistinctProfiles: probe every distinct
        resolved profile; result lands in the status line."""
        import threading
        from qtranslate.services import ai_translate as _AI
        self._status.setStyleSheet("color:#888;")
        self._status.setText("Testing profiles…")

        def work():
            err = _AI.validate_all()
            self._tested.emit(err)   # queued to the GUI thread

        threading.Thread(target=work, daemon=True,
                         name="qtranslate-ai-validate").start()

    def _test_done(self, err):
        self._status.setStyleSheet("color:#a33;" if err else "color:#2a2;")
        self._status.setText(err or "All profiles answered.")


class AIProfilesPage(OptionsBase):
    """Sidebar wrapper for the AI capability profiles editor.

    The editor itself stays ``AIProfilesDialog`` (a standalone
    QDialog with its own layout, not an OptionsBase page): this page
    only makes it discoverable from the sidebar and searchable, with
    the same dialog the Internet page's "Per-capability overrides…"
    button already opens. SEL 11 trails the port-owned pages, after
    "Comparison".
    """

    SEL = 11

    def build(self):
        lst = panel(self, 155, 31, 481, 272)
        label(lst, 167, 42, "AI capability profiles", color=HEADING,
              size=12)
        hline(lst, 42, 320, 608, HEADING_LINE)
        from PySide6.QtWidgets import QLabel
        hint = QLabel(
            "Each AI capability (translation, rewrite, summarization, "
            "spell check, dictionary, vision) either uses the Default "
            "profile or overrides its preset, base URL, model, "
            "temperature, max tokens, headers and API key. Blank "
            "fields inherit from Default; API keys are stored in "
            "secrets.json, never in Options.json.")
        hint.setStyleSheet("QLabel{color:%s;}" % DIM)
        hint.setWordWrap(True)
        put(self, hint, 167, 66, 460, 60)
        label(self, 167, 148, "Open editor on:")
        caps = [cap_label for _cap, cap_label in CAPS]
        self._cap_combo = combo(self, 290, 138, 180, caps[0], values=caps)
        btn = button(self, 167, 175, 200, "Edit capability profiles…",
                     shadow=True)
        btn.clicked.connect(
            lambda: AIProfilesDialog(
                self, capability=CAPS[
                    self._cap_combo.currentIndex()][0]).exec())
