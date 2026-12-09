"""Clipboard helpers — port of the native clipboard primitives.

- `FUN_0043BE56` = clipboard WRITE: `OpenClipboard` → `EmptyClipboard` →
  `SetClipboardData(CF_UNICODETEXT=0xD)`.
- `FUN_0043BF30` = clipboard SEQUENCE poll: `GetClipboardSequenceNumber`
  (the Ctrl+C+C engine uses it to prove the copy landed).

The port uses `pyperclip` for read/write (equivalent to CF_UNICODETEXT)
and `ctypes` for the sequence number. Both are wrapped so the contract is
testable and so callers get an honest False / -1 on a missing backend
instead of an exception.
"""
from __future__ import annotations

CF_UNICODETEXT = 0xD  # 13, the format FUN_0043BE56 writes


class ClipboardBusyError(RuntimeError):
    """The clipboard stayed busy (another process holds it open) past the
    bounded open retries. The ONLY retryable restore failure -- every
    other restore failure is permanent. Selection capture retries this
    up to its attempt bound, exactly like .tmp's IllegalStateException
    branch in ``SelectionCapture.restoreWithRetry``."""


def write_text(text) -> bool:
    """Write text to the clipboard; True on success (native FUN_0043BE56).

    pyperclip first: this is also called from worker threads
    (``selection`` restore), where touching the Qt clipboard would be
    thread-unsafe. Writing via xclip cannot deadlock -- it takes
    ownership, it never waits on the current owner. UI-thread callers
    that need a read use ``read_text_qt()`` instead (B1).
    """
    try:
        import pyperclip
        pyperclip.copy("" if text is None else str(text))
        return True
    except Exception:
        pass
    try:
        cb = _qt_clipboard()
        if cb is None:
            return False
        cb.setText("" if text is None else str(text))
        return True
    except Exception:
        return False


def read_text() -> str:
    """Read the clipboard as text; "" when unavailable/empty.

    pyperclip first: this is called from worker threads (the
    ``selection`` capture poll), where touching the Qt clipboard would
    be thread-unsafe -- and from a worker it cannot deadlock, because
    the UI thread stays free to serve the X11 selection request.
    UI-thread callers must use ``read_text_qt()`` instead (B1).
    """
    try:
        import pyperclip
        return pyperclip.paste() or ""
    except Exception:
        pass
    try:
        cb = _qt_clipboard()
        if cb is None:
            return ""
        return cb.text() or ""
    except Exception:
        return ""


def read_text_qt() -> str:
    """Read the clipboard as text on the UI thread; "" if unavailable.

    UI-THREAD ONLY. The running app's Qt clipboard, same-process (no
    subprocess, no round-trip to an external owner), so it cannot
    deadlock the way ``pyperclip.paste()`` does when this app itself
    owns the clipboard: xclip waits for the selection owner to answer,
    and when the owner IS this app on the blocked UI thread the whole
    app freezes (B1: ``_clipboard_text`` hotkey paths). Returns ""
    (not None) when there is no QApplication -- callers then fall back
    to ``read_text()``.
    """
    try:
        cb = _qt_clipboard()
        if cb is None:
            return ""
        return cb.text() or ""
    except Exception:
        return ""


def _qt_clipboard():
    """The running app's ``QClipboard``, or None without a QApplication.

    Lazy import: this module is core and must stay importable where
    PySide6 is absent (headless tests, the ``keyboard``-only paths).
    """
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return None
        return app.clipboard()
    except Exception:
        return None


def sequence() -> int:
    """Monotonic clipboard change counter (native FUN_0043BF30); -1 if
    the platform counter is unavailable.

    Windows: ``GetClipboardSequenceNumber``. macOS: NSPasteboard's
    ``changeCount`` — the same "did the pasteboard change" signal,
    reached through libobjc so no PyObjC dependency is added.
    """
    try:
        import sys
        if sys.platform == "darwin":
            return _darwin_change_count()
        import ctypes
        fn = ctypes.windll.user32.GetClipboardSequenceNumber
        # The API returns a DWORD -- UNSIGNED 32-bit. ctypes' default
        # c_int restype reads values above 2^31 as NEGATIVE, which the
        # capture poll would mistake for a counter blink (``now < 0``)
        # and never see the wrap as a change. c_uint32 keeps the whole
        # range positive so mark/check compare as plain unsigned
        # integers, matching .tmp WindowsClipboardChangeMonitor whose
        # tokens only ever compare for inequality.
        fn.restype = ctypes.c_uint32
        fn.argtypes = []
        seq = int(fn())
        # The API returns 0 on failure; upstream mark() maps 0 to
        # "unavailable" -- a zero token would compare unequal to almost
        # anything and fabricate changes.
        return seq if seq else -1
    except Exception:
        return -1


