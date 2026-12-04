"""Reverso translate provider -- the .tmp Kotlin plugin's port.

Reference: .tmp/QTranslate/plugins/reverso-services
(ReversoTranslatorService.kt + ReversoClient.kt). POSTs JSON to
``https://cps.reverso.net/api2/TranslateText`` with the Chrome
extension's own request shape (``origin=chromeextension``, empty
``accessToken``) -- the free endpoint the Kotlin plugin reverse-
engineered. Direction is ``src-tgt`` in lowercase ISO codes.

Language set is exactly the Kotlin mapper's six (en/fr/de/es/it/ru);
AUTO is rejected like the Kotlin service's UnsupportedLanguageError --
the port resolves "auto" through registry.detect_language first and
raises when nothing concrete comes back, so the router moves on.
"""
from __future__ import annotations

import html as _html
import json
import re
import time
import urllib.request

from qtranslate import common
from qtranslate.common import code_from_language

BASE_URL = "https://cps.reverso.net/api2/"
MIN_INTERVAL = 0.6            # Kotlin paces at 600 ms

# Kotlin ReversoLanguageMapper.languages, as app codes.
SUPPORTED = {"en", "fr", "de", "es", "it", "ru"}
SUPPORTED_LANGS = tuple(sorted(SUPPORTED))

_last_request_at = [0.0]


def _app_code(value):
    if isinstance(value, int):
        from qtranslate.services.google_translate import SUPPORTED_LANGS
        return code_from_language(value, SUPPORTED_LANGS)
    return value


def _source_code(text, sl):
    code = _app_code(sl)
    if code in ("", "auto", None, -1):
        try:
            from qtranslate import registry
            code = registry.detect_language(text) or "auto"
        except Exception:
            code = "auto"
    if code in ("", "auto", None, -1):
        raise RuntimeError(
            "Reverso Translation does not support automatic language "
            "detection.")
    return code


def _lang_code(code):
    """Kotlin: language.tag.substringBefore('-').lowercase()."""
    return str(code).split("-")[0].lower()


def translate(text, sl="auto", tl="en") -> str:
    sl_code = _source_code(text, sl)
    tl_code = _app_code(tl)
    if tl_code in ("", "auto", None, -1):
        raise RuntimeError("Reverso Translation requires a target "
                           "language.")
    if sl_code not in SUPPORTED or tl_code not in SUPPORTED:
        raise RuntimeError(
            "Reverso Translation does not support %s." % tl_code)
    direction = "%s-%s" % (_lang_code(sl_code), _lang_code(tl_code))

    wait = MIN_INTERVAL - (time.monotonic() - _last_request_at[0])
    if wait > 0:
        time.sleep(wait)
    body = json.dumps({
        "source": text or "",
        "direction": direction,
        "deviceId": "0",
        "uiLang": "en",
        "origin": "chromeextension",
        "accessToken": "",
        "appId": "0",
    }).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + "TranslateText", data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "QTranslate/6.10"},
        method="POST")
    with common.http_open(req) as r:
        raw = r.read().decode("utf-8", errors="replace")
    _last_request_at[0] = time.monotonic()
    try:
        obj = json.loads(raw)
    except Exception:
        obj = {}
    if obj.get("error") or not obj.get("success"):
        msg = obj.get("message") or "The service returned no result."
        low = msg.lower()
        if "too many" in low or "rate" in low:
            raise RuntimeError(
                "Reverso's free service is rate-limited. Try again "
                "later or choose another service.")
        raise RuntimeError(
            "Reverso's free service could not complete the request: "
            "%s" % msg)
    out = obj.get("translation") or ""
    if not out.strip():
        raise RuntimeError(
            "Reverso Translation returned no text. The free endpoint "
            "may have changed.")
    # The endpoint currently echoes the source for real requests
    # (verified 2026-11): success=true, translation==source. Returning
    # that verbatim would show the user their own text as the
    # "translation" -- fail instead so the router moves on.
    if (out.strip() == (text or "").strip()
            and len(out.strip()) > 3
            and _lang_code(sl_code) != _lang_code(tl_code)):
        raise RuntimeError(
            "Reverso's free endpoint echoed the source text; it may "
            "have changed.")
    return out


# ------------------------------------------------------------------
# Dictionary lookup -- ReversoDictionaryService port.
#
# POSTs ReversoWordRequest JSON to ``api2/TranslateWord`` (the same
# cps.reverso.net host and 600 ms pacer as TranslateText -- one
# RequestPacer upstream). ``direction`` is ``src-tgt`` in lowercase
# ISO codes; target defaults like upstream's
# ``defaultTargetLanguage`` (EN->FR, everything else ->EN) when the
# caller has no pair target, and an explicitly unsupported target is a
# miss (upstream's UnsupportedLanguageError), never a guess.
# ------------------------------------------------------------------
MAX_TRANSLATIONS = 10        # Kotlin MAX_TRANSLATIONS
MAX_CONTEXTS = 3             # Kotlin MAX_CONTEXTS_PER_TRANSLATION

