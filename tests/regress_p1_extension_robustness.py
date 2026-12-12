"""regress_p1_extension_robustness -- extension host hardening (batch5).

Pins, against isolated fake registries and temp dirs (config isolated
to a temp file BEFORE any load):

  * disable/uninstall revokes the held API object -- every method,
    bound methods captured earlier, and the ``data_dir`` property --
    while ``on_unload`` hooks still run with a valid API;
  * manifest capabilities gate the ``register_*`` surfaces;
  * core (built-in) names cannot be shadowed on any surface, while a
    declared ``replaces=`` override under an own name still works,
    and another extension's name cannot be taken over;
  * re-enable / reload / duplicate registration never duplicates
    providers, listeners, hooks, UI contributions or claims;
  * ``install_folder`` rejects symlinks (source, file, directory),
    non-regular files, and per-file / total / count size caps,
    copying nothing on refusal;
  * ``uninstall`` unregisters + deletes the folder, refuses unsafe
    paths (outside the extensions dir, symlinked folder) deleting
    nothing, and a reinstall afterwards works;
  * a timed-out load that finishes late cannot register/leak: its
    generation stays revoked even after a successful re-enable, and
    its entrypoint module leaves ``sys.modules``;
  * a failed load's API is likewise permanently revoked, an alias
    conflict fully disables both claimants, and a user-disabled
    reload turns a running extension off.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


def raises(exc_types, fn):
    try:
        fn()
    except exc_types:
        return True
    except Exception:
        return False
    return False


root = tempfile.mkdtemp(prefix="qt_extrobust_")
import qtranslate.config as _config  # noqa: E402

_saved_default = _config.DEFAULT_PATH
_config.DEFAULT_PATH = os.path.join(root, "Options.json")
io.open(_config.DEFAULT_PATH, "w", encoding="utf-8").write("{}")

from qtranslate import extensions as X  # noqa: E402
from qtranslate.extensions import (  # noqa: E402
    CapabilityError, ExtensionManager, ExtensionRevokedError,
    ManifestError)


class FakeReg:
    def __init__(self):
        self._google = lambda *a: "google"
        self._ms = lambda *a: "ms"
        self.TRANSLATORS = {"google": self._google,
                            "microsoft": self._ms,
                            "bing": self._ms}
        self.DICTS = {"oxford": lambda w, s, t: "core-oxford"}
        self.DICT_EXT = {}
        self.TTS_EXT = {"core-tts": lambda *a: None}
        self.OCR_EXT = {}
        self.SPELL_EXT = {}
        self.WORKFLOW_EXT = {}

    def reset_router(self):
        pass

    def router_order(self):
        return list(self.TRANSLATORS)


def manifest(ext_id, caps, **overrides):
    base = {"id": ext_id, "name": ext_id + " display", "version": "0.1.0",
            "sdk_version": "1.0", "entrypoint": "__init__:register",
            "capabilities": caps}
    base.update(overrides)
    return base


def write_ext(parent, name, man, source):
    folder = os.path.join(parent, name)
    os.makedirs(folder, exist_ok=True)
    with io.open(os.path.join(folder, "manifest.json"), "w",
                 encoding="utf-8") as fh:
        fh.write(json.dumps(man))
    with io.open(os.path.join(folder, "__init__.py"), "w",
                 encoding="utf-8") as fh:
        fh.write(source)
    return folder


def manager(reg=None):
    return ExtensionManager(reg or FakeReg(),
                            data_dir=os.path.join(root, "extensions_data"))


ALL_CAPS = ["provider", "theme", "ui", "dictionary", "tts", "ocr",
            "spell", "workflow"]

try:
    # ================================================================
    # 1. disable revokes the held API (incl. bound methods/data_dir)
    # ================================================================
    ext_root = os.path.join(root, "exts1")
    os.makedirs(ext_root)
    write_ext(
        ext_root, "ext_a", manifest("ext.a", ALL_CAPS),
        "def register(api):\n"
        "    api.register_provider('ext.a.p', lambda t, s, g: 'P')\n"
        "    api.on_unload(lambda a: a.set_setting('unloaded', True))\n")
    reg = FakeReg()
    m = manager(reg)
    sent = []
    m.set_notify_hook(lambda *a: sent.append(a))
    report = m.load_dir(ext_root)
    ck("ext.a loads", report[0]["status"] == "loaded", str(report))
    m.commit(reg)
    api = m._ext_apis["ext.a"]
    bound_register = api.register_provider
    api.secrets_set("k", "v")
    ck("api works while enabled",
       api.get_setting("nope", "d") == "d"
       and api.secrets_get("k") == "v"
       and os.path.isdir(api.data_dir))
    ck("disable known id", m.disable("ext.a") is True)
    ck("on_unload ran with a still-valid api",
       m.get_setting("ext.a", "unloaded") is True)
    ck("provider removed on disable", "ext.a.p" not in reg.TRANSLATORS)
    revoked_calls = [
        ("register_provider", lambda: api.register_provider(
            "ext.late", lambda *a: "x")),
        ("bound register_provider", lambda: bound_register(
            "ext.late2", lambda *a: "x")),
        ("register_theme", lambda: api.register_theme("t", {})),
        ("register_dictionary", lambda: api.register_dictionary(
            "d", lambda *a: "x")),
        ("register_ui", lambda: api.register_ui(
            "menu", "tray", lambda: None)),
        ("on", lambda: api.on("app.ready", lambda p: None)),
        ("on_load", lambda: api.on_load(lambda a: None)),
        ("get_setting", lambda: api.get_setting("k")),
        ("set_setting", lambda: api.set_setting("k", "v")),
        ("secrets_get", lambda: api.secrets_get("k")),
        ("secrets_set", lambda: api.secrets_set("k2", "v")),
        ("secrets_delete", lambda: api.secrets_delete("k")),
        ("data_dir", lambda: api.data_dir),
        ("notify", lambda: api.notify("info", "t", "b")),
        ("http_get", lambda: api.http_get("http://127.0.0.1:9/")),
        ("get_config", lambda: api.get_config()),
        ("get_services", lambda: api.get_services()),
        ("tr", lambda: api.tr("key", "fallback")),
    ]
    for label, call in revoked_calls:
        ck("held api revoked after disable: %s" % label,
           raises(ExtensionRevokedError, call))
    ck("revoked notify never reached the hook", sent == [], str(sent))
    ck("revoked registrations did not leak",
       "ext.late" not in m.providers()
       and "ext.late2" not in m.providers()
       and not m.listeners("app.ready"))
    out = m.enable("ext.a", saved={}, disabled=set())
    ck("re-enable loads", out and out["status"] == "loaded", str(out))
    ck("provider back after re-enable", "ext.a.p" in reg.TRANSLATORS)
    ck("held api valid again after re-enable (toggle semantics)",
       api.get_setting("unloaded") is True)

    # user-disabled reload turns a running extension off
    report = m.load_dir(ext_root, disabled={"ext.a"})
    ck("user-disabled reload reports disabled",
       report[0]["status"] == "disabled", str(report))
    ck("user-disabled reload removed the provider",
       "ext.a.p" not in reg.TRANSLATORS)
    ck("user-disabled reload revoked the api",
       raises(ExtensionRevokedError, lambda: api.get_setting("k")))

    # ================================================================
    # 2. capabilities gate register_*
    # ================================================================
    cap_root = os.path.join(root, "exts_cap")
    os.makedirs(cap_root)
    write_ext(
        cap_root, "ext_cap", manifest("ext.cap", ["provider"]),
        "def register(api):\n"
        "    api.register_provider('ext.cap.p', lambda t, s, g: 'P')\n"
        "    api.register_dictionary('ext.cap.d', lambda w, s, t: 'D')\n")
    m_cap = manager()
    report = m_cap.load_dir(cap_root)
    ck("undeclared capability fails the load",
       report[0]["status"] == "disabled"
       and "CapabilityError" in (report[0]["reason"] or ""),
       str(report))
    ck("capability failure rolls back earlier registrations",
       "ext.cap.p" not in m_cap.providers())

    write_ext(
        cap_root, "ext_cap2", manifest("ext.cap2", ["provider"]),
        "def register(api):\n"
        "    api.register_provider('ext.cap2.p', lambda t, s, g: 'P')\n")
    # load only the second folder via a fresh dir
    cap2_root = os.path.join(root, "exts_cap2")
    os.makedirs(cap2_root)
    shutil.copytree(os.path.join(cap_root, "ext_cap2"),
                    os.path.join(cap2_root, "ext_cap2"))
    m_cap2 = manager()
    m_cap2.load_dir(cap2_root)
    api2 = m_cap2._ext_apis["ext.cap2"]
    for label, call in [
            ("theme", lambda: api2.register_theme("t", {})),
            ("ui", lambda: api2.register_ui("menu", "tray",
                                            lambda: None)),
            ("dictionary", lambda: api2.register_dictionary(
                "d", lambda *a: "x")),
            ("tts", lambda: api2.register_tts("t", lambda *a: None)),
            ("ocr", lambda: api2.register_ocr("o", lambda *a: "x")),
            ("spell", lambda: api2.register_spell("s", lambda *a: [])),
            ("workflow", lambda: api2.register_workflow(
                "w", lambda *a: "x"))]:
        ck("capability enforced: %s" % label,
           raises(CapabilityError, call))
    ck("declared capability still works",
       api2.register_provider("ext.cap2.q", lambda *a: "Q")
       == "ext.cap2.q")

    # ================================================================
    # 3. core names cannot be shadowed; replaces= still works
    # ================================================================
    core_root = os.path.join(root, "exts_core")
    os.makedirs(core_root)
    write_ext(
        core_root, "ext_core", manifest("ext.core", ALL_CAPS),
        "def register(api):\n"
        "    api.register_provider('ext.core.p', lambda t, s, g: 'P')\n")
    reg3 = FakeReg()
    m3 = manager(reg3)
    m3.load_dir(core_root)
    api3 = m3._ext_apis["ext.core"]
    for label, call in [
            ("provider google", lambda: api3.register_provider(
                "google", lambda *a: "x")),
            ("provider Google (casefold)", lambda:
                api3.register_provider("Google", lambda *a: "x")),
            ("provider bing", lambda: api3.register_provider(
                "bing", lambda *a: "x")),
            ("dictionary oxford (DICTS)", lambda:
                api3.register_dictionary("oxford", lambda *a: "x")),
            ("dictionary ai-dictionary (core DICT_EXT)", lambda:
                api3.register_dictionary("ai-dictionary",
                                         lambda *a: "x")),
            ("tts core-tts", lambda: api3.register_tts(
                "core-tts", lambda *a: None)),
            ("theme Theme119", lambda: api3.register_theme(
                "Theme119", {})),
            ("theme Default", lambda: api3.register_theme(
                "Default", {}))]:
        ck("core name refused: %s" % label, raises(ValueError, call))
    ck("core provider intact", reg3.TRANSLATORS["google"] is reg3._google
       and m3.providers()["google"] is reg3._google)
    ck("declared replaces override under own name works",
       api3.register_provider("ext.core.goog", lambda *a: "G",
                              replaces="google") == "ext.core.goog")
    m3.commit(reg3)
    ck("replaces override serves google",
       reg3.TRANSLATORS["google"] is not reg3._google)
    ck("manager direct core registration refused",
       raises(ValueError,
              lambda: m3.register("google", lambda *a: "x")))

    # another extension's name cannot be taken over
    write_ext(
        core_root, "ext_other", manifest("ext.other", ALL_CAPS),
        "def register(api):\n"
        "    api.register_provider('ext.other.p', lambda t, s, g: 'P')\n")
    other_root = os.path.join(root, "exts_other")
    os.makedirs(other_root)
    shutil.copytree(os.path.join(core_root, "ext_other"),
                    os.path.join(other_root, "ext_other"))
    m3.load_dir(other_root)
    api_other = m3._ext_apis["ext.other"]
    ck("other extension's provider name refused",
       raises(ValueError, lambda: api_other.register_provider(
           "ext.core.p", lambda *a: "x")))
    ck("own name re-registration is idempotent",
       api3.register_provider("ext.core.p", lambda *a: "P2")
       == "ext.core.p")

    # sdk.dict_lookup: built-in wins even over a polluted table
    from qtranslate import registry as RG
    from qtranslate import sdk
    saved_dict = RG.DICTS.get("oxford")
    saved_ext = RG.DICT_EXT.get("oxford")
    RG.DICTS["oxford"] = lambda w, s, t: "built-in"
    RG.DICT_EXT["oxford"] = lambda w, s, t: "shadow"
    try:
        ck("sdk dict_lookup prefers the built-in dictionary",
           sdk.dict_lookup("x", service="oxford") == "built-in")
    finally:
        if saved_dict is None:
            RG.DICTS.pop("oxford", None)
        else:
            RG.DICTS["oxford"] = saved_dict
        if saved_ext is None:
            RG.DICT_EXT.pop("oxford", None)
        else:
            RG.DICT_EXT["oxford"] = saved_ext

    # manifest id traversal + manifest size cap
    ck("manifest id with traversal refused",
       raises(ManifestError, lambda: X.validate(
           manifest("../evil", ["provider"]))))
    saved_cap = X.MAX_MANIFEST_BYTES
    X.MAX_MANIFEST_BYTES = 10
    try:
        ck("oversized manifest refused",
           raises(ManifestError,
                  lambda: X.read_manifest(
                      os.path.join(core_root, "ext_core"))))
    finally:
        X.MAX_MANIFEST_BYTES = saved_cap

    # ================================================================
    # 4. re-enable / reload never duplicates
    # ================================================================
    dup_root = os.path.join(root, "exts_dup")
    os.makedirs(dup_root)
    events = os.path.join(root, "dup_events.log")
    write_ext(
        dup_root, "ext_dup",
        manifest("ext.dup", ALL_CAPS, replaces=["google"]),
        "EVENTS = %r\n"
        "def _listen(p):\n"
        "    open(EVENTS, 'a').write('hit\\n')\n"
        "def _ui():\n"
        "    return 'ui'\n"
        "def register(api):\n"
        "    api.register_provider('ext.dup.p', lambda t, s, g: 'P',\n"
        "                          replaces='google')\n"
        "    api.register_provider('ext.dup.p', lambda t, s, g: 'P',\n"
        "                          replaces='google')\n"
        "    api.on('app.ready', _listen)\n"
        "    api.on('app.ready', _listen)\n"
        "    api.register_ui('menu', 'tray', _ui)\n"
        "    api.register_ui('menu', 'tray', _ui)\n"
        "    api.on_load(lambda a: None)\n" % events)
    reg4 = FakeReg()
    m4 = manager(reg4)
    m4.load_dir(dup_root)
    m4.commit(reg4)
    for label, act in [
            ("enable while active",
             lambda: m4.enable("ext.dup", saved={}, disabled=set())),
            ("disable+enable",
             lambda: (m4.disable("ext.dup"),
                      m4.enable("ext.dup", saved={}, disabled=set()))),
            ("load_dir again",
             lambda: (m4.load_dir(dup_root), m4.commit(reg4)))]:
        act()
        ck("no duplicate listeners after %s" % label,
           len(m4.listeners("app.ready")) == 1,
           str(m4._listeners))
        ui_entries = [e for e in m4.ui_slots.entries("menu", "tray")
                      if e.get("owner") == "ext.dup"]
        ck("no duplicate UI contributions after %s" % label,
           len(ui_entries) == 1, str(ui_entries))
        ck("no duplicate load hooks after %s" % label,
           len(m4._hooks["ext.dup"]["load"]) == 1)
        ck("no duplicate claims after %s" % label,
           m4._claims.get("google") == ["ext.dup"],
           str(m4._claims))
        ck("provider singular after %s" % label,
           list(reg4.TRANSLATORS).count("ext.dup.p") == 1)
    m4.emit("app.ready", {})
    hits = io.open(events).read().count("hit") \
        if os.path.exists(events) else 0
    ck("listener fires exactly once", hits == 1, str(hits))

    # a second manager over the same live table (load_user_extensions
    # called again) must not mistake committed extension names for
    # core names and refuse the reload
    m4b = manager(reg4)
    report = m4b.load_dir(dup_root)
    ck("second manager reloads committed extension names",
       report[0]["status"] == "loaded", str(report))

    # ================================================================
    # 5. install_folder: symlinks, special files, size caps
    # ================================================================
    src_root = os.path.join(root, "install_src")
    dst_root = os.path.join(root, "install_dst")
    os.makedirs(src_root)
    os.makedirs(dst_root)
    reg5 = FakeReg()
    m5 = manager(reg5)
    m5.load_dir(dst_root)
    outside = os.path.join(root, "outside_secret.txt")
    io.open(outside, "w").write("secret")

    def install_src(name, ext_id):
        return write_ext(
            src_root, name, manifest(ext_id, ["provider"]),
            "def register(api):\n"
            "    api.register_provider(%r, lambda t, s, g: 'P')\n"
            % (ext_id + ".p"))

    src = install_src("link_file", "ext.linkfile")
    os.symlink(outside, os.path.join(src, "leak.txt"))
    ck("install rejects symlinked file escaping the folder",
       raises(ValueError, lambda: m5.install_folder(src)))
    ck("rejected install copied nothing",
       not os.path.exists(os.path.join(dst_root, "link_file")))

    src = install_src("link_dir", "ext.linkdir")
    os.symlink(root, os.path.join(src, "escape"))
    ck("install rejects symlinked directory",
       raises(ValueError, lambda: m5.install_folder(src)))
    ck("rejected dir install copied nothing",
       not os.path.exists(os.path.join(dst_root, "link_dir")))

    src = install_src("real_one", "ext.real")
    link_src = os.path.join(src_root, "link_src")
    os.symlink(src, link_src)
    ck("install rejects a symlinked source folder",
       raises(ValueError, lambda: m5.install_folder(link_src)))

    if hasattr(os, "mkfifo"):
        src_fifo = install_src("fifo_one", "ext.fifo")
        os.mkfifo(os.path.join(src_fifo, "pipe"))
        ck("install rejects non-regular files",
           raises(ValueError, lambda: m5.install_folder(src_fifo)))

    src_big = install_src("big_one", "ext.big")
    io.open(os.path.join(src_big, "blob.bin"), "wb").write(b"x" * 2048)
    saved = (X.MAX_EXTENSION_FILE_BYTES, X.MAX_EXTENSION_TOTAL_BYTES,
             X.MAX_EXTENSION_FILES)
    try:
        X.MAX_EXTENSION_FILE_BYTES = 1024
        ck("install enforces per-file cap",
           raises(ValueError, lambda: m5.install_folder(src_big)))
        X.MAX_EXTENSION_FILE_BYTES = saved[0]
        X.MAX_EXTENSION_TOTAL_BYTES = 1024
        ck("install enforces total cap",
           raises(ValueError, lambda: m5.install_folder(src_big)))
        X.MAX_EXTENSION_TOTAL_BYTES = saved[1]
        X.MAX_EXTENSION_FILES = 1
        ck("install enforces file-count cap",
           raises(ValueError, lambda: m5.install_folder(src_big)))
    finally:
        (X.MAX_EXTENSION_FILE_BYTES, X.MAX_EXTENSION_TOTAL_BYTES,
         X.MAX_EXTENSION_FILES) = saved
    ck("capped installs copied nothing",
       not os.path.exists(os.path.join(dst_root, "big_one")))

    # ================================================================
    # 6. uninstall: happy path, reinstall, unsafe paths
    # ================================================================
    out = m5.install_folder(src)      # ext.real, from the symlink leg
    ck("install loads", out["status"] == "loaded", str(out))
    ck("installed provider live", "ext.real.p" in reg5.TRANSLATORS)
    api5 = m5._ext_apis["ext.real"]
    X.write_disabled_extensions(["ext.real"])
    ck("uninstall returns True", m5.uninstall("ext.real") is True)
    ck("uninstall deleted the folder",
       not os.path.exists(os.path.join(dst_root, "real_one")))
    ck("uninstall unregistered the provider",
       "ext.real.p" not in reg5.TRANSLATORS
       and "ext.real.p" not in m5.providers())
    ck("uninstall revoked the held api",
       raises(ExtensionRevokedError, lambda: api5.get_setting("k")))
    ck("uninstall cleared the disabled entry",
       "ext.real" not in X.read_disabled_extensions())
    ck("uninstall unknown id is False",
       m5.uninstall("ext.real") is False)
    out = m5.install_folder(src)
    ck("reinstall after uninstall works",
       out["status"] == "loaded" and "ext.real.p" in reg5.TRANSLATORS,
       str(out))
    ck("uninstall while disabled works",
       m5.disable("ext.real") is True
       and m5.uninstall("ext.real") is True)

    # unsafe: folder outside the extensions dir
    dev_root = os.path.join(root, "dev_exts")
    os.makedirs(dev_root)
    write_ext(dev_root, "ext_dev", manifest("ext.dev", ["provider"]),
              "def register(api):\n"
              "    api.register_provider('ext.dev.p',"
              " lambda t, s, g: 'P')\n")
    reg6 = FakeReg()
    m6 = manager(reg6)
    m6.load_dir(dev_root)
    m6.commit(reg6)
    m6._extensions_dir = dst_root       # manager now owns another dir
    ck("uninstall refuses a folder outside the extensions dir",
       raises(ValueError, lambda: m6.uninstall("ext.dev")))
    ck("refused uninstall deleted nothing and left it running",
       os.path.isdir(os.path.join(dev_root, "ext_dev"))
       and "ext.dev.p" in reg6.TRANSLATORS)

    # unsafe: symlinked folder inside the extensions dir
    m6._extensions_dir = dev_root
    real_folder = os.path.join(dev_root, "ext_dev")
    moved = os.path.join(root, "moved_dev")
    shutil.move(real_folder, moved)
    os.symlink(moved, real_folder)
    try:
        ck("uninstall refuses a symlinked folder",
           raises(ValueError, lambda: m6.uninstall("ext.dev")))
        ck("symlink refusal left the target intact",
           os.path.isfile(os.path.join(moved, "manifest.json")))
    finally:
        os.unlink(real_folder)
        shutil.move(moved, real_folder)

    # ================================================================
    # 7. timeout rollback race (fake importer, generation token)
    # ================================================================
    slow_root = os.path.join(root, "exts_slow")
    os.makedirs(slow_root)
    write_ext(slow_root, "ext_slow", manifest("ext.slow", ALL_CAPS),
              "def register(api):\n    pass\n")
    reg7 = FakeReg()
    m7 = manager(reg7)
    captured = {}
    late_done = threading.Event()

    def slow_importer(folder, man):
        def register(api):
            captured["api"] = api
            captured["bound"] = api.register_provider
            api.register_provider("ext.slow.p", lambda *a: "P")
            api.on("app.ready", lambda p: None)
            time.sleep(0.7)
            for label, call in [
                    ("late", lambda: api.register_provider(
                        "ext.late", lambda *a: "x")),
                    ("bound", lambda: captured["bound"](
                        "ext.bound", lambda *a: "x")),
                    ("setting", lambda: api.set_setting("late", 1)),
                    ("data_dir", lambda: api.data_dir)]:
                try:
                    call()
                    captured[label] = "NO RAISE"
                except Exception as exc:    # noqa: BLE001
                    captured[label] = type(exc).__name__
            late_done.set()
        return register

    saved_timeout = X._REGISTER_TIMEOUT_S
    X._REGISTER_TIMEOUT_S = 0.25
    try:
        report = m7.load_dir(slow_root, importer=slow_importer)
    finally:
        X._REGISTER_TIMEOUT_S = saved_timeout
    ck("timed-out load reported disabled",
       report[0]["status"] == "disabled"
       and "timed out" in (report[0]["reason"] or ""), str(report))
    ck("timed-out registrations rolled back",
       "ext.slow.p" not in m7.providers()
       and not m7.listeners("app.ready"))
    ck("late thread finished", late_done.wait(5))
    for label in ("late", "bound", "setting", "data_dir"):
        ck("late %s after timeout raised" % label,
           captured.get(label) not in (None, "NO RAISE"),
           str(captured))
    ck("late registrations did not leak",
       "ext.late" not in m7.providers()
       and "ext.bound" not in m7.providers()
       and m7.get_setting("ext.slow", "late") is None)

    def fast_importer(folder, man):
        def register(api):
            captured["api2"] = api
            api.register_provider("ext.slow.p", lambda *a: "P")
        return register

    out = m7.enable("ext.slow", importer=fast_importer,
                    saved={}, disabled=set())
    ck("re-enable after timeout loads",
       out and out["status"] == "loaded", str(out))
    ck("timed-out generation stays revoked after re-enable",
       raises(Exception, lambda: captured["api"].get_setting("k"))
       and raises(Exception,
                  lambda: captured["bound"]("ext.zombie",
                                            lambda *a: "x")))
    ck("zombie registration did not leak",
       "ext.zombie" not in m7.providers())
    ck("new generation api works",
       captured["api2"].get_setting("k", "d") == "d")

    # real-module timeout: late completion drops the module too
    real_slow_root = os.path.join(root, "exts_realslow")
    os.makedirs(real_slow_root)
    marker = os.path.join(root, "realslow_marker.txt")
    write_ext(
        real_slow_root, "ext_realslow",
        manifest("ext.realslow", ["provider"]),
        "import time\n"
        "def register(api):\n"
        "    api.register_provider('ext.realslow.p',"
        " lambda t, s, g: 'P')\n"
        "    time.sleep(0.7)\n"
        "    try:\n"
        "        api.register_provider('ext.realslow.late',"
        " lambda t, s, g: 'x')\n"
        "        result = 'NO RAISE'\n"
        "    except Exception as exc:\n"
        "        result = type(exc).__name__\n"
        "    open(%r, 'w').write(result)\n" % marker)
    m7b = manager()
    X._REGISTER_TIMEOUT_S = 0.25
    try:
        report = m7b.load_dir(real_slow_root)
    finally:
        X._REGISTER_TIMEOUT_S = saved_timeout
    ck("real timed-out load disabled",
       report[0]["status"] == "disabled", str(report))
    deadline = time.time() + 5
    while time.time() < deadline and not os.path.exists(marker):
        time.sleep(0.05)
    ck("real late registration raised",
       os.path.exists(marker)
       and io.open(marker).read() != "NO RAISE",
       io.open(marker).read() if os.path.exists(marker) else "no marker")
    ck("real late registration did not leak",
       "ext.realslow.late" not in m7b.providers()
       and "ext.realslow.p" not in m7b.providers())
    deadline = time.time() + 5
    while time.time() < deadline and any(
            name.startswith("qtranslate_ext_ext_realslow")
            for name in sys.modules):
        time.sleep(0.05)
    ck("timed-out entrypoint module left sys.modules",
       not any(name.startswith("qtranslate_ext_ext_realslow")
               for name in sys.modules),
       str([n for n in sys.modules if "realslow" in n]))

    # ================================================================
    # 8. failed load revokes permanently; alias conflict disables
    # ================================================================
    fail_root = os.path.join(root, "exts_fail")
    os.makedirs(fail_root)
    write_ext(fail_root, "ext_fail", manifest("ext.fail", ["provider"]),
              "def register(api):\n    pass\n")
    m8 = manager()
    fail_captured = {}

    def fail_importer(folder, man):
        def register(api):
            fail_captured["api"] = api
            api.register_provider("ext.fail.p", lambda *a: "P")
            raise RuntimeError("boom")
        return register

    report = m8.load_dir(fail_root, importer=fail_importer)
    ck("failed load disabled", report[0]["status"] == "disabled",
       str(report))
    ck("failed load rolled back", "ext.fail.p" not in m8.providers())
    ck("failed load api revoked",
       raises(ExtensionRevokedError,
              lambda: fail_captured["api"].get_setting("k")))

    def ok_importer(folder, man):
        def register(api):
            fail_captured["api2"] = api
            api.register_provider("ext.fail.p", lambda *a: "P")
        return register

    out = m8.enable("ext.fail", importer=ok_importer,
                    saved={}, disabled=set())
    ck("enable after failure loads",
       out and out["status"] == "loaded", str(out))
    ck("failed generation stays revoked after enable",
       raises(ExtensionRevokedError,
              lambda: fail_captured["api"].get_setting("k")))
    ck("new generation works after failure",
       fail_captured["api2"].get_setting("k", "d") == "d")

    alias_root = os.path.join(root, "exts_alias")
    os.makedirs(alias_root)
    for tag, base in (("ms", "microsoft"), ("bing", "bing")):
        write_ext(
            alias_root, "ext_" + tag,
            manifest("ext." + tag, ["provider"], replaces=[base]),
            "def register(api):\n"
            "    api.register_provider('ext.%s.p',"
            " lambda t, s, g: 'P', replaces=%r)\n"
            "    api.on('app.ready', lambda p: None)\n" % (tag, base))
    reg9 = FakeReg()
    m9 = manager(reg9)
    alias_apis = {}

    def alias_importer(folder, man):
        register = X.import_entrypoint(folder, man)

        def wrapped(api):
            alias_apis[man["id"]] = api
            register(api)
        return wrapped

    report = m9.load_dir(alias_root, importer=alias_importer)
    ck("alias-conflicting extensions both disabled",
       all(r["status"] == "disabled" for r in report), str(report))
    ck("alias conflict removed listeners too",
       not m9.listeners("app.ready"))
    for ext_id in ("ext.ms", "ext.bing"):
        ck("alias conflict revoked %s api" % ext_id,
           raises(ExtensionRevokedError,
                  lambda eid=ext_id:
                  alias_apis[eid].get_setting("k")))
    ck("alias conflict kept the built-in",
       reg9.TRANSLATORS["microsoft"] is reg9._ms)
finally:
    _config.DEFAULT_PATH = _saved_default
    shutil.rmtree(root, ignore_errors=True)

if fails:
    print("FAIL %d/%d" % (len(fails), n[0]))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_p1_extension_robustness: all checks ok (%d assertions)"
      % n[0])
