"""1:1 port of Services/Google Translate/Service.js (SERVICE_ID=1).

Covers the whole file: serviceHeader/Host/Link, tk(), detect
request/response, translate request/response (incl. the `dt=bd`
dictionary branch), getSourceLanguage, listen request,
SupportedLanguages. Live behavior (gtx + dict-chrome-ex fallback)
verified 2026-10-07.
"""
import json
import queue
import random
import sys
import threading
import time
import urllib.parse
import urllib.request
from qtranslate import common

from qtranslate.common import (
    MAX_URI_LEN,
    NL2,
    Capability,
    HttpMethod,
    ServiceHeader,
    code_from_language,
    encode_uri_param,
    get_header,
    is_language,
    js_number,
    language_from_code,
    limit_source,
    parse_json_lenient,
    add_option,
    Options,
)

SERVICE_ID = 1
SERVICE_NAME = "Google"

SUPPORTED_LANGS = [
    -1, "auto", "af", "az", "sq", "ar", "hy", "eu", "be", "bg", "ca",
    "zh-CN", "zh-TW", "hr", "cs", "da", "nl", "en", "et", "fi", "tl",
    "fr", "gl", "de", "el", "ht", "iw", "hi", "hu", "is", "id", "it",
    "ga", "ja", "ka", "ko", "lv", "lt", "mk", "ms", "mt", "no", "fa",
    "pl", "pt", "ro", "ru", "sr", "sk", "sl", "es", "sw", "sv", "th",
    "tr", "uk", "ur", "vi", "cy", "yi", "eo", "hmn", "la", "lo", "kk",
    "uz", "si", "tg", "te", "km", "mn", "kn", "ta", "mr", "bn", "tt",
]

HOST = "https://translate.google.com"


def service_header() -> ServiceHeader:
    return ServiceHeader(
        1, "Google",
        "Google's free online language translation service instantly "
        "translates text and web pages." + NL2 + service_host() + NL2 +
        "© 2020 Google",
        Capability.TRANSLATE | Capability.DETECT_LANGUAGE | Capability.LISTEN)


def service_host() -> str:
    return ("https://translate.google."
            + (Options.get("PreferredDomain")
               or Options.get("GoogleDomain") or "com"))


def service_link(text="", sl="auto", tl="en") -> str:
    from qtranslate.common import encode_get_param, format_q
    h = service_host() + "/"
    if text:
        if isinstance(sl, int):
            sl = code_from_language(sl, SUPPORTED_LANGS)
        elif not is_language(language_from_code(sl, SUPPORTED_LANGS),
                             SUPPORTED_LANGS):
            sl = "auto"
        if isinstance(tl, int):
            tl = code_from_language(tl, SUPPORTED_LANGS)
        h += format_q("#{0}/{1}/{2}", sl, tl, encode_get_param(text))
    return h


def _lang_code(idx_or_code) -> str:
    if isinstance(idx_or_code, int):
        return code_from_language(idx_or_code, SUPPORTED_LANGS)
    return idx_or_code


def _b(a: int, b: str) -> int:
    for d in range(0, len(b) - 2, 3):
        c = b[d + 2]
        c = (ord(c) - 87) if "a" <= c else int(c)
        c = (a >> c) if b[d + 1] == "+" else (a << c) & 0xFFFFFFFF
        a = (a + c) & 0xFFFFFFFF if b[d] == "+" else a ^ c
    return a


