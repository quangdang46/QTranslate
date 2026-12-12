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
import threading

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


# Hooks installed by install_crash_hook(). The previous handlers are
# chained when they are custom (a test harness / embedder); the stock
# handlers are replaced by a redacted print of the same traceback, so
# credentials scrubbed from Exceptions.json do not leak to stderr.
_prev_sys_hook = None
_prev_thread_hook = None
_prev_qt_handler = None
_qt_handler_installed = False
_MAX_ENTRIES = 50


def _append_entry(text: str) -> None:
    """Append one type==2 entry to Exceptions.json (best-effort)."""
    try:
        import json as _j
        path = exceptions_path()
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        try:
            with open(path, encoding="utf-8") as fh:
                entries = _j.load(fh)
        except Exception:
            entries = []
        if not isinstance(entries, list):
            entries = []
        # Scrub the new entry and any pre-existing ones (written by
        # an older build) before the file goes back to disk.
        for e in entries:
            if isinstance(e, dict) and isinstance(e.get("path"), str):
                e["path"] = redact(e["path"])
        entries.append({"type": 2, "path": redact(text)[-2000:]})
        entries = entries[-_MAX_ENTRIES:]
        # Unique tmp per writer: a main-thread and a worker-thread
        # crash racing on one fixed ".tmp" name could publish a
        # half-written mix of the two reports.
        tmp = "%s.tmp.%d.%d" % (path, os.getpid(),
                                threading.get_ident())
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(_j.dumps(entries, ensure_ascii=False))
            os.replace(tmp, path)
        except Exception:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except Exception:
        pass


def report_exception(typ, val, tb, context: str = "") -> str:
    """Record an exception in Exceptions.json; return its redacted text.

    The shared capture point for every unhandled-exception surface:
    ``sys.excepthook`` (main thread), ``threading.excepthook``
    (worker threads -- translation/OCR/update workers included), and
    the Qt event/slot path (``qtranslate.qt.app``'s QApplication
    ``notify`` override, which is where a Python exception raised in
    a slot surfaces). A MemoryError never reaches the reporter:
    native's fail-fast (FUN_0040345B) terminates without unwinding,
    so it must not fall through to the crash-report writer.
    """
    if typ is MemoryError:
        fail_fast(_NATIVE_NO_MEMORY)   # -> 0xC0000017, never returns
    import traceback as _tb
    text = "".join(_tb.format_exception(typ, val, tb))
    if context:
        text = "%s\n%s" % (context, text)
    _append_entry(text)
    return redact(text)


def _sys_hook(typ, val, tb):
    if typ is MemoryError:
        fail_fast(_NATIVE_NO_MEMORY)
    if typ is not None and issubclass(typ, (KeyboardInterrupt,
                                            SystemExit)):
        # A user Ctrl+C / explicit exit is not a crash report.
        prev = _prev_sys_hook
        if prev is not None and prev is not _sys_hook:
            return prev(typ, val, tb)
        return sys.__excepthook__(typ, val, tb)
    text = report_exception(typ, val, tb)
    prev = _prev_sys_hook
    if prev is not None and prev not in (sys.__excepthook__, _sys_hook):
        try:
            return prev(typ, val, tb)
        except Exception:
            pass
    try:
        sys.stderr.write(text if text.endswith("\n") else text + "\n")
    except Exception:
        sys.__excepthook__(typ, val, tb)


_sys_hook._qtranslate_crash_hook = True


def _thread_hook(args):
    typ = getattr(args, "exc_type", None)
    if typ is MemoryError:
        fail_fast(_NATIVE_NO_MEMORY)
    if typ is not None and issubclass(typ, SystemExit):
        return
    thread = getattr(args, "thread", None)
    name = getattr(thread, "name", None) or "unknown"
    text = report_exception(
        typ, getattr(args, "exc_value", None),
        getattr(args, "exc_traceback", None),
        context="Exception in thread %s:" % name)
    prev = _prev_thread_hook
    stock = getattr(threading, "__excepthook__", None)
    if prev is not None and prev not in (stock, _thread_hook):
        try:
            return prev(args)
        except Exception:
            pass
    try:
        sys.stderr.write(text if text.endswith("\n") else text + "\n")
    except Exception:
        pass


_thread_hook._qtranslate_crash_hook = True


def _qt_message_handler(mode, context, message):
    """Qt message capture: qFatal/qCritical land in Exceptions.json.

    Python exceptions in slots are captured through the excepthook /
    QApplication.notify path; this covers the messages Qt itself
    emits (a fatal Qt assertion otherwise kills the process with
    nothing recorded for the next launch). Other severities are
    passed through untouched -- installing a handler suppresses
    Qt's default stderr logging, so it is replicated/chained here.
    """
    name = getattr(mode, "name", "") or str(mode)
    try:
        _mode_value = int(getattr(mode, "value", mode))
    except (TypeError, ValueError):
        _mode_value = -1
    if "Fatal" in name or "Critical" in name or _mode_value in (2, 3):
        where = ""
        try:
            if context is not None and getattr(context, "file", None):
                where = " (%s:%s %s)" % (
                    context.file, getattr(context, "line", "?"),
                    getattr(context, "function", "") or "")
        except Exception:
            where = ""
        _append_entry("Qt %s: %s%s" % (name, message, where))
    prev = _prev_qt_handler
    if prev is not None and prev is not _qt_message_handler:
        try:
            return prev(mode, context, message)
        except Exception:
            pass
    try:
        sys.stderr.write("%s\n" % (message,))
    except Exception:
        pass


_qt_message_handler._qtranslate_crash_hook = True


def _install_qt_handler() -> None:
    global _prev_qt_handler, _qt_handler_installed
    if _qt_handler_installed:
        return
    try:
        from PySide6.QtCore import qInstallMessageHandler
    except Exception:
        return
    try:
        prev = qInstallMessageHandler(_qt_message_handler)
        if prev is not _qt_message_handler:
            _prev_qt_handler = prev
        _qt_handler_installed = True
    except Exception:
        pass


def install_crash_hook(include_qt: bool = True) -> None:
    """Install every unhandled-exception filter, as early as possible.

    Appends a type==2 entry to Exceptions.json so the next launch
    reports it once (native's minidump-writer equivalent; no dump,
    just the traceback). Covers the main thread
    (``sys.excepthook``), worker threads
    (``threading.excepthook`` -- previously a crashing translation
    worker vanished with only a stderr print), and Qt's own
    fatal/critical messages. Idempotent: the launcher installs it
    before importing PySide6 (``include_qt=False``) and the Qt app
    installs it again once Qt exists, without stacking wrappers.
    Installing the hook does NOT consume/delete a previous report;
    that stays gated behind the single-instance check in
    ``qtranslate.qt.app.main``.
    """
    global _prev_sys_hook, _prev_thread_hook
    if not getattr(sys.excepthook, "_qtranslate_crash_hook", False):
        _prev_sys_hook = sys.excepthook
        sys.excepthook = _sys_hook
    if not getattr(threading.excepthook, "_qtranslate_crash_hook",
                   False):
        _prev_thread_hook = threading.excepthook
        threading.excepthook = _thread_hook
    if include_qt:
        _install_qt_handler()
