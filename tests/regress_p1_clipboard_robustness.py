"""P1 clipboard robustness: rich preserve, no clobbering newer copies,
honest macOS fallback, UI-thread marshaling on Linux.

Pins four fixes in qtranslate/clipboard.py (+ the note_own_clipboard
pin in selection.py):

1. Qt QMimeData snapshot/restore preserves EVERY format (html, urls,
   custom raw bytes, color, image pixels), not just plain text; a
   format that cannot be captured makes snapshot() fail closed.
2. restore() only overwrites content provably ours (the snapshot
   itself, the noted captured copy, or our own write_text); a newer
   user copy is preserved and restore still reports success.
3. macOS: without PyObjC the Qt mime snapshot is the fallback (not a
   text-only imitation); with PyObjC, a promised type with no data
   fails the snapshot closed, a refused setData fails the restore
   BEFORE clearContents, and a failed writeObjects rolls back.
4. Qt clipboard access from a worker thread is marshaled to the UI
   thread, with a bounded timeout that cancels the queued call so it
   cannot mutate the clipboard after failure was reported.

Windows format handling is exercised through fake user32/kernel32
(in-memory HGLOBALs): unreadable formats fail the snapshot closed,
CF_BITMAP is skipped when a DIB regenerates it, and the guard is
checked under the open clipboard.

Offscreen Qt; config path isolated to a temp file before any import
that could load it. No real clipboard/keystroke/network beyond the
offscreen Qt clipboard.
"""
from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import threading
import time
import types

# Force (not setdefault): a CI preset must not turn this into a
# native-clipboard suite.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import qtranslate.config as _cfg  # noqa: E402
_cfg.DEFAULT_PATH = os.path.join(tempfile.mkdtemp(prefix="qt-cb-"),
                                 "Options.json")

fail = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fail.append(name + (" -- " + detail if detail else ""))


from PySide6.QtCore import QByteArray, QMimeData, QUrl  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from qtranslate import clipboard as CB  # noqa: E402
from qtranslate import selection  # noqa: E402

app = QApplication.instance() or QApplication([])
cb = app.clipboard()
MAIN_IDENT = threading.get_ident()
REAL_PLATFORM = sys.platform
# Sections 1-3 exercise the Qt-mime backend against the OFFSCREEN Qt
# clipboard. On win32/darwin snapshot()/restore() dispatch to the REAL
# native clipboard (Win32 formats / NSPasteboard) while cb.setMimeData
# writes the offscreen one -- mismatched backends that mutated the CI
# runner's clipboard and crashed natively (win rc=3221225477, mac
# rc=-11). Pin the dispatch to the linux Qt path; the native win/mac
# backends are covered with fakes in sections 4-5.
sys.platform = "linux"


class _BoomPyperclip:
    @staticmethod
    def copy(s):
        raise RuntimeError("no pyperclip backend")

    @staticmethod
    def paste():
        raise RuntimeError("no pyperclip backend")


def set_rich(text="hello", html="<b>hello</b>"):
    mime = QMimeData()
    mime.setText(text)
    mime.setHtml(html)
    mime.setUrls([QUrl("file:///tmp/a.txt")])
    mime.setData("application/x-custom", QByteArray(b"\x00\x01raw"))
    cb.setMimeData(mime)


def pump_until(thread, timeout=10.0):
    deadline = time.time() + timeout
    while thread.is_alive() and time.time() < deadline:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


# === 1. rich Qt snapshot/restore ======================================

set_rich()
snap = CB.snapshot()
ck("rich snapshot taken", snap is not None, repr(snap))
ck("snapshot token keeps linux-qt shape",
   snap is not None and snap[0] in ("linux-qt", "qt-mime")
   and snap[1] == "hello", repr(snap[:2] if snap else snap))
formats = dict(snap[3]) if snap and len(snap) > 3 else {}
ck("snapshot captures html/custom/uri-list bytes",
   formats.get("text/html") == b"<b>hello</b>"
   and formats.get("application/x-custom") == b"\x00\x01raw"
   and b"file:///tmp/a.txt" in formats.get("text/uri-list", b""),
   repr(sorted(formats)))

