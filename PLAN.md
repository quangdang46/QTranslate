# PLAN — Port upstream logic (`.tmp/QTranslate`, Kotlin ~6.10) into the Python port

> Status: **DRAFT for review.** Produced 2026-12-04 from two parallel code
> inventories: (A) the Python/PySide6 port itself, (B) the upstream
> Kotlin/Swing repo cloned at `.tmp/QTranslate` (github.com/ahatem/QTranslate).
>
> Existing audits (`docs/RE_COVERAGE_CHECKLIST.md`, `docs/GAP_AUDIT_2.md`,
> `docs/GAP_AUDIT_3.md`) already establish **feature presence parity**. This
> plan is about **logic parity** — exact endpoints, parsing rules, state
> machines, pacing, retry, defaults — which presence audits do not cover.

---

## Part A — Feature inventory of the Python port

The port is substantially real code: **zero `TODO`/`FIXME`/stub markers in
product code**, native-evidence docstrings and `tests/regress_*.py` suites
throughout. Verdicts: **OK** = mature · **PARTIAL** = degraded mostly by
upstream, not port bugs · **WATCH** = suspicious item needing a decision.

### A.1 Core engine & orchestration — OK

| Feature | Files | Notes |
|---|---|---|
| Request/result model | `qtranslate/core.py` | Frozen `Result`/`TranslationRequest` |
| Engine orchestration | `qtranslate/engine.py` | detect → execute → reliability fallback → back-translation → phonetics |
| Provider registry | `qtranslate/registry.py`, `providers/` | Single dispatch source; alias dedup by callable identity |
| Reliability layer | `qtranslate/reliability.py` | `ErrorKind`, `RetryPolicy`, `Budget`, `HealthTracker`, `FallbackRouter`, `ProviderRouter` |
| Session/net | `qtranslate/session.py` | Proxy/TLS/timeout/Retry-After + per-provider token scrapers (Bing/Baidu/Promt) |

### A.2 Capture & input — OK

| Feature | Files | Notes |
|---|---|---|
| Clipboard | `clipboard.py` | Full-format snapshot/restore (Win32 HGLOBAL, NSPasteboard), `ClipboardBusyError` |
| Selection capture | `selection.py` | Modifier neutralization 2s fail-closed, seq-proof poll 8→320ms backoff, snapshot/restore retry |
| SendKeys / mouse | `sendkeys.py`, `mouse_capture.py` | `keyboard` pkg on Windows, CGEvent on macOS; WH_MOUSE_LL + IAccessible fallback |
| Exclusions | `exclusions.py` | Foreground class/process blocklist — **WATCH: Windows-only, empty off-Windows** |
| macOS input | `macos_hotkeys.py`, `macos_tap.py`, `macos_input.py`, `macos_mouse.py` | Carbon hotkeys, CGEventTap chords + DoubleCtrl, unicode typing |
| Hotkeys | `qt/hotkeys.py` | Windows `keyboard` + macOS Carbon/tap; LEGACY/MODERN/CUSTOM presets |

### A.3 Translation services

**OK/mature:** `google_translate.py`, `microsoft.py` (Bing), `deepl.py`,
`mymemory.py`, `reverso.py`, `yandex_web.py`, `mozhi.py`, `libretranslate.py`,
`google_spell.py`, `bing_spell.py`, `spell.py`, `system_tts.py`, `sapi.py`,
`system_spell.py`, `services/ocr.py`, `services/ai_translate.py`,
`services/dictionary.py`, `google_dict.py`, `services/commons_images.py`,
`document.py`, `pdf_layout.py`.

**PARTIAL (provider-side dead/walled — port honest about it):**
`babylon.py` (cert/host dead), `promt.py` ("temporarily unavailable"),
`baidu.py` (translate needs live gtk+token; detect/suggest OK),
`yandex.py` (403 → Android variant), `youdao.py` (legacy err 50 → web ext),
`naver.py` (legacy 404 → Next.js ext), `deepl.py` web path (LMT walled →
official API + free-web).

### A.4 Dictionary / OCR / TTS / document — OK

| Feature | Files | Notes |
|---|---|---|
| Dictionary render | `dict_render.py`, `dict_template.html`, `dictionary_search.py` | RT_HTML card shell; FUN_00414f54 lookup semantics |
| Dictionary services | `services/dictionary.py`, `google_dict.py`, Reverso dict path | Multi-provider HTML scraping + live fallbacks |
| OCR chain | `services/ocr.py`, `qt/ocr_window.py` | extension → macOS Vision → tesseract → ocr.space → Google Vision → AI vision |
| TTS | `system_tts.py`, `sapi.py`, `player.py` (BASS ctypes), `flac_encode.py` | **WATCH:** BASS Windows-DLL-only; `flac_encode` has no consumer (retired Google duplex target) |
| Document translation | `document.py` | docx/pdf/txt/srt/vtt, markup-protected subtitle segments, 30s segment timeout |
| PDF layout-aware | `pdf_layout.py` | pdfplumber → pypdfium2 raster → reportlab overlay; arbitrary angles raise honestly |
| Image search | `services/commons_images.py`, `qt/image_search.py` | Wikimedia Commons only; minimal panel vs native |

### A.5 UI / Qt front end — OK

`qt/app.py` (3713 ln; `_MouseBridge`/`_UiInvoker` queued-signal marshalling),
`qt/popup.py`, `qt/main_window.py`, `qt/dictionary.py` (word chips),
`qt/history_window.py`, `qt/image_search.py`, `qt/document_dialog.py`,
`qt/ocr_pick.py`, `qt/tray.py`, `qt/notify.py` (NotificationBus port),
`qt/options/*` (all pages incl. settings search, hotkey presets, comparison,
exceptions, extensions), `qt/override_picker.py`.

### A.6 Config / persistence / platform / misc — OK

`config.py` (695 ln: 20-section Options.json schema, atomic write, corrupt
quarantine, Kotlin DataStore migration, secrets migration, hotkey packing
FUN_00405A17-compatible), `migrate.py` (966 ln protobuf codec),
`history_migrate.py`, `history.py` (Csv/Html/Json/Txt exporters),
`secrets.py` (0600 JSON), `startup.py`, `single_instance.py`,
`update_check.py`, `locale.py`, `placement.py`, `presets.py`, `registry.py`,
`extensions.py` (2149 ln: manifest validation, fail-open loading, override
conflicts), `platforms.py` (abstract adapters).

### A.7 WATCH items found by the inventory

1. **`qt/app.py::_save_history` truncates to `[:3]`** while `history.py`
   preserves 4 slots (incl. "favorite") — real data-loss edge.
2. **`platforms.py` may be dead code** — abstract shells; the app calls
   `clipboard.py`/`player.py`/`mouse_capture.py` directly. Decide: delete or
   complete the contract.
3. **`exclusions.py` never fires off-Windows** — macOS/Linux capture has no
   exclusion support.
4. **`qt/ocr_window.py` "Edit image"** menu — likely unwired (no image-editor
   module exists).
5. **`qt/image_search.py`** — Commons-only, minimal vs upstream panel
   internals (provider strip/favorites).
6. **`ai_translate.py` / `providers/__init__.py`** — bodies not audited;
   spot-check AI URL/SSRF validation and dispatch.

---

## Part B — Upstream logic inventory (`.tmp/QTranslate` Kotlin ~6.10)

Condensed from a full read of `api/`, `core/`, `app/`, `ui-swing/`,
`plugins/*`. Port-value: **HIGH** = port exactly · **MED** = useful detail ·
**LOW** = cosmetic/platform-specific.

### B.1 Shared provider plumbing — `plugins/common` — HIGH

- `ApiConfig.kt` — browser header factory: UA pool of 3 Chrome/120 strings
  (Win/Mac/Linux, random per call); `Accept:*/*`,
  `Accept-Language:en-US,en;q=0.9`, `Accept-Encoding:gzip, deflate`;
  `createJsonHeaders` adds JSON Content-Type/Accept.
