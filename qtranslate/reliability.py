"""Reliability layer — classification, bounded retry, fallback, provider health.

Phase 1 of docs/IMPLEMENTATION_PLAN.md. Reliability is a Core concern (D15):
providers stay dumb, this module holds the policy. It imports neither tkinter
nor any Win32 binding, so Phase 4's platform-absence tests run it unchanged.

Design source: docs/RELIABILITY.md.

  §2 taxonomy  -> ErrorKind + classify()
  §3 retries   -> RetryPolicy + run_provider() (one shared budget, Retry-After
                  honored, never past the budget)
  §5 fallback  -> FallbackRouter (preserves the request, transparent about who
                  answered, follows ServicesOrder, skips dead providers)
  §6 health    -> HealthTracker (healthy/degraded/unavailable/unsupported)
  §7 logs      -> Failure.log_line() + the on_event callbacks. `fell_back` is
                  set by FallbackRouter, which is the only part that knows
                  whether the route actually continued. The composed line is
                  written by the process-wide log sink (`set_log_sink`), so
                  the "which layer failed, which provider, what Core did"
                  report is answerable from a file.

No network I/O happens here: the call, the sleep and the clock are injected,
so tests run offline and deterministically.
"""
from __future__ import annotations

import dataclasses
import datetime
import email.utils
import enum
import errno
import os
import re
import socket
import time

from qtranslate.core import Result  # noqa: F401  (re-exported public name)


class ErrorKind(enum.Enum):
    """The nine kinds of RELIABILITY.md §2, and nothing else."""

    TRANSIENT_NETWORK = "transient-network"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate-limited"
    AUTH_EXPIRED = "auth-expired"
    UNSUPPORTED_PAIR = "unsupported-pair"
    MALFORMED_RESPONSE = "malformed-response"
    PROVIDER_DEAD = "provider-dead"
    CONFIG_ERROR = "config-error"
    USER_NETWORK_DOWN = "user-network-down"


# §2: kinds that justify another attempt on the same provider.
RETRYABLE = frozenset({
    ErrorKind.TRANSIENT_NETWORK,
    ErrorKind.TIMEOUT,
    ErrorKind.RATE_LIMITED,
    ErrorKind.AUTH_EXPIRED,
})

# §5: no useful fallback target exists — surface to the user instead.
NO_FALLBACK = frozenset({ErrorKind.CONFIG_ERROR, ErrorKind.USER_NETWORK_DOWN})

# Kinds whose repetition across providers means the user's own link is down.
NETWORK_LEVEL = frozenset({ErrorKind.TRANSIENT_NETWORK, ErrorKind.TIMEOUT})

_STATUS_KINDS = {
    400: ErrorKind.MALFORMED_RESPONSE,
    401: ErrorKind.AUTH_EXPIRED,
    403: ErrorKind.AUTH_EXPIRED,
    404: ErrorKind.PROVIDER_DEAD,
    410: ErrorKind.PROVIDER_DEAD,
    422: ErrorKind.MALFORMED_RESPONSE,
    429: ErrorKind.RATE_LIMITED,
}
_RETRYABLE_STATUS_KINDS = frozenset({
    ErrorKind.TRANSIENT_NETWORK, ErrorKind.RATE_LIMITED,
    ErrorKind.AUTH_EXPIRED,
})


def _status_kind(code: int) -> ErrorKind | None:
    if code in _STATUS_KINDS:
        return _STATUS_KINDS[code]
    if 500 <= code <= 599:
        # A 502/503/504 is usually transient; a bare 500 means the endpoint
        # exists but is broken, which still deserves one retry, not death.
        return ErrorKind.TRANSIENT_NETWORK
    return None


_REASON_KINDS = (
    # TLS/cert failures are an endpoint that is gone, not a flaky connection.
    ("certificate", ErrorKind.PROVIDER_DEAD),
    ("ssl", ErrorKind.PROVIDER_DEAD),
    ("timed out", ErrorKind.TIMEOUT),
    ("timeout", ErrorKind.TIMEOUT),
    ("network is down", ErrorKind.USER_NETWORK_DOWN),
    ("getaddrinfo", ErrorKind.TRANSIENT_NETWORK),
    ("name or service not known", ErrorKind.TRANSIENT_NETWORK),
    ("nodename nor servname", ErrorKind.TRANSIENT_NETWORK),
    ("temporary failure in name resolution", ErrorKind.TRANSIENT_NETWORK),
    ("connection reset", ErrorKind.TRANSIENT_NETWORK),
    ("connection refused", ErrorKind.TRANSIENT_NETWORK),
    ("connection aborted", ErrorKind.TRANSIENT_NETWORK),
    ("broken pipe", ErrorKind.TRANSIENT_NETWORK),
    ("no route to host", ErrorKind.TRANSIENT_NETWORK),
    ("network is unreachable", ErrorKind.TRANSIENT_NETWORK),
    ("proxy", ErrorKind.CONFIG_ERROR),
)

# OSError errno -> kind, for stdlib-level failures that carry no HTTP status.
# ``*_KINDS`` lookups use .get() so a platform that lacks a member still works.
_ERRNO_KINDS = {
    errno.ECONNRESET: ErrorKind.TRANSIENT_NETWORK,
    errno.ECONNABORTED: ErrorKind.TRANSIENT_NETWORK,
    errno.EPIPE: ErrorKind.TRANSIENT_NETWORK,
    errno.EHOSTUNREACH: ErrorKind.TRANSIENT_NETWORK,
    errno.ENETUNREACH: ErrorKind.TRANSIENT_NETWORK,
    errno.ENETDOWN: ErrorKind.USER_NETWORK_DOWN,
    errno.ETIMEDOUT: ErrorKind.TIMEOUT,
}


