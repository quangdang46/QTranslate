"""LibreTranslate provider -- the .tmp Kotlin plugin's port.

Reference: .tmp/QTranslate/plugins/libretranslate-services
(LibreTranslateService.kt). Self-hosted (or public-instance) engine:
POST ``{instance}/translate`` with ``{q, source, target, api_key}``.
The Kotlin plugin defaults the instance to ``http://localhost:5000``
and reads its URL/key from plugin settings; the port reads the same
URL from ``General.LibreTranslateUrl`` in Options.json and the key
from secrets.json ``libretranslate.apiKey`` (legacy
``General.LibreTranslateApiKey`` is migrated there by config.load
and read only as a fallback; no dedicated UI yet -- set the legacy
key by hand once and it migrates). The key rides in the JSON body
(``api_key``), not the URL: LibreTranslate's documented auth is the
body field, and a body does not leak into URL logs.

LibreTranslate accepts ``source="auto"`` natively, so -- unlike
MyMemory -- an undetected source is passed through verbatim.
"""
from __future__ import annotations

import json
import urllib.request

from qtranslate import common
from qtranslate.common import code_from_language

DEFAULT_INSTANCE_URL = "http://localhost:5000"
MAX_BATCH = 50                # Kotlin maxBatchSize
MAX_BATCH_CHARS = 50_000      # Kotlin maxBatchCharacters

# App code -> LibreTranslate code where they differ.
_CODE_MAP = {
    "zh-CN": "zh",
    "zh-TW": "zt",
    "iw": "he",
}


def _settings():
    try:
        from qtranslate import config
        general = (config.load() or {}).get("General", {}) or {}
    except Exception:
        general = {}
    url = (general.get("LibreTranslateUrl") or "").strip().rstrip("/") \
        or DEFAULT_INSTANCE_URL
    try:
        from qtranslate import secrets as _S
        key = _S.stored_or_legacy(
            _S.LIBRETRANSLATE_API_KEY,
            (general.get("LibreTranslateApiKey") or "").strip()).strip()
    except Exception:
        key = (general.get("LibreTranslateApiKey") or "").strip()
    return url, key


def _lt_code(value):
    if isinstance(value, int):
        from qtranslate.services.google_translate import SUPPORTED_LANGS
        value = code_from_language(value, SUPPORTED_LANGS)
    if value in ("", None, -1):
        return "auto"
    return _CODE_MAP.get(value, value)


def translate(text, sl="auto", tl="en") -> str:
    """Port of LibreTranslateService.translate (single segment)."""
    url, key = _settings()
    body = {"q": text or "",
            "source": _lt_code(sl),
            "target": _lt_code(tl)}
    if key:
        body["api_key"] = key
    req = urllib.request.Request(
        url + "/translate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST")
    with common.http_open(req) as r:
        raw = r.read().decode("utf-8", errors="replace")
    try:
        obj = json.loads(raw)
    except Exception:
        obj = {}
    out = obj.get("translatedText")
    if isinstance(out, str) and out:
        return out
    detail = obj.get("error") or obj.get("message") or \
        "LibreTranslate did not return a translation."
    raise RuntimeError("LibreTranslate: %s" % detail)


def translate_batch(texts, sl="auto", tl="en"):
    """Port of LibreTranslateService.translateBatch (BatchTranslator).

    ``q`` goes out as an ARRAY (upstream posts the same JSON with a list
    for batch); the response's ``translatedText`` must come back as a
    list of the same length or the whole batch is rejected, exactly like
    upstream's count validation. Returns a list aligned with ``texts``.
    """
    url, key = _settings()
    body = {"q": [t or "" for t in texts],
            "source": _lt_code(sl),
            "target": _lt_code(tl)}
    if key:
        body["api_key"] = key
    req = urllib.request.Request(
        url + "/translate",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "Accept": "application/json"},
        method="POST")
    with common.http_open(req) as r:
        raw = r.read().decode("utf-8", errors="replace")
    try:
        obj = json.loads(raw)
    except Exception:
        obj = {}
    out = obj.get("translatedText")
    if isinstance(out, list) and len(out) == len(texts) \
            and all(isinstance(x, str) for x in out):
        return list(out)
    if isinstance(out, str) and len(texts) == 1:
        return [out]
    detail = obj.get("error") or obj.get("message") or \
        "LibreTranslate returned an invalid batch response."
    raise RuntimeError("LibreTranslate: %s" % detail)