# Clobber with OUR write, then restore: every format must come back.
_saved_pyperclip = sys.modules.get("pyperclip")
sys.modules["pyperclip"] = _BoomPyperclip
try:
    ck("write_text falls back to Qt", CB.write_text("clobber") is True)
finally:
    if _saved_pyperclip is not None:
        sys.modules["pyperclip"] = _saved_pyperclip
    else:
        sys.modules.pop("pyperclip", None)
ck("clobber landed", cb.text() == "clobber", repr(cb.text()))
ck("restore of rich snapshot succeeds", CB.restore(snap) is True)
mime = cb.mimeData()
ck("restore brings back html", mime is not None
   and mime.html() == "<b>hello</b>", repr(mime.html() if mime else None))
ck("restore brings back custom bytes",
   mime is not None
   and bytes(mime.data("application/x-custom")) == b"\x00\x01raw")
ck("restore brings back urls",
   mime is not None
   and [u.toString() for u in mime.urls()] == ["file:///tmp/a.txt"],
   repr(mime.urls() if mime else None))
ck("second restore of same token still works",
   CB.restore(snap) is True and cb.text() == "hello")

# Image + color survive (image pixels ride as PNG beside the entries).
img = QImage(4, 3, QImage.Format.Format_RGB32)
img.fill(QColor(255, 0, 0))
mime = QMimeData()
mime.setImageData(img)
mime.setColorData(QColor(10, 20, 30, 40))
mime.setText("pic")
cb.setMimeData(mime)
snap_img = CB.snapshot()
ck("image snapshot taken", snap_img is not None and bool(snap_img[4]),
   repr(snap_img))
cb.setText("other")
# "other" was not ours and no note was pinned: restore must preserve
# it rather than clobber (see section 2). Pin it as ours first.
ck("note_own_clipboard pins intermediate content",
   CB.note_own_clipboard(snap_img, "other") is True)
ck("image restore succeeds", CB.restore(snap_img) is True)
mime = cb.mimeData()
restored_img = mime.imageData() if mime is not None else None
ck("image pixels restored",
   mime is not None and mime.hasImage()
   and isinstance(restored_img, QImage)
   and restored_img.size().width() == 4
   and QColor(restored_img.pixel(0, 0)).red() == 255,
   repr(restored_img))
ck("color restored",
   mime is not None and mime.hasColor()
   and mime.colorData().red() == 10
   and mime.colorData().alpha() == 40,
   repr(mime.colorData() if mime else None))

# Empty clipboard snapshots and restores as empty.
cb.clear()
snap_empty = CB.snapshot()
ck("empty clipboard snapshots", snap_empty is not None
   and snap_empty[1] == "", repr(snap_empty))
sys.modules["pyperclip"] = _BoomPyperclip
try:
    CB.write_text("ours")
finally:
    sys.modules.pop("pyperclip", None)
ck("empty restore clears our write",
   CB.restore(snap_empty) is True
   and (cb.mimeData() is None or cb.text() == ""))

# A format that cannot be read fails the snapshot closed.
class _BadMime:
    def formats(self):
        return ["application/x-thing"]

    def data(self, fmt):
        raise RuntimeError("owner gone")

    def hasText(self):
        return False

    def hasImage(self):
        return False

    def hasColor(self):
        return False

    def hasUrls(self):
        return False

    def text(self):
        return ""


_real_qt_clipboard = CB._qt_clipboard
CB._qt_clipboard = lambda: types.SimpleNamespace(
    mimeData=lambda: _BadMime(), text=lambda: "")
try:
    ck("unreadable format fails snapshot closed (None)",
       CB.snapshot() is None)
finally:
    CB._qt_clipboard = _real_qt_clipboard

# Signature covers rich formats: same text, different html differs.
set_rich(html="<b>one</b>")
sig1 = CB.signature()
set_rich(html="<i>two</i>")
sig2 = CB.signature()
ck("signature distinguishes rich re-copy with same text",
   sig1 is not None and sig2 is not None and sig1 != sig2,
   repr((sig1, sig2)))

# === 2. never overwrite a newer user copy =============================