- `HttpJson.kt` — lenient kotlinx Json (`ignoreUnknownKeys, isLenient,
  coerceInputValues, explicitNulls=false`); parse failure →
  `InvalidResponseError("Failed to parse JSON response")`.
- `HttpRequestRetry.kt` — `getOnce()` bypasses transport retry when caller
  owns retry policy (`SingleAttemptHttpClient`).
- `RequestPacer.kt` — mutex-serialized min-interval pacing; `markSent()` only
  when request actually reached provider; ≤0 = serialize only. Intervals:
  DeepL-web 2000 ms, MyMemory 350 ms, Reverso 600 ms, Yandex 750 ms,
  Wikimedia 300 ms.
- `LanguageMapper.kt` — `toProviderCode`/`fromProviderCode`/
  `getSupportedLanguages()` contract.

### B.2 Providers (per-plugin logic)

**Bing** (`plugins/bing-services`) — HIGH
- `BingTranslatorService.kt:42-129` — `POST bing.com/ttranslatev3` form
  `text,fromLang,to,token,key,isAuthv2=true,tryFetchingGenderDebiasedTranslations=true`;
  query `isVertical=1,IG,IID`; cookie `MUID`. Response JSON array; first
  element having both `detectedLanguage`+`translations`; join
  `translations[].text`. On `AuthenticationError`: invalidate→fresh auth→
  **exactly one retry, never a loop**.
- `BingAuthManager.kt:32-136` — scrape `GET bing.com/translator`: regexes
  `IG:"(.*?)"`, `data-iid="(.*?)"`, `params_AbusePreventionHelper = (.*?);`
  (JSON array ≥2 → `key`,`token`), optional `muid/sid/tid`. TTL 1 h;
  mutex-serialized refresh; `invalidateIfCurrent` CAS so stale rejection
  can't clobber newer token.
- `BingResponseParser.kt` — errors arrive as HTTP-200 JSON objects with
  `statusCode`/`errorMessage`; 401/403→Auth, others→InvalidResponse;
  non-JSON body starting `{`/`[`→InvalidResponse else ServiceUnavailable;
  message whitespace-collapsed, ≤200 chars.
- `BingLanguageMapper.kt` — `auto→auto-detect`, `no→nb`, `pt-BR→pt`,
  `sr→sr-Cyrl`; inbound `nb→NO`, `pt-br→PORTUGUESE_BRAZIL`,
  `sr-Cyrl/sr-Latn→SERBIAN`; ~100 langs incl. Arabic dialects
  (`arz ary apc arq ayl arh aym`), `zh-HK/zh-MO/nan`, `hmn pdc tlh wls sm to
  ty yua yue`; separate TTS (~80) and spell (~20) sets.
- `BingTTSService.kt` — `POST bing.com/tfettts` form `ssml,token,key`, same
  IG/IID+MUID. SSML with `prosody rate='%+.2f%%'` of `(speed-1)*100`;
  `MAX_CHUNK_LENGTH=500` word-greedy; chunks **concurrent**, MP3 concat.
  `defaultVoiceMap` per-language `(locale,gender,shortName)` e.g.
  `en→en-US-AriaNeural(F)`, `zh-Hans→zh-CN-XiaoxiaoNeural`,
  `yue→zh-HK-HiuGaaiNeural`, `iu→iu-CANS-CA-SiqiniqNeural`; fallback `en`.
- `BingSpellCheckerService.kt` — `POST bing.com/tspellcheckv3` form
  `text,fromLang,token,key`, query `SFX=2`; chunk 1000; `correctedText`
  empty→keep original; corrections via **word-level diff** (CHANGE/DELETE
  only, INSERT skipped), position via `indexOf`.

**Google** (`plugins/google-services`) — HIGH
- `GoogleTranslatorService.kt` — official API first when `translateApiKey`
  set (`POST translation.googleapis.com/language/translate/v2`, `source`
  omitted when AUTO); failure → unofficial on `translate.googleapis.com`.
  Unofficial: **primary flat** `GET /translate_a/t?client=dict-chrome-ex`
  (fastest/least throttled) vs **fallback** `GET /translate_a/single?client=gtx`
  (dict features `bd,ex,md` dropped ~750 ms cost). **Hedging**: fallback armed
  only after `PRIMARY_HEDGE_MILLIS=2000`; probes never hedged; first answer
  wins but completed primary beats fallback. **`HedgeBudget`**: ≥2
  consecutive hedge-misses → prefer fallback for `DIRECT_FALLBACK_MILLIS=30000`,
  cleared on in-budget primary answer. Flat shapes `["translated"]` or
  `[["translated","fr"]]`; detected lang = field[1] else requested source.
  `suppressesFallback` for Auth/InvalidInput/Validation/UnsupportedLang/Config.
- `GoogleEndpointHealth.kt` — circuit breaker shared translator+spell:
  HEALTHY→OPEN_COOLDOWN→HALF_OPEN; opens immediately on RateLimit else 2nd
  consecutive transient; cooldown 2000 ms doubling ×2 cap 60000, ≤5 doublings,
  +0-1000 ms jitter, `max(Retry-After, backoff)` when header present;
  generation-counter permits; `releasePrimary` NonCancellable.
- `GoogleLanguageMapper.kt` — `auto→auto`, pt-BR/pt-PT preserved, zh-CN/TW,
  `he→iw`; else `tag.split('-').first()`; inbound `iw→he`,
  `zh-CN→CHINESE_SIMPLIFIED`, `zh-TW→CHINESE_TRADITIONAL`; ~90 langs incl.
  Google-only codes.
- `GoogleSpellCheckerService.kt` — split `(?<=[.?!])\s*`; per-sentence
  `GET /translate_a/single?client=gtx&dj=1&sl=lang&tl=zu&q=…&dt=qc` (`tl=zu`
  spell-only trick); Semaphore(4); 200-entry LRU, successes only; corrections
  from `spellHtmlRes` `<b><i>(.*?)</i></b>` with word-index alignment rebased
  to full-text offsets; unrecognised payload→InvalidResponse never cached.
- `GoogleTTSService.kt` — `GET translate_tts`; primary `client=gtx` params
  `ie,tl,q,total,idx,textlen`; fallback `client=tw-ob` `tl,q` only; chunk 200
  word-greedy sequential; `speed` accepted but **not sent**.
- `GoogleDictionaryService.kt` — `dt=[bd,ex,md]`; `dict[]` entries:
  synonyms = `terms`−`baseForm` ≤10, definitions ≤10 `distinctBy{text}`;
  fallback `definitions[]`+`examples` matched by `definitionId`.
- `GoogleOCRService.kt` — needs `visionApiKey`; `POST vision.googleapis.com
  /v1/images:annotate` TEXT_DETECTION + `languageHints`; returns
  `fullTextAnnotation.text.trim()` + `pages[0].property.detectedLanguages[0]`.
- `GoogleTranslateResponse.kt` — full gtx payload schema (sentences, dict,
  alternative_translations, spell, synsets, ld_result, definitions, examples).

**DeepL** (`plugins/deepl-services`) — HIGH
- `DeepLTranslatorService.kt` — dual mode. Official `POST {baseUrl}/v2/translate`
  JSON `{text,target_lang,source_lang?}`. Free-web `POST
  oneshot-free.www.deepl.com/v1/translate` `Authorization: None`; rate-limit
  detected by body `"Too many requests"`/`"code":1042911` → RateLimit; retry
  ≤1 after `max(10000ms, Retry-After*1000)`; `RequestPacer(2000ms)`. Mode
  machine: key≠`rejectedApiKey`→OFFICIAL; Auth error→`rejectedApiKey` latch +
  FREE_WEB_AFTER_REJECTION + one-time notify, never loops. `splitForWeb`:
  hard 5000-char chunks, whitespace boundary preferred in second half,
  never split surrogate pairs. Codes: official `ZH-HANS/ZH-HANT`, source PT→`PT`;
  web `zh`, region stripped.