def signature():
    """Cheap content signature of the clipboard, for change detection.

    .tmp ``SystemClipboard.signature`` / ``SignatureClipboardChangeMonitor``:
    the fallback change monitor on platforms WITHOUT a generation
    counter (everything non-Windows upstream -- the port's macOS
    ``changeCount`` already covers darwin). Upstream hashes the flavor
    list plus the text; pyperclip exposes text only, so this hashes the
    text -- the same "most changes are seen, identical re-copy is not"
    contract, and a failed read returns None, which callers must treat
    as "not a change" (never as a confirmed one).
    """
    try:
        import pyperclip
        import zlib
        text = pyperclip.paste()
    except Exception:
        text = None
        try:
            cb = _qt_clipboard()
            if cb is not None:
                text = cb.text()
        except Exception:
            text = None
    if text is None:
        return None
    return zlib.crc32(str(text).encode("utf-8", "replace"))


def snapshot():
    """Capture the clipboard's full contents for later restore.

    .tmp's ``SelectionCapture`` snapshots before synthesizing Copy and
    restores afterwards, so a translation trigger never clobbers what
    the user had copied (an image, a file, rich text -- not just a
    string). This returns an opaque token for ``restore()``, or None
    where a faithful snapshot is not possible; callers treat None as
    "do not restore" rather than risk destroying content they cannot
    put back.

    macOS: every pasteboard item, every declared type, the raw data --
    restored item-for-item through NSPasteboard. Windows: every
    registered clipboard format, the raw bytes behind each HGLOBAL --
    restored format-for-format through ``SetClipboardData`` (a text-only
    restore would silently destroy images/files/rich text, so this
    copies every format ``EnumClipboardFormats`` reports). Linux: the
    Qt clipboard holds text only, so the snapshot is the text plus a
    content hash (the same hash ``signature()`` returns, which doubles
    as the sequence/signature the capture poll needs on a platform
    with no generation counter). A text-only snapshot cannot restore
    a non-text clipboard faithfully, so it is used only when the
    clipboard actually holds text -- otherwise None, and callers fail
    closed rather than destroying content they cannot put back.
    Returns None only when the platform has no faithful snapshot or
    the clipboard could not be opened; callers treat None as "do not
    restore" rather than risk destroying content they cannot put back.
    """
    try:
        import sys
        if sys.platform == "darwin":
            return _darwin_snapshot()
        if sys.platform == "win32":
            return _win_snapshot()
        if sys.platform.startswith("linux"):
            return _linux_snapshot()
    except Exception:
        return None
    return None


def restore(token) -> bool:
    """Put a ``snapshot()`` token back.

    True on success, False on a PERMANENT failure, and raises
    :class:`ClipboardBusyError` when the clipboard stayed busy past the
    bounded open retries -- the one failure a caller may retry
    (.tmp ``SelectionCapture.restoreWithRetry`` retries busy up to 3
    attempts and fails fast on anything else).
    """
    if token is None:
        return False
    try:
        import sys
        if sys.platform == "darwin":
            return _darwin_restore(token)
        if sys.platform == "win32":
            return _win_restore(token)
        if sys.platform.startswith("linux"):
            return _linux_restore(token)
    except ClipboardBusyError:
        raise
    except Exception:
        return False
    return False


def _darwin_snapshot():
    """``[(pasteboardItem entries)]`` via PyObjC, or None on failure."""
    import AppKit  # noqa: F401  -- registers NSPasteboard with objc
    pb = AppKit.NSPasteboard.generalPasteboard()
    items = pb.pasteboardItems()
    snap = []
    for item in items or []:
        entries = []
        for pbtype in item.types() or []:
            data = item.dataForType_(pbtype)
            if data is not None:
                entries.append((pbtype, data))
        snap.append(entries)
    return snap