def _exception_status(exc: BaseException) -> int | None:
    code = getattr(exc, "code", None)
    if not isinstance(code, int) or isinstance(code, bool):
        return None
    return code


def _retry_after_seconds(exc: BaseException) -> float | None:
    headers = getattr(exc, "headers", None)
    get = getattr(headers, "get", None)
    if get is None:
        return None
    return parse_retry_after(get("Retry-After"))


def _error_retry_after(exc: BaseException):
    """The Retry-After hint carried ON the error (.tmp's
    ``ServiceError.RateLimitError.retryAfterSeconds``).

    ``session._net_open`` stamps ``exc.retry_after_seconds`` on every 429
    it raises (delta-seconds or a future HTTP-date -> whole seconds,
    capped at 600; past-date/absent/negative -> None). Errors that never
    crossed that funnel (test doubles, foreign exceptions) fall back to
    the header parse with the same "past date means unset" rule --
    ``parse_retry_after`` floors a past date at 0.0 for SLEEP purposes,
    which is not the same contract as the error hint.
    """
    hint = getattr(exc, "retry_after_seconds", None)
    if hint is not None:
        return hint
    try:
        from qtranslate import session as _S
        return _S._retry_after_seconds(exc)
    except Exception:
        secs = _retry_after_seconds(exc)
        return secs if secs and secs > 0 else None


def classify(exc: BaseException | None, *, status: int | None = None) -> ErrorKind:
    """Put a provider failure into exactly one kind from §2.

    Total and raise-free: an unrecognized exception becomes MALFORMED_RESPONSE
    rather than a bucket the router cannot act on.

    Message text is consulted before ``errno`` because urllib surfaces the
    failure as ``URLError.reason`` (an OSError whose ``strerror`` names the
    cause), and errno values for the same condition differ per platform.
    """
    if status is None:
        status = _exception_status(exc if exc is not None else None)
    if status is not None:
        kind = _status_kind(status)
        if kind is not None:
            return kind

    if exc is None:
        return ErrorKind.MALFORMED_RESPONSE
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return ErrorKind.TIMEOUT
    if isinstance(exc, ValueError):
        return ErrorKind.MALFORMED_RESPONSE

    reason = getattr(exc, "reason", None)
    text = str(reason if reason is not None else exc).lower()
    for needle, kind in _REASON_KINDS:
        if needle in text:
            return kind

    if isinstance(exc, socket.gaierror):
        return ErrorKind.TRANSIENT_NETWORK
    if isinstance(exc, OSError):
        return _ERRNO_KINDS.get(exc.errno, ErrorKind.TRANSIENT_NETWORK)
    return ErrorKind.MALFORMED_RESPONSE


def parse_retry_after(value) -> float | None:
    """Seconds from a Retry-After header: delta-seconds or an HTTP-date (§3).

    ``Retry-After``'s delta-seconds form is an **integer** grammar per
    RFC 7231 (`delta-seconds = 1*DIGIT`), and every real implementation
    reads it with an integer parse -- the port's host gets this behaviour
    from libcurl, whose strings sit in the recovered image at `1249348`
    (`"Retry-After:"` among the other header names it knows).

    A naive ``float(text)`` therefore accepts shapes no server legitimately
    sends and no client legitimately reads: ``"1e3"`` becomes 1000 seconds
    (a quarter-hour stall), ``"inf"`` and ``"nan"`` become unclampable
    specials, and ``"+5"``/``"  5 "`` become 5. Those are all rejected
    here; only digits, a whole-number float, or a date are accepted, and a
    float is truncated toward zero the way an integer parse would be.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return float(value) if value >= 0 else None
    if isinstance(value, float):
        # a whole float is a delta-seconds value; anything else is junk
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return float(int(value)) if value >= 0 else None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():                      # the RFC grammar, exactly
        return float(int(text))
    # A float-shaped value (e.g. from a test double or a lenient server)
    # is still honoured, but truncated -- and only when it is genuinely a
    # plain decimal, not scientific notation and not a signed special.
    try:
        secs = float(text)
    except ValueError:
        pass
    else:
        plain = re.fullmatch(r"\d+(?:\.\d+)?", text)
        if plain is None:                   # +5, -5, 1e3, inf, nan, hex...
            return None
        return float(int(secs)) if secs >= 0 else None
    try:
        when = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0.0, (when - now).total_seconds())


@dataclasses.dataclass(frozen=True)
class RetryPolicy:
    """Bounded retry inside one wall-clock budget shared by every provider.

    ``total_budget`` is the whole allowance for a translate attempt — §3: the
    user waits once, not once per provider.
    """

    total_budget: float = 10.0
    max_attempts: int = 3
    base_delay: float = 0.2
    max_delay: float = 0.8
    honor_retry_after: bool = True
    # Wall-clock cap for ONE provider's whole run (retries included) before
    # the router abandons it and moves to the next fallback. 0 = unbounded
    # (legacy; tests inject fake clocks and stay synchronous). Without a
    # cap a single dead endpoint can consume the entire shared budget on
    # its socket timeout and starve every fallback (found live 2026-12-04:
    # babylon's dead host burned all 10s, google was never tried).
    per_provider_timeout: float = 0.0

    def delay_for(self, attempt: int) -> float:
        """Exponential backoff, capped. ``attempt`` is 1-based."""
        if attempt < 1:
            return 0.0
        return min(self.base_delay * (2 ** (attempt - 1)), self.max_delay)


class Budget:
    """One shared deadline: every provider's retries draw from the same clock."""

    def __init__(self, total: float, clock=time.monotonic):
        self.total = float(total)
        self._clock = clock
        self._start = clock()

    @classmethod
    def start(cls, total: float, clock=time.monotonic) -> "Budget":
        return cls(total, clock)

    def consumed(self) -> float:
        return self._clock() - self._start

    def remaining(self) -> float:
        return max(0.0, self.total - self.consumed())

    def expired(self) -> bool:
        return self.remaining() <= 0


