"""Core secrets store — credentials that must never ride in Options.json.

Upstream (.tmp ``NetworkConfig`` + ``NetworkConfigMappingTest``) keeps the
proxy password in a SecretStore, deliberately OUTSIDE the persisted
configuration: ``NetworkConfig`` has no password field at all, and the
secret-store key is ``"network.proxy.password"``. The port used to write
``Proxy.Password`` straight into Options.json — a plain, exportable,
screenshottable JSON file.

This module is the core-side equivalent of the per-extension
``secrets.json`` in ``extensions.py``: one flat JSON map next to
Options.json (``<app data>/secrets.json``), written atomically
(tmp+rename, same discipline as ``config.save``) and chmod 0600
best-effort. Reads fail open to ``{}`` — a broken store must not take
the app down.

Only strings are stored, like upstream's ``SecretStore.put``.
"""
import json
import os
import time
import uuid

from qtranslate.platforms import app_data_dir

# Same directory as Options.json (config.DEFAULT_PATH), different file.
DEFAULT_PATH = os.path.join(app_data_dir(), "secrets.json")


def path_for(options_path):
    """The secrets file that sits NEXT TO a given Options.json.

    ``config.load`` resolves ``DEFAULT_PATH`` at call time, so a test (or
    tool) that points Options.json elsewhere must get the secrets file
    beside THAT file, not the real one -- same rule the Kotlin
    SecretStore follows (one store per settings location).
    """
    return os.path.join(os.path.dirname(os.path.abspath(options_path)),
                        "secrets.json")

# Upstream's secret-store key for the manual-proxy password
# (core/settings/data/NetworkConfig.kt: ``proxyPasswordKey``).
PROXY_PASSWORD_KEY = "network.proxy.password"

# Provider API keys (issue #36): these used to sit in plaintext in
# Options.json (``Advanced.OcrApiKey``, ``General.*ApiKey``), where any
# config export/screenshot/extension ``get_config`` could leak them.
# They now live here, 0600, under dotted names like ``ai.apiKey``.
OCR_API_KEY = "ocr.apiKey"
GOOGLE_VISION_API_KEY = "google.visionApiKey"
GOOGLE_TRANSLATE_API_KEY = "google.translateApiKey"
DEEPL_API_KEY = "deepl.apiKey"
LIBRETRANSLATE_API_KEY = "libretranslate.apiKey"

# (Options.json section, config key, secret-store key) for every
# provider key migrated out of Options.json. ``Ocr.OcrApiKey`` is the
# duplicate OCR slot in the defaults; it is migrated FIRST so the
# canonical ``Advanced.OcrApiKey`` (the one the Options UI edits) wins
# when both carry a value.
PROVIDER_KEYS = (
    ("Ocr", "OcrApiKey", OCR_API_KEY),
    ("Advanced", "OcrApiKey", OCR_API_KEY),
    ("General", "GoogleVisionApiKey", GOOGLE_VISION_API_KEY),
    ("General", "GoogleTranslateApiKey", GOOGLE_TRANSLATE_API_KEY),
    ("General", "DeeplApiKey", DEEPL_API_KEY),
    ("General", "LibreTranslateApiKey", LIBRETRANSLATE_API_KEY),
)


def stored_or_legacy(secret_key, legacy=""):
    """A provider key: the secrets store first, legacy config second.

    ``config.load()`` migrates plaintext keys into the store (and
    blanks them in Options.json), so the store is authoritative. The
    legacy value is the fallback for a config dict that never went
    through that migration (explicit-path loads, a failed migration
    write, hand-built dicts in tests/tools).
    """
    try:
        from qtranslate import config as _C
        value = get(secret_key, "", path=path_for(_C.DEFAULT_PATH))
    except Exception:
        value = ""
    return str(value or legacy or "")