def tk(text: str, tkk: str = "0.0") -> str:
    r"""Port of tk(a) in Service.js. tkk = Options.GoogleTkk (seed from page).

    The seed segments go through native's ``Number(c[i]) || 0``, so a
    non-numeric segment is ``NaN`` -> ``0`` rather than an error. Recovered
    text::

        for(var c=(Options.GoogleTkk||"0.0").split("."),h=Number(c[0])||0,...
            ...;a^=Number(c[1])||0;...

    A scraped TKK of ``"abc.def"`` (or ``"1e3.9"``) therefore signs with a
    0 seed, exactly like ``"0.0"``; the port used to raise ``ValueError``
    there. ``_js_number`` carries that rule (shared with Baidu's
    ``sign()``, which has the identical ``Number(g[i])||0``).
    """
    parts = tkk.split(".")
    h = js_number(parts[0])
    g = []
    e = 0
    while e < len(text):
        f = ord(text[e])
        if f < 128:
            # ASCII emits ONE byte and must NOT fall through to the
            # shared `g.append((f & 63) | 128)` below -- that appended a
            # stray continuation byte for every ASCII character (same
            # class of bug as Baidu's sign(), tests/regress_baidu_sign.py).
            g.append(f)
            e += 1
            continue
        if f < 2048:
            g.append((f >> 6) | 192)
        else:
            if 55296 == (f & 64512) and e + 1 < len(text) and 56320 == (ord(text[e + 1]) & 64512):
                f = 65536 + ((f & 1023) << 10) + (ord(text[e + 1]) & 1023)
                e += 1
                g.append((f >> 18) | 240)
                g.append(((f >> 12) & 63) | 128)
            else:
                g.append((f >> 12) | 224)
            g.append(((f >> 6) & 63) | 128)
        g.append((f & 63) | 128)
        e += 1
    a = h
    for d in g:
        a += d
        a = _b(a, "+-a^+6")
    a = _b(a, "+-3^+b+-f")
    a ^= js_number(parts[1]) if len(parts) > 1 else 0
    if a < 0:
        a = (a & 2147483647) + 2147483648
    a %= 1_000_000
    return f"{a}.{a ^ h}"


def _parse(resp) -> str:
    out = ""
    if resp and resp[0]:
        for seg in resp[0]:
            if seg and len(seg):
                out += seg[0] or ""
    return out


def get_source_language(resp) -> int:
    """Port of getSourceLanguage(a)."""
    from qtranslate.common import UNKNOWN_LANGUAGE
    if not resp or len(resp) < 9:
        return UNKNOWN_LANGUAGE
    a = resp[8]
    if a and len(a):
        return language_from_code(a[0][0], SUPPORTED_LANGS)
    return UNKNOWN_LANGUAGE


