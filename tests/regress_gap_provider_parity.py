#!/usr/bin/env python3
"""Provider/config parity fixes (gap wave):

* reverso.lookup -- ReversoDictionaryService port (TranslateWord,
  direction API, pos map, isGood context filtering).
* wikimedia.wikipedia_lookup -- WikipediaService port (REST
  search/page, description + stripped excerpt).
* yandex_web.translate -- Mozhi fallback fires on every non-200 HTTP
  status EXCEPT 429 (upstream maps all of them to
  ServiceUnavailableError; 429 stays RateLimitError).
* deepl -- :fx keys hit api-free.deepl.com, auth rides the
  Authorization header, 402 latches rejectedApiKey like 401/403, and
  the web chunker budgets UTF-16 units.
* update_check.is_newer -- strict SemVer (VersionInfo.isNewerThan).

All transports are stubbed; no live network.
"""
import io
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAIL = []


def ck(name, cond, detail=""):
    if cond:
        print("  ok", name)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail)


from qtranslate import common  # noqa: E402
from qtranslate.services import reverso as REV  # noqa: E402
from qtranslate.services import wikimedia as WM  # noqa: E402
from qtranslate.services import yandex_web as YW  # noqa: E402
from qtranslate.services import deepl as DL  # noqa: E402
from qtranslate import update_check as UC  # noqa: E402


def _resp(payload, status=200):
    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    body = payload if isinstance(payload, (bytes, str)) else json.dumps(payload)
    if isinstance(body, str):
        body = body.encode()
    r = R(body)
    r.status = status
    return r


def _http_error(code):
    return urllib.error.HTTPError("http://x", code, "err", {}, None)