# (a) No note, no own write: external change is the user's.
set_rich(text="original", html="<b>original</b>")
snap = CB.snapshot()
set_rich(text="user newer", html="<b>user newer</b>")
ck("restore preserves newer user copy and reports success",
   CB.restore(snap) is True and cb.text() == "user newer"
   and cb.mimeData().html() == "<b>user newer</b>",
   repr(cb.text()))

# (b) Noted captured copy, then user copies again before restore.
cb.setText("original")
snap = CB.snapshot()
cb.setText("captured selection")
CB.note_own_clipboard(snap, "captured selection")
set_rich(text="user even newer", html="<u>newer</u>")
ck("restore after note still preserves a later user copy",
   CB.restore(snap) is True and cb.text() == "user even newer",
   repr(cb.text()))

# (c) Noted captured copy untouched: restore proceeds.
cb.setText("original")
snap = CB.snapshot()
set_rich(text="captured", html="<b>captured</b>")
CB.note_own_clipboard(snap, "captured")
ck("restore overwrites the noted captured copy",
   CB.restore(snap) is True and cb.text() == "original",
   repr(cb.text()))

# (d) Copy never landed: clipboard still holds the snapshot itself.
set_rich(text="still here", html="<b>still here</b>")
snap = CB.snapshot()
ck("restore with unchanged clipboard succeeds",
   CB.restore(snap) is True and cb.text() == "still here")

# (e) User cleared the clipboard after the snapshot: preserve empty.
cb.setText("original")
snap = CB.snapshot()
cb.clear()
ck("restore preserves a user-cleared clipboard",
   CB.restore(snap) is True
   and (cb.mimeData() is None or cb.text() == ""))

# (f) expected_text parameter identifies our intermediate content.
cb.setText("original")
snap = CB.snapshot()
cb.setText("captured")
ck("restore(expected_text=) overwrites our captured copy",
   CB.restore(snap, expected_text="captured") is True
   and cb.text() == "original")
cb.setText("original")
snap = CB.snapshot()
cb.setText("something else")
ck("restore(expected_text=) preserves non-matching content",
   CB.restore(snap, expected_text="captured") is True
   and cb.text() == "something else")

# (f2) A stale own write from BEFORE the snapshot does not make a
# later identical user copy "ours".
sys.modules["pyperclip"] = _BoomPyperclip
try:
    CB.write_text("stale own text")
finally:
    sys.modules.pop("pyperclip", None)
cb.setText("original")
snap = CB.snapshot()
cb.setText("stale own text")  # user re-copies the same plain text
ck("restore preserves user copy matching a stale own write",
   CB.restore(snap) is True and cb.text() == "stale own text",
   repr(cb.text()))

# (g) Selection integration: synthetic copy lands, original rich
# clipboard is restored, captured text dispatched.
set_rich(text="before", html="<b>before</b>")
sys.modules["pyperclip"] = _BoomPyperclip
try:
    def _send(combo):
        cb.setText("SELECTED")
        return True

    text = selection.copy_selection(
        backend=object(), send=_send, sequence=lambda: -1,
        sleep=lambda s: None, pressed=lambda k: False)
finally:
    sys.modules.pop("pyperclip", None)
ck("selection capture dispatches captured text", text == "SELECTED",
   repr((text, selection.last_reason())))
ck("selection capture restores rich original",
   cb.text() == "before" and cb.mimeData().html() == "<b>before</b>",
   repr(cb.text()))

# === 3. UI-thread marshaling ===========================================

# Worker-thread Qt access executes on the UI thread.
seen_idents = []
_real_qt_clipboard = CB._qt_clipboard


def _recording_clipboard():
    seen_idents.append(threading.get_ident())
    return _real_qt_clipboard()


set_rich(text="threaded", html="<b>threaded</b>")
results = {}
sys.modules["pyperclip"] = _BoomPyperclip
CB._qt_clipboard = _recording_clipboard
try:
    def _worker():
        results["read"] = CB.read_text_qt()
        results["snap"] = CB.snapshot()
        results["write"] = CB.write_text("from worker")
        results["restore"] = CB.restore(results["snap"])

    worker = threading.Thread(target=_worker)
    worker.start()
    pump_until(worker)
    worker.join(5)
finally:
    CB._qt_clipboard = _real_qt_clipboard
    sys.modules.pop("pyperclip", None)
