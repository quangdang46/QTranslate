"""The crash fail-fast path — port of `FUN_0040345B` -> `FUN_00403446`.

The coverage checklist's Q3 row described this as
"`__fastfail`/terminate". The image settles which: **`RaiseFailFastException`
is absent from the import table**, while `TerminateProcess` and
`UnhandledExceptionFilter` are both imported. So the mechanism is a
terminate, and the property that matters is that it **does not return** —
no unwinding, no destructors, no crash-report hook.

Python's equivalent is ``os._exit``. ``sys.exit()`` raises ``SystemExit``
and an uncaught exception runs ``finally`` blocks, ``atexit`` handlers and
``sys.excepthook`` — which would include this project's own crash-report
writer. That is exactly what native's fail-fast avoids, so using either
would invert the behaviour being ported.

The exception-code mapping is native's: ``-0x7FF8FFF2`` (the negative
literal `FUN_0040345B` tests) resolves to ``0xC0000017``
(``STATUS_NO_MEMORY``), and anything else to ``0xC000001D``
(``STATUS_ILLEGAL_INSTRUCTION``).
"""
import os
import re
import sys

STATUS_NO_MEMORY = 0xC0000017
STATUS_ILLEGAL_INSTRUCTION = 0xC000001D

# The one negative literal FUN_0040345B recognises.
_NATIVE_NO_MEMORY = -0x7FF8FFF2


def resolve_code(code: int) -> int:
    """Map an incoming code the way `FUN_0040345B` does."""
    return STATUS_NO_MEMORY if code == _NATIVE_NO_MEMORY \
        else STATUS_ILLEGAL_INSTRUCTION


def fail_fast(code: int = 0) -> None:
    """Terminate immediately with the resolved Windows status code.

    Never returns. ``os._exit`` bypasses ``finally``, ``atexit`` and
    ``sys.excepthook`` -- which is the point: native's fail-fast runs
    nothing, and in particular does NOT let the crash-report writer see
    it.

    ``os._exit`` takes a C ``int``, so the 32-bit NTSTATUS
    (``0xC0000017``) has to be narrowed before it is passed. Passing it raw
    raises ``OverflowError`` from inside the fail-fast, which would be a
    Python traceback where native produces silence. Windows itself keeps
    only the low byte of a process exit code, so the value the parent
    observes is ``status & 0xFF`` anyway; the full NTSTATUS is what the
    mapping resolves to, and it is reported through
    :func:`resolve_code` for anyone comparing against native's constant.
    """
    status = resolve_code(code)
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:  # noqa: BLE001 -- the flush is best-effort
        pass
    os._exit(status & 0xFF)


# ---------------------------------------------------------------- reporter
# The once-crash reporter (native's row G). Native `FUN_00462C03`
# (decompiled 2026-10-15): if `Exceptions.json` exists, parse it,
# process the entries (`FUN_00462A82`), then `DeleteFileW` it -- so a
# crash is reported exactly ONCE, on the next launch, and the file is
# gone afterwards. The port mirrors that: the filter appends a type==2
# entry, and the next launch prints it and removes the file.
#
# These two live here, in Core, and not in a view: the crash reporter
# is a property of the APP, not of the toolkit that draws it.

# Credentials must not ride into Exceptions.json (a file users paste
# into bug reports) or the next launch's "[previous crash]" print.
# Tracebacks routinely carry request URLs and headers -- ``?key=...``
# query strings, ``Authorization: Bearer ...`` -- so the report text
# is scrubbed before it is written AND before a consumed report is
# printed (the second pass covers files written by older builds).
_REDACT_PATTERNS = (
    # Authorization: Bearer/Basic/DeepL-Auth-Key <value> (and bare value)
    (re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer|basic|"
                r"deepl-auth-key)?\s*)\S+"), r"\1***"),
    # x-goog-api-key: <value> / x-api-key=<value> (quoted or not)
    (re.compile(r"(?i)((?:x-goog-api-key|x-api-key)[\"']?\s*[:=]\s*"
                r"[\"']?)[^\s\"'&,}\]]+"), r"\1***"),
    # A bare Bearer token with no Authorization label.
    (re.compile(r"(?i)(\bbearer\s+)\S+"), r"\1***"),
    # key=/api_key=/apikey=/token=/access_token=/secret=/password=...
    # in URLs (?key=..&x=1), JSON ("api_key": ".."), or prose. The
    # optional word prefix catches prefixed names (BingToken=,
    # DeeplApiKey:) -- over-redacting a crash line is harmless.
    (re.compile(r"(?i)\b([\w-]*(?:api[_-]?key|access[_-]?token|key|"
                r"token|secret|password|passwd|auth)\s*[\"']?\s*[:=]\s*"
                r"[\"']?)[^\s\"'&,}\]]+"), r"\1***"),
    # Tuple/dict reprs: ('apikey', '...'), ('token', "...")
    (re.compile(r"(?i)([\"'][\w-]*(?:api[_-]?key|token|secret|"
                r"password)[\"']\s*,\s*[\"'])[^\"']+"), r"\1***"),
    # URL userinfo: scheme://user:password@host
    (re.compile(r"(://[^/\s:@]+:)[^/\s@]+(@)"), r"\1***\2"),
)


def redact(text) -> str:
    """Scrub credential-looking values from crash-report text."""
    out = "" if text is None else str(text)
    for pattern, repl in _REDACT_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def exceptions_path() -> str:
    """Where the crash entries live: next to the settings file."""
    from qtranslate import config as _C
    return os.path.join(os.path.dirname(_C.DEFAULT_PATH), "Exceptions.json")


def consume_crash_reports() -> None:
    """Read Exceptions.json, report the type==2 entries once, delete it.

    Port of ``FUN_00462C03``. The file is removed even when it holds
    nothing this run understands: native deletes it either way, and a
    file left behind would be reported again on every launch.
    """
    try:
        import json as _j
        path = exceptions_path()
        if not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as fh:
                entries = _j.load(fh)
        except Exception:
            entries = []
        for e in (entries or []):
            try:
                if isinstance(e, dict) and e.get("type") == 2:
                    print("[previous crash] %s"
                          % redact(e.get("path", e)))
            except Exception:
                pass
        try:
            os.remove(path)
        except OSError:
            pass
    except Exception:
        pass


def install_crash_hook() -> None:
    """Unhandled-exception filter: append a type==2 entry to
    Exceptions.json so the next launch reports it once (native's
    minidump-writer equivalent; no dump, just the traceback)."""
    import traceback as _tb

    def _hook(typ, val, tb):
        try:
            import json as _j
            path = exceptions_path()
            try:
                with open(path, encoding="utf-8") as fh:
                    entries = _j.load(fh)
            except Exception:
                entries = []
            # Scrub the new entry and any pre-existing ones (written
            # by an older build) before the file goes back to disk.
            for e in entries:
                if isinstance(e, dict) and isinstance(e.get("path"), str):
                    e["path"] = redact(e["path"])
            entries.append({"type": 2,
                            "path": redact("".join(
                                _tb.format_exception(typ, val, tb))[-2000:])})
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(_j.dumps(entries, ensure_ascii=False))
            os.replace(tmp, path)
        except Exception:
            pass
        # The stderr traceback gets the same scrub instead of
        # sys.__excepthook__'s verbatim print.
        try:
            sys.stderr.write(redact("".join(
                _tb.format_exception(typ, val, tb))))
        except Exception:
            sys.__excepthook__(typ, val, tb)

    sys.excepthook = _hook
