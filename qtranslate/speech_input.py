"""Speech input — Google full-duplex streaming ASR (port of FUN_004434FE).

Native lifecycle (J5/J6, REVERIFIED 2026-10-09):

  mic
    -> BASS_RecordStart(dev, 1, 0, cb FUN_00445606, ctx)   (FUN_0044555D)
    -> frame alloc FUN_00444D94 / enqueue FUN_00445659
    -> FLAC encode: init FUN_00466509 ("fLaC" magic), per-buffer
       FUN_00467437(encoder, samples, n)                    (call site FUN_00445716)
    -> upload as ``audio/x-flac; rate=<rate>`` to the full-duplex "up" URL
  results read from the parallel "down" URL.

  up:   https://www.google.com/speech-api/full-duplex/v1/up?
        key=<K>&pair=<P>&output=json&lang=<code>&pFilter=<2|0>&
        maxAlternatives=1&app=chromium&<continuous|endpoint=1>[&interim]
  down: https://www.google.com/speech-api/full-duplex/v1/down?
        key=<K>&pair=<P>&output=json

``build_urls()`` / ``new_pair_id()`` reconstruct the parts that are purely
local. There is NO embedded API key: native shipped one in the binary,
but re-shipping a scraped credential is not acceptable, so the key must
be user-configured in ``secrets.json`` under ``speech.googleApiKey``
(see ``qtranslate/secrets.py``) or passed explicitly. Without one,
``build_urls`` raises :class:`SpeechInputDisabledError` with a clear
message instead of silently using someone else's key. The live
round-trip also needs a microphone + FLAC capture path the port does
not implement for this endpoint. Nothing here performs network I/O.

The FLAC *encode* stage itself is implemented in
``qtranslate/flac_encode.py`` (J6, libsndfile-backed): ``flac_payload``
below is the chain link a future capture path would call before upload.

``run_recognition`` is the shared timeout/cancellation wrapper the UI
hotkey uses so a blocking recogniser (SAPI / SFSpeechRecognizer) never
runs on, or wedges, the UI thread.
"""
from __future__ import annotations

import secrets as _stdlib_secrets
import threading
import time
import urllib.parse

# User-configured key location in secrets.json (0600, beside
# Options.json -- qtranslate/secrets.py). Never an embedded literal.
API_KEY_SECRET = "speech.googleApiKey"
DISABLED_MESSAGE = (
    "[speech input disabled -- no Google speech API key configured; "
    "set \"%s\" in secrets.json to enable it]" % API_KEY_SECRET)
BASE = "https://www.google.com/speech-api/full-duplex/v1"

DEFAULT_RATE = 16000
DEFAULT_LANG = "en-US"  # native default when LanguageSpeechRecognition unset
DEFAULT_TIMEOUT_S = 15.0


class SpeechInputDisabledError(RuntimeError):
    """Raised when speech input has no user-configured API key."""


class RecognitionCancelled(RuntimeError):
    """Raised when a recognition run is cancelled via its event."""


def configured_api_key(api_key=None, secrets_path=None) -> str:
    """The explicit key, else the user's ``speech.googleApiKey``
    secret (resolved beside the active Options.json, like every other
    secret), else ``""``."""
    if api_key and str(api_key).strip():
        return str(api_key).strip()
    try:
        from qtranslate import config as _config
        from qtranslate import secrets as _store
        path = (secrets_path if secrets_path is not None
                else _store.path_for(_config.DEFAULT_PATH))
        return str(_store.get(API_KEY_SECRET, "", path=path) or "").strip()
    except Exception:
        return ""


def new_pair_id() -> str:
    """Random pair id (native FUN_00443b9a: 8 CryptGenRandom bytes encoded)."""
    return _stdlib_secrets.token_hex(8)


def build_urls(lang: str = DEFAULT_LANG, rate: int = DEFAULT_RATE,
               pair: str | None = None, pfilter: int = 2,
               continuous: bool = False, interim: bool = False,
               api_key: str | None = None,
               secrets_path: str | None = None) -> dict:
    """Build the native up/down URLs + upload Content-Type.

    Requires a user-configured key (``api_key`` argument or the
    ``speech.googleApiKey`` secret); raises
    :class:`SpeechInputDisabledError` when none is configured.

    ``pfilter``  -> ``pFilter`` (native: 2 when the flag at ctx+0xc is set,
                    else 0). ``continuous`` -> ``continuous`` else
                   ``endpoint=1``. ``interim`` adds the bare ``interim`` param.
    """
    key = configured_api_key(api_key, secrets_path=secrets_path)
    if not key:
        raise SpeechInputDisabledError(DISABLED_MESSAGE)
    pair = pair or new_pair_id()
    q = lambda v: urllib.parse.quote(str(v), safe="")  # noqa: E731
    common = "key={0}&pair={1}&output=json".format(q(key), q(pair))

    down = "{0}/down?{1}".format(BASE, common)

    up_params = [
        common,
        "lang={0}".format(q(lang)),
        "pFilter={0}".format(pfilter),
        "maxAlternatives=1",
        "app=chromium",
        "continuous" if continuous else "endpoint=1",
    ]
    if interim:
        up_params.append("interim")
    up = "{0}/up?{1}".format(BASE, "&".join(up_params))

    return {
        "up": up,
        "down": down,
        "content_type": "audio/x-flac; rate={0}".format(rate),
        "pair": pair,
    }


def run_recognition(recognize, timeout_s: float = DEFAULT_TIMEOUT_S,
                    cancel_event=None, poll_s: float = 0.02):
    """Run blocking ``recognize()`` off the caller's thread, bounded.

    Returns whatever ``recognize`` returns. Raises ``TimeoutError``
    after ``timeout_s`` and :class:`RecognitionCancelled` as soon as
    ``cancel_event`` (a ``threading.Event``) is set -- including
    before the run starts, in which case ``recognize`` is never
    called. Exceptions from ``recognize`` propagate unchanged.

    A timed-out/cancelled worker cannot be killed (Python threads),
    so it is a daemon whose late result is discarded; recognisers
    should still honour their own internal timeout so the daemon
    eventually exits.
    """
    if cancel_event is not None and cancel_event.is_set():
        raise RecognitionCancelled("speech recognition cancelled")
    box = {}

    def work():
        try:
            box["value"] = recognize()
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            box["error"] = exc

    thread = threading.Thread(target=work, daemon=True,
                              name="qtranslate-speech-recognize")
    thread.start()
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    while True:
        thread.join(timeout=max(0.001, float(poll_s)))
        if not thread.is_alive():
            break
        if cancel_event is not None and cancel_event.is_set():
            raise RecognitionCancelled("speech recognition cancelled")
        if time.monotonic() >= deadline:
            raise TimeoutError(
                "speech recognition timed out after %.1fs" % timeout_s)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def flac_payload(pcm_i16, rate: int = DEFAULT_RATE) -> tuple:
    """J6 encode stage: int16 mono PCM -> ``(flac_bytes, content_type)``.

    ``pcm_i16`` is the BASS-frame shape -- little-endian int16 samples
    (numpy array, sequence, or raw bytes). The returned content type is
    the same ``audio/x-flac; rate=<rate>`` header the up-URL upload
    carries. Raises ``flac_encode.FlacUnavailableError`` when
    soundfile/numpy are absent -- the caller reports honestly.
    """
    from qtranslate import flac_encode
    return (flac_encode.encode(pcm_i16, rate, channels=1),
            flac_encode.content_type(rate))