ck("worker read/snapshot/write/restore all succeeded",
   results.get("read") == "threaded"
   and results.get("snap") is not None
   and results.get("write") is True
   and results.get("restore") is True, repr(results))
ck("every Qt clipboard access ran on the UI thread",
   bool(seen_idents) and all(i == MAIN_IDENT for i in seen_idents),
   repr(seen_idents))
ck("worker restore put the rich original back",
   cb.text() == "threaded" and cb.mimeData().html() == "<b>threaded</b>")

# Timeout: UI thread not pumping -> honest failure, and the cancelled
# queued call must not run later when events resume.
seen_idents.clear()
CB._qt_clipboard = _recording_clipboard
_saved_timeout = CB._QT_CALL_TIMEOUT_S
CB._QT_CALL_TIMEOUT_S = 0.2
try:
    results.clear()
    worker = threading.Thread(
        target=lambda: results.__setitem__("read", CB.read_text_qt()))
    worker.start()
    worker.join(5)  # deliberately NOT pumping events
    ck("marshaled call times out honestly instead of hanging",
       not worker.is_alive() and results.get("read") == "",
       repr(results))
    app.processEvents()
    time.sleep(0.05)
    app.processEvents()
    ck("cancelled queued call never touches the clipboard",
       seen_idents == [], repr(seen_idents))
finally:
    CB._QT_CALL_TIMEOUT_S = _saved_timeout
    CB._qt_clipboard = _real_qt_clipboard

# === 4. macOS fallback honesty (fake AppKit) ============================

class _FakePBItem:
    def __init__(self, entries=None):
        self._entries = list(entries or [])
        self.refuse = False

    def types(self):
        return [t for t, _ in self._entries]

    def dataForType_(self, pbtype):
        for t, d in self._entries:
            if t == pbtype:
                return d
        return None

    def setData_forType_(self, data, pbtype):
        if self.refuse:
            return False
        self._entries.append((pbtype, data))
        return True


class _FakePasteboard:
    def __init__(self):
        self.items = []
        self.clear_calls = 0
        self.write_ok = True
        self.write_failures = 0
        self.written = None

    def pasteboardItems(self):
        return list(self.items)

    def types(self):
        return [t for item in self.items for t in item.types()]

    def stringForType_(self, pbtype):
        for item in self.items:
            data = item.dataForType_(pbtype)
            if data is not None:
                return bytes(data).decode("utf-8", "replace")
        return None

    def clearContents(self):
        self.clear_calls += 1
        self.items = []
        return self.clear_calls

    def writeObjects_(self, objects):
        if self.write_failures > 0:
            self.write_failures -= 1
            return False
        if not self.write_ok:
            return False
        self.items = list(objects)
        self.written = objects
        return True


def _fake_appkit(pb, refuse_items=False):
    class _ItemAlloc:
        @staticmethod
        def alloc():
            return _ItemAlloc()

        def init(self):
            item = _FakePBItem()
            item.refuse = refuse_items
            return item

    return types.SimpleNamespace(
        NSPasteboard=types.SimpleNamespace(
            generalPasteboard=lambda: pb),
        NSPasteboardItem=_ItemAlloc)