**MyMemory** — HIGH
- `GET api.mymemory.translated.net/get?q&langpair=SRC|TGT&mt=1`; AUTO→
  UnsupportedLanguage. **`Utf8Segmenter.split(text, 500)`** — UTF-8 byte
  budget per code point, forced break after `\n\n` paragraph even under
  limit; pacer 350 ms. HTML-unescape `translatedText`; success iff
  `responseStatus 200..299 && text non-blank`; `quotaFinished||429`→RateLimit,
  `>=500`→ServiceUnavailable.

**Reverso** — HIGH
- `POST cps.reverso.net/api2/{TranslateText|TranslateWord}`; pacer 600 ms;
  "too many"/"rate"→RateLimit else ServiceUnavailable; `success==false||error`
  →providerError; blank translation→InvalidResponse. Dict: `TranslateWord`
  `{source:word,word:word,direction}`; default target = opposite of English;
  `lookupBilingual` explicit pair, fallback when src==tgt. Entries ≤10 per
  `source.translations`, contexts `isGood` ≤3 as Definition(text=target,
  example=source); `partOfSpeech` = readable pos + slang/informal + term;
  pos map `n/nm/nf→noun, v/vi/vt/vr→verb, adj, adv, prep, pron`.

**Yandex Web** — HIGH
- `POST api.browser.yandex.com/instaserp/translate` form `text,brandID=int,
  statLang=target,targetLang=auto,locale=target,clid=2270494,disable=serp,
  use_llm_srv=0`; YaBrowser UA; response JSON array first `{text,from}`;
  pacing 750 ms; `MAX_TEXT_LENGTH=5000`. On InvalidResponse/ServiceUnavailable
  only → **Mozhi fallback** `GET {mozhi.adminforge.de|mozhi.pussthecat.org}
  /api/translate?engine=yandex&from=auto&to=TGT&text=`.

**LibreTranslate** — HIGH — `BatchTranslator`: `maxBatchSize=50`,
`maxBatchCharacters=50000`; `GET {url}/languages` (codes+targets+AUTO;
`zh/zh-hans/zh-cn→CHINESE_SIMPLIFIED`, `zt/zh-hant/zh-tw→CHINESE_TRADITIONAL`);
`POST /translate` `{q,source,target,api_key?}`, batch array validated
count==count else InvalidResponse; `detectedLanguage` per-index.

**Mozhi** — HIGH — `GET {instanceUrl}/api/translate?engine={lower}&from&to&text`;
response `translatedText`, `detected`/`sourceLanguage` (AUTO only),
`targetTransliteration`→`transliteration`. Reverse: `zh/zh-cn/zh-hans→
SIMPLIFIED`, `zh-tw/zh-hant→TRADITIONAL`. Blank text→InvalidResponse naming engine.

**Google Lens OCR** (`google-lens-services`) — HIGH — `POST
lensfrontend-pa.googleapis.com/v1/crupload` protobuf body
(`GoogleLensProto.buildRequest(imageBytes,w,h,language)`), header
`X-Goog-Api-Key` (default public Chromium key, overridable); AUTO→`"en"`;
response `parseResponse`→`{text,language}`; blank→InvalidResponse; dims
default 1000×1000.

**CSV dictionary** (`csv-services`) — HIGH — `CsvIndex.kt`: delimiter
resolve (`"\\t"`→tab, empty→`,`, else first char); header = first non-blank
line; columns by **name (case-insensitive) or 1-based number**, null→whole
index empty (deliberate: wrong delimiter must not yield plausible wrong
data); header skipped only when a column is named; rows need non-empty
term+definition; keys trim + optional lowercase; `lookup` returns all rows in
file order.

**AI services** (`ai-services`) — HIGH
- `AIServiceClient.kt` — single protocol `POST {baseUrl}/chat/completions`;
  request `{model,messages,temperature,maxCompletionTokens}`; `validate()`
  probe `system="Reply with the single character: 1"`; `completeWithImage`
  multipart `[{type:image_url,...},{type:text,...}]`; `Authorization: Bearer`
  only when key non-blank; customHeaders merged skipping
  Authorization/Content-Type case-insensitively. `extractContent`:
  `finish_reason=="length"`→distinct InvalidResponse; error mapping by
  code/keyword → Auth (`invalid_api_key,401,403`), RateLimit (`429,
  rate_limit_exceeded,quota`), ServiceUnavailable (`503,529,overloaded`),
  InvalidInput (`bad request,does not support`).
- `AIPlugin.kt` — 6 services (translator/summarizer/rewriter/spell/dict/vision
  OCR); **Default profile + 6 per-capability override blocks**, each
  `*UseDefault` + preset/baseUrl/apiKey/model/customHeaders/temperature/
  maxTokens; blank string inherits, `-1` sentinel inherits scalars; keys in
  secret store; `validateAllDistinctProfiles` dedups by `identityKey`,
  validates all before any write on `onSettingsChanged`. Defaults: OpenRouter
  baseUrl, model `openrouter/free`, temp 0.3, maxTokens 4096, customHeaders
  with HTTP-Referer/X-Title.
- Per-service prompts: translator (direct + AUTO JSON `{translation,
  detected_language}` cleaned via `AiJson.extractJson`); summarizer
  (SHORT≤30 words / LONG multi-para / else 2–4 sentences); rewriter
  (CASUAL/CONCISE/DETAILED/SIMPLIFIED/FORMAL, same-language rule); spell
  (JSON `{corrected_text,corrections[]}` indices coerced, per-item drop);
  dict (`{entries:[{word,pos,phonetic,definitions[{text,example}],synonyms}]}`
  ≤3×3); vision (`{text,detected_language}`, confidence always null).

**Wikimedia** (`wikimedia-reference`) — MED-HIGH — REST
`{lang}.{project}.org/w/rest.php/v1/search/page?q&limit=1` and
`/v1/page/{key}/with_html`; Commons via `commons.wikimedia.org/w/api.php`
`generator=search,gsrsearch="{q} filetype:{bitmap|drawing}",gsrnamespace=6,
iiprop=url|extmetadata,iiurlwidth=480`; pacing 300 ms; UA
`QTranslate/1.0`. Wikipedia excerpt = jsoup text; definitions = description+
excerpt distinct; Wiktionary pos-grouped parse; Commons `ImageResult`
(thumb 480w, full, source, title stripped, attribution from Artist
extmetadata, license `LicenseShortName`, mediaType BOTH/PHOTOS/DIAGRAMS).

**System services** (`system-services`) — HIGH for OCR
- `SystemOcrBackends.kt` — Windows→PowerShell `windows-ocr.ps1` (arg list,
  never shell string; temp image+JSON; timeouts 25 s/10 s; AUTO→
  UnsupportedLanguage), macOS→`native/macos/vision_ocr` helper, Linux→
  `tesseract`.