@dataclasses.dataclass(frozen=True)
class Failure:
    """One classified provider failure, as §7 diagnostics require.

    ``fell_back`` records whether the route continued past this failure to
    another provider. §7 requires it in the log line ("whether it fell back"),
    and only the router knows — a `Failure` on its own cannot distinguish
    "then we tried Google" from "then we stopped".
    """

    provider: str
    kind: ErrorKind
    status: int | None = None
    detail: str = ""
    attempts: int = 1
    elapsed: float = 0.0
    fell_back: bool = False
    # .tmp ServiceError.RateLimitError.retryAfterSeconds: the server's
    # Retry-After hint carried ON the error (seconds), not only consumed
    # by the retry sleep. Set only for RATE_LIMITED failures; None when
    # the header was absent, a past HTTP-date, or negative.
    retry_after: float | None = None

    @property
    def retryable(self) -> bool:
        return self.kind in RETRYABLE

    def log_line(self) -> str:
        parts = [f"provider={self.provider}", f"kind={self.kind.value}",
                 f"attempts={self.attempts}", f"elapsed={self.elapsed:.3f}s",
                 "fell_back=1" if self.fell_back else "fell_back=0"]
        if self.status is not None:
            parts.append(f"status={self.status}")
        if self.detail:
            parts.append(f"detail={self.detail}")
        if self.retry_after is not None:
            parts.append(f"retry_after={self.retry_after:g}s")
        return " ".join(parts)


@dataclasses.dataclass(frozen=True)
class Success:
    provider: str
    value: object
    attempts: int = 1
    elapsed: float = 0.0


# --------------------------------------------------------------------------
# §7 diagnostics — where the log lines actually GO.
#
# `Failure.log_line()` composes the line §7 asks for (provider / kind /
# status / elapsed / attempts / fell-back), but composing it is not logging
# it: until now nothing wrote those lines anywhere, so the "mất kết nối"
# report §7 requires ("which layer failed, which provider, what Core did")
# was not answerable from the app.
#
# The sink is a process-wide callable the app installs. It is deliberately
# tiny and deliberately total: `log_line()` never raises, because a log that
# cannot be written must never break a translation.
# --------------------------------------------------------------------------

_LOG_SINK = None

#: Environment override for the log file's whole path (tests point it at a
#: temp file; a user can point it anywhere).
LOG_PATH_ENV = "QTRANSLATE_RELIABILITY_LOG"


def set_log_sink(sink):
    """Install the process-wide log sink. Returns the previous one.

    Pass ``None`` to remove the sink. The app installs one at startup; a
    test installs a capture callable and restores the previous sink after.
    """
    global _LOG_SINK
    previous = _LOG_SINK
    _LOG_SINK = sink
    return previous


def get_log_sink():
    """The installed sink, or None."""
    return _LOG_SINK


def log_line(line):
    """Write one line to the sink. True when it was written.

    Never raises: a broken sink is a logging problem, not a translation
    problem.
    """
    sink = _LOG_SINK
    if sink is None:
        return False
    try:
        sink(line)
    except Exception:
        return False
    return True


def log_failure(failure):
    """Write a classified failure's §7 log line to the sink."""
    try:
        line = failure.log_line()
    except Exception:
        return False
    return log_line(line)


def default_log_path() -> str:
    """Where the reliability log lives: the user's data dir (D16).

    Windows: ``%APPDATA%\\QTranslate\\reliability.log`` — next to
    ``Options.json``, which is where the native app keeps its settings.
    Elsewhere: ``~/.config/QTranslate/reliability.log``.
    ``QTRANSLATE_RELIABILITY_LOG`` overrides the whole path.
    """
    override = os.environ.get(LOG_PATH_ENV)
    if override:
        return override
    base = os.environ.get("APPDATA", "")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "QTranslate", "reliability.log")


class FileLogSink:
    """Append log lines to a file, rotating once it outgrows ``max_bytes``.

    The file is created on the first write, not on construction, so an app
    that never fails leaves no file behind. One previous generation is kept
    (``<path>.1``) so a runaway loop cannot fill the disk.
    """

    def __init__(self, path: str, max_bytes: int = 1 << 20):
        self.path = path
        self.max_bytes = int(max_bytes)

    def __call__(self, line) -> bool:
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            self._rotate()
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(str(line).rstrip("\n") + "\n")
        except Exception:
            return False
        return True

    def _rotate(self) -> None:
        try:
            if self.max_bytes <= 0 or not os.path.exists(self.path):
                return
            if os.path.getsize(self.path) < self.max_bytes:
                return
            os.replace(self.path, self.path + ".1")
        except Exception:
            pass


def ensure_log_sink(path: str | None = None):
    """Install the default file sink once per process; returns the sink.

    A sink already installed (by the app, or by a test) is never replaced.
    """
    global _LOG_SINK
    if _LOG_SINK is not None:
        return _LOG_SINK
    sink = FileLogSink(path or default_log_path())
    _LOG_SINK = sink
    return sink