def detect(text: str):
    """Port of serviceDetectLanguageRequest/Response. Returns lang index."""
    from qtranslate.common import UNKNOWN_LANGUAGE
    text = limit_source(text)
    token = tk(text, Options.get("GoogleTkk", "0.0"))
    q = encode_uri_param(text)
    get = len(q) <= MAX_URI_LEN
    path = ("/translate_a/single?client=gtx&sl=auto&dt=ld&ie=UTF-8&oe=UTF-8"
            f"&tk={token}" + ("" if not get else f"&q={q}"))
    data = None if get else ("q=" + q).encode()
    req = urllib.request.Request(service_host() + path, data=data,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with common.http_open(req) as r:
        obj = parse_json_lenient(r.read().decode("utf-8"))
    return get_source_language(obj)


def detect_code(text: str) -> str:
    """``detect`` resolved to a language CODE string.

    ``detect`` returns the language *index* (native's ``languageFromCode``),
    which is only meaningful against THIS provider's table. The registry's
    detect chain has to hand back code strings -- the request's ``src`` is a
    code, and an index that reaches a provider adapter is read as that
    provider's own index (a different language, or an ``AttributeError`` when
    the adapter calls ``str.upper`` on it).

    Native stores the source as an index too (``FUN_0045fde8`` ->
    ``FUN_0046021c``), so this is the port's boundary conversion, not a
    change of meaning.
    """
    return code_from_language(detect(text), SUPPORTED_LANGS)


def _translate_response(obj, sl, tl):
    """Port of serviceTranslateResponse (translation + dt=bd dict branch).

    Returns `(translation, sl, tl, romanization)`. The 4th value is the
    `dt=rm` romanization — J7's phonetics source — which `translate()`
    requests and this parser has read since the first 1:1 port, but which
    the caller discarded until now.

    The slot is **index 3**, not index 2. Live shape for
    `client=gtx&sl=zh-CN&tl=en&dt=t&dt=rm` on `你好` (fetched 2026-10-10):

    ```json
    [[["Hello","你好",null,null,10],
      [null,null,null,"Nǐ hǎo"]]]
    ```

    Index 2 is `null` on the romanization segment; index 3 carries the
    string. Verified against the live endpoint for zh/ko/ja/ru and by
    isolating the `dt` values: `dt=rm` alone yields exactly one segment
    `[null,null,null,"Nǐ hǎo"]`, `dt=t` alone yields none.
    """
    from qtranslate.common import UNKNOWN_LANGUAGE
    b = ""
    g = ""
    if obj:
        f = obj[0] if len(obj) > 0 else None
        if f:
            for d, e in enumerate(f):
                if e and len(e):
                    b += e[0] or ""
                    # native reads the romanization slot off the LAST segment
                    if d == len(f) - 1 and len(e) > 3:
                        g = e[3] or ""
        if len(obj) > 1 and obj[1]:
            for e in obj[1]:
                if e and len(e) >= 3:
                    b += NL2 + e[0] + ":"
                    for k in e[2]:
                        if len(k) > 1:
                            b += "\n    " + k[0]
                            if k[1] and len(k[1]):
                                b += " (" + ", ".join(k[1]) + ")"
        if isinstance(sl, int) and not is_language(sl, SUPPORTED_LANGS):
            sl = get_source_language(obj)
    return b, sl, tl, g


_TKK_CACHE = ("", 0.0)  # (tkk, fetched_at) — native caches hourly
_TKK_START = "_ctkk='"   # native DAT_0051d57c (FUN_0040FB54 primary)
_TKK_START_ALT = "TKK='"  # native DAT_0051d5c4 (fallback marker)
_TKK_END = "';"          # native DAT_0051d58c (shared end marker)
_TKK_URL = "/translate_a/element.js"  # native literal (FUN_0040fec9 path)


def _tkk_slice(js: str) -> str:
    """Slice the tkk between native markers.

    FUN_0040FB54 builds a CString from 8 bytes at DAT_0051d57c (the wide
    chars `_ctkk='`), then at DAT_0051d5c4 (`TKK='`) — sharing the end marker
    `';` at DAT_0051d58c. It calls FUN_0040fec9 with each marker pair, and
    retries with the alternate start marker when the primary slice comes back
    empty (the `*(int *)(DAT_00549774 + -0xc) == 0` guard in the decompile).
    """
    for start in (_TKK_START, _TKK_START_ALT):
        begin = js.find(start)
        if begin < 0:
            continue
        begin += len(start)
        end = js.find(_TKK_END, begin)
        if end < 0:
            continue
        token = js[begin:end]
        if token:
            return token
    return ""


def refresh_tkk(force: bool = False) -> str:
    """Port of FUN_0040FB54 → FUN_0040FEC9 (GoogleTkk seed pipeline).

    GET https://translate.google.<domain>/translate_a/element.js, slice the TKK
    between the native marker pair, cache hourly (native keys its cache on the
    calendar hour, `DAT_0054977c != local_20.wHour`). Returns the "a.b"-style
    token, or "0.0" on failure (native defaults to 0.0 until the fetch works).
    """
    import time
    global _TKK_CACHE
    now = time.time()
    if not force and _TKK_CACHE[0] and now - _TKK_CACHE[1] < 3600:
        return _TKK_CACHE[0]
    url = service_host() + _TKK_URL
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0"})
        with common.http_open(req) as r:
            js = r.read().decode("utf-8", "replace")
    except Exception:
        return _TKK_CACHE[0] or "0.0"
    tkk = _tkk_slice(js) or "0.0"
    _TKK_CACHE = (tkk, now)
    try:
        Options["GoogleTkk"] = tkk
    except Exception:
        pass
    return tkk


# ------------------------------------------------------------------ J7
# dt=rm romanization — the phonetics field for `qtranslate/phonetics.py`
# (J7, FUN_0042ED3F's `entry[5]`).
#
# Native carries it in the result struct at index 5. Until 2026-10-10 the port
# carried it in THIS GLOBAL, which was a documented stopgap: the `_t_*` adapter
# contract is a bare `str`, so the only channel back to `app._phonetics()` was
# module state. That global was a real bug surface, not merely inelegant —
# a second thread, or a later unrelated translate, could read a value this call
# never produced, and the fallback path had to remember to clear it by hand.
#
# The channel now is EXPLICIT: `translate()` takes an optional mutable sink
# (`out`) and writes the romanization there, and the caller keeps the same
# value for precisely the call it made. The global is gone from the production
# path. `set_romanization`/`get_romanization` survive for the one caller that
# genuinely has no out-parameter to offer — `tests/regress_google_romanization.py`,
# which pins the 429 fallback's clear-on-absence behavior at the accessor level
# — and they are marked as a test seam rather than left looking like the design.
_ROMANIZATION = [""]


def set_romanization(value: str | None) -> None:
    """Record the `dt=rm` romanization — TEST SEAM, not the production path.

    Kept because the romanization suite pins the fallback's clear-on-absence
    through the accessors. The production channel is `translate(..., out=...)`.
    """
    _ROMANIZATION[0] = value or ""


def get_romanization() -> str:
    """The last romanization seen ("" when none, or after a reset)."""
    return _ROMANIZATION[0]


def translate(text: str, sl: str = "auto", tl: str = "en", tkk: str = "0.0",
             out: list | None = None) -> str:
    """Port of serviceTranslateRequest + serviceTranslateResponse.

    Primary: original client=gtx + tk token. Fallback: dict-chrome-ex
    (no token needed) when Google rate-limits gtx (HTTP 429).

    ``out``, when given, is a one-element mutable sink: `translate` writes the
    `dt=rm` romanization to `out[0]` ("" when none), so a caller that passes a
    fresh `[""]` gets exactly this call's value and no earlier call's — see the
    module comment above on why this replaced the module global. It is a `list`
    rather than a return value because the `_t_*` contract that
    `reliability.FallbackRouter` calls is a bare `str`, and widening that would
    mean editing every provider table entry and the retry loop.
    """
    import urllib.error
    # plugins/google-services GoogleTranslatorService: when a Cloud
    # Translation API key is configured (General.GoogleTranslateApiKey),
    # the official v2 endpoint is tried first; any failure falls
    # through to the unofficial gtx path below.
    api_key = _google_api_key()
    if api_key:
        try:
            return _official_translate(text, sl, tl, api_key)
        except Exception:
            pass
    if tkk == "0.0":
        tkk = Options.get("GoogleTkk", "0.0")
    text = limit_source(text)
    token = tk(text, tkk)
    q = encode_uri_param(text)
    get = len(q) <= MAX_URI_LEN
    hl = Options.get("LanguageCode", "en")
    path = ("/translate_a/single?client=gtx&sl={}&tl={}&hl={}"
            "&dt=bd&dt=t&dt=ld&dt=rm&ie=UTF-8&oe=UTF-8&tk={}").format(
                sl, tl, hl, token)
    if get:
        path += "&q=" + q
        data = None
    else:
        data = ("q=" + q).encode()
    primary_req = urllib.request.Request(
        service_host() + path, data=data,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                 "Accept": "*/*", "Accept-Language": "en-US;q=0.8,en;q=0.6"})
    fb_req = urllib.request.Request(
        service_host() + ("/translate_a/single?client=dict-chrome-ex"
                          "&sl={}&tl={}&dt=t&q={}").format(sl, tl, q),
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})

    class _Fatal(Exception):
        """A primary failure the fallback cannot fix -- upstream's
        suppressesFallback (a deterministic 4xx, not throttling)."""

    def _primary_call(permit):
        """-> text; records ENDPOINT_HEALTH exactly once; raises."""
        try:
            with common.http_open(primary_req) as r:
                obj = parse_json_lenient(r.read().decode("utf-8"))
                b, _, _, g = _translate_response(obj, sl, tl)
                # J7's phonetics source: `dt=rm` romanization reported
                # through the caller's sink, not module state.
                if out is not None:
                    out[0] = g or ""
                else:
                    set_romanization(g)
                ENDPOINT_HEALTH.record_success(permit)
                return b
        except urllib.error.HTTPError as e:
            if e.code == 429:
                ENDPOINT_HEALTH.record_failure(
                    permit, rate_limited=True,
                    retry_after=(getattr(e, "headers", None) or {})
                    .get("Retry-After"))
            elif e.code >= 500:
                ENDPOINT_HEALTH.record_failure(permit)
            else:
                ENDPOINT_HEALTH.release(permit)
                raise _Fatal(e)
            raise
        except Exception:
            # Network/parse failures are endpoint-transient upstream too:
            # they feed the breaker and still fall back below.
            ENDPOINT_HEALTH.record_failure(permit)
            raise

    def _fallback_call():
        # The dict-chrome-ex fallback sends no `dt=rm`, so it yields no
        # romanization. Clear the channel rather than leave a previous
        # value in place: the sink contract is "this call's value", and
        # the fallback IS this call.
        if out is not None:
            out[0] = ""
        else:
            set_romanization("")
        with common.http_open(fb_req) as r:
            return _parse(parse_json_lenient(r.read().decode("utf-8")))

    def _fallback_first():
        """hedgeBudget.prefersFallbackNow(): fallback alone, then the
        slow primary only if the fallback cannot serve -- an unreachable
        fallback can never fail a request the primary could have served."""
        try:
            return _fallback_call()
        except Exception as fb_err:
            permit = ENDPOINT_HEALTH.try_acquire()
            if permit is None:
                raise fb_err
            try:
                res = _primary_call(permit)
            except _Fatal as f:
                raise f.args[0]
            HEDGE_BUDGET.record_fallback_unusable()
            return res

    # GoogleTranslatorService.translateWithUnofficialAPI: the fallback
    # exists for a throttled primary, so reaching it only after the
    # primary's whole timeout defeats it. The two paths run against a
    # hedge budget instead of strictly one after the other.
    if HEDGE_BUDGET.prefers_fallback_now():
        return _fallback_first()

    # GoogleEndpointHealth port: an open circuit skips the throttled
    # primary entirely; the dict-chrome-ex fallback serves instead.
    permit = ENDPOINT_HEALTH.try_acquire()
    if permit is None:
        return _fallback_call()

    if permit[1]:
        # Half-open probe: never raced -- hedging it would cancel the
        # very answer the circuit is waiting for.
        try:
            return _primary_call(permit)
        except _Fatal as f:
            raise f.args[0]

    # Hedged race. The fallback waits for `armed` instead of starting
    # with the primary, so an ordinary request still costs one call.
    results = queue.Queue()
    armed = threading.Event()

    def _unwrap(e):
        return e.args[0] if isinstance(e, _Fatal) else e

    def _primary_thread():
        try:
            results.put(("p", _primary_call(permit), None))
        except _Fatal as f:
            results.put(("p", None, f))
        except Exception as e:
            results.put(("p", None, e))

    def _fallback_thread():
        armed.wait()
        try:
            results.put(("f", _fallback_call(), None))
        except Exception as e:
            results.put(("f", None, e))

    threading.Thread(target=_primary_thread, daemon=True).start()
    threading.Thread(target=_fallback_thread, daemon=True).start()

    try:
        tag, val, err = results.get(timeout=PRIMARY_HEDGE_S)
    except queue.Empty:
        tag = None   # primary missed the hedge budget

    if tag == "p" and err is None:
        # Answered inside the budget.
        HEDGE_BUDGET.record_primary_answered()
        return val
    if tag == "p":
        # Failed inside the budget. A suppressesFallback error is
        # returned as-is -- the other host cannot fix it; anything else
        # arms the fallback and takes its answer.
        if isinstance(err, _Fatal):
            raise _unwrap(err)
        perr = err
        armed.set()
        _, val, err = results.get()
        if err is None:
            return val
        raise perr

    # Primary missed the budget: arm the fallback and take whichever
    # path answers first.
    armed.set()
    tag, val, err = results.get()
    if tag == "p":
        if err is None:
            return val
        # Primary failed first -> the fallback's answer decides.
        perr = err
        _, val, ferr = results.get()
        if ferr is None:
            return val
        raise _unwrap(perr)
    if err is None:
        # A primary answer already in hand wins over the fallback's,
        # so a slow primary that did answer is never discarded.
        try:
            while True:
                t2, v2, e2 = results.get_nowait()
                if t2 == "p":
                    if e2 is None:
                        return v2
                    break
        except queue.Empty:
            pass
        # The fallback served while the primary was too slow: a fact
        # about this service's patience, not the endpoint -- noted
        # privately, never recorded on the shared circuit.
        HEDGE_BUDGET.record_miss()
        return val
    # Fallback failed first -> the primary's answer decides.
    _, val, perr = results.get()
    if perr is None:
        return val
    raise _unwrap(perr)