def _chmod_private(path):
    """Best-effort owner-only permissions.

    POSIX: chmod 0600. Windows: os.chmod cannot express per-user ACLs,
    so strip inheritance and grant only the current user via icacls
    (the secrets file holds the proxy password -- it must not be
    readable by other accounts on a shared machine).
    """
    try:
        if os.name == "nt":
            import getpass
            import subprocess
            user = getpass.getuser()
            subprocess.run(
                ["icacls", path, "/inheritance:r", "/grant:r",
                 "%s:F" % user],
                capture_output=True, timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return
        os.chmod(path, 0o600)
    except Exception:
        pass


def _quarantine_corrupt(path):
    """Rename a corrupt secrets file aside, uniquely. The original
    bytes (which may still hold recoverable credentials) are preserved
    instead of being silently overwritten by the next ``set`` of an
    empty map. Never overwrites an earlier quarantine."""
    stamp = time.strftime("%Y%m%dT%H%M%S")
    for _ in range(100):
        dest = "%s.corrupt-%s-%s" % (path, stamp, uuid.uuid4().hex[:8])
        if os.path.exists(dest):
            continue
        try:
            os.replace(path, dest)
            _chmod_private(dest)
            return dest
        except OSError:
            return None
    return None


def _load_state(path=None):
    """(secret map, status) -- status ok|missing|corrupt|unreadable.

    A missing file is a fresh store. A CORRUPT file (unparseable, not
    a JSON object, or holding non-string values) is quarantined aside
    with a unique timestamped name and the store starts empty -- the
    alternative, returning {} while leaving the corrupt file in place,
    meant the next ``set`` overwrote it and destroyed whatever was
    recoverable. A transient OS read error does NOT quarantine (the
    file may be fine) and also does not get overwritten blindly by
    callers that check: ``set``/``delete`` re-load under the lock, and
    a still-unreadable file fails their save the same way."""
    if path is None:
        path = DEFAULT_PATH
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return {}, "missing"
    except (ValueError, UnicodeDecodeError):
        _quarantine_corrupt(path)
        return {}, "corrupt"
    except OSError:
        return {}, "unreadable"
    if not isinstance(data, dict) or any(
            not isinstance(v, str) for v in data.values()):
        _quarantine_corrupt(path)
        return {}, "corrupt"
    _chmod_private(path)
    return {str(k): v for k, v in data.items()}, "ok"


def _load(path=None):
    """The whole secret map; {} on any read problem (see _load_state)."""
    return _load_state(path)[0]


def _save(data, path=None):
    """Atomically write the secret map, owner-only where supported."""
    if path is None:
        path = DEFAULT_PATH
    from qtranslate import atomic_io as _aio
    _aio.atomic_write_text(path, json.dumps(data), mode=0o600)
    _chmod_private(path)


def get(key, default=None, path=None):
    """One stored secret, or ``default``."""
    return _load(path).get(key, default)


def set(key, value, path=None):
    """Persist one secret; returns ``value``.

    String-only, like upstream's ``SecretStore.put``: a non-string value
    raises ``TypeError`` at the call site instead of being silently
    coerced into the file.
    """
    if not isinstance(key, str) or not key:
        raise ValueError("secret key must be a non-empty string")
    if not isinstance(value, str):
        raise TypeError("secret value must be a string")
    from qtranslate import atomic_io as _aio
    real = DEFAULT_PATH if path is None else path
    with _aio.locked(real):
        data, status = _load_state(real)
        if status == "unreadable":
            # The file exists but could not be read; overwriting it
            # with a one-key map would destroy every other secret.
            raise OSError("secrets store unreadable; refusing to overwrite")
        data[key] = value
        _save(data, real)
    return value


def delete(key, path=None):
    """Remove one secret; no-op when absent."""
    if not isinstance(key, str) or not key:
        raise ValueError("secret key must be a non-empty string")
    from qtranslate import atomic_io as _aio
    real = DEFAULT_PATH if path is None else path
    with _aio.locked(real):
        data, status = _load_state(real)
        if status == "unreadable":
            raise OSError("secrets store unreadable; refusing to overwrite")
        if key in data:
            del data[key]
            _save(data, real)


def migrate_options(cfg, path=None):
    """Move plaintext secrets out of a loaded Options dict.

    ``Proxy.Password`` lands under upstream's own secret key,
    ``network.proxy.password``; ``General.AiApiKey`` (the AI plugin's
    default-profile key, upstream secret key ``apiKey``) lands under
    ``ai.apiKey``; every provider key in ``PROVIDER_KEYS`` (OCR,
    Google Vision/Translate, DeepL, LibreTranslate) lands under its
    dotted secret key and its Options.json slot is blanked to ``""``
    (the config defaults stay empty strings, so the shape is stable
    and a later load does not churn). Returns True when the dict was
    changed (the caller should persist it so the plaintext leaves the
    file). An absent or empty value changes nothing for that key --
    empty strings carry no secret.
    """
    try:
        changed = False
        px = (cfg or {}).get("Proxy")
        if isinstance(px, dict) and "Password" in px:
            pw = px["Password"]
            # Store BEFORE popping: if the secrets write fails, the
            # config keeps its plaintext so nothing is silently lost --
            # the next load simply retries the migration.
            if pw:
                set(PROXY_PASSWORD_KEY, str(pw), path=path)
            del px["Password"]
            changed = True
        # General.AiApiKey is the AI plugin's default-profile key; upstream
        # keeps it in the SecretStore under "apiKey" (AIPlugin.KEY_API_KEY),
        # never in settings. Same move, under the port's "ai." prefix.
        gen = (cfg or {}).get("General")
        if isinstance(gen, dict) and "AiApiKey" in gen:
            key = gen["AiApiKey"]
            if key:
                set("ai.apiKey", str(key), path=path)
            del gen["AiApiKey"]
            changed = True
        # Provider API keys: store BEFORE blanking, same discipline as
        # above -- a failed secrets write leaves the plaintext in place
        # for the next load to retry, never silently lost.
        for section, config_key, secret_key in PROVIDER_KEYS:
            sec = (cfg or {}).get(section)
            if isinstance(sec, dict) and sec.get(config_key):
                set(secret_key, str(sec[config_key]), path=path)
                sec[config_key] = ""
                changed = True
        return changed
    except Exception:
        return False