#: The provider name a detection failure is recorded under.
DETECT_PROVIDER = "detect"


def detect_failure(detail: str = "", *, provider: str = DETECT_PROVIDER) -> Failure:
    """The failure for a detection that produced no source language.

    ``registry.detect_language`` returns the ``"auto"`` sentinel when it
    cannot name the source: either every detector failed, or a detector
    answered ``"auto"`` (it could not tell either). The port cannot tell
    those two apart — the per-detector exceptions are swallowed upstream —
    so this is a **chain-level** classification, not a per-provider one.

    The kind is ``USER_NETWORK_DOWN`` because that is what RELIABILITY.md
    §2 defines it as: "all providers failed at once". The router applies
    the same inference one level down — a run of network-level failures
    across providers is relabelled ``USER_NETWORK_DOWN`` (see
    ``FallbackRouter.route``) — and the detect chain is exactly such a run.

    The *stop* semantics of that kind (``NO_FALLBACK``) belong to the
    translate route and are enforced by the router, not here: a detection
    failure degrades the request to ``src="auto"`` and the service
    resolves the source itself where it can. See ``qtranslate/engine.py``.
    """
    if not detail:
        detail = ("no concrete source language: the detect chain returned "
                  "the auto sentinel")
    return Failure(provider=provider, kind=ErrorKind.USER_NETWORK_DOWN,
                   detail=detail)


def tts_failure_plan(exc: BaseException, *, provider: str = "tts"):
    """What the TTS fallback chain should do with this failure.

    Returns ``(action, failure)`` where *action* is ``"fallback"`` (try the
    offline engine) or ``"surface"`` (report it; do not run the other
    engine).

    RELIABILITY.md §5: ``CONFIG_ERROR`` must not fall back — the same
    broken configuration would fail again, and two failures are not one
    diagnosis. ``USER_NETWORK_DOWN`` still falls back *here*, because the
    fallback target is the **offline** engine: a dead link is precisely
    what the local voice is for. That is the one place where the TTS chain
    legitimately differs from the provider chain, whose fallback targets
    are all network-bound.
    """
    kind = classify(exc)
    failure = Failure(provider=provider, kind=kind, detail=str(exc)[:200])
    if kind is ErrorKind.CONFIG_ERROR:
        return "surface", failure
    return "fallback", failure


class _HttpLike(Exception):
    """Test double shaped like urllib.error.HTTPError (code + headers)."""

    def __init__(self, code, message="", headers=None):
        super().__init__(message or f"HTTP {code}")
        self.code = code
        self.headers = headers if headers is not None else {}


def _header_value(exc: BaseException, name: str):
    headers = getattr(exc, "headers", None)
    get = getattr(headers, "get", None)
    if get is None:
        return None
    try:
        return get(name)
    except Exception:
        return None


def run_provider(fn, provider: str, *, policy: RetryPolicy | None = None,
                 budget: Budget | None = None, sleep=time.sleep,
                 clock=time.monotonic, on_event=None):
    """Call ``fn()`` under the retry policy. Returns Success or Failure.

    The loop stops early when the shared budget can no longer cover the next
    backoff plus a call, so one provider cannot starve the rest.
    """
    policy = policy or RetryPolicy()
    budget = budget or Budget.start(policy.total_budget, clock)
    started = clock()
    attempt = 0
    kind = None
    status = None
    detail = ""
    retry_after = None
    retry_hint = None

    while True:
        attempt += 1
        try:
            value = fn()
        except Exception as exc:
            kind = classify(exc)
            status = _exception_status(exc)
            detail = str(exc)[:200]
            retry_after = (_retry_after_seconds(exc)
                           if policy.honor_retry_after else None)
            retry_hint = (_error_retry_after(exc)
                          if kind is ErrorKind.RATE_LIMITED else None)
            if on_event is not None:
                on_event(f"{provider} attempt {attempt} failed "
                         f"kind={kind.value}")
        else:
            if isinstance(value, str) and not value.strip():
                # An empty body is a parse-level fault, not a translation.
                kind = ErrorKind.MALFORMED_RESPONSE
                status, detail, retry_after = None, "empty result", None
            else:
                if on_event is not None and attempt > 1:
                    on_event(f"{provider} ok on attempt {attempt}")
                return Success(provider, value, attempt, clock() - started)

        if kind not in RETRYABLE or attempt >= policy.max_attempts:
            break
        if budget.expired():
            break
        if retry_after is not None:
            if retry_after > budget.remaining():
                # §3: a Retry-After longer than the budget means fall back now.
                break
            delay = retry_after
        else:
            delay = min(policy.delay_for(attempt), budget.remaining())
            if policy.delay_for(attempt) > budget.remaining():
                break
        if delay:
            sleep(delay)

    return Failure(provider, kind, status, detail, attempt,
                   clock() - started, retry_after=retry_hint)


