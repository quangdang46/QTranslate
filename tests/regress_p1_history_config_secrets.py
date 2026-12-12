"""P1 robustness: history / secrets / config / Kotlin migration.

Pins, offline against temp files only:

* corrupt History.json / secrets.json are quarantined aside with a
  unique timestamped name (never wiped by the next save, never over
  an earlier quarantine) and loads return empty/default safely;
* HTML history export escapes EVERY field (service + languages too);
* CSV export guards spreadsheet formula injection (= + - @, tab/CR);
* exporters survive non-string / malformed rows;
* history import dedupes, enforces its cap, and counts only rows
  actually retained;
* config type confusion (top-level non-dict, sections non-dict,
  hotkey binding string/dict/garbage) is repaired per-section /
  per-binding without killing the rest of the config;
* Kotlin migration never overwrites an existing Options.json (or the
  DataStore) on corrupt input or failure, writes no markers, and
  stays retryable in the same process.
"""
import glob
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Isolate config BEFORE any load (AGENTS.md).
from qtranslate import config as C  # noqa: E402

_BOOT = tempfile.mkdtemp(prefix="p1boot_")
C.DEFAULT_PATH = os.path.join(_BOOT, "Options.json")

from qtranslate import history as H  # noqa: E402
from qtranslate import history_migrate as HM  # noqa: E402
from qtranslate import migrate as M  # noqa: E402
from qtranslate import secrets as SEC  # noqa: E402

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


def tmpdir():
    return tempfile.mkdtemp(prefix="p1hcs_")


def quarantines(path):
    return sorted(glob.glob(path + ".corrupt-*"))


# ---------------------------------------------------------- history corrupt
d = tmpdir()
hp = os.path.join(d, "History.json")
with open(hp, "w") as f:
    f.write("{not json!!")
ck("corrupt history loads empty", H.load_history_items(hp) == [])
q = quarantines(hp)
ck("corrupt history quarantined once", len(q) == 1, str(q))
ck("quarantine preserves original bytes",
   q and open(q[0]).read() == "{not json!!")
ck("original path cleared for a fresh save", not os.path.exists(hp))

# second corruption must not overwrite the first quarantine
with open(hp, "w") as f:
    f.write("[1,2,")
ck("second corrupt load empty", H.load_history_items(hp) == [])
q2 = quarantines(hp)
ck("second quarantine is a distinct file", len(q2) == 2, str(q2))
ck("first quarantine intact", "{not json!!" in
   [open(x).read() for x in q2])

# top-level wrong shape is corrupt too
with open(hp, "w") as f:
    json.dump({"a": 1}, f)
ck("dict-shaped history loads empty", H.load_history_items(hp) == [])
ck("dict-shaped history quarantined", len(quarantines(hp)) == 3)

# missing file: empty, no quarantine
ck("missing history loads empty",
   H.load_history_items(os.path.join(d, "nope.json")) == [])

# partially bad rows: good rows kept, no quarantine
with open(hp, "w") as f:
    json.dump([["google", "a", "b"], "junk", [1], None,
               ["deepl", "c", "d", True, "en", "vi"]], f)
rows = H.load_history_items(hp)
ck("good rows survive partial corruption", len(rows) == 2, str(rows))
ck("no quarantine for partial corruption", len(quarantines(hp)) == 3)

# save over a corrupt file quarantines it instead of wiping it.
# save_history_items resolves via qt.app.HISTORY_PATH if importable;
# point it at the temp file (no QApplication needed for the module).
try:
    from qtranslate.qt import app as _app
    _old_hp = _app.HISTORY_PATH
    _app.HISTORY_PATH = hp
except Exception:
    _app = None
    _old_hp = None
try:
    with open(hp, "w") as f:
        f.write("CORRUPT-BYTES")
    before = len(quarantines(hp))
    ck("save_history_items succeeds", H.save_history_items(
        [["google", "x", "y"]]) is True)
    ck("save quarantined the corrupt file",
       len(quarantines(hp)) == before + 1
       and "CORRUPT-BYTES" in [open(x).read() for x in quarantines(hp)])
    ck("saved content landed",
       json.load(open(hp)) == [["google", "x", "y"]])
    # cap: limit=0 keeps none (not everything), negative too
    H.save_history_items([["g", "a", "b"], ["g", "c", "d"]], limit=0)
    ck("save limit=0 keeps none", json.load(open(hp)) == [])
    H.save_history_items([["g", "a", "b"]], limit=-3)
    ck("save negative limit keeps none", json.load(open(hp)) == [])
    # malformed items skipped, not fatal
    ck("save malformed items ok", H.save_history_items(
        [None, "str", 42, ["g", "a", "b"]]) is True
        and json.load(open(hp)) == [["g", "a", "b"]])