class _GoogleEndpointHealth:
    """Port of GoogleEndpointHealth.kt -- synchronous.

    The unofficial primary host throttles intermittently; while the
    circuit is open callers skip it entirely and use the fallback, so a
    throttled endpoint never costs a request timeout per call. Shared
    by the translator and the spell checker (google_spell consults the
    same singleton), like upstream.
    """

    FAILURE_THRESHOLD = 2
    BASE_COOLDOWN_MS = 2_000
    MAX_COOLDOWN_MS = 60_000
    MAX_DOUBLINGS = 5
    JITTER_MS = 1_000

    def __init__(self, clock=None, jitter=None):
        self._lock = threading.Lock()
        self._clock = clock or (lambda: time.time() * 1000)
        self._jitter = jitter or (lambda: random.randint(0,
                                                        self.JITTER_MS))
        self._healthy = True
        self._generation = 0
        self._failures = 0
        self._open_count = 0
        self._open_until = 0.0
        self._probe_in_flight = False

    def try_acquire(self):
        """-> (generation, is_probe) permit, or None -> use fallback."""
        with self._lock:
            if self._healthy:
                return (self._generation, False)
            if (self._clock() >= self._open_until
                    and not self._probe_in_flight):
                self._healthy = False
                self._probe_in_flight = True
                return (self._generation, True)
            return None

    def record_success(self, permit):
        gen, is_probe = permit
        with self._lock:
            if gen != self._generation:
                return
            if is_probe:
                self._healthy = True
                self._failures = 0
                self._open_count = 0
                self._open_until = 0.0
                self._probe_in_flight = False
                self._generation += 1
            else:
                self._failures = 0

    def record_failure(self, permit, rate_limited=False,
                       retry_after=None):
        gen, is_probe = permit
        with self._lock:
            if gen != self._generation:
                return
            if is_probe:
                self._open_cooldown(retry_after)
                return
            self._failures += 1
            if rate_limited or self._failures >= self.FAILURE_THRESHOLD:
                self._open_cooldown(retry_after)

    def release(self, permit):
        """A permit that produced no outcome (e.g. cancelled request)."""
        gen, is_probe = permit
        with self._lock:
            if gen != self._generation or not is_probe:
                return
            self._probe_in_flight = False
            self._open_until = self._clock() + self._cooldown(None)
            self._generation += 1

    def _open_cooldown(self, retry_after):
        self._open_count += 1
        self._open_until = self._clock() + self._cooldown(retry_after)
        self._probe_in_flight = False
        self._generation += 1

    def _cooldown(self, retry_after):
        backoff = self.BASE_COOLDOWN_MS
        for _ in range(min(self._open_count - 1, self.MAX_DOUBLINGS)):
            backoff = min(backoff * 2, self.MAX_COOLDOWN_MS)
        retry_ms = None
        try:
            if retry_after is not None:
                retry_ms = max(0, int(retry_after)) * 1000
        except (TypeError, ValueError):
            retry_ms = None
        if retry_ms is not None:
            return max(retry_ms, backoff)
        return backoff + self._jitter()