class HealthState(enum.Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"
    UNSUPPORTED = "unsupported"


@dataclasses.dataclass(frozen=True)
class Health:
    state: HealthState = HealthState.HEALTHY
    kind: ErrorKind | None = None
    since: str = ""
    note: str = ""

    @property
    def skippable(self) -> bool:
        """Unavailable/unsupported providers are not worth budget (§5.3)."""
        return self.state in (HealthState.UNAVAILABLE, HealthState.UNSUPPORTED)


class HealthTracker:
    """Per-provider health for the current session (§6), in memory only."""

    UNAVAILABLE_AFTER = 3   # consecutive PROVIDER_DEAD
    DEGRADED_AFTER = 2      # consecutive timeout / rate-limit / transient

    def __init__(self):
        self._entries: dict[str, Health] = {}
        self._streak: dict[str, int] = {}

    def get(self, provider: str) -> Health:
        return self._entries.setdefault(provider, Health())

    def record_failure(self, provider: str, kind: ErrorKind,
                       now: str | None = None) -> Health:
        streak = self._streak.get(provider, 0) + 1
        self._streak[provider] = streak
        if kind is ErrorKind.UNSUPPORTED_PAIR:
            state = HealthState.UNSUPPORTED
        elif kind is ErrorKind.PROVIDER_DEAD and streak >= self.UNAVAILABLE_AFTER:
            state = HealthState.UNAVAILABLE
        elif kind in (ErrorKind.TRANSIENT_NETWORK, ErrorKind.TIMEOUT,
                      ErrorKind.RATE_LIMITED) and streak >= self.DEGRADED_AFTER:
            state = HealthState.DEGRADED
        elif streak == 1:
            state = HealthState.HEALTHY
        else:
            state = HealthState.DEGRADED
        entry = Health(state, kind, now or _today(), kind.value)
        self._entries[provider] = entry
        return entry

    def record_success(self, provider: str, now: str | None = None) -> Health:
        self._streak[provider] = 0
        entry = Health(HealthState.HEALTHY, None, now or _today(), "")
        self._entries[provider] = entry
        return entry

    def mark_unavailable(self, providers, note: str = "dead:host-retired") -> None:
        """Record known-dead providers before any budget is spent on them."""
        for name in providers:
            self._streak[name] = 0
            self._entries[name] = Health(
                HealthState.UNAVAILABLE, ErrorKind.PROVIDER_DEAD, _today(), note)

    def as_dict(self) -> dict:
        return {name: {"state": h.state.value,
                       "kind": h.kind.value if h.kind else None,
                       "since": h.since, "note": h.note}
                for name, h in self._entries.items()}


def _today() -> str:
    return datetime.date.today().isoformat()


@dataclasses.dataclass(frozen=True)
class RouteResult:
    ok: bool
    text: str = ""
    provider_used: str | None = None
    requested: str = ""
    failures: tuple = ()
    attempts: int = 0
    note: str = ""

    @property
    def tried(self) -> list:
        return [f.provider for f in self.failures]


class FallbackRouter:
    """Try the requested provider, then the ordered fallbacks (D12).

    Guarantees from RELIABILITY.md §5: the request is rebuilt identically for
    every provider, the provider that answered is named, dead providers are
    skipped before budget is spent, and one budget covers the whole route.
    """

    # Two consecutive network-level failures across providers means the user's
    # own link is down; further attempts only burn the budget (§1).
    NETWORK_DOWN_AFTER = 2

    def __init__(self, callables: dict, *, order=None, health=None,
                 policy: RetryPolicy | None = None, result_is_valid=None):
        self.callables = dict(callables)
        self.order = list(order) if order is not None else list(self.callables)
        self.health = health if health is not None else HealthTracker()
        self.policy = policy or RetryPolicy()
        self.result_is_valid = result_is_valid

    def _usable(self, value) -> bool:
        if value is None:
            return False
        if isinstance(value, str) and not value.strip():
            return False
        if self.result_is_valid is not None:
            return bool(self.result_is_valid(value))
        return True

    def _run_provider(self, fn, name, budget, on_event):
        """``run_provider`` bounded by ``policy.per_provider_timeout``.

        The provider callable is a blocking socket call; without a cap its
        own timeout can equal the whole route budget and starve every
        fallback. When the cap is set the call runs on a daemon thread and
        the router moves on at the deadline — the abandoned thread still
        finishes (socket timeout) but its result is discarded, which is
        honest: the provider did not answer in time.
        """
        cap = self.policy.per_provider_timeout
        if cap <= 0:
            return run_provider(fn, name, policy=self.policy, budget=budget,
                                on_event=on_event)
        limit = min(cap, budget.remaining())
        if limit <= 0:
            return Failure(name, ErrorKind.TIMEOUT, None,
                           "budget exhausted before call", 0, 0.0)
        import threading
        box = {}

        def _worker():
            try:
                box["outcome"] = run_provider(
                    fn, name, policy=self.policy, budget=budget,
                    on_event=on_event)
            except Exception as exc:  # noqa: BLE001 -- never lose the route
                box["outcome"] = Failure(name, classify(exc), None,
                                         str(exc)[:200], 1, 0.0)

        t = threading.Thread(target=_worker, daemon=True,
                             name=f"qt-provider-{name}")
        t.start()
        t.join(limit)
        if t.is_alive():
            return Failure(name, ErrorKind.TIMEOUT, None,
                           f"per-provider deadline {limit:.1f}s", 1, limit)
        return box.get("outcome") or Failure(
            name, ErrorKind.TIMEOUT, None, "provider thread lost", 1, limit)

    def _alive(self, name: str) -> bool:
        """A provider worth spending budget on: registered and not skippable."""
        return name in self.callables and not self.health.get(name).skippable

    def _exhausted(self, requested: str | None, failures: list, budget,
                   sequence=None) -> bool:
        """True when no further provider could be tried, so nothing fell back.

        Mirrors the loop's own exit conditions: a live budget, the
        ``NETWORK_DOWN_AFTER`` consecutive-network-level stop, and at least
        one provider left in the sequence that has not already failed.
        """
        if budget.expired():
            return True
        streak = 0
        for prior in reversed(failures):
            if prior.kind in NETWORK_LEVEL:
                streak += 1
                if streak >= self.NETWORK_DOWN_AFTER:
                    return True
            else:
                break
        remaining = [n for n in (sequence if sequence is not None
                                 else self._sequence(requested))
                     if n not in {f.provider for f in failures}]
        return not remaining

    def _sequence(self, requested: str | None) -> list:
        if requested is None:
            return [n for n in self.order if self._alive(n)]
        # A provider already marked dead is skipped even when the user picked
        # it explicitly — §5.3 exists precisely to avoid burning the budget on
        # a retired host. An unknown request degrades to the ordered list.
        head = [requested] if self._alive(requested) else []
        return head + [n for n in self.order
                       if n != requested and self._alive(n)]

    def route(self, text, src, tgt, requested: str | None = None, *,
              on_event=None, budget: Budget | None = None,
              sequence=None, text_for=None) -> RouteResult:
        """``sequence``/``text_for`` (issue #36): a caller that knows
        per-provider text limits may reorder the chain (full-text
        providers first) and shape the text per provider (truncate to
        that provider's limit) instead of one cut for everyone. The
        default keeps the historical identical-request behaviour."""
        budget = budget or Budget.start(self.policy.total_budget)
        failures: list[Failure] = []
        network_streak = 0
        attempts = 0
        seq = list(sequence) if sequence is not None \
            else self._sequence(requested)

        for name in seq:
            if failures and budget.expired():
                if on_event is not None:
                    on_event(f"budget exhausted before {name}")
                break
            fn = self.callables[name]
            send = text_for(name) if text_for is not None else text

            def _call(_fn=fn, _send=send):
                return _fn(_send, src, tgt)

            outcome = self._run_provider(_call, name, budget, on_event)
            if isinstance(outcome, Success) and self._usable(outcome.value):
                self.health.record_success(name)
                attempts += outcome.attempts
                note = ""
                if requested is not None and name != requested:
                    note = f"{name} answered (fallback from {requested})"
                _log_failures(failures)
                return RouteResult(True, _as_text(outcome.value), name,
                                   requested or name, tuple(failures), attempts,
                                   note)

            if isinstance(outcome, Success):
                outcome = Failure(name, ErrorKind.MALFORMED_RESPONSE, None,
                                  "invalid result", outcome.attempts,
                                  outcome.elapsed)
            attempts += outcome.attempts
            failures.append(outcome)
            self.health.record_failure(name, outcome.kind)

            if outcome.kind in NO_FALLBACK:
                if on_event is not None:
                    on_event(f"{name}: {outcome.kind.value} -> no fallback")
                break

            # §7: a failure is only "fell back" if another provider is actually
            # tried after it. Look ahead rather than assume the loop continues,
            # because the budget and NO_FALLBACK paths both end it here.
            if not self._exhausted(requested, failures, budget, seq):
                failures[-1] = dataclasses.replace(failures[-1], fell_back=True)

            if outcome.kind in NETWORK_LEVEL:
                network_streak += 1
                if network_streak >= self.NETWORK_DOWN_AFTER:
                    # Re-label the consecutive network-level failures as the
                    # user's link being down: the honest reason to stop here.
                    for index, prior in enumerate(failures):
                        if prior.kind in NETWORK_LEVEL:
                            failures[index] = dataclasses.replace(
                                prior, kind=ErrorKind.USER_NETWORK_DOWN)
                    if on_event is not None:
                        on_event("network appears down; stopping fallback")
                    break
            else:
                network_streak = 0

        _log_failures(failures)
        return RouteResult(False, "", None, requested or "",
                           tuple(failures), attempts, _failure_note(failures))


def _log_failures(failures) -> None:
    """Write one §7 log line per failure, after the route has judged it.

    The log is written at the END of the route, not when each failure
    happens, because the route revises two things afterwards: whether a
    failure "fell back" (only the route knows whether another provider
    was actually tried) and whether a run of network-level failures is the
    user's link being down. A line written at failure time would say
    ``fell_back=0`` for a failure that did fall back.
    """
    for failure in failures:
        log_failure(failure)


def _as_text(value) -> str:
    return value if isinstance(value, str) else str(value)


def _failure_note(failures) -> str:
    if not failures:
        return "no provider available"
    if all(f.kind is ErrorKind.PROVIDER_DEAD for f in failures):
        return "providers unavailable: " + ", ".join(f.provider for f in failures)
    kinds = sorted({f.kind.value for f in failures})
    return ("no provider answered (" + ", ".join(kinds) + "): "
            + ", ".join(f.provider for f in failures))


# --------------------------------------------------------------------------
# Adapter: the port's service callables behind the reliability policy.
#
# This is Phase 1's seam into app.py. It deliberately does NOT replace
# do_translate(): the live-path cutover is Phase 5. What it does is make the
# existing per-service callables reachable under one bounded, falling-back
# route, so Phase 1 has a testable guarantee, and Phase 5 has something to
# move rather than to invent.
#
# Two invariants the adapter exists to hold:
#   1. Request-shaping (RemoveLineBreaks, the 5000-char cut) happens ONCE,
#      before the first attempt — never once per provider.
#   2. The detect shortcut and the back-translation append stay OUTSIDE.
#      The detect shortcut changes the src that providers see, so running it
#      per-attempt could hand a retry a different source language; the
#      back-translation append post-processes a final answer, so running it
#      per-attempt would append once per failed provider. Both belong after the
#      loop, exactly once, on the returned provider_used.
# --------------------------------------------------------------------------


def prepare_input_text(text, remove_line_breaks=False) -> str:
    """(.tmp MainTranslationPolicy.prepareInputText) the input cleanup
    every externally-supplied text goes through BEFORE it is stored or
    sent: ``\\n`` -> space, ``\\r`` dropped outright (a lone CR joins its
    neighbours -- "line two\\rline" -> "twoline"), ONE non-overlapping
    pass of ``"  "`` -> ``" "``, then trim.

    This is deliberately NOT ``\\s*\\n\\s*`` -> " ": that pattern eats
    the whitespace upstream keeps ("a \\n b" keeps a double space) and
    lets a lone ``\\r`` survive. Kotlin's ``String.replace`` chain is
    single-pass, and Python's ``str.replace`` is the same single pass,
    so the port is character-for-character identical.
    """
    text = text or ""
    if remove_line_breaks:
        text = (text.replace("\n", " ").replace("\r", "")
                .replace("  ", " ").strip())
    return text


def normalize_request(text, src, tgt, *, remove_line_breaks=False,
                       max_chars=5000) -> tuple:
    """Apply the shaping transforms the live path applies, exactly once.

    Order mirrors do_translate(): RemoveLineBreaks first (it collapses
    newlines), then the length cap. Applied here so no provider sees a
    differently-shaped request than its neighbour.
    """
    text = (text or "").strip()
    if not text:
        return "", src, tgt
    if remove_line_breaks:
        text = prepare_input_text(text, True)
    if max_chars:
        text = text[:max_chars]
    return text, src, tgt


# Per-provider input limits, measured from the provider modules
# themselves (issue #36): the silent cuts that used to hide behind the
# router's single 5000-char cap. ``None`` = the provider chunks
# internally, so no prefix is lost (MyMemory segments at 500 bytes).
# A provider absent from the table gets the router's ``max_chars``
# (5000) -- unknown providers keep the historical conservative cap.
# DeepL stays 5000: its web path chunks, but the official-API path
# (taken first when a key is configured) cuts at 5000 and succeeds,
# so claiming "unlimited" would re-hide exactly this truncation.
PROVIDER_TEXT_LIMITS = {
    "google": 5000,        # limit_source default
    "deepl": 5000,         # official API limit_source; see above
    "yandex": 10000,       # YandexModel limit_source(..., 10000)
    "baidu": 5000,
    "naver": 5000,
    "youdao": 5000,
    "bing": 1000,          # session.bing_translate text[:1000]
    "microsoft": 1000,     # limit_source(text, 1000)
    "promt": 1000,         # limit_source(..., 1000)
    "babylon": 5000,
    "mymemory": None,      # _segments(): lossless 500-byte segments
    "libretranslate": 50000,  # batch character cap; single POST uncut
    "yandex-web": 5000,    # raises above MAX_TEXT_LENGTH
}


def provider_text_limit(name, callables=None, overrides=None,
                        default=5000):
    """The input-char limit for ``name``; None means "chunks, no cut".

    Precedence: explicit ``overrides`` > a ``text_limit``/``max_chars``
    attribute on the callable (extensions/tests) > the measured table
    > ``default``."""
    if overrides and name in overrides:
        return overrides[name]
    fn = (callables or {}).get(name)
    for attr in ("text_limit", "max_chars"):
        v = getattr(fn, attr, None)
        if v is not None:
            return v
    if name in PROVIDER_TEXT_LIMITS:
        return PROVIDER_TEXT_LIMITS[name]
    return default


class ProviderRouter:
    """Route a translate request across app.py's service callables.

    ``callables`` maps a service id to ``fn(text, src, tgt)`` — the same
    signature app.py's ``_t_*`` adapters already have. ``order`` is the
    fallback order (ServicesOrder ids as names); ``requested`` is the user's
    explicit choice and always runs first unless already marked dead.
    """

    def __init__(self, callables: dict, *, order=None, health=None,
                 policy: RetryPolicy | None = None, remove_line_breaks=False,
                 max_chars=5000, logger=None, text_limits=None):
        if policy is None:
            # Production default: cap each provider at ~60% of the route
            # budget so one dead endpoint cannot starve the fallbacks
            # (10s budget -> 6s cap, leaving >=4s for the next provider).
            # An explicit policy keeps whatever the caller set.
            policy = RetryPolicy(
                per_provider_timeout=min(
                    6.0, RetryPolicy().total_budget * 0.6))
        self.router = FallbackRouter(callables, order=order, health=health,
                                     policy=policy)
        self.remove_line_breaks = remove_line_breaks
        self.max_chars = max_chars
        self.logger = logger
        self.text_limits = dict(text_limits or {})

    def _limit_for(self, name):
        return provider_text_limit(
            name, self.router.callables, self.text_limits,
            default=self.max_chars or None)

    @property
    def health(self) -> HealthTracker:
        return self.router.health

    def mark_dead(self, providers, note="dead:host-retired") -> None:
        self.router.health.mark_unavailable(providers, note)

    def translate(self, service, text, src, tgt, *, config=None,
                  on_event=None, phonetics_sink=None) -> Result:
        """Translate with bounded retry + ServicesOrder fallback.

        ``config`` is read only for the shaping flags this class owns
        (``Advanced.RemoveLineBreaks``); nothing else is consumed, so a caller
        can pass a real Options.json dict or None.

        ``phonetics_sink``, when given, is a one-element mutable list that the
        caller's google callable fills with the ``dt=rm`` romanization (J7).
        After a successful route the value is read onto ``Result.phonetics``;
        on failure it is left empty. The sink is the channel from the callable
        to this method — the ``_t_*`` contract is a bare ``str``, so the value
        cannot ride in the return.
        """
        cfg = config if config is not None else {}
        remove_line_breaks = bool(
            cfg.get("Advanced", {}).get("RemoveLineBreaks",
                                        self.remove_line_breaks))

        # Shaping (strip/RemoveLineBreaks) once, up front -- but NOT the
        # old single 5000-char cut (issue #36): limits differ per
        # provider (bing/promt 1000, yandex 10000, mymemory chunks), so
        # the cut is applied per provider in text_for below, providers
        # that can take the FULL text are tried before ones that would
        # truncate it, and a truncated answer is flagged on the Result
        # instead of silently translating a prefix.
        text, src, tgt = normalize_request(
            text, src, tgt, remove_line_breaks=remove_line_breaks,
            max_chars=0)
        if not text:
            return Result("", "", service or "", attempts=0,
                          note="empty request")
        total = len(text)
        sequence = self.router._sequence(service or None)

        def fits(name):
            lim = self._limit_for(name)
            return lim is None or total <= lim

        if sequence and not fits(sequence[0]) \
                and any(fits(n) for n in sequence[1:]):
            # The requested provider would cut the input while a
            # fallback can take it whole: full-text providers first
            # (stable order), truncating ones remain as later fallback.
            sequence = ([n for n in sequence if fits(n)]
                        + [n for n in sequence if not fits(n)])
            if on_event is not None:
                on_event("input %d chars exceeds %s limit; trying "
                         "full-text provider %s first"
                         % (total, service, sequence[0]))

        def text_for(name):
            lim = self._limit_for(name)
            return text if lim is None else text[:lim]

        route = self.router.route(text, src, tgt, service or None,
                                  on_event=on_event, sequence=sequence,
                                  text_for=text_for)
        if route.ok:
            lim = self._limit_for(route.provider_used)
            truncated = lim is not None and total > lim
            note = route.note
            if truncated:
                msg = ("partial: input truncated to %d of %d chars "
                       "(%s limit); only the beginning was translated"
                       % (lim, total, route.provider_used))
                note = ("%s; %s" % (note, msg)) if note else msg
            phon = ""
            if phonetics_sink is not None:
                phon = phonetics_sink[0] or ""
            return Result(route.provider_used, route.text,
                          route.requested, route.failures, route.attempts,
                          note, phonetics=phon, truncated=truncated)
        # A failed route carries its own diagnostic note; the UI surfaces the
        # native "no data" string for the text and this note for the reason.
        # truncated still reports whether every provider tried would
        # have cut the input (no full-text provider was available).
        truncated = bool(sequence) and not any(fits(n) for n in sequence)
        note = route.note
        if truncated:
            msg = ("input %d chars exceeds every available provider's "
                   "limit" % total)
            note = ("%s; %s" % (note, msg)) if note else msg
        return Result("", "", route.requested, route.failures, route.attempts,
                      note, truncated=truncated)

    def translate_with_backtranslation(self, service, text, src, tgt, *,
                                       back_translate=False, config=None,
                                       on_event=None, phonetics_sink=None) -> Result:
        """Same route, then append the back-translation ONCE, after the loop.

        The back-translation uses the provider that actually answered — not
        the one the user picked — because that is the provider whose output is
        being back-translated. The appended segment is marked so the caller can
        split it back apart for persistence (see app.py's EditBackTranslation).
        """
        primary = self.translate(service, text, src, tgt, config=config,
                                 on_event=on_event, phonetics_sink=phonetics_sink)
        if not primary.ok or not back_translate:
            return primary
        try:
            back_fn = self.router.callables.get(primary.provider_used)
            if back_fn is None:
                return primary
            lim = self._limit_for(primary.provider_used)
            send = primary.text if lim is None else primary.text[:lim]
            back = back_fn(send, tgt, src)
            if back and not back.startswith("No data"):
                combined = (primary.text + "\n\n--- back-translation ---\n"
                            + back)
                cut = lim is not None and len(primary.text) > lim
                note = primary.note
                if cut:
                    msg = ("partial: back-translation input truncated "
                           "to %d of %d chars" % (lim, len(primary.text)))
                    note = ("%s; %s" % (note, msg)) if note else msg
                return dataclasses.replace(
                    primary, text=combined, note=note,
                    truncated=primary.truncated or cut)
        except Exception as exc:
            failure = Failure(provider=primary.provider_used or "back-translation",
                              kind=classify(exc),
                              detail="back-translation failed: %s" % (exc,))
            log_failure(failure)
            if self.logger is not None:
                self.logger("back-translation failed: %r" % (exc,))
        return primary


BACKTRANSLATION_MARKER = "\n\n--- back-translation ---\n"


def split_backtranslation(text: str) -> tuple:
    """Split a combined result into (main, back) for separate persistence.

    Inverse of the append in translate_with_backtranslation(), so the value
    saved to Contents.EditBackTranslation is exactly the segment that was
    appended. NOTE: this marker is a port convention — the native binary has no
    `back-translation` string (see docs/review/D10_SPOTCHECK_Contents_2026-10-10.md
    §4a), so this split is about our own round-trip, not native fidelity.
    """
    if BACKTRANSLATION_MARKER in text:
        main, back = text.split(BACKTRANSLATION_MARKER, 1)
        return main.rstrip(), back.strip()
    return text, ""