finally:
    if _app is not None:
        _app.HISTORY_PATH = _old_hp

# ---------------------------------------------------------- HTML escaping
evil = "<script>alert(1)</script>"
out = H.html_export([(evil, "<img src=x onerror=alert(2)>",
                      'en"><svg', "<b>tr</b> & 'q'", "vi</td>")])
ck("html: service escaped", evil not in out and "&lt;script&gt;" in out, out)
ck("html: source escaped", "<img" not in out and "&lt;img" in out)
ck("html: src_lang escaped", 'en"><svg' not in out
   and "en&quot;&gt;&lt;svg" in out, out)
ck("html: translation escaped", "<b>tr</b>" not in out
   and "&lt;b&gt;tr&lt;/b&gt; &amp; &#39;q&#39;" in out, out)
ck("html: tr_lang escaped", "vi</td>" not in out.replace(
    "</td></tr>", "") and "vi&lt;/td&gt;" in out, out)
ck("html_item direct call escapes all fields",
   "<x>" not in H.html_item("<x>", "<x>", "<x>", "<x>", "<x>", 0, 1))

# ---------------------------------------------------------- CSV injection
for payload in ("=2+2", "+2+2", "-2+2", "@SUM(A1:A9)", "\t=cmd",
                "\r=cmd", "  =cmd", "\t+cmd"):
    line = H.csv_item(payload, payload, payload, payload, payload, 0, 1)
    cells = line.rstrip("\n").split('","')
    ck("csv formula guard %r" % payload,
       all(c.lstrip('"').startswith("'") for c in cells), line)
ck("csv normal text untouched",
   H.csv_item("hello", "Google", "en", "xin chao", "vi", 0, 1)
   == '"hello","en","Google","vi","xin chao"\n')
ck("csv embedded quote still doubled",
   H.csv_item('a"b', "G", "en", "x", "vi", 0, 1)
   == '"a""b","en","G","vi","x"\n')

# ------------------------------------------------- exporter non-string safe
weird = [(123, None, ["en"], {"a": 1}, True), "bad-row", None, 42,
         ("only-service",), (b"bytes-svc", b"src", "en", 3.5, "vi")]
for name, fn in H.EXPORTERS.items():
    try:
        text = fn(weird)
        ok = isinstance(text, str) and "123" in text
    except Exception as exc:  # noqa: BLE001
        ok, text = False, repr(exc)
    ck("exporter %s survives non-string rows" % name, ok, str(text)[:200])
ck("json export of weird rows still parses",
   isinstance(json.loads(H.json_export(weird)), list))
for bad_items in (None, "string", 42, {"a": 1}):
    for name, fn in H.EXPORTERS.items():
        try:
            fn(bad_items)
            ok = True
        except Exception:  # noqa: BLE001
            ok = False
        ck("exporter %s survives items=%r" % (name, bad_items), ok)

# ---------------------------------------------------------- history import
def snap(i, ts=None, src=None):
    return {"inputText": src if src is not None else "s%d" % i,
            "translatedText": "t%d" % i, "translatorId": "google",
            "timestamp": i if ts is None else ts}


d = tmpdir()
hp = os.path.join(d, "History.json")
json.dump([["google", "s0", "t0", True, "en", "vi"]], open(hp, "w"))
added = HM.import_history_snapshots(
    [snap(0), snap(1), snap(1), snap(2), "junk", None,
     {"inputText": ["x"], "translatedText": "y"}], path=hp)
rows = json.load(open(hp))
ck("import dedupes vs existing + within batch, skips junk",
   added == 2 and len(rows) == 3, "added=%r rows=%r" % (added, rows))
ck("import keeps existing fav row", rows[0][3] is True)
added = HM.import_history_snapshots([snap(1), snap(2)], path=hp)
ck("re-import adds nothing, counts 0", added == 0
   and len(json.load(open(hp))) == 3)

# cap enforced and count = actually retained
d = tmpdir()
hp = os.path.join(d, "History.json")
added = HM.import_history_snapshots([snap(i) for i in range(5)],
                                    path=hp, limit=2)