def main():
    orig = common.http_open
    try:
        # ------------------------------------------------ Reverso dict
        print("== reverso.lookup ==")
        seen = {}

        def rev_open(req, opener=None):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode())
            return _resp({
                "success": True, "error": False,
                "sources": [{
                    "source": "bank", "displaySource": "Bank",
                    "translations": [{
                        "translation": "<b>banque</b>",
                        "pos": "nf", "isSlang": False, "isRude": False,
                        "contexts": [
                            {"source": "I sat by the <b>bank</b>.",
                             "target": "Je me suis assis près de la "
                                       "<b>banque</b>.",
                             "isGood": True},
                            {"source": "bad context", "target": "",
                             "isGood": True},
                            {"source": "dup", "target": "banque",
                             "isGood": False},
                            {"source": "Je paie à la banque.",
                             "target": "I pay at the bank.",
                             "isGood": True},
                        ],
                    }],
                }],
            })
        common.http_open = rev_open
        frag = REV.lookup("bank", "en", "fr")
        ck("TranslateWord endpoint",
           seen["url"].endswith("/api2/TranslateWord"), seen["url"])
        ck("direction en-fr", seen["body"]["direction"] == "en-fr",
           str(seen["body"]))
        ck("word request shape",
           seen["body"]["word"] == "bank"
           and seen["body"]["origin"] == "chromeextension")
        ck("renders word + pos",
           "<b>Bank</b>" in frag and "noun" in frag, frag[:160])
        ck("translation term rendered", "banque" in frag, frag[:200])
        ck("context example kept", "près de la" in frag, frag[:300])
        ck("blank-target context dropped", frag.count("<li>") == 2,
           frag[:400])
        ck("isGood=false context dropped", "dup" not in frag, frag[:300])
        # default target: en -> fr when no pair target
        frag2 = REV.lookup("bank", "en", "")
        ck("default target en->fr", seen["body"]["direction"] == "en-fr",
           str(seen["body"]))
        # fr source defaults to en
        frag3 = REV.lookup("banque", "fr", "")
        ck("default target fr->en", seen["body"]["direction"] == "fr-en",
           str(seen["body"]))
        # unsupported pair target -> miss (upstream UnsupportedLanguageError)
        frag4 = REV.lookup("bank", "en", "vi")
        ck("unsupported target -> empty", frag4 == "")
        # unsupported source -> miss
        ck("unsupported source -> empty",
           REV.lookup("x", "vi", "en") == "")
        # provider error -> empty
        common.http_open = lambda req, opener=None: _resp(
            {"success": False, "error": True, "message": "nope"})
        ck("provider error -> empty", REV.lookup("bank", "en", "fr") == "")
        common.http_open = lambda req, opener=None: (_ for _ in ()).throw(
            OSError("down"))
        ck("transport error -> empty", REV.lookup("bank", "en", "fr") == "")
        ck("blank word -> empty", REV.lookup("  ", "en", "fr") == "")

        # ------------------------------------------------ Wikipedia REST
        print("== wikimedia.wikipedia_lookup ==")
        seen.clear()

        def wm_open(req, opener=None):
            seen["url"] = req.full_url
            return _resp({"pages": [{
                "key": "Bank_(geography)", "title": "Bank (geography)",
                "description": "Geographical feature",
                "excerpt": "A <b>bank</b> is a landform.",
            }]})
        common.http_open = wm_open
        frag = WM.wikipedia_lookup("bank", "en")
        ck("wikipedia.org REST host",
           ".wikipedia.org/w/rest.php/v1/search/page" in seen["url"],
           seen["url"])
        ck("renders title + pos", "<b>Bank (geography)</b>" in frag
           and "encyclopedia" in frag, frag[:160])
        ck("description + excerpt defs",
           "Geographical feature" in frag and "landform" in frag,
           frag[:300])
        # zh variants -> zh edition; unknown edition -> miss
        frag_zh = WM.wikipedia_lookup("银行", "zh-CN")
        ck("zh-CN -> zh edition", "zh.wikipedia.org" in seen["url"],
           seen["url"])
        ck("no edition -> empty", WM.wikipedia_lookup("x", "tl") == "")
        common.http_open = lambda req, opener=None: _resp({"pages": []})
        ck("no page -> empty", WM.wikipedia_lookup("zzz", "en") == "")

        # ------------------------------------------------ yandex_web fallback
        print("== yandex_web mozhi fallback ==")
        calls = []

        def yandex_open(req, opener=None):
            calls.append(req.full_url)
            if "instaserp" in req.full_url:
                raise _http_error(404)
            return _resp({"translated-text": "hola", "source_language": "en"})
        YW._last_request_at[0] = 0.0
        common.http_open = yandex_open
        # 404 is a ServiceUnavailableError upstream -> Mozhi fallback
        out = YW.translate("hello", "en", "es")
        ck("4xx falls back to mozhi", out == "hola"
           and len(calls) == 2, str(calls))
        calls.clear()

        def yandex_429(req, opener=None):
            calls.append(req.full_url)
            if "instaserp" in req.full_url:
                raise _http_error(429)
            return _resp({"translated-text": "hola"})
        common.http_open = yandex_429
        try:
            YW.translate("hello", "en", "es")
            ck("429 does NOT fall back", False)
        except RuntimeError:
            ck("429 does NOT fall back", len(calls) == 1, str(calls))
        calls.clear()

        def yandex_net(req, opener=None):
            calls.append(req.full_url)
            raise OSError("dns fail")
        common.http_open = yandex_net
        try:
            YW.translate("hello", "en", "es")
            ck("network error does NOT fall back", False)
        except RuntimeError:
            ck("network error does NOT fall back", len(calls) == 1,
               str(calls))

        # ------------------------------------------------ deepl
        print("== deepl ==")
        # UTF-16 budget: a chunk of astral chars must stay <= 5000 units
        s = "\U0001F600" * 2600          # 5200 UTF-16 units, 2600 chars
        chunks = DL._split_for_web(s)
        ck("astral chunker respects UTF-16 budget",
           all(DL._utf16_units(c) <= 5000 for c in chunks)
           and "".join(chunks) == s,
           [DL._utf16_units(c) for c in chunks])
        # whitespace boundary still preferred in second half
        s2 = ("word " * 1100) + "tail"
        cs = DL._split_for_web(s2)
        ck("chunker joins losslessly",
           "".join(cs) == s2
           and all(DL._utf16_units(c) <= 5000 for c in cs))
        # :fx key -> api-free host; auth header not query
        seen.clear()

        def deepl_open(req, opener=None):
            seen["url"] = req.full_url
            seen["auth"] = req.headers.get("Authorization")
            return _resp({"translations": [{"text": "hola"}]})
        common.http_open = deepl_open
        out = DL.official_translate("hi", "en", "es", "KEY:fx")
        ck(":fx key -> api-free host",
           seen["url"].startswith("https://api-free.deepl.com/v2/translate"),
           seen["url"])
        ck("auth header carries key",
           seen["auth"] == "DeepL-Auth-Key KEY:fx", str(seen["auth"]))
        ck("key not in URL", "key=" not in seen["url"].split("?")[-1]
           or "KEY" not in seen["url"], seen["url"])
        out = DL.official_translate("hi", "en", "es", "PROKEY")
        ck("pro key -> api.deepl.com",
           seen["url"].startswith("https://api.deepl.com/v2/translate"),
           seen["url"])
        # 402 latches rejectedApiKey like 401/403, then falls to web
        DL._rejected_key[0] = None
        DL._key_rejected_notified[0] = False
        DL._last_web_at[0] = 0.0   # skip the 2s web pacing
        DL._deepl_api_key = lambda: "BADKEY"
        common.http_open = lambda req, opener=None: (_ for _ in ()).throw(
            _http_error(402))
        try:
            DL.translate("hi", "en", "es")
        except Exception:
            pass
        ck("402 latches rejectedApiKey",
           DL._rejected_key[0] == "BADKEY", str(DL._rejected_key[0]))
        # a rejected key is never retried against the official API
        hits = []

        def deepl_count(req, opener=None):
            hits.append(req.full_url)
            raise _http_error(500)
        common.http_open = deepl_count
        try:
            DL.translate("hi", "en", "es")
        except Exception:
            pass
        ck("rejected key not retried",
           not any("api.deepl.com/v2" in h for h in hits), str(hits))
        DL._deepl_api_key = _orig_deepl_key

        # ------------------------------------------------ update_check
        print("== update_check.is_newer ==")
        for tag, cur, want in [
                ("v6.10.1", "6.10.0", True), ("v6.10.0", "6.10.0", False),
                ("v7.0.0-rc1", "6.10.0", True), ("v7.0.0-rc1", "7.0.0", False),
                ("release-2025", "6.10.0", False), ("1.2", "6.10.0", False),
                ("v6.10.0+build", "6.10.0", False),
                ("v1.0.0-alpha.1", "v1.0.0-alpha", True),
                ("v1.0.0-1", "v1.0.0-alpha", False),
                ("v01.2.3", "6.10.0", False)]:
            ck("is_newer(%s,%s)=%s" % (tag, cur, want),
               UC.is_newer(tag, cur) == want)
    finally:
        common.http_open = orig

    print()
    if FAIL:
        print("regress_gap_provider_parity: %d FAILED: %s"
              % (len(FAIL), FAIL))
        sys.exit(1)
    print("regress_gap_provider_parity: all checks ok")


_orig_deepl_key = DL._deepl_api_key

if __name__ == "__main__":
    main()
