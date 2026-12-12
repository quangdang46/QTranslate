"""Pin the TTS playback orchestration (row F BASS / Offline TTS fallback).

Native `FUN_00461642` plays an in-memory mp3 via BASS
(`BASS_StreamCreateFile(mem=TRUE,...)` + `BASS_SYNC_END` + `ChannelPlay
restart=1`); on failure the app falls back to SAPI. `player.play_text`
mirrors that chain per platform: online TTS mp3 -> platform player
(BASS/afplay/mpv-ffplay), any failure -> offline voice
(SAPI/say/espeak).

Offline: google_tts and the platform player/voice seams are
monkey-patched; no audio, no network.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


import qtranslate.player as P
import sys as _sys

_DARWIN = _sys.platform == "darwin"
_LINUX = _sys.platform.startswith("linux")
# The online mp3 player and the offline voice are platform functions:
# BASS/SAPI on Windows, afplay/say on macOS, mpv/ffplay + espeak/spd-say
# on Linux. The orchestration pinned here is the same on all three --
# online mp3 -> platform player, any failure -> offline voice -- so
# the seams patched below are the ones the running platform actually
# calls. (The Linux player returns the player name it used, which
# play_text reports as the backend; the fake returns "ffplay".)
_ONLINE_PLAYER = ("_play_mp3_bytes_darwin" if _DARWIN
                  else "_play_mp3_bytes_linux" if _LINUX
                  else "play_mp3_bytes")
_ONLINE_BACKEND = "afplay" if _DARWIN else "ffplay" if _LINUX else "bass"

# --- online path ---------------------------------------------------------
import qtranslate.tts as TTS

_calls = {}
_orig_tts = TTS.google_tts
_orig_bing_tts = getattr(TTS, "bing_tts", None)
_orig_play = getattr(P, _ONLINE_PLAYER)
_orig_speak = None

TTS.google_tts = lambda t, l, slow=False: (_calls.__setitem__("slow", slow),
                                           b"MP3")[1]


def _fake_online_player(data, block=True):
    _calls["bytes"] = data
    return _ONLINE_BACKEND


setattr(P, _ONLINE_PLAYER, _fake_online_player)
try:
    used = P.play_text("hello", "vi", slow=False)
    ck("online success uses the platform player",
       used == _ONLINE_BACKEND, used)
    ck("mp3 bytes passed to the player", _calls.get("bytes") == b"MP3")
    ck("slow flag forwarded to the TTS builder",
       _calls.get("slow") is False, repr(_calls.get("slow")))
finally:
    TTS.google_tts = _orig_tts
    setattr(P, _ONLINE_PLAYER, _orig_play)

# --- slow flag propagation ----------------------------------------------
TTS.google_tts = lambda t, l, slow=False: (_calls.__setitem__("slow2", slow),
                                           b"MP3")[1]
setattr(P, _ONLINE_PLAYER, lambda data, block=True: _ONLINE_BACKEND)
try:
    P.play_text("hello", "vi", slow=True)
    ck("slow=True reaches the TTS builder", _calls.get("slow2") is True,
       repr(_calls.get("slow2")))
finally:
    TTS.google_tts = _orig_tts
    setattr(P, _ONLINE_PLAYER, _orig_play)

# --- offline fallback ----------------------------------------------------
_seen = {}


def _boom(_t, _l, slow=False):
    raise RuntimeError("online down")


if _DARWIN:
    _orig_darwin_speak = P._speak_darwin

    def _darwin_speak(text, lang="", slow=False):
        _seen["text"] = text
        _seen["lang"] = lang
        _seen["rate"] = -4 if slow else 0

    P._speak_darwin = _darwin_speak
    TTS.google_tts = _boom
    TTS.bing_tts = _boom
    try:
        used = P.play_text("xin chào", "vi", slow=False)
        ck("online failure falls back to the offline voice",
           used == "say", used)
        ck("offline voice receives the text",
           _seen.get("text") == "xin chào", repr(_seen.get("text")))
        ck("voice rate is 0 at normal speed",
           _seen.get("rate") == 0, repr(_seen.get("rate")))
        ck("offline voice receives the language",
           _seen.get("lang") == "vi", repr(_seen.get("lang")))
        _seen.clear()
        P.play_text("x", "vi", slow=True)
        ck("voice rate is -4 when slow",
           _seen.get("rate") == -4, repr(_seen.get("rate")))
    finally:
        TTS.google_tts = _orig_tts
        TTS.bing_tts = _orig_bing_tts
        P._speak_darwin = _orig_darwin_speak
elif _LINUX:
    # Linux has no SAPI: the offline voice is espeak/spd-say via
    # _speak_linux, and slow is forwarded as a flag (the -s wpm
    # mapping lives inside _speak_linux), not as a SAPI rate.
    _orig_linux_speak = P._speak_linux

    def _linux_speak(text, lang="", slow=False):
        _seen["text"] = text
        _seen["lang"] = lang
        _seen["slow"] = slow
        return "espeak-ng"

    P._speak_linux = _linux_speak
    TTS.google_tts = _boom
    TTS.bing_tts = _boom
    try:
        used = P.play_text("xin chào", "vi", slow=False)
        ck("online failure falls back to the offline voice",
           used == "espeak-ng", used)
        ck("offline voice receives the text",
           _seen.get("text") == "xin chào", repr(_seen.get("text")))
        ck("offline voice receives the language",
           _seen.get("lang") == "vi", repr(_seen.get("lang")))
        ck("slow=False forwarded to the offline voice",
           _seen.get("slow") is False, repr(_seen.get("slow")))
        _seen.clear()
        P.play_text("x", "vi", slow=True)
        ck("slow=True forwarded to the offline voice",
           _seen.get("slow") is True, repr(_seen.get("slow")))
    finally:
        TTS.google_tts = _orig_tts
        TTS.bing_tts = _orig_bing_tts
        P._speak_linux = _orig_linux_speak
else:
    import qtranslate.sapi as SAPI
    _orig_sapi = SAPI.speak
    from qtranslate.services import system_tts as _ST
    _orig_st_speak = _ST.speak

    def _fake_speak(text, rate=0):
        _seen["text"] = text
        _seen["rate"] = rate

    TTS.google_tts = _boom
    TTS.bing_tts = _boom
    SAPI.speak = _fake_speak
    # Windows tries system_tts.speak (SAPI SpVoice) before sapi.speak;
    # force the honest-fallback path so the fake sees the call
    # (and no real voice fires on a Windows host).
    _ST.speak = lambda *a, **k: False
    try:
        used = P.play_text("xin chào", "vi", slow=False)
        ck("online failure falls back to sapi", used == "sapi", used)
        ck("sapi receives the text", _seen.get("text") == "xin chào",
           repr(_seen.get("text")))
        ck("sapi rate is 0 at normal speed", _seen.get("rate") == 0,
           repr(_seen.get("rate")))
        _seen.clear()
        P.play_text("x", "vi", slow=True)
        ck("sapi rate is -4 when slow", _seen.get("rate") == -4,
           repr(_seen.get("rate")))
    finally:
        TTS.google_tts = _orig_tts
        TTS.bing_tts = _orig_bing_tts
        SAPI.speak = _orig_sapi
        _ST.speak = _orig_st_speak

if fails:
    print("FAIL %d" % len(fails))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_player: all checks ok (%d assertions)" % n[0])