- `OcrLineOrder.kt` — **bidi reordering**: sort words by (x,y), classify via
  `Character.getDirectionality` (LTR/RTL/EN/AN/neutral, first strong wins);
  base dir = RTL-subtag set `{ar,arc,ckb,dv,fa,he,ku,ps,sd,ug,ur,yi}` on mixed
  ends else majority; European numbers join nearest LTR run (UAX#9 W7),
  Arabic→base, neutrals→surrounding else base (N1); RTL lines reverse RTL
  runs but keep LTR runs; LTR lines returned **untouched** (preserves
  no-space scripts).
- `HelperProtocol.kt` — helper JSON `{ok,category,error,text,language,
  languages,maxImageDimension,autoDetect,textAngle,lines:[{text,words}]}`;
  categories→ServiceErrors; stderr first line + exit code in diagnostics.
- `AutoLanguageResolver.kt` — exact tag > primary subtag > sorted-first,
  prefers platform locale; `SystemOcrService` adds AUTO only if backend
  `detectsLanguage`.
- TTS backends (PowerShell SAPI Win / `say`+`afconvert` mac / `espeak-ng|
  espeak` Linux), `VoiceLocaleMapper`, spell backends (Win in-process / mac
  `system_spell` helper / Linux hunspell-aspell discovery).

### B.3 Core services

**HTTP client** `core/plugin/http/KtorHttpClient.kt` — HIGH
- Defaults: request 30 s, connect 15 s, socket 15 s, retry on, maxRetries 2,
  initial 1000 ms, maxConnPerHost 8/total 64. **Retry rule: 429 any method;
  5xx only for idempotent (GET/HEAD/OPTIONS/PUT/DELETE) — POST never retried
  on 5xx (double-billing risk).** `exponentialDelay` honors Retry-After (int
  or HTTP-date, cap 600 s) else exp+jitter. Per-host timeouts via
  `applyHostTimeout` (request timeout only). Proxy `Proxy-Authorization:
  Basic` via DefaultRequest. Errors: timeout→Timeout, 401/403→Auth, 429→
  RateLimit(retryAfterSeconds), **402→Auth with OpenRouter top-up hint**,
  else ServiceUnavailable(`HTTP {code} for {url}\n{body}`); exceptions→
  NetworkError (message only, no body). GET query expands `List<*>` values.
- `NetworkConfigMapping.kt` — seconds→ms coerce; proxy only when
  enabled+non-blank; password from secret store `network.proxy.password`.

**Plugin runtime** `core/plugin/` — HIGH (design differs; port the portable subset)
- `PluginLoader.kt` — assess pipeline: copy JAR→private cache, read
  `plugin.json`+`META-INF/services` **as ZIP entries, no classloading** →
  semver `minApiVersion` → read-only snapshot + SHA-256 → `PluginAssessment`;
  `loadApproved` re-hashes, custom classloader delegates only provider class,
  verifies `codeSource==snapshot`. Failures→`LoadFailure` (UI message kept,
  log = class name only).
- `ScopedPluginContext.kt` — per-plugin scope cancelled on disable; own
  settings/secrets stores; **own KtorHttpClient** from host config; data dir
  `appData/plugins_data/{id}`; `notify` resolves i18n first.
- `ScopedPluginStorage.kt` — keys `<instanceId>/_plugin/<key>` vs
  `<instanceId>/<serviceKey>/<key>`; service falls back to plugin-wide;
  secrets in `{pluginId}.secrets` store.
- `PluginFingerprintRepository.kt` — SHA-256 fingerprints persisted; mismatch
  → `AWAITING_VERIFICATION` until user approves (persisted across restarts).
- `PluginSettingsManager.kt` — applies settings map via reflection on a
  **fresh instance**; PASSWORD→secret store (blank=keep, clearedSecrets set =
  explicit removal); `onSettingsChanged` must accept before anything persists.
- Residual documented divergences (already accepted): JAR fingerprint (Python
  source folders — nothing signed), `validate()` timeout, host-strings-first
  i18n + `@reference`/`[meta]` TOML, per-plugin HTTP isolation (port shares
  `session._net_open`), `SettingType` richness.

### B.4 Settings/config — `core/settings/data/` — HIGH

- `Configuration.kt` — full field groups + defaults: `interfaceLanguage=""`
  (blank=OS), `popupIdleTimeoutSeconds=12`, `quickDictionaryIdleTimeoutSeconds=20`,
  transparency 5%, popup 450×250, dict 420×400, imageSearch 560×460,
  `uiFont Inter 13`, `editorFont Inter 15`, `uiScale=100`, `themeId=os_default`,
  `iconSetId=lucide`, `useUnifiedTitleBar`, `dictionaryAutoSource=TRANSLATED`
  (default ON), `closePopupsOnClickOutside`, `preferredTargetLanguage=en`,
  `preferredSourceLanguage=auto`. Writer omits defaults; `FRESH_INSTALL`
  differs for `minimizeButtonBehavior`. `effectiveHotkeys = hotkeys +
  ocrHotkeys + writingHotkeys`.
- `ConfigMigrator.kt` — **v1→v13 sequential idempotent migrations**: service
  id upgrades (`LegacyServiceIds`), timeout bumps only at legacy values,
  `isSelectionIconEnabled`→`SelectionBehavior`, OCR hotkey partitioning,
  `windowLayout` from V10 (Comparison preset restores services region to
  BOTTOM).
- `HotkeyBinding.kt` — 30 `HotkeyAction`s in 3 lists; `HotkeyScope{GLOBAL,
  LOCAL,CAPTURE}`; `keyCode=0`=unbound; `isDoubleCtrlEnabled` only for
  SHOW_MAIN_WINDOW. Defaults: double-Ctrl show window; `Ctrl+Q` quick GLOBAL;
  `Ctrl+E` listen; `Ctrl+I` OCR; `Ctrl+Shift+T` replace; `Ctrl+L` cycle LOCAL;
  `Ctrl+D` dictionary; `Ctrl+Shift+Q` images; `Ctrl+Enter` translate LOCAL;
  `Alt+1/2/3` panes; `Ctrl+Shift+C/X/S`; `Ctrl+,`; `Ctrl+Shift+H`;
  `Ctrl+Shift+D` document; OCR/writing actions unassigned.
- `HotkeyPresets.kt` — LEGACY=defaults; MODERN rebinds (`Ctrl+Shift+Q` quick,
  `Ctrl+Shift+L` listen, `Ctrl+Shift+O` OCR, `Ctrl+Shift+R` replace,
  `Ctrl+Shift+D` dict, `Ctrl+Shift+I` images, `Ctrl+Shift+F` document);
  `identify()` sorted-by-ordinal→preset.
- Enums worth mirroring exactly: `SelectionBehavior{OFF,SHOW_ICON,TRANSLATE,
  TRANSLATE_AND_READ}`, `SelectionReadSource{SOURCE,TRANSLATION}`,
  `DictionaryAutoSource{OFF,TRANSLATED,SOURCE}`, `AutoCopyTranslation{OFF,
  QUICK_TRANSLATE_ONLY,ALL}`, `CloseButtonBehavior{ASK,MINIMIZE_TO_TRAY,EXIT}`,
  `MinimizeButtonBehavior{HIDE_TO_TRAY,MINIMIZE_TO_TASKBAR}`,
  `ExtraOutputType{None,BackwardTranslate,Summarize,Rewrite}`,
  `ExtraOutputSource`, `TextSource{Input,Output,ExtraOutput}`, layout presets
  `{CLASSIC,SIDE_BY_SIDE,COMPARISON}` (`LEGACY_COMPACT`→resolve→CLASSIC).
- `SettingsRepository` — atomic write + timestamped backup recovery.

### B.5 Engine & workflows — `core/workspace/translation`, `core/main` — HIGH

- `TranslateTextUseCase.kt` (1027 ln) — `TranslationRequestOwner`
  (requestId+generation+job; claims cancel/detach; `isCurrent`/
  `withCurrentRequest` fencing; `reserveStart` pure admission). Flow: blank→
  skip; resolve translator by `ServiceRole.TRANSLATOR`; publish loading;
  **pre-resolve target from rules when source explicit
  (`resolveTargetFromRules`)**; AUTO+rules → defer until `detectedLanguage`,
  then **re-translate once** if rule target differs (only AUTO, detected
  non-null, rule match, different target); comparisons per policy (ENABLED
  only when `!isAutoDetect || rules.isEmpty()` pre-detection, else
  post-detection); `withTimeoutOrNull(TRANSLATION_TIMEOUT_MS)`; detected lang
  kept only `takeIf{isAutoDetect}`; history via `buildHistory` (dedup/cap);
  **primary published before extra output**; failure keeps same-generation
  comparison rows.
- `ParallelComparisonUseCase.kt` — `begin(generation)`/`invalidate`;
  effective ids = `comparisonTranslatorIds` − primary, dedup, **only
  resolved translators get cards** (unresolvable stay in settings, never
  rendered); LOADING rows under validity check; per-translator timeout;
  `languageCompatibilityError` for `SupportedLanguages.Specific`; failures→
  `ComparisonStatus.FAILURE` + `error.shortSummary().safeSummary()`
  (whitespace-collapse, 160 chars, "Translation failed." fallback).
- `MainTranslationPolicy.kt` — comparison policy: COMPARISON layout→ENABLED
  else DISABLED; quick→ENABLED iff `comparisonEligible`;
  **`prepareInputText`: `\n→space, \r→drop, "  "→" "` (collapses double-space
  ONCE, not all runs)**, trim; `quickCloseActions` cancels+clears comparisons
  iff in-flight; close = hide+unpin+clear loading.
- `HandleTextToSpeechUseCase.kt` — text by `TextSource` (Input/Output/
  ExtraOutput→per `extraOutputSource`); language: explicit override (AUTO→
  null) else Input→detected-or-source, Output→target, ExtraOutput→per source;
  blank→NoTextToSpeak, null lang→CannotDetermineLanguage, no service→
  NoTtsServiceActive, Specific→TtsLanguageNotSupported; timeout
  `TTS_TIMEOUT_MS`; `TTSRequest.ByLanguage`; `TTSAudio.Bytes`→play,
  `StreamUrl`→download then play; `requestStillCurrent` guard.
- `PerformSpellCheckUseCase.kt` — `SPELL_CHECK_TIMEOUT_MS=10000`; no checker
  →empty silently; language resolution: explicit source, AUTO→All→AUTO,
  Specific→set, Dynamic→cached `fetchSupportedLanguages`, AUTO∈set→AUTO,
  else detected∈set, else user-locale exact→base-subtag, `und`→null.
- `SelectionSpeechPlan.kt` + `SelectionTranslationReadGuard.kt` — govern
  TRANSLATE_AND_READ (source vs translation, stale-result guards).
- Document: `SegmentTranslation.kt` — `translateIndexed`: skip blanks;
  `BatchTranslator`→greedy pack by `maxBatchSize`/`maxBatchCharacters`
  (chars summed by `length`), count-mismatch→`DocumentTranslationException`,
  per-item timeout, progress `(done,total,source[:80])`; non-batch→sequential.
  Parsers `docx/DocxDocument.kt`, `pdf/{PdfDocument,PdfExtraction,PdfFonts,
  PdfLayout,PdfRendering}.kt` (PDFBox), `text/{TextDocuments,
  SubtitleDocument,LineContent}.kt` (srt/vtt timing preservation).

### B.6 Capture pipeline — `ui-swing/.../shared/clipboard`, `main/input`, `snippingtool` — HIGH

- `SelectionCapture.kt` — synthesized-Copy capture: snapshot clipboard first
  (unreadable→`SNAPSHOT_FAILED`, never overwrite unrestorable);
  `changeMonitor.mark()` null→`MONITOR_UNAVAILABLE`; `simulateCopy()` false→
  `COPY_INJECTION_FAILED`; poll `hasChangedSince` every **20 ms**, timeout
  **600 ms**→`COPY_UNCONFIRMED`; empty→`NoUsableText`, fail→`CAPTURE_ERROR`;
  restore via NonCancellable `restoreWithRetry` (only `IllegalStateException`,
  ≤3 attempts, 50 ms); restore failure→`RESTORE_FAILED`. Whole capture
  mutex-serialized; cancellation restores shielded then rethrows.
- `ClipboardChangeMonitor.kt` — token = clipboard **generation** not content
  (identical re-copy still counts). Windows→`GetClipboardSequenceNumber()`
  (0→null unavailable, wrap-safe inequality); else
  `SignatureClipboardChangeMonitor` (hash of flavors+text; can't detect
  identical-content copies).
- `QInputBackend.kt`/`GlobalInputBackend.kt` — native backend contract:
  `applyHotkeys` (replaces whole set, returns `Clean|Degraded(leftovers)`),
  `setRawMask`, `sendChord` (portable usages not VK codes),
  `isKeyDown`/`anyKeyDown`, `InputCapabilities{hotkeys,rawKeyboard,
  rawMouseButtons,rawMouseMotion,portalHotkeys,injectedFlag,keyboardInjection,
  keyState}` degrade-not-crash; events `Hotkey(id)`,
  `Key{...,injected,repeat,selfInjected,timestampMs(monotonic)}`,
  `MouseButton`, `MouseMove` (Swing user-space coords converted once at entry).
- `DoubleCtrlDetector.kt` — pure state machine: press must be observed
  (orphan releases ignored incl. timing); other key during hold→
  `partOfCombination` (kills tap); pair within `400 ms`→fire; `reset()` on
  disable.
- `SelectionGestureTracker.kt` — drag counts only after `minDistancePx=5.0`;
  release returns wasDrag, always resets.
- Routers/neutralizers: `SelectionBehaviorRouter`, `TriggerNeutralizer`,
  `ChordNeutralization` (suppress trigger keys while injecting),
  `CopyInjector`/`PasteInjector`/`RobotKeyDriver`, `ScreenCoordinateMapper`
  (DPI), `PopupDismissalPolicy`, `PinnedLanguages`, `ContentDropRouter`.

### B.7 History — `core/history` — HIGH

- `HistoryRepository.kt` — DataStore Preferences, single key
  `translation_history_json` JSON array; `saveHistory` `takeLast(
  MAX_HISTORY_ENTRIES)`; load failures→emptyList; `clearHistory` wipes store.
- `HistorySnapshot.kt` — `{inputText,translatedText,sourceLanguage,
  targetLanguage,translatorId,timestamp=now,detectedSourceLanguage?,
  extraOutputText="",extraOutputType="None"}` — **4-slot contract incl.
  extraOutput fields** (relevant to WATCH item A.1).
- `HistoryNavigation.kt` — prev/next index; `restoredHistoryIndex` =
  `indexOf(snapshot)+1` after mutation.

### B.8 Updates — `core/updater` — HIGH

- `Updater.kt` — `GET api.github.com/repos/{owner}/{repo}/releases/latest`
  (`Accept: application/vnd.github+json`, `X-GitHub-Api-Version:
  2022-11-28`); `VersionInfo.isNewerThan` semver; errors→typed UpdaterError.
- `ReleaseAssets.kt` — `selectDownload(names,onWindows)`: Windows prefers
  `QTranslate-\d[^-]*-windows.*\.zip`→`QTranslate-\d[^-]*\.zip`→`QTranslate-
  App-\d[^-]*\.jar`; non-Windows skips windows package; **no arbitrary-asset
  fallback**→release `htmlUrl`.
- `CheckForUpdatesUseCase` — respects `autoCheckForUpdates` unless `force`;
  UpdateAvailable→`NotificationCode.UpdateAvailable(newVersion,
  currentVersion,releaseNotes,downloadUrl,releaseUrl)`; remind-later/skip in
  dialog layer.

### B.9 UI-adjacent logic

- `PopupDismissalPolicy`/`FloatingPopupBehavior` — idle-timeout countdown
  (restart on activity), click-outside gated by `closePopupsOnClickOutside`,
  pin override. **HIGH**
- `PinnedLanguages.kt` — pinned picker filtering (separate from Ctrl+L
  cycle). MED
- `TranslateTextUseCase.resolveTargetFromRules` — exact-match on
  detected/selected source → target override, re-translate once. **HIGH**
- `StatusCode.kt`/`NotificationCode` — status + notification enumerations. MED

### B.10 Not found / gaps in upstream itself

- **Speech input (STT)**: `LISTEN_TO_TEXT` hotkey exists but no recognizer
  implementation found — grep `Recognizer|whisper|vosk` before assuming.
- Phonetics: only `transliteration` fields (Mozhi `targetTransliteration`,
  Google `translit` parsed-unused, dict `phonetic`); no romanization engine.
- Image search: only `CommonsImageSearchService` (Wikimedia).
- Update remind-later/skip persistence — dialog state, location unverified.

---

## Part C — Gap analysis: where port logic diverges from upstream

Presence parity ≠ logic parity. Highest-value deltas, mapped to upstream
sources. Status column reflects the pre-existing audits; "unverified" means
the port *claims* parity but the exact algorithm was not diffed line-by-line.

| # | Area | Upstream logic (`.tmp` ref) | Port status | Priority |
|---|------|------------------------------|-------------|----------|
| C1 | History favorite slot | `HistorySnapshot` 4-slot incl. `extraOutput*`; `HistoryRepository` cap | `qt/app.py::_save_history` truncates `[:3]` → **data loss** | **P0 bug** |
| C2 | Google translate hedge+circuit | `GoogleTranslatorService` hedge/`HedgeBudget`; `GoogleEndpointHealth` breaker | `google_translate.py` has `ENDPOINT_HEALTH` breaker; hedge algorithm unverified | P1 |
| C3 | Bing auth+forms | scrape regexes, TTL 1h CAS, single re-auth retry; ttranslatev3/tfettts/tspellcheckv3 forms+diff | `session.py` scrapers + `microsoft.py`; retry only on statusCode==205 (GAP_AUDIT_3 row 2 residual) | P1 |
| C4 | DeepL dual-mode | `rejectedApiKey` latch, FREE_WEB_AFTER_REJECTION, 5000-char surrogate-safe chunker, pacer 2s, rate-limit body sniff | `deepl.py` rewritten to official+free-web; chunker/pacer parity unverified | P1 |
| C5 | MyMemory segmentation | `Utf8Segmenter` 500-byte + `\n\n` paragraph break | GAP_AUDIT_3 row 1: port splits on size only | P1 |
| C6 | Provider pacing | `RequestPacer` per-provider intervals (DeepL 2s, MyMemory 350ms, Reverso 600ms, Yandex 750ms, Wikimedia 300ms) | no equivalent found | P2 |
| C7 | KtorHttpClient retry rules | 429 any method; 5xx idempotent-only; Retry-After int/HTTP-date cap 600s; 402→Auth+OpenRouter hint; per-host timeouts | `session.py` single urllib timeout + Retry-After sleep-hint; **POST retry semantics differ** | P1 |
| C8 | Selection capture state machine | `SelectionCapture` 20ms poll/600ms timeout/restore-retry-3/NonCancellable; generation-token monitor | `selection.py` has seq-proof+backoff+retry — close, verify exact constants & cancellation shielding | P2 |
| C9 | Clipboard change token | generation seq (Win) / signature hash (else); identical re-copy counts | `clipboard.py` seq DWORD-wrap fixed (GAP3 row 6); signature fallback for non-Windows? | P2 |
| C10 | DoubleCtrlDetector | pure state machine, 400ms, orphan-release rules, `reset()` | `macos_tap.py` + Windows detector exist; edge parity unverified | P2 |
| C11 | OcrLineOrder bidi | full UAX#9-ish reordering for Windows OCR visual-order words | Documented divergence — port has no Windows.Media.Ocr backend feeding visual-order words | P2 (blocked by backend) |
| C12 | TranslateTextUseCase rules | `resolveTargetFromRules` + AUTO re-translate once; comparison gating pre/post detection | `qt/app.py` comparison path; rules engine parity unverified | P1 |
| C13 | ParallelComparisonUseCase | generation fencing, resolved-only cards, Specific-lang pre-flight, safeSummary 160 | `qt/app.py::_run_comparison`; parity unverified | P2 |
| C14 | prepareInputText | `\n→space, \r→drop, "  "→" "` once, trim | GAP_AUDIT_3 row 9: `\s*\n\s*` misses lone `\r` | P1 |
| C15 | SegmentTranslation batching | BatchTranslator greedy pack, count validation, per-item timeout, progress | `document.py` 30s segment timeout; LibreTranslate batch support? | P2 |
| C16 | TTS request resolution | `HandleTextToSpeechUseCase` TextSource/language matrix, StreamUrl download | `player.py`/`system_tts.py`; language-source matrix parity unverified | P2 |
| C17 | Spell language resolution | `PerformSpellCheckUseCase` multi-strategy incl. Dynamic cached languages, `und`→null | `spell.py`/`bing_spell.py`/`google_spell.py`/`system_spell.py`; resolution matrix unverified | P2 |
| C18 | ConfigMigrator v1→v13 | sequential idempotent migrations | `migrate.py` protobuf codec + `config.py` migrate guards — different mechanism (Options.json vs DataStore); verify field-level parity for hotkey/service-id migrations | P2 |
| C19 | Plugin runtime residuals | `validate()` timeout, per-plugin HTTP client, SettingType richness, fingerprint | Documented divergences (accepted) — revisit only if user wants | P3 |
| C20 | Popup dismissal/idle | `PopupDismissalPolicy` restart-on-activity countdown, pin override | `qt/popup.py` idle-hide; parity unverified | P2 |
| C21 | Updater | semver `isNewerThan`, asset regex priority, no arbitrary fallback, GitHub API headers | `update_check.py` semver+asset pick (PORTED per GAP2); edge cases unverified | P3 |
| C22 | AI services | 6 capabilities, profile resolution (`-1` sentinel, blank inherit), validate-all-before-write, error keyword mapping, `finish_reason=length` | `ai_translate.py` 615 ln; profile matrix + validation ordering unverified | P1 |
| C23 | Platform adapters | `platforms.py` abstract layer | **WATCH: appears dead code** — decide delete vs complete | P2 |
| C24 | Exclusions off-Windows | upstream per-OS equivalents exist | **WATCH: never fires on macOS/Linux** | P2 |
| C25 | Speech input | upstream: hotkey only, no STT impl found | port has `speech_input.py`/`speech_macos.py` — **port may exceed upstream**; verify | P3 |
| C26 | Google dict/spell/TTS/Lens | detailed in B.2 | port has `google_dict.py`, `google_spell.py`, dict_render; TTS/Lens coverage? | P2 |
| C27 | Bing TTS/spell web APIs | `tfettts`/`tspellcheckv3` forms, voice map, word-diff | port `bing_spell.py` exists (tspellcheckv3); Bing TTS path? | P2 |
| C28 | Reverso dict details | `TranslateWord` direction API, pos map, context filtering | port Reverso dict coverage? | P2 |
| C29 | Yandex→Mozhi fallback chain | InvalidResponse/ServiceUnavailable only → Mozhi GET | port `yandex_web.py`/`mozhi.py` fallback parity? | P2 |
| C30 | Wiki/Wiktionary/Commons | REST search/page, Commons generator params, attribution fields | port `wiktionary`/`commons_images.py` coverage? | P2 |
| C31 | OCR helper protocol/system backends | Windows PS1 script, macOS Vision helper, Linux tesseract; AUTO language rules | port `services/ocr.py` chain differs (no Windows.Media.Ocr, no helper protocol) — documented divergence | P2 |
| C32 | Audio playback | `AudioPlayer` play/isPlaying; `TTSAudio.Bytes` vs `StreamUrl` | port `player.py` BASS-Windows-only; StreamUrl download path? | P2 |

---

## Part D — Port plan (proposed waves)

Ordered by value/risk. Each wave = one commit-able unit with regress suites.

### Wave 0 — Correctness fixes (no upstream port needed)

- **D0.1** Fix history 4-slot truncation (`qt/app.py::_save_history` vs
  `history.py` contract) — add regress test.
- **D0.2** Decide `platforms.py`: delete dead abstract layer or wire it;
  document decision.
- **D0.3** `prepareInputText` lone-`\r` fix (C14) — small, upstream-exact.
- **D0.4** Spot-check `ai_translate.py` URL/SSRF validation +
  `providers/__init__.py` dispatch; `ocr_window` Edit-image wiring;
  `image_search` panel parity items.

### Wave 1 — Provider logic parity (highest user-visible value)

For each provider: port exact request/response logic from `.tmp` refs, keep
existing Python structure.

- **D1.1 Google translate**: hedge algorithm + `HedgeBudget` + verify
  `GoogleEndpointHealth` cooldown/jitter/Retry-After/generation semantics
  (`google_translate.py`, `reliability.py`).
- **D1.2 Bing**: auth scrape regexes + 1h TTL + CAS invalidate + single
  re-auth retry; ttranslatev3/tfettts/tspellcheckv3 exact forms; 200-OK
  error-object parser; word-diff corrections (`microsoft.py`, `session.py`,
  `bing_spell.py`).
- **D1.3 DeepL**: `rejectedApiKey` latch + FREE_WEB_AFTER_REJECTION +
  one-time notify; surrogate-safe 5000-char chunker; pacer; rate-limit body
  sniff; retry ≤1 honoring Retry-After (`deepl.py`).
- **D1.4 MyMemory**: `Utf8Segmenter` 500-byte + paragraph break (`mymemory.py`).
- **D1.5 Shared**: `RequestPacer` equivalent (per-provider min-interval)
  across web providers; lenient-JSON error taxonomy
  (`InvalidResponse` on parse failure).
- **D1.6 Google satellite services**: spell `tl=zu` trick + LRU-200 +
  spellHtmlRes offsets; dict `dt=[bd,ex,md]` entry shaping; TTS gtx/tw-ob
  fallback; Vision OCR annotate (`google_spell.py`, `google_dict.py`,
  `services/ocr.py`, tts path).
- **D1.7 AI services**: profile resolution matrix + validate-all-before-
  write + error keyword mapping + `finish_reason=length` + per-capability
  prompts (`ai_translate.py`, `qt/options` AI page).
- **D1.8 Remaining providers**: Reverso `TranslateWord` dict + pos map;
  Yandex→Mozhi fallback conditions; LibreTranslate batch protocol;
  Wikimedia/Wiktionary/Commons param parity (`reverso.py`, `yandex_web.py`,
  `mozhi.py`, `libretranslate.py`, `wiktionary` ext, `commons_images.py`).

### Wave 2 — Engine & workflow parity

- **D2.1** `resolveTargetFromRules` + AUTO re-translate-once + comparison
  gating (`engine.py`/`qt/app.py` vs `TranslateTextUseCase`).
- **D2.2** `ParallelComparisonUseCase` generation fencing + resolved-only
  cards + Specific-lang pre-flight + `safeSummary` (`_run_comparison`).
- **D2.3** `prepareInputText` exact semantics + `quickCloseActions`
  in-flight cancel (`reliability.py`/`qt/popup.py`).
- **D2.4** TTS language/text-source matrix (`HandleTextToSpeechUseCase` →
  `player.py`/tts dispatch).
- **D2.5** Spell language resolution matrix (`PerformSpellCheckUseCase`).
- **D2.6** Document `SegmentTranslation` batching for `BatchTranslator`
  providers (LibreTranslate) + progress contract.

### Wave 3 — Capture & platform

- **D3.1** Verify/align `SelectionCapture` constants (20 ms/600 ms/3×50 ms),
  generation-token monitor, NonCancellable-equivalent restore shielding
  (`selection.py`, `clipboard.py`).
- **D3.2** DoubleCtrlDetector edge parity + `reset()` on disable.
- **D3.3** `PopupDismissalPolicy` restart-on-activity idle countdown + pin
  override (`qt/popup.py`).
- **D3.4** Exclusions on macOS/Linux (foreground app detection equivalent)
  or document as accepted divergence.
- **D3.5** OcrLineOrder: only if a visual-order OCR backend is added;
  otherwise keep documented divergence.
- **D3.6** BASS/SAPI audio path on macOS/Linux (say/espeak already exist —
  verify `player.py` dispatch honesty).

### Wave 4 — Config, history, updates, plugins

- **D4.1** `ConfigMigrator` field-level parity check for service-id/hotkey
  migrations (adapt to Options.json mechanism).
- **D4.2** History navigation `restoredHistoryIndex` semantics + snapshot
  fields (`history.py`, `history_migrate.py`).
- **D4.3** Updater edge cases (semver prerelease, asset regex, headers).
- **D4.4** Plugin `validate()` timeout + per-plugin HTTP isolation — only
  if user wants to close documented divergences.
- **D4.5** Speech input: verify port's `speech_input.py` exceeds upstream
  (upstream appears to have hotkey only) — keep, document.

### Cross-cutting verification

- Every wave: `QT_QPA_PLATFORM=offscreen .venv/bin/python tools/run_suites.py`
  (Windows venv may differ — check layout), new `tests/regress_*.py` per
  behavior pinned, live-provider probe where applicable (`tools/` live
  sweep pattern from HANDOFF §0).
- After each wave: commit + push `origin main` (user preference), kill test
  processes (`pkill -f start_qt.py` / check leftovers), update
  `docs/GAP_AUDIT_*`/`RE_COVERAGE_CHECKLIST` rows touched, `br` beads for
  tracking.
- License note: upstream is MPL-2.0 — ported logic keeps MPL headers/
  attribution where substantial; Python port file headers should note the
  `.tmp/QTranslate` source lines ported (existing docstring convention).

### Explicitly out of scope (proposals — confirm with user)

- JAR plugin ABI / fingerprint trust (Python extensions are source folders).
- Swing UI internals, QInput native lib, window-layout engine — UI already
  pixel-parity measured (0.0037 ink diff).
- Donation nudge, upstream-dead providers' revival (Babylon/Promt/Baidu
  translate — port faithfully, expect runtime failure, consider
  `DisabledServices` defaults or retired badge).

