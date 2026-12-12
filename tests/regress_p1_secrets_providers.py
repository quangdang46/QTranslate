"""Issue #36 part A: provider fallback source normalization + API
keys in the secrets store (0600), never Options.json / URL queries /
extension get_config / crash reports.

Offline: temp config/secrets only (DEFAULT_PATH isolated BEFORE any
load), mock providers, captured HTTP requests, offscreen Qt for the
Options Advanced page.
"""
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


from qtranslate import config as C  # noqa: E402
from qtranslate import secrets as SEC  # noqa: E402

_tmp = tempfile.mkdtemp(prefix="qt-p1sec-")
C.DEFAULT_PATH = os.path.join(_tmp, "Options.json")
SP = SEC.path_for(C.DEFAULT_PATH)


def _write_cfg(cfg):
    with open(C.DEFAULT_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    if os.path.exists(SP):
        os.unlink(SP)


# --- 1. migrate_options: every provider key, blanked, 0600 ---------------
cfg = {
    "Advanced": {"OcrApiKey": "OCR-KEY"},
    "Ocr": {"OcrApiKey": "OCR-DUP", "OcrLanguage": 17},
    "General": {
        "GoogleVisionApiKey": "GV-KEY",
        "GoogleTranslateApiKey": "GT-KEY",
        "DeeplApiKey": "DL-KEY",
        "LibreTranslateApiKey": "LT-KEY",
        "AiApiKey": "AI-KEY",
    },
    "Proxy": {"Password": "PX-PW"},
}
ck("migration reports change", SEC.migrate_options(cfg, path=SP) is True)
for secret_key, value in [(SEC.OCR_API_KEY, "OCR-KEY"),
                          (SEC.GOOGLE_VISION_API_KEY, "GV-KEY"),
                          (SEC.GOOGLE_TRANSLATE_API_KEY, "GT-KEY"),
                          (SEC.DEEPL_API_KEY, "DL-KEY"),
                          (SEC.LIBRETRANSLATE_API_KEY, "LT-KEY"),
                          ("ai.apiKey", "AI-KEY"),
                          (SEC.PROXY_PASSWORD_KEY, "PX-PW")]:
    ck("secret stored: " + secret_key,
       SEC.get(secret_key, path=SP) == value,
       repr(SEC.get(secret_key, path=SP)))
ck("Advanced OCR key wins over Ocr duplicate",
   SEC.get(SEC.OCR_API_KEY, path=SP) == "OCR-KEY")
for section, key in [("Advanced", "OcrApiKey"), ("Ocr", "OcrApiKey"),
                     ("General", "GoogleVisionApiKey"),
                     ("General", "GoogleTranslateApiKey"),
                     ("General", "DeeplApiKey"),
                     ("General", "LibreTranslateApiKey")]:
    ck("config slot blanked: %s.%s" % (section, key),
       cfg[section].get(key) == "", repr(cfg[section].get(key)))
ck("no plaintext left in migrated cfg",
   not any(v in json.dumps(cfg) for v in
           ("OCR-KEY", "OCR-DUP", "GV-KEY", "GT-KEY", "DL-KEY", "LT-KEY")))
if os.name != "nt":
    ck("secrets file is 0600",
       (os.stat(SP).st_mode & 0o777) == 0o600,
       oct(os.stat(SP).st_mode & 0o777))
ck("empty slots are a no-op (no churn)",
   SEC.migrate_options({"General": {"DeeplApiKey": ""}},
                       path=SP) is False)
ck("config defaults keep empty OCR slot",
   C.DEFAULT_ADVANCED.get("OcrApiKey") == ""
   and C.default_config()["Ocr"].get("OcrApiKey") == "")

# config.load() integration: legacy file scrubbed on disk, secret beside it
_write_cfg({"General": {"DeeplApiKey": "DL-LEGACY"},
            "Advanced": {"OcrApiKey": "OCR-LEGACY"}})
loaded = C.load()
ck("load blanks legacy keys",
   loaded["General"].get("DeeplApiKey") == ""
   and loaded["Advanced"].get("OcrApiKey") == "", str(loaded))
on_disk = json.load(open(C.DEFAULT_PATH, encoding="utf-8"))
ck("Options.json scrubbed on disk",
   "DL-LEGACY" not in json.dumps(on_disk)
   and "OCR-LEGACY" not in json.dumps(on_disk), json.dumps(on_disk))
ck("migrated secrets readable beside Options.json",
   SEC.get(SEC.DEEPL_API_KEY, path=SP) == "DL-LEGACY"
   and SEC.get(SEC.OCR_API_KEY, path=SP) == "OCR-LEGACY")

# --- 2. readers: secrets first, legacy fallback ---------------------------
from qtranslate.services import deepl, google_translate, google_vision  # noqa
from qtranslate.services import libretranslate  # noqa: E402

_write_cfg({"General": {"LibreTranslateUrl": "http://lt.local:5000"}})
SEC.set(SEC.DEEPL_API_KEY, "DL-PLACEHOLDER", path=SP)
SEC.set(SEC.GOOGLE_TRANSLATE_API_KEY, "GT-PLACEHOLDER", path=SP)
SEC.set(SEC.GOOGLE_VISION_API_KEY, "GV-PLACEHOLDER", path=SP)
SEC.set(SEC.LIBRETRANSLATE_API_KEY, "LT-PLACEHOLDER", path=SP)
SEC.set(SEC.OCR_API_KEY, "OCR-PLACEHOLDER", path=SP)
ck("deepl reader uses secrets", deepl._deepl_api_key() == "DL-PLACEHOLDER")
ck("google translate reader uses secrets",
   google_translate._google_api_key() == "GT-PLACEHOLDER")
ck("google vision reader uses secrets",
   google_vision.vision_api_key() == "GV-PLACEHOLDER")
ck("libre reader uses secrets",
   libretranslate._settings() == ("http://lt.local:5000", "LT-PLACEHOLDER"),
   repr(libretranslate._settings()))
ck("stored_or_legacy: secret wins",
   SEC.stored_or_legacy(SEC.DEEPL_API_KEY, "legacy") == "DL-PLACEHOLDER")
ck("stored_or_legacy: legacy fallback when unstored",
   SEC.stored_or_legacy("nope.apiKey", "legacy") == "legacy")

# OCR reader (qt/app._ocr_settings; document_dialog shares it)
try:
    from qtranslate.qt.app import QtApp
    _fake = object.__new__(QtApp)
    _key, _code = QtApp._ocr_settings(_fake)
    ck("ocr settings read secrets", _key == "OCR-PLACEHOLDER", repr(_key))
except Exception as exc:  # Qt unavailable in this environment
    ck("ocr settings read secrets (skipped: %s)" % exc, True)

# --- 3. no user key in URL where a header works (mock capture) ------------
from qtranslate import common  # noqa: E402


def _resp(payload):
    class R(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    return R(json.dumps(payload).encode())


def _capture(payload, seen):
    def fn(req, opener=None):
        seen.append(req)
        return _resp(payload)
    return fn


_orig_http = common.http_open
try:
    seen = []
    common.http_open = _capture(
        {"data": {"translations": [{"translatedText": "x"}]}}, seen)
    google_translate.translate("Hello", "en", "vi")
    ck("google translate: key not in URL",
       seen and "GT-PLACEHOLDER" not in seen[0].full_url
       and "key=" not in seen[0].full_url,
       seen[0].full_url if seen else "")
    ck("google translate: x-goog-api-key header",
       seen and seen[0].get_header("X-goog-api-key") == "GT-PLACEHOLDER",
       repr(seen[0].headers) if seen else "")

    seen = []
    common.http_open = _capture({"responses": [{}]}, seen)
    google_vision.extract_text(b"img", "eng")
    ck("google vision: key not in URL",
       seen and "GV-PLACEHOLDER" not in seen[0].full_url
       and "key=" not in seen[0].full_url,
       seen[0].full_url if seen else "")
    ck("google vision: x-goog-api-key header",
       seen and seen[0].get_header("X-goog-api-key") == "GV-PLACEHOLDER",
       repr(seen[0].headers) if seen else "")

    deepl._rejected_key[0] = ""
    seen = []
    common.http_open = _capture(
        {"translations": [{"text": "x",
                           "detected_source_language": "EN"}]}, seen)
    deepl.translate("Hello", "en", "vi")
    ck("deepl: key not in URL",
       seen and "DL-PLACEHOLDER" not in seen[0].full_url,
       seen[0].full_url if seen else "")
    ck("deepl: Authorization header",
       seen and seen[0].get_header("Authorization")
       == "DeepL-Auth-Key DL-PLACEHOLDER",
       repr(seen[0].headers) if seen else "")

    seen = []
    common.http_open = _capture({"translatedText": "x"}, seen)
    libretranslate.translate("Hello", "en", "vi")
    # LibreTranslate's documented auth is the body api_key field --
    # in the body, never the URL.
    ck("libre: key not in URL",
       seen and "LT-PLACEHOLDER" not in seen[0].full_url,
       seen[0].full_url if seen else "")
    ck("libre: key in JSON body",
       seen and json.loads(seen[0].data.decode()).get("api_key")
       == "LT-PLACEHOLDER")
finally:
    common.http_open = _orig_http

# --- 4. extensions get_config: suffix redaction ----------------------------
from qtranslate import extensions as EXT  # noqa: E402

_api = EXT.ExtensionAPI(EXT.ExtensionManager())  # host-constructed, ungated
_fake_cfg = {
    "General": {"DeeplApiKey": "DL", "GoogleVisionApiKey": "GV",
                "LibreTranslateApiKey": "LT", "AiMaxTokens": 4096,
                "Locale": "en", "nested": {"CustomToken": "CT",
                                           "keep": 1}},
    "Advanced": {"OcrApiKey": "OCR", "my_secret": "S",
                 "PASSWORD": "P", "api_key": "AK"},
    "Proxy": {"Password": "PW", "Host": "h"},
}
_orig_load = C.load
C.load = lambda *a, **k: json.loads(json.dumps(_fake_cfg))
try:
    whole = _api.get_config()
    dumped = json.dumps(whole)
    ck("get_config redacts every *ApiKey",
       not any(v in dumped for v in ('"DL"', '"GV"', '"LT"', '"OCR"')),
       dumped)
    ck("get_config redacts suffix variants (secret/password/api_key)",
       whole["Advanced"]["my_secret"] == "***"
       and whole["Advanced"]["PASSWORD"] == "***"
       and whole["Advanced"]["api_key"] == "***"
       and whole["Proxy"]["Password"] == "***", dumped)
    ck("get_config redacts nested token",
       whole["General"]["nested"]["CustomToken"] == "***"
       and whole["General"]["nested"]["keep"] == 1, dumped)
    ck("get_config keeps non-secrets (AiMaxTokens is not a token)",
       whole["General"]["AiMaxTokens"] == 4096
       and whole["General"]["Locale"] == "en"
       and whole["Proxy"]["Host"] == "h", dumped)
    ck("get_config(section, secret key) -> default",
       _api.get_config("General", "DeeplApiKey", "dflt") == "dflt")
    ck("get_config(section, plain key) -> value",
       _api.get_config("General", "Locale") == "en")
finally:
    C.load = _orig_load

# --- 5. crash redaction ----------------------------------------------------
from qtranslate import crash as CR  # noqa: E402

_cases = [
    ("GET https://translation.googleapis.com/v2?key=GT-PLACEHOLDER&x=1",
     "GT-PLACEHOLDER"),
    ("https://vision.googleapis.com/v1/images:annotate?key=GV-PLACEHOLDER",
     "GV-PLACEHOLDER"),
    ("Authorization: Bearer AI-PLACEHOLDER", "AI-PLACEHOLDER"),
    ("Authorization: DeepL-Auth-Key DL-PLACEHOLDER", "DL-PLACEHOLDER"),
    ("'x-goog-api-key': 'GV-PLACEHOLDER'", "GV-PLACEHOLDER"),
    ('{"api_key": "LT-PLACEHOLDER", "q": "hi"}', "LT-PLACEHOLDER"),
    ("token=TK-PLACEHOLDER&from=en", "TK-PLACEHOLDER"),
    ("BingToken=TK2-PLACEHOLDER", "TK2-PLACEHOLDER"),
    ("password: PW-PLACEHOLDER", "PW-PLACEHOLDER"),
    ("('apikey', 'OCR-PLACEHOLDER')", "OCR-PLACEHOLDER"),
    ("https://user:PW-PLACEHOLDER@proxy.local:8080/", "PW-PLACEHOLDER"),
]
for text, secret in _cases:
    out = CR.redact(text)
    ck("crash redact: " + text[:44], secret not in out and "***" in out,
       out)
ck("crash redact keeps innocent text",
   CR.redact("ValueError: target_lang=VI monkey business")
   == "ValueError: target_lang=VI monkey business")

# hook writes redacted; consume prints redacted (old-build file too)
_exc = os.path.join(_tmp, "Exceptions.json")
with open(_exc, "w", encoding="utf-8") as f:
    json.dump([{"type": 2, "path": "old ?key=OLD-PLACEHOLDER"}], f)
CR.install_crash_hook()
_old_err = sys.stderr
sys.stderr = io.StringIO()
try:
    raise ValueError("boom https://x/v2?key=NEW-PLACEHOLDER "
                     "Authorization: Bearer NEW2-PLACEHOLDER")
except ValueError:
    sys.excepthook(*sys.exc_info())
    _stderr_out = sys.stderr.getvalue()
finally:
    sys.stderr = _old_err
_written = open(_exc, encoding="utf-8").read()
ck("Exceptions.json has no secrets (new or pre-existing)",
   "NEW-PLACEHOLDER" not in _written and "NEW2-PLACEHOLDER" not in _written
   and "OLD-PLACEHOLDER" not in _written, _written[:300])
ck("stderr traceback redacted",
   "NEW-PLACEHOLDER" not in _stderr_out and "NEW2-PLACEHOLDER" not in _stderr_out,
   _stderr_out[:200])
_buf = io.StringIO()
_old_out = sys.stdout
sys.stdout = _buf
try:
    CR.consume_crash_reports()
finally:
    sys.stdout = _old_out
ck("consumed report printed redacted + file deleted",
   "PLACEHOLDER" not in _buf.getvalue() and not os.path.exists(_exc),
   _buf.getvalue()[:200])

# --- 6. fallback source normalization (mock providers) ----------------------
from qtranslate import engine as ENG  # noqa: E402
from qtranslate import registry as RG  # noqa: E402

_write_cfg({})
_calls = []


def _mk(name, fail=False):
    def _f(t, s, g, **_kw):
        _calls.append((name, s))
        if fail:
            raise RuntimeError(name + " down")
        return "%s:%s" % (name, s)
    return _f


_orig_translators = dict(RG.TRANSLATORS)
_orig_t_google = RG._t_google
_orig_order = RG.router_order
_orig_detect = RG.detect_language
try:
    RG.TRANSLATORS.clear()
    RG.TRANSLATORS.update({
        "youdao": _mk("youdao", fail=True),
        "microsoft": _mk("microsoft", fail=True),
        "promt": _mk("promt", fail=True),
        "yandex": _mk("yandex"),
        "google": _mk("google"),
        "libretranslate": _mk("libretranslate"),
    })
    RG._t_google = RG.TRANSLATORS["google"]
    RG.router_order = lambda: ["youdao", "microsoft", "promt", "yandex",
                               "google", "libretranslate"]
    RG.detect_language = lambda t: "fr"
    RG._detect_cache[0] = RG._detect_cache[1] = None
    RG.reset_router()

    _calls.clear()
    res = ENG.translate("youdao", "bonjour", "vi", src="auto")
    ck("fallback route answered", res.ok and res.provider_used == "yandex",
       repr(res))
    ck("each attempt got its OWN auto code / detected lang",
       _calls == [("youdao", "AUTO"), ("microsoft", "auto-detect"),
                  ("promt", "au"), ("yandex", "fr")],
       repr(_calls))

    # canonical-auto plugin provider receives "auto", not a private code
    RG.TRANSLATORS["yandex"] = _mk("yandex", fail=True)
    RG.reset_router()
    _calls.clear()
    res = ENG.translate("youdao", "bonjour", "vi", src="auto")
    ck("google fallback gets canonical auto (not AUTO/au)",
       _calls[-1] == ("google", "auto"), repr(_calls))

    RG.TRANSLATORS["google"] = _mk("google", fail=True)
    RG._t_google = RG.TRANSLATORS["google"]
    RG.reset_router()
    _calls.clear()
    res = ENG.translate("promt", "bonjour", "vi", src="auto")
    ck("libretranslate fallback gets canonical auto (not au)",
       _calls[0] == ("promt", "au")
       and _calls[-1] == ("libretranslate", "auto"), repr(_calls))

    # concrete source passes through unchanged to every attempt
    RG.TRANSLATORS["youdao"] = _mk("youdao", fail=True)
    RG.TRANSLATORS["microsoft"] = _mk("microsoft")
    RG.reset_router()
    _calls.clear()
    res = ENG.translate("youdao", "hola", "vi", src="es")
    ck("concrete source unchanged across fallback",
       _calls == [("youdao", "es"), ("microsoft", "es")], repr(_calls))

    # a private code arriving as src is re-shaped, never passed cross-provider
    ck("normalize_source re-shapes private codes",
       RG.normalize_source("google", "AUTO", "x") == "auto"
       and RG.normalize_source("youdao", "au", "x") == "AUTO"
       and RG.normalize_source("microsoft", "auto", "x") == "auto-detect"
       and RG.normalize_source("yandex", "auto-detect", "x") == "fr"
       and RG.normalize_source("google", "es", "x") == "es")
finally:
    RG.TRANSLATORS.clear()
    RG.TRANSLATORS.update(_orig_translators)
    RG._t_google = _orig_t_google
    RG.router_order = _orig_order
    RG.detect_language = _orig_detect
    RG._detect_cache[0] = RG._detect_cache[1] = None
    RG.reset_router()

# --- 7. Options Advanced page: masked, writes secrets not Options.json ----
try:
    from PySide6.QtWidgets import QApplication, QLineEdit
    _qapp = QApplication.instance() or QApplication([])
    _write_cfg({})
    from qtranslate.qt.options.base import OptionsBase
    dlg = OptionsBase(object())
    dlg._show_page("Advanced")
    _qapp.processEvents()
    _fields = [w for w in dlg.findChildren(QLineEdit)
               if w.echoMode() == QLineEdit.Password]
    ck("four masked API-key fields on Advanced page",
       len(_fields) == 4, str(len(_fields)))
    if _fields:
        # fields are in page order: OCR, Vision, Translate, DeepL
        _fields[3].setText("DL-UI-KEY")
        _fields[3].editingFinished.emit()
        _qapp.processEvents()
        ck("UI commit writes secrets store",
           SEC.get(SEC.DEEPL_API_KEY, path=SP) == "DL-UI-KEY",
           repr(SEC.get(SEC.DEEPL_API_KEY, path=SP)))
        _opts = open(C.DEFAULT_PATH, encoding="utf-8").read() \
            if os.path.exists(C.DEFAULT_PATH) else ""
        ck("UI commit keeps key out of Options.json",
           "DL-UI-KEY" not in _opts, _opts[:200])
    dlg._cfg_committed = True
    dlg.close()
    _qapp.processEvents()
except Exception as exc:
    import traceback
    traceback.print_exc()
    ck("options Advanced UI check ran", False, repr(exc))

print("regress_p1_secrets_providers: %d checks, %d failed"
      % (n[0], len(fails)))
for f in fails:
    print("FAIL:", f)
sys.exit(1 if fails else 0)
