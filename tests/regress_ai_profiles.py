#!/usr/bin/env python3
"""AI Plugin 2.0 parity: per-capability profile resolution (-1/blank
inherit), validate-all-before-write, error-code mapping,
finish_reason=length, header rules, endpoint normalization.

All network leaves are stubbed; config/secrets point at temp files.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Isolate config + secrets BEFORE any config.load().
_fd, _TMP = tempfile.mkstemp(suffix=".json")
os.close(_fd)
with open(_TMP, "w", encoding="utf-8") as _f:
    json.dump({"General": {}}, _f)

from qtranslate import config as _C  # noqa: E402
_C.DEFAULT_PATH = _TMP
_SP = None  # resolved lazily via secrets.path_for(_TMP)

from qtranslate.services import ai_translate as AI  # noqa: E402

FAIL = []


def ck(name, cond, detail=""):
    if cond:
        print("  ok", name)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail)


def _write_general(g):
    with open(_TMP, "w", encoding="utf-8") as f:
        json.dump({"General": g}, f)


def _secrets():
    from qtranslate import secrets as _S
    return _S.path_for(_TMP)


def _set_secret(k, v):
    from qtranslate import secrets as _S
    _S.set("ai." + k, v, path=_secrets())


def _del_secrets():
    from qtranslate import secrets as _S
    p = _secrets()
    try:
        os.unlink(p)
    except OSError:
        pass


print("== default profile ==")
_write_general({})
_del_secrets()
s = AI._settings()
ck("default base", s["base_url"] == AI.DEFAULT_BASE_URL, s["base_url"])
ck("default model", s["model"] == AI.DEFAULT_MODEL)
ck("default temp", s["temperature"] == 0.3)
ck("default tokens", s["max_tokens"] == 4096)
ck("default headers", "HTTP-Referer" in s["custom_headers"])
ck("default key blank", s["api_key"] == "")

print("== presets ==")
_write_general({"AiPreset": "local", "AiBaseUrl": ""})
ck("preset local", AI._settings()["base_url"]
   == "http://localhost:11434/v1", AI._settings()["base_url"])
_write_general({"AiPreset": "custom", "AiBaseUrl": ""})
ck("preset custom blank", AI._settings()["base_url"] == "")
_write_general({"AiPreset": "openai", "AiBaseUrl": "https://x/v1/"})
ck("explicit url wins", AI._settings()["base_url"] == "https://x/v1/")

print("== capability resolution ==")
_write_general({
    "AiBaseUrl": "https://def.example/v1",
    "AiApiKey": "default-key",
    "AiModel": "def-model",
    "AiTemperature": "0.2",
    "AiMaxTokens": "2048",
    "AiCustomHeaders": '{"X-A": "1"}',
    "AiTranslationUseDefault": False,
    "AiTranslationModel": "trans-model",
    # everything else blank/-1 -> inherit
    "AiTranslationTemperature": "-1",
    "AiTranslationMaxTokens": "-1",
})
s = AI._settings("translation")
ck("cap inherits base", s["base_url"] == "https://def.example/v1")
ck("cap model override", s["model"] == "trans-model")
ck("cap temp inherit", s["temperature"] == 0.2, s["temperature"])
ck("cap tokens inherit", s["max_tokens"] == 2048)
ck("cap headers inherit", s["custom_headers"] == '{"X-A": "1"}')
ck("cap key inherits hosted", s["api_key"] == "default-key")
ck("other cap uses default", AI._settings("vision")["model"]
   == "def-model")

# temperature / tokens overrides
_write_general({
    "AiBaseUrl": "https://def.example/v1", "AiApiKey": "k",
    "AiTranslationUseDefault": False,
    "AiTranslationTemperature": "0.9", "AiTranslationMaxTokens": "512",
})
s = AI._settings("translation")
ck("cap temp override", s["temperature"] == 0.9)
ck("cap tokens override", s["max_tokens"] == 512)

# blank cap key on a LOCAL endpoint resolves to no key, not the default
_write_general({
    "AiBaseUrl": "https://def.example/v1", "AiApiKey": "k",
    "AiVisionUseDefault": False,
    "AiVisionBaseUrl": "http://localhost:11434/v1",
})
s = AI._settings("vision")
ck("local cap no key", s["api_key"] == "", repr(s["api_key"]))
# ...but a blank cap key on a hosted endpoint inherits the default key
_write_general({
    "AiBaseUrl": "https://def.example/v1", "AiApiKey": "k",
    "AiVisionUseDefault": False,
    "AiVisionBaseUrl": "https://other.example/v1",
})
s = AI._settings("vision")
ck("hosted cap inherits key", s["api_key"] == "k")
# explicit cap key wins (secrets store, upstream SecretStore)
_write_general({
    "AiBaseUrl": "https://def.example/v1", "AiApiKey": "k",
    "AiVisionUseDefault": False,
    "AiVisionBaseUrl": "https://other.example/v1",
})
_del_secrets()
_set_secret("visionApiKey", "vision-key")
s = AI._settings("vision")
ck("cap secret key", s["api_key"] == "vision-key", s["api_key"])
_del_secrets()

# legacy General.AiApiKey still resolves (config.load migrates it into
# secrets.json on first read -- either way the key is found)
_write_general({"AiBaseUrl": "https://def.example/v1",
                "AiApiKey": "legacy"})
_del_secrets()
ck("legacy fallback", AI._settings()["api_key"] == "legacy")
# an ai.apiKey secret wins over the legacy General value
_set_secret("apiKey", "secret-key")
ck("secret default key", AI._settings()["api_key"] == "secret-key")
_del_secrets()

print("== validate_settings (validate-all-before-write) ==")
ck("fresh ok", AI.validate_settings({"General": {}}) is None)
ck("blank base", AI.validate_settings(
    {"General": {"AiBaseUrl": ""}}) == "Base URL must not be empty.")
ck("blank model", AI.validate_settings(
    {"General": {"AiModel": "  "}}) == "Model name must not be empty.")
ck("bad temp", AI.validate_settings(
    {"General": {"AiTemperature": "2.5"}})
   == "Temperature must be between 0.0 and 2.0.")
ck("bad tokens", AI.validate_settings(
    {"General": {"AiMaxTokens": "0"}})
   == "Max Tokens must be at least 1.")
# capability override checked only when UseDefault is off
ck("cap skipped", AI.validate_settings({"General": {
    "AiTranslationUseDefault": True,
    "AiTranslationBaseUrl": ""}}) is None)
ck("cap bad headers", AI.validate_settings({"General": {
    "AiTranslationUseDefault": False,
    "AiTranslationCustomHeaders": "{bad"}})
   == "Translation Custom Headers must be a JSON object with string "
      "values.")
ck("cap headers non-string", AI.validate_settings({"General": {
    "AiTranslationUseDefault": False,
    "AiTranslationCustomHeaders": '{"X": 1}'}})
   .startswith("Translation Custom Headers"))
ck("cap bad temp", AI.validate_settings({"General": {
    "AiTranslationUseDefault": False,
    "AiTranslationTemperature": "5"}})
   == "Translation Temperature must be between 0.0 and 2.0.")
# -1 sentinel resolves before validation: inherits a valid default
ck("sentinel ok", AI.validate_settings({"General": {
    "AiTranslationUseDefault": False,
    "AiTranslationTemperature": "-1",
    "AiTranslationMaxTokens": "-1"}}) is None)

print("== _chat_content: finish_reason + error mapping ==")
ck("stop ok", AI._chat_content(
    '{"choices":[{"message":{"content":"hi"},'
    '"finish_reason":"stop"}]}') == "hi")
try:
    AI._chat_content('{"choices":[{"message":{"content":"partial"},'
                     '"finish_reason":"length"}]}')
    ck("length raises", False)
except RuntimeError as e:
    ck("length raises", "truncated" in str(e)
       and "Max Tokens" in str(e), str(e)[:60])
for code, frag in [
        ("invalid_api_key", "authentication failed"),
        ("401", "authentication failed"),
        ("rate_limit_exceeded", "rate limit"),
        ("429", "rate limit"),
        ("service_unavailable", "unavailable"),
        ("503", "unavailable"),
        ("529", "unavailable"),
]:
    try:
        AI._chat_content('{"error":{"message":"m","code":"%s"}}'
                         % code)
        ck("code %s" % code, False)
    except RuntimeError as e:
        ck("code %s" % code, frag in str(e), str(e)[:50])
try:
    AI._chat_content('{"error":{"message":"model does not support x"}}')
    ck("keyword invalid input", False)
except RuntimeError as e:
    ck("keyword invalid input", "rejected the request" in str(e))
try:
    AI._chat_content('{"error":{"message":"weird"}}')
    ck("unknown falls through", False)
except RuntimeError as e:
    ck("unknown falls through", "AI service error" in str(e))
try:
    AI._chat_content('{"choices":[]}')
    ck("empty choices raises", False)
except RuntimeError as e:
    ck("empty choices raises", "empty response" in str(e))

print("== endpoint + headers ==")
ck("url dedup", AI._chat_url("https://h/v1/chat/completions/")
   == "https://h/v1/chat/completions", AI._chat_url(
       "https://h/v1/chat/completions/"))
ck("url plain", AI._chat_url(" https://h/v1// ")
   == "https://h/v1/chat/completions")
h = AI._request_headers({"api_key": "k",
                         "custom_headers":
                         '{"Authorization":"evil","content-TYPE":"x",'
                         '"X-Ok":"1"}'})
ck("auth header kept", h.get("Authorization") == "Bearer k")
ck("custom auth skipped", "evil" not in str(h))
ck("content-type not overridden",
   h.get("Content-Type") == "application/json")
ck("custom merged", h.get("X-Ok") == "1")
# one non-string value fails the whole Map<String,String> decode
h3 = AI._request_headers({"api_key": "k",
                          "custom_headers": '{"X-Ok":"1","N":2}'})
ck("non-string drops all", "X-Ok" not in h3 and "N" not in h3)
h2 = AI._request_headers({"api_key": "",
                          "custom_headers": '{"A":"b"}'})
ck("no bearer when blank", "Authorization" not in h2)

print("== validate_all (live probe, stubbed) ==")
_write_general({})
_del_secrets()
PROBES = []
_orig = AI._complete


def fake_complete(system, user, s=None):
    PROBES.append((system, user, s))
    return "1"


AI._complete = fake_complete
try:
    ck("all-default one probe", AI.validate_all() is None
       and len(PROBES) == 1, len(PROBES))
    ck("probe body", PROBES[0][0] == "Reply with the single character: 1"
       and PROBES[0][1] == "1")
    PROBES.clear()
    _write_general({"AiVisionUseDefault": False,
                    "AiVisionModel": "vision-model"})
    ck("distinct two probes", AI.validate_all() is None
       and len(PROBES) == 2, len(PROBES))
    PROBES.clear()

    def fake_fail(system, user, s=None):
        raise RuntimeError("probe boom")
    AI._complete = fake_fail
    ck("probe error surfaces", AI.validate_all() == "probe boom")
finally:
    AI._complete = _orig

print("== secrets migration ==")
from qtranslate import secrets as _S
cfg = {"General": {"AiApiKey": "topsecret"}}
_mig_sp = _secrets()
ck("migrate moves key", _S.migrate_options(cfg, path=_mig_sp) is True)
ck("key gone from cfg", "AiApiKey" not in cfg["General"])
ck("key in secrets", _S.get("ai.apiKey", path=_mig_sp) == "topsecret")
_S.delete("ai.apiKey", path=_mig_sp)

print()
if FAIL:
    print("regress_ai_profiles: %d FAILED: %s" % (len(FAIL), FAIL))
    sys.exit(1)
print("regress_ai_profiles: all checks ok")