rows = json.load(open(hp))
ck("import cap enforced", len(rows) == 2
   and rows[-1][1] == "s4", str(rows))
ck("import count is retained, not attempted", added == 2, str(added))
added = HM.import_history_snapshots([snap(9)], path=hp, limit=0)
ck("import limit=0 keeps none, counts 0", added == 0
   and json.load(open(hp)) == [])
ck("import non-iterable snapshots counts 0",
   HM.import_history_snapshots(42, path=hp) == 0
   and HM.import_history_snapshots("str", path=hp) == 0
   and HM.import_history_snapshots(None, path=hp) == 0)

# import into a corrupt History.json quarantines it, then merges
with open(hp, "w") as f:
    f.write("HISTORY-CORRUPT")
added = HM.import_history_snapshots([snap(1)], path=hp)
ck("import over corrupt history quarantines original",
   added == 1 and "HISTORY-CORRUPT" in
   [open(x).read() for x in quarantines(hp)])
ck("export over corrupt history quarantines + empty",
   (open(hp, "w").write("EXPORT-CORRUPT"),
    HM.export_history_snapshots(hp) == []
    and "EXPORT-CORRUPT" in [open(x).read() for x in quarantines(hp)])[1])

# ---------------------------------------------------------- secrets corrupt
d = tmpdir()
sp = os.path.join(d, "secrets.json")
with open(sp, "w") as f:
    f.write("{broken")
ck("corrupt secrets load empty", SEC.get("k", "dflt", path=sp) == "dflt")
q = quarantines(sp)
ck("corrupt secrets quarantined", len(q) == 1
   and open(q[0]).read() == "{broken", str(q))
SEC.set("k", "v", path=sp)
ck("set after quarantine starts fresh", SEC.get("k", path=sp) == "v")
ck("quarantine not wiped by set",
   len(quarantines(sp)) == 1 and open(q[0]).read() == "{broken")
if os.name != "nt":
    ck("quarantined secrets stay owner-only",
       (os.stat(q[0]).st_mode & 0o777) == 0o600,
       oct(os.stat(q[0]).st_mode & 0o777))

for payload, label in (('["list"]', "list-shaped"),
                       ('{"k": 123}', "non-string value"),
                       ('"just a string"', "string-shaped")):
    with open(sp, "w") as f:
        f.write(payload)
    before = len(quarantines(sp))
    ck("%s secrets load empty" % label, SEC.get("k", path=sp) is None)
    ck("%s secrets quarantined" % label,
       len(quarantines(sp)) == before + 1
       and payload in [open(x).read() for x in quarantines(sp)])

# ---------------------------------------------------------- config confusion
d = tmpdir()
opt = os.path.join(d, "Options.json")
C.DEFAULT_PATH = opt

for payload in ('[1,2,3]', '"hello"', '42', 'null', '{broken'):
    with open(opt, "w") as f:
        f.write(payload)
    before = len(quarantines(opt))
    cfg = C.load(opt)
    ck("top-level %s -> defaults" % payload,
       isinstance(cfg, dict)
       and cfg["General"]["EnableHistory"] is True)
    ck("top-level %s quarantined" % payload,
       len(quarantines(opt)) == before + 1)

json.dump({
    "General": "oops-string",
    "Appearance": ["list"],
    "HotKeys": {"EnableHotKeys": "false",
                "HotKeyPopupWindow": "Ctrl+Q",
                "HotKeyDictionary": {"garbage": True},
                "HotKeyListenText": "not a binding!!",
                "HotKeyHistory": True,
                "HotKeyMainWindow": "Double Ctrl",
                "HotKeyReplaceSelection": 343},
    "ServicesOrder": "google",
    "DictionariesOrder": [10, "20", "junk", None, True, 14.0],
    "LanguagePairs": [[57, 17], ["x", 1], [True, 2], "junk"],
    "Internet": {"Timeout": "5000", "RetryEnabled": "false",
                 "HostTimeouts": "nope"},
    "CustomSection": {"keep": [1, 2]},
}, open(opt, "w"))
cfg = C.load(opt)
ck("section string -> section defaults",
   isinstance(cfg["General"], dict)
   and cfg["General"]["EnableHistory"] is True)
ck("section list -> section defaults",
   isinstance(cfg["Appearance"], dict)
   and cfg["Appearance"]["Transparency"] == 217)