---

## Part E — Runtime functional verification (2026-12-04, this Windows machine)

Motivation: surface parity ≠ working UX/logic. This pass actually RAN things:
live provider sweep, full regress suite, real Win32 clipboard probe, and a
real app launch — which surfaced two genuine runtime bugs (both fixed below).

### E.1 Environment

This machine had **no `.venv` and no PySide6** — created `.venv`, installed
`requirements.txt` + `PySide6`. Native QTranslate is installed and RUNNING at
`C:\Program Files (x86)\QTranslate\QTranslate.exe` (PID observed) — relevant
below.

### E.2 Live provider sweep — `tests/live_providers.py` → **28/31 LIVE-OK**

| Result | Checks |
|---|---|
| LIVE-OK | google.translate, google.tts, deepl.detect, baidu.detect+suggest, yandex.translate, bing.translate, youdao.translate_web+dictionary, naver detect/translate/dict/tts, dict.oxford/lingvo/urban/wikipedia/multitran, reverso.translate+lookup+svc.translate, mymemory.translate, yandex_web.translate, commons_images.search, google_spell.check, spell.google_suggest, spell.yandex_spell, google_dict.lookup |
| DEAD | `deepl.translate` — free endpoint rate-limited (provider-side; official key absent) |
| DEAD | `mozhi.translate` — HTTP 500 from instance (provider-side) |
| EMPTY | `dict.wordreference` — no result for probe (headless fallback needs playwright) |

