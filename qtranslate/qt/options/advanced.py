"""The Advanced page of the Options dialog.

The geometry was measured off the native capture; see
``qtranslate-pyside6-spec.md`` section 5.

WIRED: the combos and checks read/write the ``Advanced`` section of
Options.json; the API key fields are masked and read/write the
secrets store (``qtranslate/secrets.py``, 0600) -- never Options.json,
whose legacy ``*ApiKey`` slots config.load migrates and blanks.
"""

from .base import OptionsBase, cfg_section, cfg_set, check, combo, \
    field, group, label


class AdvancedPage(OptionsBase):
    SEL = 7

    # The "API keys" group carries four provider keys (OCR, Google
    # Vision, Google Translate, DeepL) -- 50px more than the native
    # capture's three-row group, so the page and its chrome grow by
    # the same delta (HotkeysPage sets the precedent for a page with
    # its own SIZE/CHROME).
    SIZE = (644, 412)
    CHROME = dict(OptionsBase.CHROME)
    CHROME["panel"] = (4, 29, 142, 374)
    CHROME["shadow_row"] = (3, 403, 144, 1)
    CHROME["rule"] = (408, 3, 638)
    CHROME["buttons"] = {k: (x, y + 50, w, sh)
                         for k, (x, y, w, sh)
                         in OptionsBase.CHROME["buttons"].items()}

    def build(self):
        adv = cfg_section("Advanced")
        group(self, 152, 35, 484, 180, "Advanced")
        for cy, t, key, values in [
                (55, "Default browser:", "DefaultBrowserId",
                 ["Default browser", "Firefox", "Chrome", "Edge",
                  "Safari"]),
                (79, "Copy action:", "CopyAction",
                 ["Ctrl + C", "Ctrl + Insert", "Shift + Insert"]),
                (103, "Keyboard layout indicator:",
                 "KeyboardLayoutIndicator", ["None", "Show"]),
                (128, "Preferred domain:", "PreferredDomain",
                 ["com", "org", "net", "ru"])]:
            label(self, 158, cy, t)
            cur = str(adv.get(key, values[0]))
            cb = combo(self, 455, cy - 10, 175,
                       cur if cur in values else values[0],
                       values=values)
            cb.currentTextChanged.connect(
                lambda v, k=key: cfg_set("Advanced", k, v))
        check(self, 159, 153, "Enable GUI translation",
              bool(adv.get("EnableGuiTranslation", False))
              ).toggled.connect(
            lambda v: cfg_set("Advanced", "EnableGuiTranslation",
                              bool(v)))
        check(self, 159, 176,
              "Enable listening to the same text at a slower speed",
              bool(adv.get("EnableSlowerListening", False))
              ).toggled.connect(
            lambda v: cfg_set("Advanced", "EnableSlowerListening",
                              bool(v)))
        check(self, 159, 199, "Remove line breaks",
              bool(adv.get("RemoveLineBreaks", False))
              ).toggled.connect(
            lambda v: cfg_set("Advanced", "RemoveLineBreaks", bool(v)))
        group(self, 152, 224, 484, 61, "Mouse mode")
        check(self, 159, 244,
              "Enable mouse mode only when Ctrl is pressed",
              bool(adv.get("EnableMouseModeOnCtrl", False))
              ).toggled.connect(
            lambda v: cfg_set("Advanced", "EnableMouseModeOnCtrl",
                              bool(v)))
        check(self, 159, 269,
              "Click on system tray icon switches mouse mode",
              bool(adv.get("SwitchMouseModeOnTrayClick", True))
              ).toggled.connect(
            lambda v: cfg_set("Advanced", "SwitchMouseModeOnTrayClick",
                              bool(v)))
        gen = cfg_section("General")
        group(self, 152, 295, 484, 103, "API keys")
        # Provider keys live in the secrets store (0600), masked in
        # the UI, like the AI key on the Internet page: the Google
        # plugin's visionApiKey/translateApiKey, the deepl-services
        # apiKey, and the native OCR key. The legacy Options.json
        # slot is read only as a pre-migration fallback and blanked
        # on commit so plaintext never (re)enters Options.json.
        try:
            from qtranslate import config as _Cfg
            from qtranslate import secrets as _Sec
            _sp = _Sec.path_for(_Cfg.DEFAULT_PATH)
        except Exception:
            _Sec, _sp = None, None

        def _key_commit(w, sect, key, secret_key):
            # Fail closed: a failed secrets write must not fall back
            # to plaintext in Options.json.
            text = w.text().strip()
            try:
                if _Sec is None:
                    return
                if text:
                    _Sec.set(secret_key, text, path=_sp)
                else:
                    _Sec.delete(secret_key, path=_sp)
                cfg_set(sect, key, "")
            except Exception:
                pass

        for cy, t, sect, key, secret_key in [
                (311, "OCR API key:", "Advanced", "OcrApiKey",
                 "ocr.apiKey"),
                (332, "Google Vision API key:", "General",
                 "GoogleVisionApiKey", "google.visionApiKey"),
                (353, "Google Translate API key:", "General",
                 "GoogleTranslateApiKey", "google.translateApiKey"),
                (374, "DeepL API key:", "General", "DeeplApiKey",
                 "deepl.apiKey")]:
            label(self, 158, cy, t)
            sec = adv if sect == "Advanced" else gen
            initial = str(sec.get(key, ""))
            if _Sec is not None:
                initial = _Sec.stored_or_legacy(secret_key, initial)
            f = field(self, 387, cy - 9, 243, 20, initial)
            try:
                from PySide6.QtWidgets import QLineEdit
                f.setEchoMode(QLineEdit.Password)
            except Exception:
                pass
            f.editingFinished.connect(
                lambda w=f, s=sect, k=key, sk=secret_key:
                _key_commit(w, s, k, sk))