def _darwin_restore(snap) -> bool:
    import AppKit  # noqa: F401
    pb = AppKit.NSPasteboard.generalPasteboard()
    pb.clearContents()
    objects = []
    for entries in snap:
        item = AppKit.NSPasteboardItem.alloc().init()
        for pbtype, data in entries:
            item.setData_forType_(data, pbtype)
        objects.append(item)
    if not objects:
        return True
    return bool(pb.writeObjects_(objects))


def _darwin_change_count() -> int:
    """``NSPasteboard.generalPasteboard.changeCount`` via raw libobjc.

    objc_msgSend is variadic, so each call site pins its own restype:
    ``generalPasteboard`` returns an object pointer, ``changeCount``
    returns NSInteger (a long). -1 on any failure — the caller treats
    that as "counter unavailable" and takes the bounded single-read
    path, exactly like the Windows fallback.
    """
    import ctypes
    # NSPasteboard lives in AppKit; without loading the framework
    # objc_getClass cannot resolve the class name.
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    lib.objc_getClass.restype = ctypes.c_void_p
    lib.objc_getClass.argtypes = [ctypes.c_char_p]
    lib.sel_registerName.restype = ctypes.c_void_p
    lib.sel_registerName.argtypes = [ctypes.c_char_p]
    msg = lib.objc_msgSend
    cls = lib.objc_getClass(b"NSPasteboard")
    if not cls:
        return -1
    msg.restype = ctypes.c_void_p
    msg.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    pb = msg(cls, lib.sel_registerName(b"generalPasteboard"))
    if not pb:
        return -1
    msg.restype = ctypes.c_long
    msg.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    return int(msg(pb, lib.sel_registerName(b"changeCount")))


# --- Linux snapshot/restore (Qt clipboard, text + content hash) -------
#
# X11 has no generation counter and no multi-format snapshot API in
# this codebase's reach, so the Linux token is ("linux-qt", text, crc).
# The hash is the same content signature the capture poll uses as its
# change monitor (selection.py's "sig-unchanged" path). A clipboard
# holding non-text data (image, files) has no faithful text snapshot:
# snapshot() returns None there and the capture fails closed instead
# of destroying content it cannot put back. An empty clipboard
# snapshots as ("linux-qt", "", crc-of-empty) -- restoring it clears
# the clipboard, which IS the faithful restore.

def _linux_snapshot():
    """``("linux-qt", text, crc32)`` for a text clipboard, else None."""
    import zlib
    cb = _qt_clipboard()
    if cb is None:
        return None
    try:
        mime = cb.mimeData()
        if mime is not None and not mime.hasText():
            # Non-text content (image, URLs, files): no faithful
            # text-only snapshot exists -- fail closed. An EMPTY
            # clipboard has no text either, but it snapshots faithfully
            # as ("linux-qt", "", crc-of-empty) -- returning None here
            # made Ctrl+Q fail with "snapshot-failed" on the normal
            # first-use case where the clipboard is empty.
            try:
                if mime.hasImage() or mime.hasUrls():
                    return None
            except Exception:
                pass
        text = cb.text() or ""
    except Exception:
        return None
    return ("linux-qt", text,
            zlib.crc32(text.encode("utf-8", "replace")))


def _linux_restore(token) -> bool:
    """Put a ``_linux_snapshot`` token back; False for a foreign token."""
    try:
        kind, text, _sig = token
    except Exception:
        return False
    if kind != "linux-qt":
        return False
    return bool(write_text(text))


# --- Windows snapshot/restore (pure ctypes, no pywin32 dependency) ------
#
# pywin32 is only an OPTIONAL extra in this project (``win32app.py`` is a
# standalone RE view); ``requirements.txt`` does not carry it, so the
# snapshot uses the Win32 clipboard API directly. A token is a list of
# ``(format, bytes)`` pairs -- the raw contents behind every HGLOBAL the
# clipboard currently offers. Byte copies are taken while the clipboard
# is open, so the handles never outlive ``CloseClipboard``; restore
# re-allocs a movable HGLOBAL per format and hands ownership to
# ``SetClipboardData`` (which frees it on success, so failures must
# ``GlobalFree`` explicitly).