Consistent with `tests/LIVE_RESULTS.md` / HANDOFF §0 (28/31). Provider logic
that answers does answer correctly — the failures are upstream-side, not port
bugs. **Lingvo recovered** since the Nov outage notes.

### E.3 Full suite — `tools/run_suites.py` → **198 suites, 2 failed (477s)**

Both failures are **environment-dependent, not port bugs**:

- `regress_theme_all.py` — hardcodes "installer ships 8 themes" but reads the
  *installed* `C:\Program Files (x86)\QTranslate\Themes` which now has **16**
  (native was installed/upgraded since the test was written). Stale
  expectation; test should pin the bundled assets dir, not the live install.
- `ui_match.py :: babylon-error-path` — the live leg only runs when a native
  install exists (`HAVE_NATIVE`); now it does, and
  `engine.translate("babylon", ...)` returned
  `no provider answered (transient-network): babylon` — reproduced directly.
  **Root cause found:** `reliability.Budget.total_budget = 10.0`s is shared
  across the WHOLE fallback route; babylon's dead endpoint burns the entire
  budget on its own timeout, so `budget.expired()` stops the loop before any
  fallback provider (google, microsoft, …) is tried. One dead/slow provider
  starves the entire chain — a port-side design defect vs upstream's
  per-provider `withTimeoutOrNull`. **Fix candidate:** per-provider attempt
  slice of the budget, or guarantee ≥1 fallback attempt after the requested
  provider fails. Tracked as new gap — add to Part C/D if confirmed desired.

