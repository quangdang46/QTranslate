"""Regression: P1 updater/startup robustness (batch 5).

Pins, with mocked network and isolated config/history:
  * ClearHistoryOnExit on window X-close (not only tray quit),
    minimize-to-tray NOT clearing, and Contents.* scrubbed when
    history is disabled or cleared on exit;
  * single-instance before extensions load and before crash-report
    deletion, crash hook early + threading.excepthook + Qt capture;
  * updater asset fullmatch, x64-over-arm64 arch preference,
    https/GitHub-only download+release URLs, bounded streaming
    read, honoured timeout, auto-check trigger/schedule and a
    default consistent across config/UI/code;
  * corrupt History.json quarantined on the app load/save path.
"""
import glob
import io
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

fail = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fail.append(name + (" -- " + str(detail) if detail else ""))


_tmp = tempfile.mkdtemp(prefix="qt_p1_upd_")
import qtranslate.config as C  # noqa: E402

C.DEFAULT_PATH = os.path.join(_tmp, "Options.json")
HISTORY = os.path.join(_tmp, "History.json")
EXCEPTIONS = os.path.join(_tmp, "Exceptions.json")


def write_cfg(general=None, contents=None, update=None):
    cfg = {"General": dict(general or {}),
           "Contents": dict(contents or {}),
           "Update": dict(update or {})}
    with open(C.DEFAULT_PATH, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh)
    return cfg