# Shared by translate() and google_spell.check() -- see the class
# docstring; upstream shares one tracker between both services.
ENDPOINT_HEALTH = _GoogleEndpointHealth()


PRIMARY_HEDGE_S = 2.0   # GoogleTranslatorService.PRIMARY_HEDGE_MILLIS


class _GoogleHedgeBudget:
    """Port of GoogleTranslatorService.HedgeBudget.

    "The primary did not answer within the hedge budget" is NOT a
    primary failure: the host answers, only later than this service is
    willing to wait. Recording it on the shared ENDPOINT_HEALTH circuit
    would take every other consumer down with it -- and google_spell
    has no second host. So the translator keeps its own bounded note:
    after MISS_THRESHOLD consecutive misses the fallback is asked first
    for DIRECT_FALLBACK_S, then the primary is re-probed hedged as
    usual. A primary answer inside the budget, or a fallback that
    cannot serve, clears the note.
    """

    MISS_THRESHOLD = 2
    DIRECT_FALLBACK_S = 30.0   # DIRECT_FALLBACK_MILLIS

    def __init__(self, clock=None):
        self._clock = clock or time.monotonic
        self._lock = threading.Lock()
        self._misses = 0
        self._direct_until = 0.0

    def prefers_fallback_now(self):
        with self._lock:
            return (self._misses >= self.MISS_THRESHOLD
                    and self._clock() < self._direct_until)

    def record_primary_answered(self):
        self._clear()

    def record_fallback_unusable(self):
        self._clear()

    def record_miss(self):
        with self._lock:
            self._misses += 1
            if self._misses >= self.MISS_THRESHOLD:
                self._direct_until = self._clock() + self.DIRECT_FALLBACK_S

    def _clear(self):
        with self._lock:
            self._misses = 0
            self._direct_until = 0.0