### E.4 Real Win32 clipboard — `tests/verify_win_clipboard.py` → **17/17 PASS**

Multi-format snapshot/restore byte-exact on the live clipboard.

### E.5 App launch smoke — found & fixed TWO real bugs

Launched `start_qt.py` for real (offscreen) while the native app ran:

1. **Single-instance false positive (FIXED).** `_default_find` matched the
   *native* app's window — both its `QTranslate_ApplicationWindow` class AND
   its "QTranslate" caption — so the port refused to start whenever native
   was running. Fix: `qtranslate/single_instance.py::_window_is_this_app`
   resolves the window's owning PID → `QueryFullProcessImageNameW` and only
   counts windows owned by this runtime (same exe image or any `python*`).
   Verified live: port now starts with native running; `regress_single_instance`
   extended (11 assertions) and green.

2. **Mouse hook OverflowError spam (FIXED).** `mouse_capture.py` called
   `CallNextHookEx`/`UnhookWindowsHookEx` with undeclared argtypes → ctypes
   defaults to `c_int` → every WH_MOUSE_LL event raised
   `OverflowError: int too long to convert` inside the callback (thousands of
   "Exception ignored" tracebacks per session; hook chaining skipped). Fix:
   declared `restype`/`argtypes` (`c_void_p, c_int, WPARAM, LPARAM` /
   `c_void_p`). Verified live: hook installs, real `mouse_event`/`SetCursorPos`
   events processed with zero exceptions; `regress_mouse_capture*` +
   `regress_oleacc_contract` green.

