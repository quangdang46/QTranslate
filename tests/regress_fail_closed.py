"""Wave A pin: providers and OCR fail CLOSED, never as empty/silent success.

Parity audit §3.2a/§5 P0-6 + §2.2/§5 P0-7 (macOS trust probe).

Offline, no window, no network: transports are stubbed; only the
failure-vs-empty contract is asserted. The engine-level pin lives in
tests/regress_engine.py §6/§6b; this file pins the provider/OCR side:
a provider that cannot answer raises (reverso pattern) instead of
returning "" or its own error string as translation text, and
ocr_text raises when every stage failed while still returning "" for
an image a stage ran on and found no text in.
"""
import io
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


def raises(name, fn, detail=""):
    try:
        out = fn()
    except RuntimeError:
        ck(name, True)
        return
    except Exception as exc:  # noqa: BLE001
        ck(name, False, "wrong exception %r" % (exc,))
        return
    ck(name, False, "returned %r instead of raising %s" % (out, detail))


from qtranslate import config as _CFG  # noqa: E402

_CFG.DEFAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="qt-cfg-"),
                                 "Options.json")

from qtranslate import common  # noqa: E402
from qtranslate.services import yandex as _Y  # noqa: E402
from qtranslate.services import baidu as _B  # noqa: E402
from qtranslate.services import promt as _P  # noqa: E402
from qtranslate.services import youdao as _YO  # noqa: E402
from qtranslate.services import ocr as _OCR  # noqa: E402


class _Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# --- yandex ------------------------------------------------------------
_orig_open = common.http_open


def _boom_open(req, opener=None):
    raise ConnectionError("simulated network failure")


common.http_open = _boom_open
try:
    raises("yandex.translate raises when every fetch fails",
           lambda: _Y.translate("hello", "en", "vi"))
    raises("yandex.dictionary_lookup raises on fetch failure",
           lambda: _Y.dictionary_lookup("hello", "en", "vi"))
    # Empty input still yields "" (nothing to translate, not a
    # failure) -- and stays offline: the fetch stub is still in place.
    ck("yandex.translate of empty text still yields empty (no failure)",
       _Y.translate("", "en", "vi") == "")
finally:
    common.http_open = _orig_open

# --- baidu -------------------------------------------------------------
raises("baidu._translate_response raises on no data",
       lambda: _B._translate_response({}))
raises("baidu._translate_response raises on empty trans_result",
       lambda: _B._translate_response({"trans_result": {"data": []}}))
try:
    _B._translate_response({"errno": 1022, "trans_result": {"data": []}})
    ck("baidu errno surfaces in the raised error", False, "no raise")
except RuntimeError as exc:
    ck("baidu errno surfaces in the raised error",
       "1022" in str(exc), str(exc))
ck("baidu._translate_response returns real translations",
   _B._translate_response(
       {"trans_result": {"data": [{"dst": "xin chao"}]}}).strip()
   == "xin chao")

from qtranslate import session as _S  # noqa: E402
_orig_baidu_session = _S.baidu_session


def _boom_session():
    raise ConnectionError("no live page")


_S.baidu_session = _boom_session
try:
    raises("baidu.translate raises without a live session (no blind POST)",
           lambda: _B.translate("hello", "en", "vi"))
finally:
    _S.baidu_session = _orig_baidu_session

# --- promt -------------------------------------------------------------
try:
    _P._translate_response(
        {"error": "service temporarily unavailable"})
    ck("promt error response raises, never returns as text",
       False, "no raise")
except RuntimeError as exc:
    ck("promt error response raises, never returns as text",
       "temporarily unavailable" in str(exc), str(exc))
raises("promt empty response raises",
       lambda: _P._translate_response({}))
ck("promt real response still parses",
   _P._translate_response(
       {"text": "hola", "from": "en", "to": "es"})[0] == "hola")

# --- youdao ------------------------------------------------------------
raises("youdao legacy errorCode 50 raises",
       lambda: _YO._translate_response({"errorCode": 50}))
raises("youdao legacy empty result raises",
       lambda: _YO._translate_response({"translateResult": []}))
ck("youdao legacy real response still parses",
   _YO._translate_response(
       {"translateResult": [[{"tgt": "hi"}]], "type": "en2vi"})[0].strip()
   == "hi")


def _youdao_open(body):
    def _open(req, opener=None):
        return _Resp(body)
    return _open


common.http_open = _youdao_open(
    b'{"web_trans": {"web-translation": []}}')
try:
    raises("youdao.translate_web raises on empty web_trans",
           lambda: _YO.translate_web("hello", "en", "zh-CHS"))
finally:
    common.http_open = _orig_open

common.http_open = _youdao_open(
    b'{"web_trans": {"web-translation": [{"trans": [{"value": "ni hao"}]}]}}')
try:
    ck("youdao.translate_web returns real translations",
       _YO.translate_web("hello", "en", "zh-CHS") == "ni hao")
finally:
    common.http_open = _orig_open

# --- ocr ---------------------------------------------------------------
_orig_stage = _OCR._ocr_stage
_orig_ext = _OCR._extension_ocr
_OCR._extension_ocr = lambda *a, **k: None
try:
    _OCR._ocr_stage = lambda *a, **k: None
    raises("ocr_text raises when every stage failed/unavailable",
           lambda: _OCR.ocr_text(b"img"))
    _OCR._ocr_stage = lambda *a, **k: ""
    ck("ocr_text returns '' when a stage ran but found no text",
       _OCR.ocr_text(b"img") == "")
    _OCR._ocr_stage = lambda *a, **k: "found text"
    ck("ocr_text returns a stage hit",
       _OCR.ocr_text(b"img") == "found text")
finally:
    _OCR._ocr_stage = _orig_stage
    _OCR._extension_ocr = _orig_ext

# --- macOS trust probe (fail-closed; runs anywhere) --------------------
from qtranslate import macos_input as _MI  # noqa: E402
from qtranslate import macos_tap as _MT  # noqa: E402
import ctypes as _ct  # noqa: E402
_orig_cdll = _ct.CDLL
_ct.CDLL = lambda *a, **k: (_ for _ in ()).throw(
    OSError("framework unavailable"))
try:
    ck("macos_input._ax_trusted fails closed on probe failure",
       _MI._ax_trusted() is False)
finally:
    _ct.CDLL = _orig_cdll
# The grant itself cannot be probed on Linux; pin the wiring instead:
# available() must consult the AX check, not just the Quartz import.
import inspect as _insp  # noqa: E402
ck("macos_tap.available consults the Accessibility grant",
   "_ax_ok" in _insp.getsource(_MT.available),
   _insp.getsource(_MT.available))
ck("macos_tap.available is False off macOS",
   _MT.available() is False or sys.platform == "darwin")

print("regress_fail_closed: %d checks, %d failed" % (n[0], len(fails)))
for f in fails:
    print("FAIL:", f)
sys.exit(1 if fails else 0)