_saved_appkit = sys.modules.get("AppKit")
_saved_sequence = CB.sequence
# The fake pasteboard needs its OWN generation counter: with the real
# sequence() the guard sees the runner's unchanged changeCount while
# the fake content changes, concludes "still ours", and overwrites
# the simulated user copy (mac CI failure). Bump _fake_seq at every
# simulated external copy, exactly as NSPasteboard would.
_fake_seq = [100]
CB.sequence = lambda: _fake_seq[0]
try:
    sys.platform = "darwin"

    # No PyObjC: Qt mime fallback, rich formats preserved, no
    # text-only imitation.
    sys.modules["AppKit"] = None  # import AppKit raises
    set_rich(text="mac fallback", html="<b>mac</b>")
    snap = CB.snapshot()
    ck("macOS without PyObjC snapshots via Qt mime",
       snap is not None and snap[0] == "qt-mime"
       and dict(snap[3]).get("text/html") == b"<b>mac</b>", repr(snap))
    cb.setText("captured")
    CB.note_own_clipboard(snap, "captured")
    ck("macOS Qt-fallback restore preserves rich formats",
       CB.restore(snap) is True
       and cb.mimeData().html() == "<b>mac</b>")

    # PyObjC present but a promised type has no data: fail closed.
    pb = _FakePasteboard()
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"hi"),
                             ("com.example.promised", None)])]
    # dataForType_ returns the stored None for the promised type.
    sys.modules["AppKit"] = _fake_appkit(pb)
    ck("macOS promised type without data fails snapshot closed",
       CB.snapshot() is None)

    # Faithful mac snapshot/restore + newer-copy guard.
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"orig"),
                             ("public.html", b"<b>orig</b>")])]
    snap = CB.snapshot()
    ck("macOS snapshot captures every type",
       snap == [[("public.utf8-plain-text", b"orig"),
                 ("public.html", b"<b>orig</b>")]], repr(snap))
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"captured")])]
    _fake_seq[0] += 1  # synthetic copy landed
    CB.note_own_clipboard(snap, "captured")
    ck("macOS restore puts types back",
       CB.restore(snap) is True
       and pb.stringForType_("public.html") == "<b>orig</b>")
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"user new")])]
    _fake_seq[0] += 1  # user copied after our restore
    ck("macOS restore preserves newer user copy",
       CB.restore(snap) is True
       and pb.stringForType_("public.utf8-plain-text") == "user new")

    # setData refusal: restore fails BEFORE clearing.
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"orig")])]
    snap = CB.snapshot()
    pb.items = [_FakePBItem([("public.utf8-plain-text", b"captured")])]
    _fake_seq[0] += 1
    CB.note_own_clipboard(snap, "captured")
    sys.modules["AppKit"] = _fake_appkit(pb, refuse_items=True)
    clears_before = pb.clear_calls
    ck("macOS refused setData reports failure, clipboard untouched",
       CB.restore(snap) is False
       and pb.clear_calls == clears_before
       and pb.stringForType_("public.utf8-plain-text") == "captured")

    # writeObjects failure: reported, previous content rolled back.
    sys.modules["AppKit"] = _fake_appkit(pb)
    pb.write_failures = 1  # first write fails, rollback succeeds
    ck("macOS failed writeObjects reports failure (not success)",
       CB.restore(snap) is False)
    ck("macOS failed writeObjects rolls back prior content",
       pb.stringForType_("public.utf8-plain-text") == "captured",
       repr(pb.stringForType_("public.utf8-plain-text")))
finally:
    sys.platform = "linux"
    CB.sequence = _saved_sequence
    if _saved_appkit is not None:
        sys.modules["AppKit"] = _saved_appkit
    else:
        sys.modules.pop("AppKit", None)

# === 5. Windows formats (fake user32/kernel32) ==========================

class _FakeWinClipboard:
    """In-memory Win32 clipboard: format -> bytes, real HGLOBAL-ish
    buffers so ctypes.memmove/string_at in the port work verbatim."""

    def __init__(self):
        self.formats = {}
        self._buffers = {}
        self._next_handle = 1000
        self.opened = False
        self.unreadable = set()

    # user32
    def OpenClipboard(self, hwnd):
        self.opened = True
        return 1

    def CloseClipboard(self):
        self.opened = False
        return 1

    def EnumClipboardFormats(self, fmt):
        keys = sorted(self.formats)
        if fmt == 0:
            return keys[0] if keys else 0
        idx = keys.index(fmt) if fmt in keys else -1
        return keys[idx + 1] if 0 <= idx + 1 < len(keys) else 0

    def GetClipboardData(self, fmt):
        if fmt in self.unreadable or fmt not in self.formats:
            return None
        return self._alloc(self.formats[fmt])

    def SetClipboardData(self, fmt, handle):
        buf, size = self._buffers[handle]
        self.formats[fmt] = ctypes.string_at(
            ctypes.addressof(buf), size)
        return handle

    def EmptyClipboard(self):
        self.formats = {}
        return 1

    # kernel32
    def _alloc(self, data):
        self._next_handle += 1
        buf = ctypes.create_string_buffer(max(1, len(data)))
        if data:
            ctypes.memmove(buf, data, len(data))
        self._buffers[self._next_handle] = (buf, len(data))
        return self._next_handle

    def GlobalAlloc(self, flags, size):
        return self._alloc(b"\x00" * size)

    def GlobalLock(self, handle):
        buf, _size = self._buffers[handle]
        return ctypes.addressof(buf)

    def GlobalUnlock(self, handle):
        return 1

    def GlobalSize(self, handle):
        return self._buffers[handle][1]

    def GlobalFree(self, handle):
        self._buffers.pop(handle, None)
        return None