### E.6 Cannot be verified headless — manual checklist for the user

These need a real interactive session (real input devices / visible desktop):

- [ ] Global hotkey (Ctrl+Q etc.) actually fires popup on this machine
- [ ] Selection capture end-to-end: select text in another app → translate
- [ ] Mouse modes SHOW_ICON / TRANSLATE / TRANSLATE_AND_READ with real drags
- [ ] Double-Ctrl opens main window
- [ ] Popup renders + idle-hide + click-outside + pin on real display
- [ ] Tray icon menu works; close-to-tray behavior
- [ ] OCR snip region capture on real screen
- [ ] TTS actually produces audible audio (BASS path on Windows)
- [ ] Document translation dialog end-to-end (docx/pdf/srt)
- [ ] Options pages: every setting writes through and persists after restart
- [ ] Comparison mode shows all provider rows live
- [ ] History save/recall/favorite 4th slot (see C1/D0.1)
- [ ] Extension loading from `examples/extensions/` appears in UI

### E.7 Runtime verdict summary

| Layer | Verdict |
|---|---|
| Provider network logic | WORKS — 28/31 live, failures provider-side |
| Core engine/reliability | WORKS (suites green; babylon fallback question open) |
| Clipboard/capture Win32 | WORKS after today's 2 fixes |
| Qt UI logic | WORKS offscreen (suites); visual/interactive = manual checklist |
| Config/migration/secrets | WORKS (suites + live secrets round-trip per HANDOFF) |
| Single-instance | WAS BROKEN vs native install — fixed |
| Mouse hook chaining | WAS BROKEN (exception per event) — fixed |

---

## Appendix — file map for the port targets

| Upstream (`.tmp/QTranslate`) | Port target (`qtranslate/`) |
|---|---|
| `plugins/common/*` (ApiConfig, HttpJson, RequestPacer, LanguageMapper) | `session.py`, `services/*.py` shared helpers (consider `services/_common.py`) |
| `plugins/google-services/google/*` | `google_translate.py`, `google_spell.py`, `google_dict.py`, `services/ocr.py`, `dict_render.py` |
| `plugins/bing-services/bing/*` | `microsoft.py`, `session.py`, `bing_spell.py`, tts path |
| `plugins/deepl-services/deepl/*` | `deepl.py` |
| `plugins/mymemory-services/mymemory/*` | `mymemory.py` |
| `plugins/reverso-services/reverso/*` | `reverso.py` |
| `plugins/yandex-web-services/yandexweb/*` + `mozhi-services` | `yandex_web.py`, `mozhi.py` |
| `plugins/libretranslate-services/*` | `libretranslate.py`, `document.py` |
| `plugins/ai-services/ai/*` | `ai_translate.py`, `qt/options` AI page |
| `plugins/google-lens-services/*` | `examples/extensions/google_lens_ocr` or `services/ocr.py` |
| `plugins/csv-services/*` | `examples/extensions/csv_dictionary` |
| `plugins/wikimedia-reference/*` | `examples/extensions/wiktionary`, `services/commons_images.py` |
| `plugins/system-services/*` | `services/ocr.py`, `system_tts.py`, `system_spell.py`, `sapi.py`, `player.py` |
| `core/plugin/http/KtorHttpClient.kt` | `session.py` (`_net_open`, retry/Retry-After) |
| `core/workspace/translation/*` | `engine.py`, `reliability.py`, `qt/app.py` |
| `core/main/domain/usecase/*` | `qt/app.py` use-case methods, `services/ai_translate.py` |
| `core/settings/data/*` | `config.py`, `migrate.py` |
| `core/history/*` | `history.py`, `history_migrate.py`, `qt/history_window.py` |
| `core/updater/*` | `update_check.py`, `updater.py` |
| `ui-swing/.../clipboard/*`, `main/input/*` | `clipboard.py`, `selection.py`, `mouse_capture.py`, `sendkeys.py`, `exclusions.py` |
| `ui-swing/.../snippingtool/*` | `qt/ocr_pick.py` |
| `core/shared/notification/*` | `notify.py`, `qt/notify.py` |
| `core/ocr/*` | `services/ocr.py`, `qt/ocr_window.py` |
| `core/document/*` | `document.py`, `pdf_layout.py` |

---

## Implementation status (2026-12-04, all waves landed on origin/main)

- **W0** `f586f07` `8d22fe9`: per-provider timeout (no fallback starvation), mouse-hook ctypes argtypes, single-instance process-owner check, history 4-slot, prepareInputText `\r`.
- **W1** `443ae0a` `1226189` `51c5642`: DeepL rejected-key latch + Retry-After + UTF-16 chunker + header auth + api-free host; Google hedge + HedgeBudget; LibreTranslate batch + document `_SegmentRunner` (txt/srt/vtt/docx/pdf); Yandex->Mozhi fallback conditions; Reverso dict lookup; Wikipedia REST; strict semver updater.
- **W2** `e8de693`: rules re-translate (explicit-source target publish, AUTO keeps "auto", comparison gated on Compare preset), safeSummary 160 + generation fencing, spell/TTS lang resolution order, document batch 30s timeout + unreachable-batch fix.
- **W3** `33afb5d`: clipboard signature monitor (non-Windows), popup focus/blur idle restart. C8/C10/C11/C24/C32 verified at parity or documented divergence.
- **W4** `4a354e0`: AI profile resolution (-1/blank-inherit/UseDefault/presets/local-endpoint key rule), validate-all-before-write, error.code mapping, finish_reason=length, secrets-backed API keys.
- **Verify**: 200 suites / 2 env-only fails (theme count, provider_api_keys fixed->now ok); live sweep 27-28/31 LIVE-OK (provider-side DEAD: deepl rate-limit, mozhi 500, wordreference empty, transient reverso 403). App launches clean; no stray processes.