# Private to this service, like upstream -- never touches ENDPOINT_HEALTH.
HEDGE_BUDGET = _GoogleHedgeBudget()


def _google_api_key() -> str:
    """The plugins/google-services ``translateApiKey`` secret
    (secrets.json ``google.translateApiKey``; legacy
    ``General.GoogleTranslateApiKey`` is migrated there by
    config.load and read only as a fallback). Optional Cloud
    Translation quota."""
    try:
        from qtranslate import config as _C
        from qtranslate import secrets as _S
        legacy = str((_C.load() or {}).get("General", {})
                     .get("GoogleTranslateApiKey", "") or "")
        return _S.stored_or_legacy(_S.GOOGLE_TRANSLATE_API_KEY, legacy)
    except Exception:
        return ""


def _official_translate(text: str, sl: str, tl: str, api_key: str) -> str:
    """GoogleTranslatorService.translateWithOfficialAPI:
    POST translation.googleapis.com/language/translate/v2 with the
    key in the ``x-goog-api-key`` header -- never the ``?key=``
    query, which leaks into logs/proxies/crash reports.
    ``source`` is omitted for auto (the API rejects "auto")."""
    body = {"q": text, "target": tl, "format": "text"}
    if sl and sl != "auto":
        body["source"] = sl
    req = urllib.request.Request(
        "https://translation.googleapis.com/language/translate/v2",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json; charset=utf-8",
                 "x-goog-api-key": api_key})
    with common.http_open(req) as r:
        obj = json.loads(r.read().decode("utf-8"))
    translations = ((obj.get("data") or {}).get("translations")) or []
    if not translations:
        raise ValueError("no translation in official response")
    return translations[0].get("translatedText") or ""


def listen_url(text: str, lang: str = "en", slow: bool = False) -> str:
    """Port of serviceListenRequest (returns the mp3 URL, no fetch)."""
    from qtranslate.common import encode_get_param
    url = ("/translate_tts?ie=UTF-8&q={0}&tl={1}&client=gtx&tk={2}".format(
        encode_get_param(text), _lang_code(lang), tk(text)))
    if slow:
        url += "&ttsspeed=0.24"
    return service_host() + url


if __name__ == "__main__":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    text = sys.argv[1] if len(sys.argv) > 1 else "Hello world"
    tl = sys.argv[2] if len(sys.argv) > 2 else "vi"
    print("tk:", tk(text))
    print("translation:", translate(text, "auto", tl))