fake_win = _FakeWinClipboard()
_saved_win_apis = CB._win32_apis
CB._win32_apis = lambda: (fake_win, fake_win)
# Same isolation as section 4: the guard must read the FAKE
# clipboard's sequence number, not the runner's real one (which
# stands still while fake formats change and would license
# overwriting a simulated user copy).
_win_seq = [200]
CB.sequence = lambda: _win_seq[0]
try:
    sys.platform = "win32"
    uni = "héllo".encode("utf-16-le") + b"\x00\x00"
    fake_win.formats = {13: uni, 49321: b"<html>rich</html>"}
    snap = CB.snapshot()
    ck("windows snapshot captures every format",
       snap is not None and dict(snap).get(49321) == b"<html>rich</html>"
       and dict(snap).get(13) == uni, repr(snap))

    # Our plain write, then restore.
    fake_win.formats = {13: "ours".encode("utf-16-le") + b"\x00\x00"}
    _win_seq[0] += 1
    with CB._STATE_LOCK:
        CB._LAST_OWN_WRITE = {"text": "ours", "seq": None,
                              "at": time.monotonic() + 1}
    ck("windows restore overwrites our own write",
       CB.restore(snap) is True
       and fake_win.formats.get(49321) == b"<html>rich</html>")

    # Newer user copy preserved.
    fake_win.formats = {13: "user new".encode("utf-16-le") + b"\x00\x00",
                        49321: b"<html>new</html>"}
    _win_seq[0] += 1  # user copied after our restore
    ck("windows restore preserves newer user copy",
       CB.restore(snap) is True
       and fake_win.formats.get(49321) == b"<html>new</html>")

    # Unreadable (delayed-render) format: snapshot fails closed.
    fake_win.formats = {13: uni, 49321: b"x"}
    fake_win.unreadable = {49321}
    ck("windows unreadable format fails snapshot closed",
       CB.snapshot() is None)
    fake_win.unreadable = set()

    # CF_BITMAP beside CF_DIB: bitmap skipped (regenerated), DIB kept.
    fake_win.formats = {2: b"hbitmap-not-hglobal", 8: b"DIBBYTES"}
    snap = CB.snapshot()
    ck("windows CF_BITMAP skipped when DIB present",
       snap is not None and dict(snap) == {8: b"DIBBYTES"}, repr(snap))
    # CF_BITMAP alone: no faithful capture -> fail closed.
    fake_win.formats = {2: b"hbitmap-not-hglobal"}
    ck("windows CF_BITMAP alone fails snapshot closed",
       CB.snapshot() is None)
finally:
    sys.platform = "linux"
    CB.sequence = _saved_sequence
    CB._win32_apis = _saved_win_apis
    with CB._STATE_LOCK:
        CB._LAST_OWN_WRITE = None

cb.clear()
app.processEvents()
try:
    from PySide6.QtCore import QEvent
    for _w in list(app.topLevelWidgets()):
        _w.close()
        _w.deleteLater()
    app.processEvents()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
    app.quit()
    app.processEvents()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
except Exception:  # noqa: BLE001
    pass
sys.platform = REAL_PLATFORM

_code = 1 if fail else 0
if fail:
    print("FAIL %d/%d" % (len(fail), n[0]))
    for f in fail:
        print("  -", f)
else:
    print("regress_p1_clipboard_robustness: all checks ok (%d assertions)"
          % n[0])
sys.stdout.flush()
sys.stderr.flush()
if REAL_PLATFORM in ("darwin", "win32"):
    # Verdict printed/flushed and Qt teardown done above; interpreter
    # finalization destroying QApplication segfaulted on mac CI
    # (rc=-11) and access-violated on Windows (rc=3221225477).
    os._exit(_code)
raise SystemExit(_code)