hk = cfg["HotKeys"]
ck("EnableHotKeys 'false' string is False", hk["EnableHotKeys"] is False)
ck("binding string 'Ctrl+Q' parsed", hk["HotKeyPopupWindow"] == 593,
   str(hk["HotKeyPopupWindow"]))
ck("binding dict garbage unbound, isolated", hk["HotKeyDictionary"] == 0)
ck("binding garbage string unbound, isolated", hk["HotKeyListenText"] == 0)
ck("binding bool unbound, isolated", hk["HotKeyHistory"] == 0)
ck("binding 'Double Ctrl' parsed", hk["HotKeyMainWindow"] == 0x8000)
ck("good binding untouched by bad neighbours",
   hk["HotKeyReplaceSelection"] == 343)
ck("ServicesOrder string -> default order",
   cfg["ServicesOrder"] == C.DEFAULT_SERVICES_ORDER)
ck("DictionariesOrder filtered/coerced",
   cfg["DictionariesOrder"] == [10, 20, 14], str(cfg["DictionariesOrder"]))
ck("LanguagePairs filtered", cfg["LanguagePairs"] == [[57, 17]])
ck("Internet.Timeout numeric string coerced",
   cfg["Internet"]["Timeout"] == 5000)
ck("Internet.RetryEnabled 'false' is False",
   cfg["Internet"]["RetryEnabled"] is False)
ck("Internet.HostTimeouts string -> {}",
   cfg["Internet"]["HostTimeouts"] == {})
ck("unknown section preserved", cfg["CustomSection"] == {"keep": [1, 2]})
ck("services_order() sane on confused cfg",
   C.services_order({"ServicesOrder": "x"}) == C.DEFAULT_SERVICES_ORDER
   and C.services_order("junk") == C.DEFAULT_SERVICES_ORDER)
ck("hotkey helpers survive garbage",
   C.decode_hotkey("junk!!")["enabled"] is False
   and C.hotkey_combo({"x": 1}) == ""
   and C.format_hotkey(None) == ""
   and C.hotkey_qt_sequence([1]) == ""
   and C.hotkey_preset_kind("junk") == "CUSTOM"
   and C.apply_hotkey_preset("junk", "LEGACY")["HotKeyPopupWindow"] == 593
   and C.backfill_hotkeys("junk") is not None)

# save refuses non-dict and leaves the file untouched
json.dump({"General": {"EnableHistory": False}}, open(opt, "w"))
before_bytes = open(opt, "rb").read()
try:
    C.save(["not", "a", "dict"], opt)
    raised = False
except TypeError:
    raised = True
ck("save non-dict raises", raised)
ck("save non-dict leaves file untouched",
   open(opt, "rb").read() == before_bytes)

# ---------------------------------------------------------- Kotlin migration
def fresh_mig():
    tmp = tmpdir()
    opts = os.path.join(tmp, "Options.json")
    pb = os.path.join(tmp, "datastore", "app_settings.preferences_pb")
    os.makedirs(os.path.dirname(pb), exist_ok=True)
    os.environ["QTRANSLATE_KOTLIN_DATASTORE"] = pb
    M._DONE = False
    C.DEFAULT_PATH = opts
    return tmp, opts, pb


def write_pb(pb, config_json):
    out = b""
    if config_json is not None:
        val = M._string_value_bytes(config_json)
        out += M._len_field(1, M._entry_for(M.CONFIG_JSON_KEY, val))
    with open(pb, "wb") as f:
        f.write(out)


def markers(tmp):
    return [f for f in (".migrated_from_kotlin", ".migrated_to_kotlin")
            if os.path.exists(os.path.join(tmp, f))]


# corrupt Kotlin configuration_json: Options untouched, no markers,
# retryable in-process after fixing the source.
tmp, opts, pb = fresh_mig()
C.save(C.default_config(), opts)
opts_bytes = open(opts, "rb").read()
write_pb(pb, "{corrupt kotlin json")
pb_bytes = open(pb, "rb").read()
os.utime(opts, (time.time() - 100, time.time() - 100))
rep = M.migrate_if_needed(opts)
ck("corrupt kotlin: skipped", rep["skipped"] == "datastore-corrupt", str(rep))
ck("corrupt kotlin: Options untouched",
   open(opts, "rb").read() == opts_bytes)
ck("corrupt kotlin: DataStore untouched (not overwritten)",
   open(pb, "rb").read() == pb_bytes)
