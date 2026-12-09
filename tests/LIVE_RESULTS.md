# Live verification results (2026-12-09 — supersedes the 31/31 of 2026-11-08)

**Do not quote "31/31 live" any more.** A fresh live sweep on 2026-12-09
(system Python 3.12, Linux VM, 1–3 requests per provider, full report in
`~/workspace/qtranslate-audit/REPORT-live-providers.md`) found the core
Ctrl+Q path alive but several legs dead or degraded since 2026-11-08:

- **Core translate EN↔VI live now:** Google ("Hello world" → "Xin chào thế
  giới", 2.6 s), DeepL keyless web JSON-RPC (0.9–2.1 s), Bing
  (`session.bing_translate`, 2.3 s), Yandex `srv=android` (2.7 s). TTS also
  live: Google TTS and Naver TTS download real MP3s (ffprobe-verified).
- **Detect broke:** Google `detect_code` → **HTTP 400**; Yandex `detect` →
  **-1 (UNKNOWN)** on both legs (translate on the same host still works).
  Do not fix the detect code in this round without knowing the cause —
  tracked as an issue; the README table now marks both Detect ❌.
- **Dead / walled now:** MyMemory **HTTP 429** (curl confirms in 1.6 s;
  the in-process call burns ~60 s of retries first), Mozhi **timeout**,
  PROMT **session scrape timeout 45.7 s** (worse than the old
  "temporarily unavailable").
- **Flaky, not solid-live:** Naver — 2× 45 s timeouts + 1 empty result on
  the first sweep, all OK on re-probe. Google spell/dict flap with per-IP
  429 (`google_spell` None then recovered; `google_dict.lookup` `""` on
  two probes).
- **WordReference is an empty pass:** returns a 357-char fragment with no
  entry, but `tests/live_providers.py` scores it LIVE-OK because it only
  checks `bool(out)`. Same class of hole as `google_dict.lookup` returning
  `""`. The live suite needs content assertions (tracked issue), and a
  429 should fail fast instead of burning ~60 s of retries
  (circuit-breaker, tracked issue).
- Unchanged from 2026-11-08: Baidu translate token-walled (`""`),
  `reverso.lookup` empty, Lingvo server timeout, Reverso free endpoint
  403/echo-flapping (while `services/reverso.py` translate works),
  Yandex Web slow but live (16.9 s), Youdao live but noisy (~30 alt lines).

# Live verification results (2026-11-08, sweep extended to 31 checks)

**Re-run note (later same day):** one sweep came back 29/31 --
`google_spell.check` and `google_dict.lookup` both hit
`translate.googleapis.com`, which answered **HTTP 429** after the
sweep's own google calls exhausted the per-IP quota. Both degrade
honestly (`check` -> `None`, `lookup` -> `""`); the spell lambda was
also hardened so a throttled `None` reports EMPTY instead of crashing
on `.get` (same for the youdao/naver indexing lambdas). Provider-side
rate limit, not a code regression. **Recovered later the same day** --
`google_spell.check` and `google_dict.lookup` both verified live again
(spell returns real corrections, dict returns the entry card).
A further re-run after the audit waves also came back **31/31
LIVE-OK** -- the Google throttle stayed recovered.

**Re-run note (2026-11-08, post-audit):** sweep came back **28/31
LIVE-OK** -- two provider-side degradations, both verified honest:
`dict.lingvo` read-timeout again (lingvolive.com connection reset on
curl too -- the server-side outage first seen this session persists);
`reverso.translate` flapped between HTTP 403 (WAF/rate-limit during
the sweep) and the deliberate echo guard on a direct re-probe (the
free endpoint once again returns `translation == source`, so the port
raises rather than show the user's own text). `reverso.svc.translate`
and `reverso.lookup`-adjacent paths unaffected; `reverso.lookup` itself
reported EMPTY (free endpoint returned no entry for the probed pair).
No code regression -- request shapes unchanged since the 31/31 run.

`.venv/Scripts/python.exe tests/live_providers.py` re-run repeatedly
the same day. Extensions added every remaining keyless provider
surface: `mymemory.translate`, `mozhi.translate`, `yandex_web.translate`
(extension-plugin ports), `commons_images.search` (Wikimedia Commons),
the spell backends (`google_spell.check`, `spell.google_suggest`,
`spell.yandex_spell`), `reverso.lookup` with an INDEX pair (after
fixing its API-fallback legs -- `_api_leg` resolves int legs through
REVERSO_LANGS, code strings pass through so "vi" still maps to
"vie"), the registered `reverso` TRANSLATE provider
(`services/reverso.py` -- distinct from the dictionary lookup), and
`google_dict.lookup` (the extension-port dictionary card):
**31/31 LIVE-OK**. An earlier same-day run showed `dict.lingvo` time
out twice -- transient provider slowness, LIVE-OK on every re-run.
`services/microsoft.py`'s raw `_service_request` still answers
`statusCode:400` without pre-seeded `Options.Bing*` credentials -- it
is the faithful dormant Service.js port; the live `bing`/`microsoft`
service routes through `session.bing_translate` (in the sweep).
PROMT re-probed separately: HTTP 200 + schema, provider's own
"temporarily unavailable" -- unchanged.

**OCR multipart fix (same day):** live-probing `ocr_space` exposed a
real body bug -- every field part was emitted with a leading `\r\n`,
producing `\r\n\r\n------Boundary` blank lines, so each part's VALUE
carried a trailing CRLF (`apikey` parsed as `"helloworld\r\n"`) and
ocr.space intermittently answered `E555: API key not valid` / 403.
`_native_multipart` now joins parts exactly per the recovered format
strings (each template begins at the dashes, ends with `\r\n`). The
demo key is also heavily rate-limited (429 after ~8 probe calls), so
cloud OCR effectively wants a user key (`Advanced.OcrApiKey`) --
unchanged upstream behaviour.

# Live verification results (2026-11-08, sweep re-run)

`.venv/Scripts/python.exe -I tests/live_providers.py` re-run after the
PDF waves: **21/21 LIVE-OK** again (google translate+tts, deepl
detect+translate, baidu detect+suggest, yandex, bing, youdao
translate_web+dictionary, naver detect+translate+dict+tts, oxford,
lingvo, urban, wikipedia, multitran, reverso, wordreference). PROMT
re-probed the same day through `session()`+`translate()`: HTTP 200 +
schema, provider's own "temporarily unavailable" -- unchanged.

# Live verification results (2026-11-08, PROMT re-probe)

PROMT re-probed by hand (`qtranslate/services/promt.py` session +
translate, en->ru): the site's page bundle had changed the request
hash — UTF-16 code units with a forward+backward accumulation (h1+h2)
and a `#Gener\u0430l#` literal carrying a CYRILLIC a — and the old
native-Service.js hash was rejected with **HTTP 400**. `ghcs`/`ghcd`
now mirror the current client, `translate()` also sends the session
opener (cookies) it previously dropped, and the text is trimmed with
U+0301 stripped like the web client. Result: **HTTP 200 + correct
schema** again, backend still answering "service temporarily
unavailable" — request shape fixed, provider state unchanged
(`dead:service-unavailable`). Pinned by `regress_promt_hash.py` (28).
Re-probed again later the same day: identical outcome (HTTP 200 +
the provider's own unavailable message) — still provider-side.

# Live verification results (2026-10-24, commit 5191dd5 + bing fix)

Run: `.venv/Scripts/python.exe -I tests/live_providers.py` -- **21/21
LIVE-OK**, the first full sweep with every endpoint answering.

**What "21/21" covers, exactly.** The sweep is the 21 checks
`tests/live_providers.py` drives -- and its list is NOT the whole
service surface. IN the sweep: google (translate+tts), deepl
(detect+translate), baidu (detect+suggest only), yandex (translate),
bing (translate), youdao (translate_web+dictionary), naver
(detect+translate+dict+tts), and the dictionaries oxford, lingvo,
urban, wikipedia, multitran, reverso (translate), wordreference. NOT in
the sweep, probed separately by hand the same day: PROMT (scrape OK,
backend answers "temporarily unavailable" -> `dead:service-unavailable`)
and Babylon (SSL chain broken -> `dead:ssl`). Baidu *translate* is not
swept and stays token-walled. So "21/21" means "every endpoint the
sweep exercises answered" -- the dead/blocked endpoints are recorded
here and in the matrix, never averaged away.

The change against the 2026-10-23 record is Bing, fixed in
`qtranslate/session.py`:

- The page moved the credentials from the adjacent `IG:"...","token",key`
  form into `params_AbusePreventionHelper = [<expiry-ts>,"<token>",<TTL>]`;
  the scrape now reads them there (separate regexes).
- The POST's `key=` is the EXPIRY TIMESTAMP (the array's first member),
  not the trailing TTL: `key=3600000` answers `statusCode:205`, `key=<ts>`
  translates (both verified live before the fix landed).
- Proof: `bing.translate EN->VI` -> "Chào buổi sáng", VI->EN -> "Hello
  world", and the full sweep came back 21/21. `regress_session.py` and
  `regress_session_markers.py` pin the new shapes against a
  today-shaped fixture.

Also re-probed by hand, outside the sweep:

| Provider | Status 2026-10-24 |
|---|---|
| PROMT | session scrape SUCCEEDS (fresh `paft`/`xsrf`), but the translate endpoint answers HTTP 200 with "Sorry, the service is temporarily unavailable" -- the backend, not the request, is refusing. Recorded as unavailable, not fixed |
| Babylon | still dead: `SSL: CERTIFICATE_VERIFY_FAILED` (host cert chain broken, as the 2026-10-07 audit recorded) |
| Baidu | unchanged: detect + suggest live-OK, translate token-walled |

# Live verification results (2026-10-23, commit f8f82c5)

Run: `.venv/Scripts/python.exe -I tests/live_providers.py` -- 20/21 LIVE-OK.

Changes against the 2026-10-08 record:

| Endpoint | 2026-10-08 | 2026-10-23 |
|---|---|---|
| `bing.translate` | LIVE-OK | **DEAD** -- `Could not scrape Bing session (page layout changed?)`; the request-shape defect the docs already recorded (statusCode 400) has become a session-scrape failure |
| `dict.reverso` / `reverso.translate` | 403 Cloudflare wall | **LIVE-OK** -- the wall is gone (translate EN->FR verified) |

Everything else matches the previous record, live from this commit:
google (translate+tts), deepl (detect+translate), baidu (detect+suggest;
translate still token-walled), yandex (translate), youdao
(translate_web+dictionary), naver (detect+translate+dict+tts), oxford,
lingvo, urban, wikipedia, multitran, wordreference (headless Chromium).

`tests/live_bass.py` was NOT run to completion here: it needs 32-bit
Python for `bass.dll` (WinError 193 under the 64-bit venv) and real
audio hardware -- unchanged, as the matrix records it.

# Live verification results (2026-10-08)

Run: `python -I tests/live_providers.py`

```
LIVE-OK  google.translate EN->VI      Chào buổi sáng
LIVE-OK  google.tts                   mp3-bytes
LIVE-OK  deepl.detect                 EN
LIVE-OK  deepl.translate EN->VI       Chào buổi sáng
LIVE-OK  baidu.detect                 en
LIVE-OK  baidu.suggest                suggest-entries
LIVE-OK  yandex.translate EN->RU      Доброе утро
LIVE-OK  bing.translate EN->VI        Chào buổi sáng
LIVE-OK  youdao.translate_web EN->ZH  早上好
LIVE-OK  youdao.dictionary            dict-html
LIVE-OK  naver.detect                 en
LIVE-OK  naver.translate EN->VI       Xin chào thế giới
LIVE-OK  naver.dict                   dict-items
LIVE-OK  naver.tts                    mp3-bytes
LIVE-OK  dict.oxford                  <div><style>.phonetics-font,.eph,.phon{font-family:"Lucida Sans Unicode",Arial}.
LIVE-OK  dict.lingvo                  <div class="_QT6_ALLs"><style>._QT6_ALLs *{font-size:100%}._QT6_ALLs table{borde
LIVE-OK  dict.urban                   <div><style>.justify-between,.mug-ad,.ad-panel{display:none}.italic{font-style:i
LIVE-OK  dict.wikipedia               <div aria-labelledby="firstHeading" data-mw-ve-target-container>
LIVE-OK  dict.multitran               <div><style>.gray{border:1px dotted gray}</style><table width="100%">
LIVE-OK  reverso.translate EN->FR     bonjour tout le monde
LIVE-OK  dict.wordreference           <div><style>.rh_me,span.phrase,span.hw{font-weight: bold}.rh_ex,.FrEx,.ToEx{disp
21/21 live OK
```

Extended regression (same day, ad-hoc): `yandex-android` EN→RU OK,
`bing` (shared-jar) EN→VI OK, `urban` HTML OK, `lingvo` HTML OK,
`google_suggest` list OK, `yandex_spell` corrections OK.
(Console `charmap` errors on this Windows shell are print-only; payloads
verified non-empty. Total live-verified endpoints: 12.)

## TTS re-probe (2026-10-07, later same day)

| TTS | Status |
|---|---|
| Google TTS | **LIVE-OK** (MP3 downloads, BASS playback verified) |
| Yandex TTS (`tts.voicetech.yandex.net`) | connect timeout — host dead with the API |
| Baidu TTS (`tts.baidu.com/text2audio`) | JSON `err_detail` (locked like translate API) |

## Dictionary providers (probed 2026-10-07)

| Provider | Status |
|---|---|
| Urban Dictionary | **LIVE-OK** (old `/define.php?term=` markup intact) |
| ABBYY Lingvo Live | **LIVE-OK** (dictionary HTML path intact) |
| Reverso | 403 Forbidden (Cloudflare/bot-wall since ~2020) |
| ImTranslator | 404 (endpoint `/translation/dictionary/DicService.asmx` retired) |
| Babylon | SSL verify fail (host cert chain broken/retired) |
| Wikipedia | **LIVE-OK** (Vector-skin fallback slice, 2026-10-07) |
| Multitran | **LIVE-OK** (anchor-table slice fix, 2026-10-07) |
| WordReference | **LIVE-OK via headless Chromium** (`qtranslate/headless.py`, stealth flags beat the Anubis wall, 2026-10-07) |

## Known-dead / blocked endpoints (as of 2026-10-07)

| Provider | Endpoint | Status |
|---|---|---|
| Yandex | `translate.yandex.net/api/v1/tr.json/*` | HTTP 403 Forbidden — API retired |
| Naver Papago | `papago.naver.com/apis/*` | HTTP 404 — path changed/retired |
| Baidu translate | `fanyi.baidu.com/v2transapi` | needs live page `token`+`gtk` (JS-rendered page, not scrapable with urllib) |
| Youdao | `fanyi.youdao.com/translate_o` | needs live page `salt`/cookie refresh |
| Microsoft | `bing.com/ttranslatev3` | needs session `IG`/`token`/`key`/cookie scraped from page |
| Promt | `/api/getTranslation` | needs `XSRF-TOKEN`/cookie from page |
| Babylon | `translation.babylon-software.com` translate | HTTP 404 — endpoint retired (re-probed 2026-11-08; the dictionary leg fails earlier at TLS handshake) |

These providers' *request-building and response-parsing logic* is still a
faithful port of the original `Service.js` — what's missing is the ephemeral
session-token scraping step the native app does by first loading the
provider's web page (handled by the embedded Chakra/JS engine +
`UtilsDispatch`, see `docs/NATIVE_ARCH.md`).

## Follow-up: qtranslate/session.py (token scraping)

Added `qtranslate/session.py` to reproduce that bootstrap step:

- `bing_session()` — scrapes `IG`/`token`/`key` + `Set-Cookie` from
  `bing.com/translator`. **Still 401 Unauthorized live** — Bing's
  `ttranslatev3` now rejects this cookie set entirely (tested 2026-10-07);
  likely needs a full browser-grade TLS/header fingerprint, not just cookies.
- `promt_session()` — scrapes `XSRF-TOKEN` cookie from `online-translator.com`.
  **Still 400 Bad Request live** — the `paft` field regex no longer matches
  the current page markup (site redesigned since the JS was written).

Both are honest dead ends with urllib alone, documented rather than hidden;
a real fix needs either reverse-engineering the current page's JS for the
new token format, or driving an actual headless browser.

## Update 2026-10-07: Bing UNBLOCKED via shared cookie jar

Decompiling `FUN_00465A92` (native option setter → JS `addOption`) revealed
cookie *values* come from the engine's own jar across sequential page loads —
not from native code. Reproducing with one shared `CookieJar` opener for
scrape + translate (`session.bing_translate()`) returns live translations.
**Bing is now LIVE-OK.**

## Verified JS-rendered (need headless, not just cookies)

Probed 2026-10-07 with shared-jar sessions — tokens absent from static HTML:

- Baidu: fresh BAIDUID/BIDUPSID/PSTM cookies OK, but v2transapi → errno
  1022 (anti-bot: needs live `gtk`+`token` from the JS bundle).
  `/sug` suggest + `/langdetect` are **LIVE-OK with no auth** (reversed
  2026-10-07 from headless traffic capture). New `/transapi` goes through
  `v2Fetch` with `acsToken` (per-session JS challenge); the AIT endpoint
  `/ait/text/translateIncognitoAi` returns errno 995 (not authorized)
  even in-browser.
- Youdao: live OUTFOX cookie plumbed through (was hardcoded), but
  translate_o → `errorCode 50` (new `bv`/`mysticTime` fields required).
- Promt: Antiforgery cookies OK, `paft` absent → API 400. ghcs() verified.
- Naver: legacy `/apis/*` 404 (migrated), but new web API
  (`/api/text/translation`, `/api/langs/dect`, `/api/dictionary/search`,
  `/api/tts/makeID` + `/api/tts/{id}`) is **LIVE-OK with no auth**
  (reversed 2026-10-07 from Next.js chunks; speaker map ported).

## 2026-10-08 note: DeepL 429

DeepL endpoints rate-limit this IP after repeated suite runs
(HTTP 429 on detect + translate; code path verified working
earlier same day — 21/21 green). Retry after cooldown.
WordReference Anubis wall flaps (EMPTY/500 transient); headless
fallback covers it.