_GMEM_MOVEABLE = 0x0002
_WIN_OPEN_RETRIES = 10
_WIN_OPEN_RETRY_S = 0.01


def _win32_apis():
    """``(user32, kernel32)`` with clipboard prototypes pinned, or raise."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalSize.argtypes = [ctypes.c_void_p]
    kernel32.GlobalSize.restype = ctypes.c_size_t
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p
    return user32, kernel32


def _win_open(user32, retries=_WIN_OPEN_RETRIES):
    """``OpenClipboard`` with a bounded retry -- another app holding the
    clipboard is transient, so a single-shot open would spuriously fail
    the whole capture."""
    import time
    for _ in range(max(1, retries)):
        if user32.OpenClipboard(None):
            return True
        time.sleep(_WIN_OPEN_RETRY_S)
    return False


def _win_open_empty(user32, retries=_WIN_OPEN_RETRIES):
    """``OpenClipboard`` + ``EmptyClipboard`` with reopen-on-failure.

    Windows occasionally answers ``OpenClipboard`` with success but then
    fails ``EmptyClipboard`` with ERROR_CLIPBOARD_NOT_OPEN when calls
    land in quick succession (the open did not take). Retrying
    ``EmptyClipboard`` inside the same open cannot help, so the whole
    open+empty pair is retried -- verified live: a tight
    open/empty/close loop fails every second call until the pair is
    retried, and 8/8 succeed with this shape.
    """
    import time
    for _ in range(max(1, retries)):
        if not user32.OpenClipboard(None):
            time.sleep(_WIN_OPEN_RETRY_S)
            continue
        if user32.EmptyClipboard():
            return True
        user32.CloseClipboard()
        time.sleep(_WIN_OPEN_RETRY_S)
    return False


def _win_format_bytes(kernel32, user32, fmt):
    """The bytes behind one clipboard format's HGLOBAL, or None when the
    format cannot be read right now (e.g. a delayed-render owner that
    declines to render)."""
    import ctypes
    handle = user32.GetClipboardData(fmt)
    if not handle:
        return None
    size = int(kernel32.GlobalSize(handle) or 0)
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr, size) if size else b""
    finally:
        kernel32.GlobalUnlock(handle)


def _win_snapshot():
    """``[(format, bytes)]`` for every clipboard format, or None."""
    user32, kernel32 = _win32_apis()
    if not _win_open(user32):
        return None
    try:
        entries = []
        fmt = 0
        while True:
            fmt = int(user32.EnumClipboardFormats(fmt) or 0)
            if not fmt:
                break
            try:
                data = _win_format_bytes(kernel32, user32, fmt)
            except Exception:
                data = None
            if data is not None:
                entries.append((fmt, data))
        return entries
    finally:
        user32.CloseClipboard()


def _win_restore(token) -> bool:
    """Rebuild the clipboard from a ``_win_snapshot`` token.

    Empty token (the clipboard was empty at snapshot time) still clears
    the current contents -- that IS the faithful restore. Returns False
    when the clipboard could not be opened or a format could not be
    set; a partial restore is reported honestly rather than retried
    blindly (Kotlin retries on busy; the open+empty retry above covers
    the common busy case and the rapid-succession
    ERROR_CLIPBOARD_NOT_OPEN quirk).
    """
    import ctypes
    user32, kernel32 = _win32_apis()
    if not _win_open_empty(user32):
        # Open+empty already retried its bounded busy window; still
        # locked means another process holds the clipboard -- the one
        # restore failure worth retrying (.tmp IllegalStateException).
        raise ClipboardBusyError("clipboard still busy after open retries")
    ok = True
    try:
        for fmt, data in token or []:
            # GlobalAlloc(0) is invalid; a zero-length payload still
            # needs a real (1-byte) movable block to hand over.
            handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE,
                                          max(1, len(data)))
            if not handle:
                ok = False
                continue
            ptr = kernel32.GlobalLock(handle)
            if not ptr:
                kernel32.GlobalFree(handle)
                ok = False
                continue
            try:
                if data:
                    ctypes.memmove(ptr, data, len(data))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(int(fmt), handle):
                # SetClipboardData owns the handle on success only.
                kernel32.GlobalFree(handle)
                ok = False
        return ok
    finally:
        user32.CloseClipboard()