ck("corrupt kotlin: no markers", markers(tmp) == [])
ck("corrupt kotlin: not marked done", M._DONE is False)
write_pb(pb, json.dumps({"interfaceLanguage": "vi", "hotkeys": []}))
os.utime(pb, None)
rep = M.migrate_if_needed(opts)
ck("retry after fixing kotlin source migrates",
   rep["from_kotlin"] is True, str(rep))
ck("retry applied kotlin settings",
   json.load(open(opts))["General"]["LocaleFoderName"] == "Vietnamese")

# corrupt Options.json: neither side overwritten, no markers, retryable.
tmp, opts, pb = fresh_mig()
with open(opts, "w") as f:
    f.write("{corrupt options")
write_pb(pb, json.dumps({"interfaceLanguage": "fr", "hotkeys": []}))
pb_bytes = open(pb, "rb").read()
os.utime(pb, (time.time() - 100, time.time() - 100))
os.utime(opts, None)  # options newer: python->kotlin would push defaults
rep = M.migrate_if_needed(opts)
ck("corrupt options: skipped", rep["skipped"] == "options-corrupt", str(rep))
ck("corrupt options: file untouched (not quarantined by migration)",
   open(opts).read() == "{corrupt options")
ck("corrupt options: DataStore untouched",
   open(pb, "rb").read() == pb_bytes)
ck("corrupt options: no markers, retryable",
   markers(tmp) == [] and M._DONE is False)
C.save(C.default_config(), opts)
rep = M.migrate_if_needed(opts)
ck("retry after fixing options migrates", rep["to_kotlin"] is True, str(rep))

# type-confused Kotlin hotkeys: string binding isolated, others migrate.
tmp, opts, pb = fresh_mig()
C.save(C.default_config(), opts)
write_pb(pb, json.dumps({
    "interfaceLanguage": "en",
    "hotkeys": "not-a-list",
    "uiFontConfig": "not-a-dict",
    "toolbarVisibility": [1, 2],
}))
os.utime(opts, (time.time() - 100, time.time() - 100))
os.utime(pb, None)
rep = M.migrate_if_needed(opts)
ck("confused kotlin config still migrates", rep["from_kotlin"] is True,
   str(rep))

tmp, opts, pb = fresh_mig()
C.save(C.default_config(), opts)
write_pb(pb, json.dumps({"hotkeys": [
    "string-binding",
    {"action": "SHOW_QUICK_TRANSLATE", "keyCode": "81", "modifiers": 128},
    {"action": "SHOW_DICTIONARY", "keyCode": 68, "modifiers": 128,
     "isEnabled": True},
]}))
os.utime(opts, (time.time() - 100, time.time() - 100))
os.utime(pb, None)
rep = M.migrate_if_needed(opts)
o = json.load(open(opts))
ck("string/confused bindings isolated, good binding migrated",
   rep["from_kotlin"] is True
   and o["HotKeys"]["HotKeyDictionary"] == 0x244
   and o["HotKeys"]["HotKeyPopupWindow"] == 593,  # untouched default
   str(o["HotKeys"]))

# failed write (save raises): target untouched, no markers, retryable.
tmp, opts, pb = fresh_mig()
C.save(C.default_config(), opts)
opts_bytes = open(opts, "rb").read()
write_pb(pb, json.dumps({"interfaceLanguage": "vi", "hotkeys": []}))
os.utime(opts, (time.time() - 100, time.time() - 100))
os.utime(pb, None)
_real_save = C.save
C.save = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
try:
    rep = M.migrate_if_needed(opts)
finally:
    C.save = _real_save
ck("failed migration reports error, not success",
   rep["skipped"] is not None and not rep["from_kotlin"], str(rep))
ck("failed migration leaves Options untouched",
   open(opts, "rb").read() == opts_bytes)
ck("failed migration writes no markers, retryable",
   markers(tmp) == [] and M._DONE is False)
rep = M.migrate_if_needed(opts)
ck("retry after failed write migrates", rep["from_kotlin"] is True, str(rep))

# empty preferences_pb is corrupt, not a fresh store to overwrite.
tmp, opts, pb = fresh_mig()
C.save(C.default_config(), opts)
open(pb, "wb").close()
rep = M.migrate_if_needed(opts)
ck("empty DataStore not overwritten",
   rep["skipped"] == "datastore-unreadable"
   and os.path.getsize(pb) == 0 and markers(tmp) == [], str(rep))

if fails:
    print("FAIL %d/%d" % (len(fails), n[0]))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_p1_history_config_secrets: all checks ok (%d assertions)"
      % n[0])
