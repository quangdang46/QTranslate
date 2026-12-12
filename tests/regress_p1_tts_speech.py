"""Regression (issue #36 part C): TTS slow speed actually sent,
speech-CLI argv ``--`` guard, no embedded speech API key, and
speech recognition timeout/cancellation off the UI thread.

Offline: provider fetches and subprocesses are mocked; config is
isolated to a temp Options.json before any config load (AGENTS.md).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TMP = tempfile.mkdtemp(prefix="qt_p1_tts_speech_")
from qtranslate import config as _config  # noqa: E402

_config.DEFAULT_PATH = os.path.join(_TMP, "Options.json")

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


# ------------------------------------------------- 1. TTS slow speed
from qtranslate import tts as T  # noqa: E402

_urls = []
_orig_fetch = T._fetch_audio
T._fetch_audio = lambda url, what: (_urls.append(url), b"MP3")[1]
try:
    # Long enough to force >1 chunk on the primary chunked path --
    # the path that used to drop `slow` on the floor.
    _long = " ".join(["hello"] * 80)
    T.google_tts(_long, "en", slow=True)
    ck("slow: chunked google requests sent", len(_urls) >= 2, repr(_urls))
    ck("slow: every chunk carries ttsspeed=0.24",
       all("ttsspeed=0.24" in u for u in _urls), repr(_urls))
    _urls.clear()
    T.google_tts(_long, "en", slow=False)
    ck("fast: no ttsspeed on any chunk",
       _urls and all("ttsspeed" not in u for u in _urls), repr(_urls))
    # The tw-ob fallback pass honours slow too.
    _urls.clear()
    T._gt_chunks_endpoint("hi there", "en", True, "tw-ob", False)
    ck("slow: tw-ob fallback carries ttsspeed",
       _urls and all("ttsspeed=0.24" in u for u in _urls), repr(_urls))
finally:
    T._fetch_audio = _orig_fetch

# ------------------------------------------- 2. player argv '--' guard
from qtranslate import player as P  # noqa: E402
from qtranslate.services import system_tts as ST  # noqa: E402

_popens = []


class _FakePopen:
    def __init__(self, cmd, **kw):
        _popens.append(list(cmd))

    def wait(self):
        return 0

    def kill(self):
        pass


_orig_popen, _orig_which, _orig_voice = (
    subprocess.Popen, shutil.which, ST.preferred_voice)
subprocess.Popen = _FakePopen
ST.preferred_voice = lambda lang="": None
try:
    # macOS `say`: dash-leading text must not parse as flags.
    P._speak_darwin("-o /tmp/pwned hello", "en", slow=True)
    ck("say argv guard", _popens[-1][-2:] == ["--", "-o /tmp/pwned hello"],
       repr(_popens[-1]))
    ck("say slow rate kept", _popens[-1][1:3] == ["-r", "120"],
       repr(_popens[-1]))
    P._speak_darwin("hello", "en")
    ck("say normal argv unchanged (no --)",
       _popens[-1] == ["say", "hello"], repr(_popens[-1]))

    # Linux espeak.
    shutil.which = lambda name: ("/usr/bin/espeak-ng"
                                 if name == "espeak-ng" else None)
    name = P._speak_linux("--help", "en", slow=True)
    ck("espeak backend", name == "espeak-ng", repr(name))
    ck("espeak argv guard + slow rate",
       _popens[-1] == ["/usr/bin/espeak-ng", "-s", "110", "--", "--help"],
       repr(_popens[-1]))
    P._speak_linux("hi", "auto")
    ck("espeak normal argv unchanged (no --)",
       _popens[-1] == ["/usr/bin/espeak-ng", "-s", "175", "hi"],
       repr(_popens[-1]))

    # Linux spd-say fallback: guard AND slow rate (was ignored).
    shutil.which = lambda name: ("/usr/bin/spd-say"
                                 if name == "spd-say" else None)
    name = P._speak_linux("-S stop everything", "en", slow=True)
    ck("spd-say backend", name == "spd-say", repr(name))
    ck("spd-say argv guard + slow rate",
       _popens[-1] == ["/usr/bin/spd-say", "-l", "en", "-r", "-50",
                       "--", "-S stop everything"], repr(_popens[-1]))
    P._speak_linux("hola", "es-MX")
    ck("spd-say normal argv unchanged (no --, no rate)",
       _popens[-1] == ["/usr/bin/spd-say", "-l", "es-MX", "hola"],
       repr(_popens[-1]))
finally:
    subprocess.Popen, shutil.which, ST.preferred_voice = (
        _orig_popen, _orig_which, _orig_voice)

# --------------------------------- 3. speech input: no embedded key
from qtranslate import speech_input as S  # noqa: E402

_src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "qtranslate", "speech_input.py"),
    encoding="utf-8").read()
ck("no embedded Google API key literal",
   not re.search(r"AIza[0-9A-Za-z_\-]{10,}", _src))
ck("no embedded-key constant assignment",
   not re.search(r"(?m)^GOOGLE_KEY\s*=", _src))
ck("no GOOGLE_KEY attribute", not hasattr(S, "GOOGLE_KEY"))

# Missing key -> disabled with a clear message (isolated config dir
# has no secrets.json, so the default lookup finds nothing).
try:
    S.build_urls(pair="p")
    ck("missing key raises", False, "build_urls succeeded without a key")
except S.SpeechInputDisabledError as exc:
    ck("missing key -> disabled message",
       "disabled" in str(exc) and "speech.googleApiKey" in str(exc),
       str(exc))

# User-configured key via secrets.json is honoured.
_secrets_path = os.path.join(_TMP, "secrets.json")
with open(_secrets_path, "w", encoding="utf-8") as fh:
    json.dump({"speech.googleApiKey": "user configured/key"}, fh)
_u = S.build_urls(pair="p", secrets_path=_secrets_path)
ck("configured key used (url-encoded)",
   "key=user%20configured%2Fkey" in _u["up"]
   and "key=user%20configured%2Fkey" in _u["down"], repr(_u))
_u2 = S.build_urls(pair="p", api_key="explicit-key")
ck("explicit key used", "key=explicit-key" in _u2["up"], repr(_u2))

# ------------------------------- 4. recognition timeout + cancellation
ck("run_recognition returns value",
   S.run_recognition(lambda: "xin chao", timeout_s=2.0) == "xin chao")


def _boom():
    raise ValueError("mic exploded")


try:
    S.run_recognition(_boom, timeout_s=2.0)
    ck("recognizer error propagates", False, "no exception")
except ValueError:
    ck("recognizer error propagates", True)

_t0 = time.monotonic()
try:
    S.run_recognition(lambda: time.sleep(5), timeout_s=0.15)
    ck("timeout raises", False, "no exception")
except TimeoutError:
    ck("timeout raises promptly", time.monotonic() - _t0 < 2.0,
       "%.2fs" % (time.monotonic() - _t0))

_cancel = threading.Event()
threading.Timer(0.1, _cancel.set).start()
_t0 = time.monotonic()
try:
    S.run_recognition(lambda: time.sleep(5), timeout_s=30.0,
                      cancel_event=_cancel)
    ck("cancel raises", False, "no exception")
except S.RecognitionCancelled:
    ck("cancel raises promptly", time.monotonic() - _t0 < 2.0,
       "%.2fs" % (time.monotonic() - _t0))

_called = []
_preset = threading.Event()
_preset.set()
try:
    S.run_recognition(lambda: _called.append(1), timeout_s=2.0,
                      cancel_event=_preset)
    ck("pre-cancelled raises", False, "no exception")
except S.RecognitionCancelled:
    ck("pre-cancelled never calls recognizer", _called == [], repr(_called))

# The hotkey must route through the bounded worker, not block the UI
# thread in the recogniser (structural pin on qt/app.py).
_app_src = open(os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "qtranslate", "qt", "app.py"),
    encoding="utf-8").read()
_fn = _app_src[_app_src.index("def hotkey_speech_input"):]
_fn = _fn[:_fn.index("\n    def ", 10)]
ck("hotkey uses run_recognition worker", "run_recognition" in _fn)
ck("hotkey spawns a thread", "threading.Thread" in _fn)
ck("hotkey second press cancels", "_speech_cancel" in _fn
   and "cancelled" in _fn)

if fails:
    print("FAIL %d" % len(fails))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_p1_tts_speech: all checks ok (%d assertions)" % n[0])