def read_cfg():
    with open(C.DEFAULT_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def write_history(items):
    with open(HISTORY, "w", encoding="utf-8") as fh:
        json.dump(items, fh)


def read_history():
    with open(HISTORY, encoding="utf-8") as fh:
        return json.load(fh)


write_cfg()
write_history([])

from qtranslate import crash as CR  # noqa: E402
from qtranslate import single_instance as SI  # noqa: E402
from qtranslate import update_check as U  # noqa: E402
import qtranslate.qt.app as appmod  # noqa: E402

appmod.HISTORY_PATH = HISTORY

# ---------------------------------------------------------------- crash
CR.install_crash_hook()
ck("sys.excepthook installed",
   getattr(sys.excepthook, "_qtranslate_crash_hook", False))
ck("threading.excepthook installed",
   getattr(threading.excepthook, "_qtranslate_crash_hook", False))
CR.install_crash_hook()  # idempotent: must not stack/wrap itself
ck("crash hook install is idempotent",
   getattr(sys.excepthook, "_qtranslate_crash_hook", False)
   and getattr(threading.excepthook, "_qtranslate_crash_hook", False))


def exception_entries():
    if not os.path.exists(EXCEPTIONS):
        return []
    with open(EXCEPTIONS, encoding="utf-8") as fh:
        return json.load(fh)


if os.path.exists(EXCEPTIONS):
    os.remove(EXCEPTIONS)
_err = io.StringIO()
_old_err = sys.stderr
sys.stderr = _err
try:
    def _boom():
        raise ValueError("worker boom ?key=SECRETTOKEN123")
    _t = threading.Thread(target=_boom, name="p1-worker")
    _t.start()
    _t.join(5)
finally:
    sys.stderr = _old_err
_entries = exception_entries()
ck("worker-thread exception recorded",
   any("worker boom" in (e.get("path") or "") for e in _entries),
   _entries)
ck("worker-thread crash text redacted",
   all("SECRETTOKEN123" not in (e.get("path") or "")
       for e in _entries)
   and "SECRETTOKEN123" not in _err.getvalue())

# Qt message capture: fatal recorded, warning not.
_before = len(exception_entries())


class _Mode:
    def __init__(self, name, value):
        self.name, self.value = name, value


_old_err = sys.stderr
sys.stderr = io.StringIO()
try:
    CR._qt_message_handler(_Mode("QtFatalMsg", 3), None,
                           "qt fatal token=SECRETTOKEN123")
    CR._qt_message_handler(_Mode("QtWarningMsg", 1), None, "just a warning")
finally:
    sys.stderr = _old_err
_entries = exception_entries()
ck("Qt fatal message recorded (redacted)",
   len(_entries) == _before + 1
   and "qt fatal" in (_entries[-1].get("path") or "")
   and "SECRETTOKEN123" not in (_entries[-1].get("path") or ""),
   _entries[-2:])

# Startup ordering (structural): hook -> single -> consume -> extensions.
_app_src = open(os.path.join(ROOT, "qtranslate", "qt", "app.py"),
                encoding="utf-8").read()
_main_src = _app_src[_app_src.index("def main("):]
ck("main: crash hook before single-instance",
   _main_src.index("install_crash_hook")
   < _main_src.index("ensure_single"))
ck("main: single-instance before crash-report deletion",
   _main_src.index("ensure_single")
   < _main_src.index("consume_crash_reports"))
ck("main: single-instance before extensions load",
   _main_src.index("ensure_single")
   < _main_src.index("load_user_extensions"))
ck("main: auto-check triggered explicitly at startup",
   "maybe_auto_check(app)" in _main_src)
ck("main: aboutToQuit funnels through exit cleanup",
   "aboutToQuit.connect(app._handle_exit_cleanup)" in _main_src)
_start_src = open(os.path.join(ROOT, "start_qt.py"),
                  encoding="utf-8").read()
ck("launcher: crash hook + single-instance before PySide6 import",
   _start_src.index("install_crash_hook")
   < _start_src.index("ensure_single")
   < _start_src.index("import PySide6"))

# Exact multi-instance flag only.
_seen = []
ck("substring flag does not bypass single-instance",
   SI.ensure_single(["x-allow-multiple-instances"],
                    find_window=lambda: 7,
                    activate=lambda h: _seen.append(h)) is True
   and _seen == [7])
ck("exact dashed flag bypasses single-instance",
   SI.ensure_single(["--allow-multiple-instances"],
                    find_window=lambda: 7,
                    activate=lambda h: _seen.append(h)) is False
   and _seen == [7])

# ---------------------------------------------------------------- updater
ck("fullmatch: .zip.backup rejected",
   U.select_download_asset(
       ["QTranslate-0.2.0-windows-x64.zip.backup"],
       platform="windows", arch="x64") is None)
ck("fullmatch: prefixed name rejected",
   U.select_download_asset(
       ["evil-QTranslate-0.2.0-windows-x64.zip"],
       platform="windows", arch="x64") is None)
ck("fullmatch: .zip.exe rejected",
   U.select_download_asset(
       ["QTranslate-0.2.0-windows-x64.zip.exe"],
       platform="windows", arch="x64") is None)
ck("x64 preferred over arm64 (alphabetical arm64 first)",
   U.select_download_asset(
       ["QTranslate-0.2.0-windows-arm64.zip",
        "QTranslate-0.2.0-windows-x64.zip"],
       platform="windows", arch="x64")
   == "QTranslate-0.2.0-windows-x64.zip")
ck("arm64 host gets arm64",
   U.select_download_asset(
       ["QTranslate-0.2.0-windows-x64.zip",
        "QTranslate-0.2.0-windows-arm64.zip"],
       platform="windows", arch="arm64")
   == "QTranslate-0.2.0-windows-arm64.zip")
ck("unknown arch prefers x64 over arm64",
   U.select_download_asset(
       ["QTranslate-0.2.0-macos-arm64.dmg",
        "QTranslate-0.2.0-macos-x64.dmg"],
       platform="darwin", arch="")
   == "QTranslate-0.2.0-macos-x64.dmg")
ck("windows zip does not leak onto darwin as portable",
   U.select_download_asset(
       ["QTranslate-0.2.0-windows-x64.zip"],
       platform="darwin", arch="x64") is None)
ck("macos dmg does not leak onto windows/linux",
   U.select_download_asset(
       ["QTranslate-0.2.0-macos-arm64.dmg"],
       platform="windows", arch="x64") is None
   and U.select_download_asset(
       ["QTranslate-0.2.0-macos-arm64.dmg"],
       platform="linux", arch="x64") is None)
ck("prerelease version asset matches",
   U.select_download_asset(
       ["QTranslate-0.2.0-beta-windows-x64.zip"],
       platform="windows", arch="x64")
   == "QTranslate-0.2.0-beta-windows-x64.zip")

for _url, _ok in [
        ("https://github.com/q/QTranslate/releases/download/v0.2.0/x.zip",
         True),
        ("https://objects.githubusercontent.com/x", True),
        ("https://release-assets.githubusercontent.com/x", True),
        ("http://github.com/x.zip", False),
        ("https://github.com.evil.example/x.zip", False),
        ("https://evilgithub.com/x.zip", False),
        ("https://user:pass@github.com/x.zip", False),
        ("https://github.com:8443/x.zip", False),
        ("file:///etc/passwd", False),
        ("javascript:alert(1)", False)]:
    ck("trusted-url %s -> %s" % (_url, _ok),
       U.is_trusted_github_url(_url) is _ok)


class _Resp:
    """Streaming response double: records how much was actually read."""

    def __init__(self, body, headers=None):
        self._body = body
        self.headers = headers or {}
        self.served = 0
        self.max_want = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            size = len(self._body) - self.served
        self.max_want = max(self.max_want, size)
        chunk = self._body[self.served:self.served + size]
        self.served += len(chunk)
        return chunk


def _release(assets, html="https://github.com/q/QTranslate/releases/v9"):
    return json.dumps({
        "tag_name": "v9.0.0", "body": "notes", "html_url": html,
        "assets": [{"name": name, "browser_download_url": url}
                   for name, url in assets]}).encode()


import qtranslate.common as _common  # noqa: E402
import qtranslate.session as _session  # noqa: E402

_orig_open = _common.http_open
try:
    # Evil x64 URL is not a candidate; trusted arm64 wins instead.
    _common.http_open = lambda req, opener=None: _Resp(_release([
        ("QTranslate-9.0.0-windows-x64.zip",
         "https://evil.example/QTranslate-9.0.0-windows-x64.zip"),
        ("QTranslate-9.0.0-windows-arm64.zip",
         "https://github.com/q/QTranslate/releases/download/v9/"
         "QTranslate-9.0.0-windows-arm64.zip")]))
    res = U.check_for_update(platform="windows", arch="x64")
    ck("untrusted download URL skipped for trusted asset",
       res["download_url"].endswith("windows-arm64.zip"), res)

    _common.http_open = lambda req, opener=None: _Resp(_release([
        ("QTranslate-9.0.0-windows-x64.zip",
         "http://github.com/x.zip")],
        html="https://evil.example/releases"))
    res = U.check_for_update(platform="windows", arch="x64")
    ck("all-untrusted URLs -> empty download_url and url",
       res["download_url"] == "" and res["url"] == "", res)

    # Timeout honoured as a deadline budget inside the net layer.
    _budgets = []

    def _timed_open(req, opener=None):
        _budgets.append(_session.remaining_budget())
        return _Resp(_release([]))

    _common.http_open = _timed_open
    res = U.check_for_update(timeout=5, platform="windows")
    ck("explicit timeout reaches net layer as budget",
       _budgets and _budgets[0] is not None
       and 4.0 < _budgets[0] <= 5.0, _budgets)
    _budgets.clear()
    res = U.check_for_update(timeout=0, platform="windows")
    ck("non-positive timeout rejected without a request",
       res["status"] == "error" and not _budgets, res)

    # Bounded streaming read: cap enforced while reading.
    _orig_cap = U.MAX_RESPONSE_BYTES
    U.MAX_RESPONSE_BYTES = 1024
    try:
        _big = _Resp(b"x" * 200000)
        _common.http_open = lambda req, opener=None: _big
        res = U.check_for_update(platform="windows")
        ck("oversized body -> error", res["status"] == "error"
           and "oversized" in res["error"], res)
        ck("oversized body not fully read (streaming cap)",
           _big.served <= 1024 + 1, _big.served)
        _declared = _Resp(b"x" * 10,
                          headers={"Content-Length": "999999"})
        _common.http_open = lambda req, opener=None: _declared
        res = U.check_for_update(platform="windows")
        ck("declared oversize rejected before reading",
           res["status"] == "error" and _declared.served == 0, res)
    finally:
        U.MAX_RESPONSE_BYTES = _orig_cap
finally:
    _common.http_open = _orig_open

# Auto-check default consistency + due gate.
ck("auto-check default matches config seed",
   U.AUTO_CHECK_DEFAULT
   == C.default_config()["Update"]["CheckForUpdates"])
ck("absent key -> not due (default off)",
   U.auto_check_due(section={}) is False)
ck("enabled + never checked -> due",
   U.auto_check_due(section={"CheckForUpdates": True}) is True)
ck("enabled + checked recently -> not due",
   U.auto_check_due(now=1000000.0,
                    section={"CheckForUpdates": True,
                             "LastCheckAt": 999999.0}) is False)
ck("disabled + never checked -> not due",
   U.auto_check_due(section={"CheckForUpdates": False}) is False)

# ------------------------------------------------------------- Qt surface
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

qapp = QApplication.instance() or appmod._QApplication([])
ck("app uses exception-capturing QApplication",
   isinstance(qapp, appmod._QApplication))

# Qt slot exception capture (notify override and/or excepthook).
if os.path.exists(EXCEPTIONS):
    os.remove(EXCEPTIONS)
_btn = QPushButton("boom")
_btn.clicked.connect(
    lambda: (_ for _ in ()).throw(ValueError("slot boom")))
_old_err = sys.stderr
sys.stderr = io.StringIO()
try:
    _btn.click()
    qapp.processEvents()
finally:
    sys.stderr = _old_err
ck("Qt slot exception recorded",
   any("slot boom" in (e.get("path") or "")
       for e in exception_entries()), exception_entries())

# Auto-check actually triggers (and arms its schedule) when due.
write_cfg(update={"CheckForUpdates": True, "LastCheckAt": 0})
_called = threading.Event()
_orig_check = U.check_for_update
U.check_for_update = lambda *a, **k: (
    _called.set(),
    {"status": "current", "version": "v0.1.0", "notes": "",
     "url": "", "download_url": "", "error": ""})[1]
U._last_auto_attempt = 0.0
try:
    ck("maybe_auto_check starts a check when due",
       U.maybe_auto_check(object()) is True)
    ck("auto-check worker actually ran", _called.wait(5))
    qapp.processEvents()
    ck("second maybe_auto_check does not double-spawn",
       U.maybe_auto_check(object()) is False)
    ck("auto-check poll timer armed",
       U._auto_timer is not None
       and U._auto_timer.interval() == U.AUTO_CHECK_POLL_MS)
    _deadline = time.time() + 5
    while time.time() < _deadline and not float(
            read_cfg()["Update"].get("LastCheckAt") or 0) > 0:
        qapp.processEvents()
        time.sleep(0.02)
    ck("successful auto-check stamped LastCheckAt",
       float(read_cfg()["Update"].get("LastCheckAt") or 0) > 0,
       read_cfg())
finally:
    U.check_for_update = _orig_check
    U._last_auto_attempt = 0.0

# Dialog never offers/opens untrusted URLs.
import PySide6.QtGui as _G  # noqa: E402
import PySide6.QtWidgets as _W  # noqa: E402

_opened = []


class _FakeDesktop:
    @staticmethod
    def openUrl(url):
        _opened.append(url.toString())


class _RecBox(_W.QMessageBox):
    CLICK = None
    texts = []

    def addButton(self, *a, **kw):
        btn = super().addButton(*a, **kw)
        _RecBox.texts.append(btn.text())
        return btn

    def exec(self):
        for b in self.buttons():
            if b.text() == type(self).CLICK:
                b.click()
                break
        return 0


_real_box, _real_desk = _W.QMessageBox, _G.QDesktopServices
_W.QMessageBox, _G.QDesktopServices = _RecBox, _FakeDesktop
try:
    _RecBox.texts, _opened = [], []
    _RecBox.CLICK = "Download"
    U.show_update_result(None, {
        "status": "update", "version": "v9", "notes": "n",
        "url": "https://evil.example/r",
        "download_url": "https://evil.example/x.zip", "error": ""})
    ck("dialog offers no button for untrusted URLs",
       _RecBox.texts == ["Close"] and _opened == [],
       (_RecBox.texts, _opened))
    _RecBox.texts, _opened = [], []
    _good = ("https://github.com/q/QTranslate/releases/download/"
             "v9/QTranslate-9.0.0-windows-x64.zip")
    U.show_update_result(None, {
        "status": "update", "version": "v9", "notes": "n",
        "url": "https://github.com/q/QTranslate/releases/v9",
        "download_url": _good, "error": ""})
    ck("dialog Download opens trusted GitHub URL",
       "Download" in _RecBox.texts and _opened == [_good],
       (_RecBox.texts, _opened))
finally:
    _W.QMessageBox, _G.QDesktopServices = _real_box, _real_desk

# ------------------------------------------------- corrupt history wiring
with open(HISTORY, "w", encoding="utf-8") as fh:
    fh.write("{not json SECRET-HISTORY")
ck("corrupt History.json loads as []",
   appmod._load_history() == [])
_quarantined = glob.glob(HISTORY + ".corrupt-*")
ck("corrupt History.json quarantined with bytes preserved",
   len(_quarantined) == 1
   and "SECRET-HISTORY" in open(_quarantined[0],
                                encoding="utf-8").read(),
   _quarantined)
appmod._save_history([("google", "src", "res", False, "en", "vi")])
ck("save after quarantine writes fresh History.json",
   read_history() == [["google", "src", "res", False, "en", "vi"]]
   and len(glob.glob(HISTORY + ".corrupt-*")) == 1,
   read_history())
ck("app load round-trips saved history",
   appmod._load_history()
   == [("google", "src", "res", False, "en", "vi")])

# ------------------------------------------- contents / history on exit
from qtranslate.qt.main_window import MainWindow  # noqa: E402

write_cfg(general={"EnableHistory": True, "ClearHistoryOnExit": True,
                   "SaveContentsOnExit": True, "CloseAction": "exit"})
write_history([["google", "old src", "old res", False, "en", "vi"]])
app = appmod.QtApp([])
app.win = MainWindow(app)
win = app.win

# 1. X-close with CloseAction=exit clears history + scrubs Contents.
app.history = [("google", "old src", "old res", False, "en", "vi")]
win.src.setPlainText("secret source")
win.out.setPlainText("secret translation")
win.show()
qapp.processEvents()
win.close()
qapp.processEvents()
_cont = read_cfg().get("Contents", {})
ck("X-close clears History.json (ClearHistoryOnExit)",
   read_history() == [], read_history())
ck("X-close clears in-memory history", app.history == [])
ck("X-close scrubs Contents source/translation",
   _cont.get("EditSource") == "" and _cont.get("EditTranslation") == ""
   and _cont.get("EditBackTranslation") == "", _cont)

# 2. Minimize-to-tray close does NOT clear.
write_cfg(general={"EnableHistory": True, "ClearHistoryOnExit": True,
                   "SaveContentsOnExit": True,
                   "CloseAction": "minimize"})
write_history([["google", "keep", "keep res", False, "en", "vi"]])
app._exit_cleanup_done = False
app.history = [("google", "keep", "keep res", False, "en", "vi")]
win.show()
qapp.processEvents()
win.close()
qapp.processEvents()
ck("minimize close keeps history",
   len(read_history()) == 1 and len(app.history) == 1
   and not win.isVisible())

# 3. History disabled: persist/restore scrub, exit clears file.
write_cfg(general={"EnableHistory": False, "ClearHistoryOnExit": False,
                   "SaveContentsOnExit": True},
          contents={"EditSource": "old secret",
                    "EditTranslation": "old secret tr",
                    "EditBackTranslation": "old back"})
write_history([["google", "old", "old res", False, "en", "vi"]])
win.src.setPlainText("new secret")
win.out.setPlainText("new secret tr")
app._persist_contents()
_cont = read_cfg().get("Contents", {})
ck("history disabled: _persist_contents scrubs instead of saving",
   _cont.get("EditSource") == "" and _cont.get("EditTranslation") == ""
   and _cont.get("EditBackTranslation") == "", _cont)
write_cfg(general={"EnableHistory": False, "ClearHistoryOnExit": False,
                   "SaveContentsOnExit": True},
          contents={"EditSource": "old secret",
                    "EditTranslation": "old secret tr",
                    "EditBackTranslation": ""})
win.src.setPlainText("")
win.out.setPlainText("")
app._restore_contents()
_cont = read_cfg().get("Contents", {})
ck("history disabled: _restore_contents restores nothing, scrubs",
   win.src.toPlainText() == "" and win.out.toPlainText() == ""
   and _cont.get("EditSource") == "", _cont)
app._exit_cleanup_done = False
app.history = [("google", "old", "old res", False, "en", "vi")]
app._handle_exit_cleanup()
ck("history disabled: exit cleanup clears History.json",
   read_history() == [] and app.history == [])

# 4. History on + clear off: contents persist, history retained.
write_cfg(general={"EnableHistory": True, "ClearHistoryOnExit": False,
                   "SaveContentsOnExit": True})
write_history([["google", "keep", "keep res", False, "en", "vi"]])
app._exit_cleanup_done = False
app.history = [("google", "keep", "keep res", False, "en", "vi")]
win.src.setPlainText("remember me")
win.out.setPlainText("remembered")
win.back.setPlainText("")
app._handle_exit_cleanup()
_cont = read_cfg().get("Contents", {})
ck("clear-off exit persists Contents and keeps history",
   _cont.get("EditSource") == "remember me"
   and _cont.get("EditTranslation") == "remembered"
   and len(read_history()) == 1, (_cont, read_history()))
# Idempotent: a second cleanup (aboutToQuit after quit) is a no-op.
win.src.setPlainText("changed after exit")
app._handle_exit_cleanup()
ck("exit cleanup is idempotent",
   read_cfg().get("Contents", {}).get("EditSource") == "remember me")

if fail:
    print("FAIL %d/%d" % (len(fail), n[0]))
    for f in fail:
        print("  -", f)
    raise SystemExit(1)
print("regress_p1_updater_startup: all checks ok (%d assertions)" % n[0])
