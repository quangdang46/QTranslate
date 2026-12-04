"""Wikimedia REST reference dictionary -- the ``wikimedia-reference``
plugin's ``WikipediaService`` port.

Reference: .tmp/QTranslate/plugins/wikimedia-reference
(WikimediaClient.search + WikipediaService.lookup). One REST call
finds the page (``{edition}.wikipedia.org/w/rest.php/v1/search/page``
with ``q`` + ``limit=1``); the search hit's ``description`` and HTML-
stripped ``excerpt`` become the entry's definitions, exactly like
upstream's ``DictionaryEntry(page.title, "encyclopedia", ...)``.

Wiktionary is already covered by ``examples/extensions/wiktionary``
(same plugin, same REST shape) and Commons image search by
``services/commons_images.py`` -- this module ports the remaining
Wikipedia half. Requests are paced at the plugin's 300 ms minimum
interval, shared across calls like ``WikimediaClient.requestMutex``.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request

from qtranslate import common
from qtranslate.common import code_from_language

_UA = {"User-Agent":
       "QTranslate/1.0 (https://github.com/ahatem/QTranslate)",
       "Accept": "application/json"}
MIN_INTERVAL = 0.3            # WikimediaClient minimumIntervalMillis
_last_request = [0.0]

# WikimediaLanguages.editionCodes -- languages with a
# {lang}.wikipedia.org site. Chinese variants both map to "zh".
EDITIONS = {
    "af", "ar", "az", "be", "bg", "bn", "ca", "cs", "cy", "da", "de",
    "el", "en", "eo", "es", "et", "eu", "fa", "fi", "fr", "ga", "gl",
    "he", "hi", "hr", "hu", "hy", "id", "is", "it", "ja", "ka", "kk",
    "km", "ko", "la", "lo", "lt", "lv", "mk", "ml", "mn", "mr", "ms",
    "mt", "my", "ne", "nl", "no", "pl", "pt", "ro", "ru", "si", "sk",
    "sl", "sq", "sr", "sv", "sw", "ta", "te", "th", "tr", "uk", "ur",
    "uz", "vi", "yi", "zh",
}
_ZH_VARIANTS = {"zh-hans", "zh-hant", "zh-cn", "zh-tw", "zh-hk", "zh-sg"}

_TAG_RE = re.compile(r"<[^>]+>")


def _edition(code):
    """``WikimediaLanguages.editionCode``: the wikipedia.org subdomain
    for a language code, or None when the language has no edition
    (upstream's UnsupportedLanguageError -> a miss, not an error)."""
    c = str(code or "").strip().lower()
    if c in _ZH_VARIANTS:
        return "zh"
    base = c.split("-")[0].split("_")[0]
    return base if base in EDITIONS else None


def _app_code(value):
    if isinstance(value, int):
        from qtranslate.services.google_translate import SUPPORTED_LANGS
        return code_from_language(value, SUPPORTED_LANGS)
    return value


def _strip_markup(markup):
    """``Jsoup.parseBodyFragment(...).text().trim()`` for the REST
    excerpt/description fields, which arrive as HTML."""
    if not markup:
        return ""
    txt = _TAG_RE.sub(" ", str(markup))
    return html.unescape(txt).strip()


def _get_json(url, opener=None):
    """One GET paced at the plugin's 300 ms minimum interval.
    ``opener`` is forwarded to ``common.http_open`` so tests can stub
    the transport."""
    wait = MIN_INTERVAL - (time.monotonic() - _last_request[0])
    if _last_request[0] and wait > 0:
        time.sleep(wait)
    _last_request[0] = time.monotonic()
    req = urllib.request.Request(url, headers=_UA)
    with common.http_open(req, opener) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def wikipedia_lookup(word, lang="", opener=None):
    """fn(word, src, tgt) -> HTML fragment (DICT_EXT contract) or "".

    ``lang`` is the word's language (the dictionary language); ``tgt``
    is unused -- Wikipedia editions are per-language, not per-pair,
    like upstream's monolingual ``Dictionary.lookup``. ``opener`` is
    forwarded to ``common.http_open`` for tests.
    """
    word = (word or "").strip()
    edition = _edition(_app_code(lang))
    if not word or edition is None:
        return ""
    try:
        q = urllib.parse.urlencode({"q": word, "limit": 1})
        data = _get_json(
            "https://%s.wikipedia.org/w/rest.php/v1/search/page?%s"
            % (edition, q), opener=opener)
        pages = data.get("pages") or []
        page = pages[0] if pages else None
        if not page:
            return ""
        # upstream: description first, then the stripped excerpt,
        # distinctBy(text), both optional.
        defs = []
        seen = set()
        for d in (_strip_markup(page.get("description")),
                  _strip_markup(page.get("excerpt"))):
            if d and d not in seen:
                seen.add(d)
                defs.append(d)
        if not defs:
            return ""
        title = str(page.get("title") or word)
    except Exception:
        return ""

    def _esc(s):
        return html.escape(str(s), quote=False)

    parts = ['<div class="wikipedia-entry"><b>%s</b>'
             ' <i>(encyclopedia)</i><ul>' % _esc(title)]
    for d in defs:
        parts.append("<li>%s</li>" % _esc(d))
    parts.append("</ul></div>")
    return "".join(parts)