# readablePartOfSpeech: abbreviation -> display name; unknown values
# pass through unchanged (upstream returns ``value``, not lowered).
_POS_NAMES = {"n": "noun", "nm": "noun", "nf": "noun",
              "v": "verb", "vi": "verb", "vt": "verb", "vr": "verb",
              "adj": "adjective", "adv": "adverb", "prep": "preposition",
              "pron": "pronoun"}
_TAG_RE = re.compile(r"<[^>]+>")


def _clean(markup):
    """``Jsoup.parseBodyFragment(markup).text().trim()`` plus the
    whitespace fold Kotlin's ``clean`` gets from Jsoup's text()."""
    txt = _TAG_RE.sub(" ", markup or "")
    return re.sub(r"\s+", " ", _html.unescape(txt)).strip()


def _dict_target(src, tgt):
    """Resolve the pair target like upstream's lookup/lookupBilingual.

    Returns the target app code, or ``None`` when the lookup must miss
    (unsupported target language -> upstream UnsupportedLanguageError).
    """
    t = _app_code(tgt)
    if t in ("", "auto", None, -1) or t == src:
        # defaultTargetLanguage: ENGLISH->FRENCH else ENGLISH.
        return "fr" if src == "en" else "en"
    return t if t in SUPPORTED else None


def _pos_label(pos, is_slang, is_rude, term):
    """Kotlin partOfSpeech: readable pos + slang/informal tags + the
    translated term, ``" - "``-joined, blanks filtered."""
    low = (pos or "").lower()
    parts = [_POS_NAMES.get(low, pos or "")]
    if is_slang:
        parts.append("slang")
    if is_rude:
        parts.append("informal")
    parts.append(term)
    return " - ".join(p for p in parts if p)


def lookup(word, sl="en", tgt="", opener=None):
    """fn(word, src, tgt) -> HTML fragment (DICT_EXT contract) or "".

    ``sl`` is the dictionary language (the word's language); ``tgt``
    the caller's pair target when it has one. ``opener`` is forwarded
    to ``common.http_open`` so tests can stub the transport, the same
    contract google_dict carries. Any failure -- network, provider
    error, unsupported language, empty result -- returns "" so the
    dictionary strip moves on, matching how the Kotlin service
    surfaces errors as no-entries.
    """
    word = (word or "").strip()
    if not word:
        return ""
    src = _app_code(sl)
    if src not in SUPPORTED:
        return ""
    target = _dict_target(src, tgt)
    if target is None:
        return ""
    direction = "%s-%s" % (_lang_code(src), _lang_code(target))

    wait = MIN_INTERVAL - (time.monotonic() - _last_request_at[0])
    if wait > 0:
        time.sleep(wait)
    body = json.dumps({
        "source": word,
        "word": word,
        "wordPos": "0",
        "direction": direction,
        "pageUrl": "0",
        "pageTitle": "0",
        "reversoPage": "null",
        "deviceId": "0",
        "uiLang": "en",
        "origin": "chromeextension",
        "accessToken": "",
        "appId": "0",
    }).encode("utf-8")
    req = urllib.request.Request(
        BASE_URL + "TranslateWord", data=body,
        headers={"Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": "QTranslate/6.10"},
        method="POST")
    try:
        with common.http_open(req, opener) as r:
            obj = json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:
        _last_request_at[0] = time.monotonic()
        return ""
    _last_request_at[0] = time.monotonic()
    if not isinstance(obj, dict) or obj.get("error") \
            or not obj.get("success"):
        return ""

    entries = []
    for source in (obj.get("sources") or []):
        if not isinstance(source, dict):
            continue
        display = (source.get("displaySource")
                   or source.get("source") or word)
        for tr in (source.get("translations") or [])[:MAX_TRANSLATIONS]:
            if not isinstance(tr, dict):
                continue
            term = _clean(tr.get("translation"))
            if not term:
                continue
            # contexts: isGood && both sides non-blank, distinct on
            # (text, example), capped -- toEntry() verbatim.
            seen = set()
            defs = []
            for ctx in (tr.get("contexts") or []):
                if not isinstance(ctx, dict):
                    continue
                if ctx.get("isGood") is False:
                    continue
                c_src = _clean(ctx.get("source"))
                c_tgt = _clean(ctx.get("target"))
                if not c_src or not c_tgt:
                    continue
                key = (c_tgt, c_src)
                if key in seen:
                    continue
                seen.add(key)
                defs.append((c_tgt, c_src))
                if len(defs) >= MAX_CONTEXTS:
                    break
            if not defs:
                defs = [(term, "")]
            entries.append((display,
                            _pos_label(tr.get("pos"), tr.get("isSlang"),
                                       tr.get("isRude"), term),
                            defs))
    if not entries:
        return ""

    def _esc(s):
        return _html.escape(str(s), quote=False)

    parts = []
    for display, pos, defs in entries:
        head = "<b>%s</b>" % _esc(display)
        if pos:
            head += " <i>(%s)</i>" % _esc(pos)
        lines = ["<div>%s</div>" % head, "<ul>"]
        for text, example in defs:
            item = "<li>%s" % _esc(text)
            if example:
                item += " &mdash; <i>%s</i>" % _esc(example)
            lines.append(item + "</li>")
        lines.append("</ul>")
        parts.append("<div>%s</div>" % "".join(lines))
    return "".join(parts)
