"""Extension Manager — built-ins (Slice 3) + directory loading (Slice 7).

Built on ``EXTENSION_SDK.md`` §3/§4/§6/§7 (folder layout, manifest schema,
override rules, fail-open loading) as the design source of truth:

- ``registered`` ≠ ``enabled``: a provider is registered when it has a
  table entry (even a retired host — dead ≠ deleted); it is enabled
  only when reachable through the configured order minus disabled.
- ``ordered_services()`` (strip, no extras) vs ``router_order()``
  (fallback chain, TRANSLATORS-appended + dedupe by callable identity
  per rule (b)) are two separate contracts and are never merged.
- Override conflicts (D18) are REPORTED (returned to the caller), never
  auto-resolved by scan/load order.
- Broken registrations fail open: the extension is skipped and the
  built-in stays active.

Two slices land here:

- **Slice 3 (built-in only):** ``register``/``providers``/``enabled``/
  ``strip``/``active``/``conflicts`` over the registry.
- **Slice 7 (directory discovery + fail-open loading):** ``validate``/
  ``read_manifest``/``discover`` plus ``load_dir``, which scans the
  per-user extensions folder, validates each manifest, imports the
  entrypoint, and applies registrations — disabling (not crashing on)
  any extension that fails, per ``EXTENSION_SDK.md`` §7.

Override consistency (rule (b) / D18): ``commit`` applies a declared
override to **every** name sharing the replaced callable, because
``microsoft`` and ``bing`` are one provider — so ``TRANSLATORS``,
``router_order()`` and :meth:`ExtensionManager.active` never disagree. An
alias conflict (two extensions claiming such aliases) applies **no**
override and keeps the built-in: with no winner-selection UI yet, discovery
order must not choose one.

Scope still out: the override *UI* (who picks the D18 winner is a UI
slice), vendored-dependency *isolation* (D17 is solved here only for the
import path, not for cross-extension collisions), packaging, and startup
wiring in ``app.py`` (a UI-host slice).

tkinter-free (pinned by ``tests/regress_extensions.py`` and
``tests/regress_extension_loading.py``).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys

# SDK contract version this runtime implements. ``EXTENSION_SDK.md`` §4:
# ``sdk_version`` is a compatibility gate, so only the major must match.
SDK_VERSION = "1.0"
SDK_MAJOR = SDK_VERSION.split(".", 1)[0]

# Options.json section holding the user's saved override winners (D18):
# ``{base_id: extension_id}``. Written by the override UI, applied at
# startup. Empty until the user picks a winner.
OVERRIDES_SECTION = "ExtensionOverrides"

# Options.json section holding the user's saved override winners (D18):
# ``{base_id: extension_id}``. Written by the override UI, applied at
# startup. Empty until the user picks a winner.
OVERRIDES_SECTION = "ExtensionOverrides"

# Options.json section holding the user's per-extension switches:
# ``{"Disabled": [ext ids], "Settings": {ext_id: {key: value}}}``. The
# Extensions Options page writes it; the loader applies it at startup.
# An extension id here is OFF until the user turns it back on.
EXTENSIONS_SECTION = "Extensions"

# Capability kinds the manifest SCHEMA knows (§2). A name here is a word
# the schema recognises, not a promise that the runtime can host it.
KNOWN_CAPABILITIES = frozenset((
    "provider", "workflow", "theme", "ui",
    "dictionary", "tts", "ocr", "spell",
))

# The events an extension may subscribe to (api.on). A closed list: the
# host emits exactly these, with the payloads documented beside them.
KNOWN_EVENTS = frozenset((
    "translation.done",   # {"provider","text","result","ok"} after a
                          # finished translation reaches the UI
    "app.ready",          # {} once the app is up (hotkeys installed)
))

# The subset the runtime can actually HOST: each has a register_* on
# ExtensionAPI and a consumer in the app. A manifest declaring anything
# outside this set is disabled with a defined error rather than loaded and
# then silently ignored -- ``capabilities`` must not be a lie, which is
# what the comment above has said since the field was added.
#
# 2026-10-23: the other five (dictionary, tts, ocr, spell, workflow) have
# their register_* now and a live table the app reads (registry.DICT_EXT
# and friends), so they moved in here. docs/CONTRACT_AUDIT.md tracks the
# state of each.
HOSTED_CAPABILITIES = frozenset((
    "provider", "theme", "ui", "dictionary", "tts", "ocr", "spell",
    "workflow",
))

_REQUIRED_FIELDS = ("id", "name", "version", "sdk_version", "entrypoint",
                    "capabilities")


class ManifestError(Exception):
    """A manifest failed validation; the extension is disabled (§7)."""


def _sdk_major(value):
    if not isinstance(value, str):
        raise ManifestError("sdk_version must be a string")
    head = value.split(".", 1)[0].strip()
    if not head.isdigit():
        raise ManifestError("sdk_version %r has no numeric major" % (value,))
    return head


def validate(data):
    """Validate a parsed manifest and return it unchanged.

    Raises ``ManifestError`` on the first problem. The rules are the
    minimum schema in ``EXTENSION_SDK.md`` §4 plus the Phase-3 test
    matrix (``TEST_STRATEGY.md`` §3): missing/short/bad ``sdk_version``,
    broken ``entrypoint``, and malformed capability/override lists.
    """
    if not isinstance(data, dict):
        raise ManifestError("manifest must be a JSON object")
    for key in _REQUIRED_FIELDS:
        if key not in data:
            raise ManifestError("missing required field %r" % (key,))
    for key in ("id", "name", "version"):
        if not isinstance(data[key], str) or not data[key].strip():
            raise ManifestError("%s must be a non-empty string" % key)
    if _sdk_major(data["sdk_version"]) != SDK_MAJOR:
        raise ManifestError(
            "sdk_version %r is incompatible with SDK %s"
            % (data["sdk_version"], SDK_VERSION))

    entrypoint = data["entrypoint"]
    if not isinstance(entrypoint, str) or entrypoint.count(":") != 1:
        raise ManifestError("entrypoint must be 'module:callable'")
    module, callable_name = entrypoint.split(":")
    if not module.strip() or not callable_name.strip():
        raise ManifestError("entrypoint must be 'module:callable'")

    capabilities = data["capabilities"]
    if not isinstance(capabilities, list) or not capabilities:
        raise ManifestError("capabilities must be a non-empty list")
    for capability in capabilities:
        if capability not in KNOWN_CAPABILITIES:
            raise ManifestError("unknown capability %r" % (capability,))
        if capability not in HOSTED_CAPABILITIES:
            raise ManifestError(
                "capability %r is not hostable by this app yet (hostable: "
                "%s); declaring it would promise behaviour the runtime "
                "cannot deliver" % (capability,
                                    ", ".join(sorted(HOSTED_CAPABILITIES))))

    replaces = data.get("replaces", [])
    if not isinstance(replaces, list) or any(
            not isinstance(r, str) or not r.strip() for r in replaces):
        raise ManifestError("replaces must be a list of ids")
    return data


def read_manifest(folder):
    """Read + validate ``folder/manifest.json``; raises ``ManifestError``."""
    path = os.path.join(folder, "manifest.json")
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except OSError as exc:
        raise ManifestError("cannot read manifest.json: %s" % (exc,))
    except ValueError as exc:
        raise ManifestError("manifest.json is not valid JSON: %s" % (exc,))
    return validate(raw)


def discover(extensions_dir):
    """Folders directly under ``extensions_dir`` that carry a manifest.

    Sorted for deterministic load order; hidden folders and loose files
    are skipped. A missing directory is not an error — the user simply
    has no extensions yet (D16: never auto-load from the install dir).
    """
    if not extensions_dir or not os.path.isdir(extensions_dir):
        return []
    found = []
    for name in sorted(os.listdir(extensions_dir)):
        if name.startswith("."):
            continue
        folder = os.path.join(extensions_dir, name)
        if os.path.isfile(os.path.join(folder, "manifest.json")):
            found.append(folder)
    return found


def _module_path(folder, module):
    """Resolve ``module`` inside an extension folder to (path, subdirs).

    ``__init__`` is the package root; any other name may be a module or a
    subpackage (``EXTENSION_SDK.md`` §3 shows ``provider.py``/``ui.py`` as
    siblings of ``__init__.py``).  Rejects anything that could escape the
    folder: separators, ``..``, absolute paths.
    """
    if module == "__init__":
        return os.path.join(folder, "__init__.py"), [folder]
    if (not module or module.startswith(("/", "\\")) or ".." in module
            or "/" in module or "\\" in module):
        return None, None
    flat = os.path.join(folder, module + ".py")
    if os.path.isfile(flat):
        return flat, None
    package = os.path.join(folder, module, "__init__.py")
    if os.path.isfile(package):
        return package, [os.path.join(folder, module)]
    return None, None


# D17 bookkeeping: which plain module names each extension's vendored
# deps shadowed, so the loader can report them (never auto-resolve).
# Entry format: (extension_id, [module_name, ...]).
_LAST_VENDOR_SHADOWS = []
_VENDOR_SHADOW_LIMIT = 64

# Original objects for names a vendored dep overwrote, so the extension
# keeps its bound copy while everyone else sees Core's again.
_MODULE_ORIGIN = {}


def _is_under(folder, mod):
    """True when ``mod``'s file lives inside ``folder``."""
    f = getattr(mod, "__file__", None)
    if not f:
        return False
    try:
        return os.path.abspath(f).startswith(os.path.abspath(folder)
                                             + os.sep)
    except Exception:
        return False


def _restore_modules(before, folder=None, keep=()):
    """Undo the ``sys.modules`` side effects of an extension import.

    Two kinds, both undone:
      * names that were NOT imported before (the extension's vendored
        deps and their submodules) -- dropped, so they cannot shadow Core
        or a later extension -- except those in ``keep`` (the entrypoint
        module, which the loader owns);
      * names that WERE imported before but now resolve to a file inside
        ``folder`` -- a vendored dep that overwrote them: Core's original
        object is restored, so Core keeps the module it actually imported.

    Returns the set of names in the second category (the shadows).
    """
    shadowed = set()
    if folder is None:
        for name in list(sys.modules):
            if name not in before and name not in keep:
                sys.modules.pop(name, None)
        return shadowed
    for name in list(sys.modules):
        mod = sys.modules.get(name)
        if name in before:
            if name in keep:
                continue
            if mod is not None and _is_under(folder, mod):
                # the vendored copy is installed under a name Core owns
                shadowed.add(name)
            continue
        if name not in keep:
            sys.modules.pop(name, None)
    for name in shadowed:
        orig = _MODULE_ORIGIN.get(name)
        if orig is not None:
            sys.modules[name] = orig
    return shadowed


def _snapshot_owners(names):
    """Remember which object each currently-shadowable name holds."""
    saved = {}
    for name in names:
        mod = sys.modules.get(name)
        if mod is not None:
            saved[name] = mod
    return saved


def import_entrypoint(folder, manifest):
    """Import the manifest's entrypoint callable from ``folder``.

    The extension folder is placed on ``sys.path`` for the duration of the
    import only, so a vendored dependency inside the folder is importable
    (the D17 mechanism). This is **not** isolation: collisions between two
    extensions — or with Core — are still possible, which is why D17's
    full isolation remains designed-for. Any failure raises; the caller
    (``load_dir``) turns it into a disabled extension.
    """
    module_name, callable_name = manifest["entrypoint"].split(":")
    module_name, callable_name = module_name.strip(), callable_name.strip()
    path, subdirs = _module_path(folder, module_name)
    if path is None:
        raise ImportError("entrypoint module %r not found in %s"
                          % (module_name, folder))

    safe_id = re.sub(r"[^0-9A-Za-z_]", "_", manifest["id"])
    full_name = "qtranslate_ext_%s_%s" % (safe_id, module_name)
    spec = importlib.util.spec_from_file_location(
        full_name, path, submodule_search_locations=subdirs)
    if spec is None or spec.loader is None:
        raise ImportError("cannot load %s" % (path,))
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module

    # D17 hygiene: the extension's own ``sys.path`` entry makes its
    # *vendored* packages importable, but any plain-named module it
    # imports lands in ``sys.modules`` under that plain name and stays
    # there after the import -- shadowing the same name for Core and for
    # every later extension (a second extension silently gets the first
    # one's version). Snapshot ``sys.modules`` so the call can report and
    # then undo those shadows.
    before = set(sys.modules)
    _MODULE_ORIGIN.update(_snapshot_owners(before))
    try:
        sys.path.insert(0, folder)
        try:
            spec.loader.exec_module(module)
        finally:
            try:
                sys.path.remove(folder)
            except ValueError:
                pass
    except BaseException:
        _restore_modules(before)
        sys.modules.pop(full_name, None)
        raise
    finally:
        # The entrypoint module itself is owned by the loader and survives.
        # Everything else that was not imported before (the vendored deps
        # and their submodules) is dropped; a vendored dep that overwrote
        # a name Core already owns is rolled back to Core's object, while
        # the extension keeps working via the module object it bound at
        # import time.
        owned = {full_name}
        shadowed = _restore_modules(before, folder, keep=owned)
        if shadowed:
            if len(_LAST_VENDOR_SHADOWS) < _VENDOR_SHADOW_LIMIT:
                _LAST_VENDOR_SHADOWS.append(
                    (manifest["id"], sorted(shadowed)))

    register = getattr(module, callable_name, None)
    if register is None:
        raise ImportError("entrypoint %r has no callable %r"
                          % (manifest["entrypoint"], callable_name))
    if not callable(register):
        raise TypeError("entrypoint %r is not callable"
                        % (manifest["entrypoint"],))
    return register


class OverrideConflict(Exception):
    """Two providers claim the same id and the user must pick the winner."""


# Upper bound for one extension's import+register.  A hung extension must
# not wedge app startup (the Kotlin host bounds every plugin callback).
_REGISTER_TIMEOUT_S = 15

_API_METHODS = (
    "get_setting", "set_setting", "on", "register_provider",
    "register_theme", "register_dictionary", "register_tts",
    "register_ocr", "register_spell", "register_workflow", "register_ui",
    "get_hotkeys", "get_hotkey_info", "get_tray_icons", "get_services",
    "get_languages", "get_config", "get_app_info",
    # The PluginContext-parity surface (data dir, notify, http, lifecycle
    # hooks). ``data_dir`` is a read-only property and is deliberately not
    # listed: sealing it would setattr over a property descriptor.
    "notify", "http_get", "http_post",
    "on_load", "on_unload", "on_settings_changed",
    # Credentials (upstream SecretStore) and the localization lookup
    # (upstream DisplayText resolution). Both must seal with the rest:
    # a timed-out extension must not keep reading or writing secrets.
    "secrets_get", "secrets_set", "secrets_delete", "secrets_contains",
    "tr",
)


def _seal_api(api):
    """Make every public method on ``api`` raise -- used when register()
    outlives its timeout so late writes cannot leak past the rollback."""
    def _dead(*a, **k):
        raise RuntimeError("extension timed out during register()")
    for name in _API_METHODS:
        if hasattr(api, name):
            setattr(api, name, _dead)


class ExtensionAPI:
    """Provisional host API handed to an extension's ``register`` callable.

    Registration forwards to the manager, which reports override conflicts
    (D18) instead of resolving them. This surface is **provisional**:
    ``EXTENSION_SDK.md`` states the SDK signatures freeze before release, so
    an extension registers a provider by calling
    ``api.register_provider(name, fn, replaces=…)``.
    """

    def __init__(self, manager, ext_id=None):
        self._manager = manager
        # The extension this API was handed to. ``load_dir`` sets it
        # before each folder's ``register`` runs, so ``get_setting`` /
        # ``set_setting`` land in THAT extension's own section and one
        # extension can never read or write another's.
        self._ext_id = ext_id

    def get_setting(self, key, default=None):
        """Read THIS extension's persisted setting (Options.json).

        The value lives under ``Extensions.Settings.<ext id>`` — the
        app's own keys are unreachable through this surface, which is
        the point: an extension customises itself, not the host.
        """
        return self._manager.get_setting(self._ext_id, key, default)

    def set_setting(self, key, value):
        """Persist THIS extension's setting (Options.json, same section).

        ``key`` must be declared in the manifest's ``settings_schema``
        when the manifest declares one; a raise here is the extension's
        to catch, because ``register`` failing disables the extension
        (§7) and a broken save must not do that silently mid-run.
        """
        return self._manager.set_setting(self._ext_id, key, value)

    def on(self, event, fn):
        """Subscribe to a host event (§ ``KNOWN_EVENTS``).

        ``fn(payload: dict)`` runs on the UI thread at the emit point. A
        closed event list: the host emits exactly what it documents, and
        an unknown name is refused HERE rather than silently never
        firing. A raising listener is skipped, never fatal (§7).
        """
        return self._manager.add_listener(self._ext_id, event, fn)

    def register_provider(self, name, fn, replaces=None):
        out = self._manager.register(name, fn, replaces=replaces)
        self._manager._own(self._ext_id, "provider", name, fn, replaces)
        return out

    def register_theme(self, name, record, replaces=None):
        """Register a theme colour record (Slice 9a).

        ``record`` is the same shape ``theme.load_theme_at`` returns: a
        ``{"Common": ..., "Window": ..., ...}`` dict (any subset of the
        sections/slots -- ``theme.slot()`` reports unset for the rest, so
        a theme may override two colours and inherit the rest).
        ``replaces`` names a built-in theme id; enabling it is the
        caller's decision (D18), never implicit.
        """
        out = self._manager.register_theme(name, record, replaces=replaces)
        self._manager._own(self._ext_id, "theme", name, record, replaces)
        return out

    def register_ui(self, kind, slot, contribution, replaces=None):
        """Register a UI contribution (menu / panel / popup slot).

        The slot names are ``ui_slots``'s, which are derived from the native
        UI surface rather than invented: the menu ids are the ``Menus[].Id``
        values a locale pack declares, and the panel names are the three
        ``Show*Pane`` toggles the Options page reads.

        Contributions land in ``self._manager.ui_slots``; a host reads them
        through ``UISlotRegistry.contributions`` / ``winner``. Same
        last-wins-with-declared-replaces policy as the provider and theme
        slots, so an outcome never depends on discovery order.
        """
        # The menu label is the EXTENSION's display name, not the
        # callable's __name__ -- the operator's tray read "tray_entry"
        # verbatim (2026-10-24).
        manifest = self._manager._manifests.get(self._ext_id) or {}
        label = str(manifest.get("name") or self._ext_id or "")
        out = self._manager.register_ui(kind, slot, contribution,
                                        replaces=replaces, label=label,
                                        owner=self._ext_id)
        self._manager._own(self._ext_id, "ui", kind, slot, label)
        return out

    # ---- the four capability tables -----------------------------------
    # Each registers into a live table the app reads, the same way
    # register_provider does. The signatures are the app's own; an
    # extension that implements one is called with the arguments the app
    # already passes its built-in equivalent.

    def register_dictionary(self, name, fn, replaces=None):
        """``fn(word, src, tgt)`` -- a dictionary provider."""
        out = self._manager.register_dictionary(name, fn,
                                                replaces=replaces)
        self._manager._own(self._ext_id, "table", "DICT_EXT", name, fn)
        return out

    def register_tts(self, name, fn, replaces=None):
        """``fn(text, lang, slow=False)`` -- a speech backend."""
        out = self._manager.register_tts(name, fn, replaces=replaces)
        self._manager._own(self._ext_id, "table", "TTS_EXT", name, fn)
        return out

    def register_ocr(self, name, fn, replaces=None):
        """``fn(image_bytes, lang, api_key) -> str`` -- a text recogniser."""
        out = self._manager.register_ocr(name, fn, replaces=replaces)
        self._manager._own(self._ext_id, "table", "OCR_EXT", name, fn)
        return out

    def register_spell(self, name, fn, replaces=None):
        """``fn(text, lang) -> list`` -- a spell suggester."""
        out = self._manager.register_spell(name, fn, replaces=replaces)
        self._manager._own(self._ext_id, "table", "SPELL_EXT", name, fn)
        return out

    def register_workflow(self, name, fn, replaces=None):
        """``fn(text, src, tgt) -> text`` -- runs after a translation."""
        out = self._manager.register_workflow(name, fn,
                                              replaces=replaces)
        self._manager._own(self._ext_id, "table", "WORKFLOW_EXT",
                           name, fn)
        return out

    def get_hotkeys(self):
        """Expose the hotkey table (name -> combo string) for extensions."""
        try:
            from qtranslate import config as _C
            out = {}
            cfg = _C.load()
            hk = cfg.get("HotKeys", {}) or {}
            for name in getattr(_C, "ALL_HOTKEY_NAMES",
                              getattr(_C, "HOTKEY_NAMES", [])):
                code = hk.get(name, 0) or 0
                out[name] = _C.hotkey_combo(code) or ""
            return out
        except Exception:
            return {}

    def get_hotkey_info(self):
        """Expose full hotkey info (name -> {combo, code}) for extensions."""
        try:
            from qtranslate import config as _C
            out = {}
            cfg = _C.load()
            hk = cfg.get("HotKeys", {}) or {}
            for name in getattr(_C, "ALL_HOTKEY_NAMES",
                              getattr(_C, "HOTKEY_NAMES", [])):
                code = hk.get(name, 0) or 0
                out[name] = {"code": int(code or 0),
                             "combo": _C.hotkey_combo(code) or "",
                             "display": _C.format_hotkey(code) or ""}
            return out
        except Exception:
            return {}

    def get_tray_icons(self):
        """Expose tray icon assets (available service/UI icons) for extensions."""
        try:
            import os
            base = os.path.dirname(os.path.abspath(__file__))
            assets_base = os.path.join(base, "assets")
            out = {}
            for kind in ["ui_icons", "service_icons"]:
                d = os.path.join(assets_base, kind)
                if not os.path.isdir(d):
                    continue
                out[kind] = []
                for fn in os.listdir(d):
                    if fn.endswith(".png"):
                        out[kind].append(fn[:-4])
            return out
        except Exception:
            return {"ui_icons": [], "service_icons": []}

    def get_services(self):
        """Expose available translation services."""
        try:
            from qtranslate import registry as _RG
            from qtranslate import config as _C
            services = []
            for name in _RG.TRANSLATORS:
                if name in ("_router",):
                    continue
                services.append({
                    "name": name,
                    "display": _C.SERVICE_DISPLAY.get(name, name),
                })
            return services
        except Exception:
            return []

    def get_languages(self):
        """Expose supported languages."""
        try:
            from qtranslate import languages as _L
            return {"langs": list(getattr(_L, "LANGS", [])),
                    "display": dict(getattr(_L, "LANG_DISPLAY", {}))}
        except Exception:
            return {"langs": [], "display": {}}

    # Keys that must never be handed to extension code: credentials and
    # secrets stay host-side (the Kotlin host keeps them in a SecretStore).
    # Suffix-based, case-insensitive (issue #36): an exact-name set let
    # DeeplApiKey/GoogleVisionApiKey/LibreTranslateApiKey straight
    # through, and the next provider key would leak the same way. Any
    # key ENDING in one of these is a credential by construction.
    _SECRET_SUFFIXES = ("apikey", "api_key", "password", "token",
                        "secret")
    # Kept for callers/tests that read the old exact set; the suffix
    # rule above is what _redact/get_config actually enforce.
    _SECRET_KEYS = {"OcrApiKey", "Password", "ApiKey", "Token", "Secret"}

    @classmethod
    def _is_secret_key(cls, key):
        return isinstance(key, str) and key.lower().endswith(
            cls._SECRET_SUFFIXES)

    @classmethod
    def _redact(cls, section, data):
        if not isinstance(data, dict):
            return data
        return {k: ("***" if cls._is_secret_key(k)
                    else cls._redact(section, v)
                    if isinstance(v, dict) else v)
                for k, v in data.items()}

    def get_config(self, section=None, key=None, default=None):
        """Read app config (read-only, secrets redacted)."""
        try:
            from qtranslate import config as _C
            cfg = _C.load()
            if section is None:
                return {s: self._redact(s, v)
                        for s, v in cfg.items()} if isinstance(cfg, dict) else {}
            sec = (cfg.get(section) or {}) if isinstance(cfg, dict) else {}
            if key is None:
                return self._redact(section, sec)
            if self._is_secret_key(key):
                return default
            return sec.get(key, default)
        except Exception:
            return default if key is not None else {}

    def get_app_info(self):
        """Expose basic app info."""
        return {
            "version": "6.10.0",
            "name": "QTranslate",
        }

    # ---- PluginContext parity (GAP_AUDIT_2 item 5) --------------------
    #
    # The .tmp PluginContext gives every plugin a scoped data directory,
    # a notify bridge, a host-configured HTTP client and lifecycle
    # hooks. The port maps them onto what exists here: ``data_dir`` is a
    # per-extension folder under the user data dir, ``notify`` bridges
    # to the app's notification surface (a host-registered hook first,
    # then the ``qtranslate.notify`` NotificationBus module),
    # ``http_get``/``http_post`` are
    # thin wrappers over ``session._net_open`` so proxy/timeout/retry
    # settings apply, and the ``on_*`` hooks fire on the load/unload/
    # settings paths the manager already owns.

    @property
    def data_dir(self):
        """This extension's private data directory (``str`` path).

        ``<app data>/extensions_data/<ext id>/`` -- the port of upstream's
        ``plugins_data/<pluginId>``. Created on first access and unique
        per extension id; the extension must keep its files inside it.
        """
        return self._manager.data_dir_for(self._ext_id)

    def notify(self, severity="info", title="", message=""):
        """Post a user notification through the host's surface.

        ``severity`` is ``"info"`` (default), ``"warning"`` or
        ``"error"``; anything else is coerced to ``"info"``. Returns
        True when a surface accepted the message. With no notification
        module and no registered hook this is an honest no-op (False) --
        extensions must not treat notification as guaranteed delivery.
        """
        return self._manager.notify(self._ext_id, severity, title,
                                    message)

    def http_get(self, url, headers=None, timeout=None):
        """GET ``url`` through the host's shared HTTP path.

        Goes through ``session._net_open``, so the user's proxy,
        timeout and retry policy apply exactly as they do for built-in
        providers. Returns the decoded body (UTF-8, errors replaced).
        HTTP errors raise ``urllib.error.HTTPError`` after retries --
        the extension catches what it cares about.
        """
        return self._manager.http_request("GET", url, headers=headers,
                                          timeout=timeout)[1]

    def http_post(self, url, data=None, headers=None, json=None,
                  timeout=None):
        """POST ``url`` through the host's shared HTTP path.

        ``data`` is bytes or a string (encoded UTF-8); ``json`` is an
        object serialised with ``Content-Type: application/json``
        (``json`` wins over ``data`` when both are given). Same return
        and error contract as :meth:`http_get`.
        """
        return self._manager.http_request(
            "POST", url, data=data, headers=headers, json_body=json,
            timeout=timeout)[1]

    # ---- lifecycle hooks (upstream Plugin.initialize/onEnable/
    # onDisable/onSettingsChanged mapped onto the load paths) -----------
    #
    # ``register(api)`` itself is the port's ``initialize``: it runs once
    # per load. The hooks below subscribe callables fired by the
    # manager: ``on_load`` after every successful load (including a
    # live re-enable, matching upstream's per-enable onEnable),
    # ``on_unload`` when the extension is disabled, and
    # ``on_settings_changed`` after a successful ``set_setting``.
    # ``on_load``/``on_unload`` receive ``api``; ``on_settings_changed``
    # receives ``(key, value)``. A raising
    # ``on_load`` fails the load (fail-open, §7); ``on_unload`` and
    # ``on_settings_changed`` exceptions are skipped, never fatal.

    def on_load(self, fn):
        """``fn(api)`` after each successful load/enable of this ext."""
        return self._manager.add_hook(self._ext_id, "load", fn)

    def on_unload(self, fn):
        """``fn(api)`` when this extension is disabled."""
        return self._manager.add_hook(self._ext_id, "unload", fn)

    def on_settings_changed(self, fn):
        """``fn(key, value)`` after a successful ``set_setting``."""
        return self._manager.add_hook(self._ext_id, "settings", fn)

    # ---- credentials (upstream PluginContext.secrets / SecretStore) ---
    #
    # Upstream keeps a plugin's credentials in a SecretStore backed by a
    # per-plugin key-value file, separate from SettingsStore so secrets
    # can move to the OS keychain later and are never exported, logged
    # or shown in settings UI. The port's equivalent is a JSON file
    # inside THIS extension's own ``data_dir`` -- ``secrets.json`` --
    # never Options.json. Same threat model as upstream: not encrypted,
    # protected by the data directory's file permissions (0600).

    def secrets_get(self, key, default=None):
        """This extension's stored secret for ``key``, or ``default``.

        Returns ``None`` (or ``default``) when unset; secrets written by
        another extension are unreachable -- each id has its own file.
        """
        return self._manager.secrets_get(self._ext_id, key, default)

    def secrets_set(self, key, value):
        """Persist ``value`` as this extension's secret for ``key``.

        ``key`` must be a non-empty string and ``value`` a string --
        upstream's SecretStore is string-only, and silently stringifying
        a dict would hide the extension's own bug. The file is written
        atomically with owner-only permissions (0600 where the platform
        honours them).
        """
        return self._manager.secrets_set(self._ext_id, key, value)

    def secrets_delete(self, key):
        """Remove this extension's secret for ``key``; no-op when absent."""
        return self._manager.secrets_delete(self._ext_id, key)

    def secrets_contains(self, key):
        """Whether a secret is set, without requiring the caller to use it.

        Mirrors upstream's ``SecretStore.contains``: lets an extension
        report "no key configured" without pulling the value into scope.
        """
        return self._manager.secrets_contains(self._ext_id, key)

    # ---- localization (upstream DisplayText resolution) ----------------

    def tr(self, key, fallback="", *args):
        """Translate ``key`` through this extension's own bundle.

        Looks ``key`` up in ``localization/<lang>.toml`` files inside the
        extension's folder for the active UI language (written tag, then
        base language, then ``en`` -- upstream's chain, see
        ``qtranslate.ext_i18n``). Returns the translation when found,
        else ``fallback`` (or ``key`` itself when both are empty), with
        ``*args`` applied printf-style (``%s``) to whichever string wins.

        Divergence from upstream, documented in ``ext_i18n``: there is no
        host-strings-first step (host packs are id-addressed, not
        key-addressed) and no ``DisplayText`` object -- ``tr`` is the
        whole contract.
        """
        return self._manager.ext_translate(self._ext_id, key, fallback,
                                           args)


class ExtensionManager:
    """Manager over ``registry``: built-ins plus loaded extensions."""

    def __init__(self, registry=None, data_dir=None):
        from qtranslate import registry as _RG
        self._rg = registry if registry is not None else _RG
        # Explicit override for the extensions_data base (tests, unusual
        # installs). None -> derived from the loaded extensions dir, then
        # the platform app-data dir (see ``_data_dir_base``).
        self._data_dir = data_dir
        self._providers = {}
        self._replaces = {}
        self._claims = {}
        self._themes = {}
        self._theme_replaces = {}
        self._manifests = {}    # ext id -> the manifest that loaded it
        self._last_report = []  # the last load_dir outcome list (the UI reads it)
        self._listeners = {}    # event -> [(ext_id, fn)]
        # PluginContext-parity state: lifecycle hooks per ext id
        # ({"load","unload","settings"} -> [fn]), the api each loaded ext
        # was handed (unload hooks receive it), and an optional host
        # notify hook (``set_notify_hook``) consulted before the lazy
        # ``qtranslate.notify`` import.
        self._hooks = {}        # ext_id -> {"load": [], "unload": [],
                                #           "settings": []}
        self._ext_apis = {}     # ext_id -> the ExtensionAPI it got
        self._notify_hook = None
        self._ui = None      # ui_slots.UISlotRegistry, created on first use
        # Live enable/disable bookkeeping: what each extension id owns
        # on every writable surface, the folder it loaded from, and the
        # TRANSLATORS contents at construction (the built-in baseline a
        # disable rebuilds back to).
        self._owned = {}         # ext_id -> {"providers","replaces_bases",
                                #   "themes","theme_bases","tables","ui"}
        self._ext_folders = {}   # ext_id -> folder path
        self._table_baseline = dict(self._rg.TRANSLATORS)
        for name in self._rg.TRANSLATORS:
            self._providers[name] = self._rg.TRANSLATORS[name]
        # The ai-services plugin's AIDictionaryService port
        # (services/ai_translate.dict_lookup) joins DICT_EXT as a
        # built-in contribution: id-less like extension entries, so it
        # stays eligible in dictionary_search, and it raises before any
        # network I/O while the AI endpoint is unconfigured. Not tracked
        # in _owned -- it is core, not an extension, so disable() never
        # removes it.
        try:
            from qtranslate.services import ai_translate as _AI
            self._rg.DICT_EXT.setdefault(
                "ai-dictionary",
                lambda w, sl, tl: _AI.dict_lookup(
                    w, sl or "en", tl or ""))
        except Exception:
            pass
        # plugins/google-services GoogleDictionaryService port
        # (services/google_dict.lookup): the gtx dictionary data types
        # (bd/ex/md) -- pos-tagged glosses, examples, synonyms.
        try:
            from qtranslate.services import google_dict as _GD
            self._rg.DICT_EXT.setdefault(
                "google-dict",
                lambda w, sl, tl: _GD.lookup(w, sl or "en", tl or ""))
        except Exception:
            pass
        # plugins/reverso-services ReversoDictionaryService port
        # (services/reverso.lookup): cps.reverso.net/api2/TranslateWord
        # -- direction API, pos map, isGood context filtering. The
        # built-in "reverso" dictionary stays the native Service.js
        # scrape; this is the plugin's bilingual entry.
        try:
            from qtranslate.services import reverso as _REV
            self._rg.DICT_EXT.setdefault(
                "reverso-dict",
                lambda w, sl, tl: _REV.lookup(w, sl or "en", tl or ""))
        except Exception:
            pass
        # plugins/wikimedia-reference WikipediaService port
        # (services/wikimedia.wikipedia_lookup): the REST search/page
        # endpoint -- description + stripped excerpt as definitions.
        # Distinct from the built-in "wikipedia" (native Service.js
        # HTML scrape); Wiktionary/Commons already have their ports.
        try:
            from qtranslate.services import wikimedia as _WM
            self._rg.DICT_EXT.setdefault(
                "wikipedia-rest",
                lambda w, sl, tl: _WM.wikipedia_lookup(w, sl or "en"))
        except Exception:
            pass

    # -- registration ---------------------------------------------------
    def register(self, name, fn, replaces=None):
        """Register a provider callable.

        ``replaces`` declares an explicit override of a built-in id;
        enabling it is the caller's decision (D18), never implicit.
        A broken callable (non-callable) raises and the caller keeps
        the built-in — fail-open at the call site.
        """
        if not callable(fn):
            raise TypeError("provider %r is not callable" % (name,))
        if replaces and replaces in self._replaces:
            raise OverrideConflict(
                "%r and %r both replace %r: the user must pick the winner"
                % (self._replaces[replaces], name, replaces))
        self._providers[name] = fn
        if replaces:
            self._replaces[replaces] = name
        return name

    def register_theme(self, name, record, replaces=None):
        """Register a theme record under ``name`` (Slice 9a).

        Mirrors ``register``: a non-dict record raises and the caller keeps
        whatever themes were loaded before it (fail-open at the call site).
        Two extensions claiming the same built-in theme id raises
        ``OverrideConflict`` -- the user must pick the winner (D18).
        """
        if not isinstance(record, dict):
            raise TypeError("theme %r must be a dict of sections" % (name,))
        if replaces and replaces in self._theme_replaces:
            raise OverrideConflict(
                "%r and %r both replace theme %r: the user must pick the "
                "winner" % (self._theme_replaces[replaces], name, replaces))
        self._themes[name] = record
        if replaces:
            self._theme_replaces[replaces] = name
        return name

    def _register_in(self, table_name, name, fn):
        """Put ``fn`` in a live dispatch table and report the winner.

        The table is the module-level dict on ``registry`` (DICT_EXT,
        SPELL_EXT, OCR_EXT, TTS_EXT, WORKFLOW_EXT), so the app reads the
        same object the extension wrote -- no copy, no re-import. The
        name is given in full rather than derived from the capability:
        the two do not map by a rule (``dictionary`` -> ``DICT_EXT``),
        and a derived name silently wrote to a NEW attribute the first
        time this was written.
        """
        if not callable(fn):
            raise TypeError("%s registration needs a callable" % table_name)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("registration needs a name")
        table = getattr(self._rg, table_name)
        table[name] = fn
        return name

    def register_dictionary(self, name, fn, replaces=None):
        """A dictionary provider, into ``registry.DICT_EXT``.

        ``replaces`` is accepted for signature parity with
        ``register``/``register_theme`` but is INERT here: the dispatch
        tables have no built-in ids to override (unlike TRANSLATORS or
        the theme records), so there is nothing for it to name."""
        return self._register_in("DICT_EXT", name, fn)

    def register_tts(self, name, fn, replaces=None):
        """A speech backend, into ``registry.TTS_EXT``.

        ``replaces`` is inert here -- the table has no built-in ids to
        override (see ``register_dictionary``)."""
        return self._register_in("TTS_EXT", name, fn)

    def register_ocr(self, name, fn, replaces=None):
        """A text recogniser, into ``registry.OCR_EXT``.

        ``replaces`` is inert here -- the table has no built-in ids to
        override (see ``register_dictionary``)."""
        return self._register_in("OCR_EXT", name, fn)

    def register_spell(self, name, fn, replaces=None):
        """A spell suggester, into ``registry.SPELL_EXT``.

        ``replaces`` is inert here -- the table has no built-in ids to
        override (see ``register_dictionary``)."""
        return self._register_in("SPELL_EXT", name, fn)

    def register_workflow(self, name, fn, replaces=None):
        """A post-translation step, into ``registry.WORKFLOW_EXT``.

        ``replaces`` is inert here -- the table has no built-in ids to
        override (see ``register_dictionary``)."""
        return self._register_in("WORKFLOW_EXT", name, fn)

    def register_ui(self, kind, slot, contribution, replaces=None,
                    label=None, owner=""):
        """Register a UI contribution into the ``ui_slots`` registry.

        Lazily creates the registry so a headless caller that never touches
        UI slots pays nothing for it. Fail-open: a bad ``kind``/``slot``
        raises from ``ui_slots.UISlotRegistry.add`` and the caller keeps the
        built-in surface, which is the same contract the provider and theme
        registrations use. ``label`` is the menu text (the API layer
        supplies the extension's display name).
        """
        if self._ui is None:
            from qtranslate.ui_slots import UISlotRegistry
            self._ui = UISlotRegistry()
        return self._ui.add(kind, slot, contribution, replaces=replaces,
                            label=label, owner=owner)

    @property
    def ui_slots(self):
        """The UI slot registry, or None until something registers a slot."""
        return self._ui

    def providers(self):
        """All registered providers, including retired-host ones."""
        return dict(self._providers)

    def themes(self):
        """All registered extension themes, by extension-given name."""
        return dict(self._themes)

    def theme_conflicts(self):
        """Declared theme overrides, for the user to review (D18)."""
        return dict(self._theme_replaces)

    # -- per-extension settings (the Options → Extensions surface) -------
    def get_setting(self, ext_id, key, default=None, path=None):
        """One extension's persisted setting, or ``default``.

        Stored under ``Options.json → Extensions.Settings.<ext id>``. A
        missing file, a missing section or a wrong type all fail open to
        ``default`` -- a corrupt config must not take an extension down.
        """
        if not ext_id:
            return default
        try:
            from qtranslate import config as _C
            cfg = _C.load(path)
        except Exception:                       # noqa: BLE001
            return default
        section = cfg.get(EXTENSIONS_SECTION, {})
        settings = (section or {}).get("Settings", {})
        mine = (settings or {}).get(ext_id, {})
        return (mine or {}).get(key, default)

    def set_setting(self, ext_id, key, value, path=None):
        """Persist one extension's setting (same section as get_setting).

        When the extension's manifest declares a ``settings_schema`` and
        ``key`` is not in it, raises ``ValueError`` -- the schema is a
        promise the extension made its users; silently storing an
        undeclared key would break it. Returns the value.
        """
        if not ext_id:
            raise ValueError("set_setting needs an extension id")
        manifest = self._manifests.get(ext_id) or {}
        schema = manifest.get("settings_schema")
        if isinstance(schema, dict) and key not in schema:
            raise ValueError("setting %r is not in %s's settings_schema"
                             % (key, ext_id))
        from qtranslate import config as _C
        cfg = _C.load(path)
        section = cfg.setdefault(EXTENSIONS_SECTION, {})
        settings = section.setdefault("Settings", {})
        mine = settings.setdefault(ext_id, {})
        mine[key] = value
        _C.save(cfg, path)
        # Upstream's onSettingsChanged: the extension hears about its
        # own writes (fail-open -- a hook raise never loses the save).
        self._fire_settings_hooks(ext_id, key, value)
        return value

    # -- events (api.on) --------------------------------------------------
    def add_listener(self, ext_id, event, fn):
        """Subscribe an extension's callable to a host event.

        The listener is tagged with its extension id, so the Extensions
        page can show who listens and a disabled extension's listeners
        are trivially attributable. An unknown event or a non-callable
        raises -- at REGISTER time, where the fail-open rule turns it
        into a disabled extension, not a silent no-op at 2 a.m.
        """
        if event not in KNOWN_EVENTS:
            raise ValueError("unknown event %r (known: %s)"
                             % (event, sorted(KNOWN_EVENTS)))
        if not callable(fn):
            raise TypeError("event listener %r is not callable" % (event,))
        self._listeners.setdefault(event, []).append((ext_id, fn))
        return event

    def listeners(self, event):
        """The callables subscribed to ``event`` (fail-open copy)."""
        return [fn for _ext, fn in self._listeners.get(event, [])]

    def emit(self, event, payload):
        """Run every listener for ``event``; a raising listener is
        skipped (§7). The host calls this at the documented points."""
        for fn in self.listeners(event):
            try:
                fn(payload)
            except BaseException:           # noqa: BLE001
                continue

    # -- PluginContext parity: data dir, notify, http, lifecycle ---------

    def _data_dir_base(self):
        """Where ``extensions_data`` lives, or None when unresolvable.

        Order: the explicit ``data_dir`` ctor arg (tests), then a
        sibling of the loaded extensions dir -- ``<app data>/
        extensions`` -> ``<app data>/extensions_data``, which is where
        ``platforms.*.extensions_dir()`` points in production -- then
        the platform app-data dir directly for an api used outside
        ``load_dir``.
        """
        if self._data_dir:
            return self._data_dir
        ext_dir = getattr(self, "_extensions_dir", None)
        if ext_dir:
            return os.path.join(
                os.path.dirname(os.path.abspath(ext_dir)),
                "extensions_data")
        try:
            from qtranslate import platforms as _P
            return os.path.join(_P.current().app_data(),
                                "extensions_data")
        except Exception:                   # noqa: BLE001
            return None

    def data_dir_for(self, ext_id):
        """Create + return ``<base>/extensions_data/<ext id>/``.

        The id is sanitised to ``[0-9A-Za-z_-]`` (same rule as the
        importer's module names) so a manifest id can never traverse
        out of the data root. Raises ``RuntimeError`` when no base can
        be resolved -- an honest failure the extension sees, not a
        silent write to a shared location.
        """
        base = self._data_dir_base()
        if base is None:
            raise RuntimeError(
                "no extensions data directory available on this host")
        safe = re.sub(r"[^0-9A-Za-z_-]", "_", str(ext_id or "ext"))
        path = os.path.join(base, safe)
        os.makedirs(path, exist_ok=True)
        return path

    # -- notify bridge ---------------------------------------------------
    #
    # Two delivery paths, in order: a host-registered hook
    # (``set_notify_hook`` -- the wiring a front end installs without
    # this module importing UI code), then the optional
    # ``qtranslate.notify`` module (the NotificationBus port). The lazy
    # import tolerates the module not existing and probes a few call
    # shapes; the canonical one is
    # ``notify.notify(severity=..., title=..., body=..., source=<ext>)``
    # -- exactly ``qtranslate/notify.py``'s signature.

    _NOTIFY_SEVERITIES = ("info", "warning", "error")

    def set_notify_hook(self, fn):
        """Register ``fn(ext_id, severity, title, message) -> bool|None``.

        The host's own notification surface installs itself here; it is
        consulted before the ``qtranslate.notify`` fallback. ``None``
        clears it.
        """
        self._notify_hook = fn

    def notify(self, ext_id, severity, title, message):
        """Deliver one extension notification; True when accepted."""
        sev = str(severity or "info").lower()
        if sev not in self._NOTIFY_SEVERITIES:
            sev = "info"
        title = str(title or "")
        message = str(message or "")
        hook = self._notify_hook
        if hook is not None:
            try:
                hook(ext_id, sev, title, message)
                return True
            except Exception:               # noqa: BLE001
                return False
        try:
            from qtranslate import notify as _N
        except Exception:                   # noqa: BLE001
            return False
        for name in ("notify", "post", "show", "emit",
                     "notify_message"):
            fn = getattr(_N, name, None)
            if not callable(fn):
                continue
            for call in (
                    lambda f=fn: f(severity=sev, title=title,
                                   body=message, source=ext_id),
                    lambda f=fn: f(severity=sev, title=title,
                                   message=message, plugin=ext_id),
                    lambda f=fn: f(sev, title, message),
                    lambda f=fn: f(title, message, sev)):
                try:
                    call()
                    return True
                except TypeError:
                    continue
                except Exception:           # noqa: BLE001
                    return False
        return False

    # -- scoped HTTP ------------------------------------------------------

    def http_request(self, method, url, data=None, headers=None,
                     json_body=None, timeout=None):
        """One HTTP request through ``session._net_open``.

        Returns ``(status, text)`` -- status from the response, text
        decoded UTF-8 with errors replaced. ``timeout`` overrides the
        configured per-request timeout for this call only. The shared
        opener means proxy, timeout and retry policy are the user's,
        not the extension's -- the same contract upstream's
        ``PluginContext.http`` states.
        """
        import urllib.request
        from qtranslate import session as _S
        if json_body is not None:
            import json as _json
            data = _json.dumps(json_body).encode("utf-8")
            headers = dict(headers or {})
            headers.setdefault("Content-Type", "application/json")
        elif isinstance(data, str):
            data = data.encode("utf-8")
        req = urllib.request.Request(
            url, data=data, headers=dict(headers or {}),
            method=str(method).upper())
        with _S._net_open(req, data=data, timeout=timeout) as r:
            status = getattr(r, "status", None) or \
                getattr(r, "code", None) or 200
            raw = r.read()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("utf-8", errors="replace")
        return int(status), text

    # -- lifecycle hooks ---------------------------------------------------

    def add_hook(self, ext_id, kind, fn):
        """Subscribe ``fn`` to one of this extension's lifecycle hooks.

        ``kind`` is ``"load"`` / ``"unload"`` / ``"settings"``. Like
        ``add_listener``, a bad kind or non-callable raises at REGISTER
        time so fail-open disables the extension instead of silently
        never firing.
        """
        if kind not in ("load", "unload", "settings"):
            raise ValueError("unknown lifecycle hook %r" % (kind,))
        if not callable(fn):
            raise TypeError("lifecycle hook %r is not callable" % (kind,))
        slot = self._hooks.setdefault(
            ext_id, {"load": [], "unload": [], "settings": []})
        slot[kind].append(fn)
        return kind

    def _fire_load_hooks(self, ext_id, api):
        """Run an extension's ``on_load`` hooks; first raise propagates.

        Called inside the loader's timed thread, so a hook that hangs
        or raises fails the load exactly like a bad ``register`` --
        the §7 fail-open contract covers the whole enable path.
        """
        for fn in list((self._hooks.get(ext_id) or {})
                       .get("load", [])):
            fn(api)

    def _fire_unload_hooks(self, ext_id):
        """Run ``on_unload`` hooks on disable; failures are skipped."""
        slot = self._hooks.pop(ext_id, None)
        api = self._ext_apis.pop(ext_id, None)
        for fn in (slot or {}).get("unload", []):
            try:
                fn(api)
            except BaseException:           # noqa: BLE001
                continue

    def _fire_settings_hooks(self, ext_id, key, value):
        """Run ``on_settings_changed`` hooks; failures are skipped."""
        for fn in list((self._hooks.get(ext_id) or {})
                       .get("settings", [])):
            try:
                fn(key, value)
            except BaseException:           # noqa: BLE001
                continue

    # -- credentials (upstream SecretStore port) ------------------------
    #
    # Upstream's ``ScopedSecretStore`` keeps each plugin's credentials in
    # a ``<pluginId>.secrets`` key-value file, deliberately separate from
    # settings so they can move to the OS keychain later and never ride
    # along in exports, logs or the settings UI. The port's equivalent
    # is ``secrets.json`` inside the extension's own ``data_dir`` --
    # outside Options.json entirely, so ``get_config`` and every config
    # dump are structurally incapable of leaking it. Writes are
    # tmp+rename (same discipline as ``config.save``) and chmod 0600,
    # best-effort: on filesystems without POSIX modes the file is still
    # written, just without the extra protection.

    _SECRETS_FILENAME = "secrets.json"

    def _secrets_file(self, ext_id):
        """``<data_dir>/<ext id>/secrets.json`` -- per-extension file."""
        return os.path.join(self.data_dir_for(ext_id),
                            self._SECRETS_FILENAME)

    @staticmethod
    def _chmod_private(path):
        """Best-effort owner-only permissions (0600)."""
        try:
            os.chmod(path, 0o600)
        except (OSError, AttributeError):
            pass

    def _load_secrets(self, ext_id):
        """This extension's secret map; {} on any read problem.

        A corrupt or hand-edited file yields {} rather than raising --
        same fail-open rule as ``get_setting``: a broken store must not
        take the extension down. A successfully read file is also
        tightened to 0600 in case it was created by an older build or
        copied in with loose permissions.
        """
        path = self._secrets_file(ext_id)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:                   # noqa: BLE001
            return {}
        if not isinstance(data, dict):
            return {}
        self._chmod_private(path)
        return {str(k): v for k, v in data.items()
                if isinstance(v, str)}

    def _save_secrets(self, ext_id, data):
        """Atomically write the secret map, owner-only where supported."""
        path = self._secrets_file(ext_id)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self._chmod_private(tmp)
        os.replace(tmp, path)
        self._chmod_private(path)

    @staticmethod
    def _check_secret_key(key):
        if not isinstance(key, str) or not key:
            raise ValueError("secret key must be a non-empty string")

    def secrets_get(self, ext_id, key, default=None):
        """One extension's stored secret, or ``default``."""
        if not ext_id:
            return default
        self._check_secret_key(key)
        return self._load_secrets(ext_id).get(key, default)

    def secrets_set(self, ext_id, key, value):
        """Persist one extension's secret; returns ``value``.

        String-only, like upstream's ``SecretStore.put``: a non-string
        value raises ``TypeError`` at the call site (inside the
        extension's own code) instead of being silently coerced.
        """
        if not ext_id:
            raise ValueError("secrets_set needs an extension id")
        self._check_secret_key(key)
        if not isinstance(value, str):
            raise TypeError("secret value must be a string")
        data = self._load_secrets(ext_id)
        data[key] = value
        self._save_secrets(ext_id, data)
        return value

    def secrets_delete(self, ext_id, key):
        """Remove one extension's secret; no-op when absent."""
        if not ext_id:
            return
        self._check_secret_key(key)
        data = self._load_secrets(ext_id)
        if key in data:
            del data[key]
            self._save_secrets(ext_id, data)

    def secrets_contains(self, ext_id, key):
        """Whether a secret is present, without requiring its value."""
        if not ext_id:
            return False
        self._check_secret_key(key)
        return key in self._load_secrets(ext_id)

    # -- localization (upstream DisplayText resolution port) ------------

    def ext_translate(self, ext_id, key, fallback, args):
        """Resolve ``key`` against the extension's own bundles.

        The extension's install folder (``_ext_folders``) holds
        ``localization/<tag>.toml``; ``qtranslate.ext_i18n`` walks the
        active-language chain. Returns the formatted translation, else
        the formatted ``fallback``, else ``key`` when both are empty --
        the readable-string guarantee upstream's ``DisplayText.fallback``
        states. ``args`` apply printf-style; a format mismatch falls
        back to the unformatted string rather than raising into the
        caller's UI path.
        """
        folder = self._ext_folders.get(ext_id)
        try:
            from qtranslate import ext_i18n as _I18N
            text = _I18N.translate(folder, key) if folder else None
        except Exception:                   # noqa: BLE001
            text = None
        if text is None:
            text = str(fallback or "") or str(key or "")
        if args:
            try:
                text = text % tuple(args)
            except (TypeError, ValueError):
                pass
        return text

    # -- live enable/disable ---------------------------------------------
    #
    # The Options → Extensions checkbox used to persist Extensions.Disabled
    # and wait for a restart. ``disable``/``enable`` now apply the same
    # switch to the running process: every registration an extension made
    # is attributed to its id (``_own``), so disabling removes exactly
    # those entries from every writable surface and ``_rebuild`` puts
    # TRANSLATORS back to the built-in baseline plus whatever remains.

    def _own(self, ext_id, kind, *args):
        """Attribute one registration to ``ext_id`` for live removal."""
        if not ext_id:
            return
        slot = self._owned.setdefault(ext_id, {
            "providers": {}, "replaces_bases": set(), "themes": {},
            "theme_bases": set(), "tables": {}, "ui": []})
        if kind == "provider":
            name, fn, replaces = args
            slot["providers"][name] = (fn, replaces)
            if replaces:
                slot["replaces_bases"].add(replaces)
        elif kind == "theme":
            name, record, replaces = args
            slot["themes"][name] = (record, replaces)
            if replaces:
                slot["theme_bases"].add(replaces)
        elif kind == "table":
            table_name, name, fn = args
            slot["tables"].setdefault(table_name, {})[name] = fn
        elif kind == "ui":
            slot["ui"].append(args)          # (kind, slot, label)

    def _apply_providers(self, reg, before):
        """The commit() write, shared with _rebuild: providers into the
        live table, declared overrides under their built-in id, alias
        propagation (rule b), router cache dropped."""
        table = reg.TRANSLATORS
        self._drop_unresolved_alias_conflicts()
        for name, fn in self._providers.items():
            table[name] = fn
        for base, winner in self._replaces.items():
            fn = self._providers.get(winner)
            if fn is None:
                continue
            table[base] = fn
            replaced = before.get(base)
            if replaced is not None:
                for key, val in before.items():
                    if val is replaced:
                        table[key] = fn
                        self._providers[key] = fn
        reset = getattr(reg, "reset_router", None)
        if reset is not None:
            reset()
        return reg

    def _rebuild(self, registry=None):
        """Restore TRANSLATORS to the built-in baseline, then re-apply
        every provider/override still owned by ENABLED extensions.

        ``commit`` only ever adds; a live disable needs subtraction, so
        the table is rebuilt from ``_table_baseline`` (the TRANSLATORS
        contents when this manager was constructed) instead of diffed.
        """
        reg = registry if registry is not None else self._rg
        table = reg.TRANSLATORS
        baseline = self._table_baseline
        for key in list(table.keys()):
            if key not in baseline:
                del table[key]
        for key, val in baseline.items():
            table[key] = val
        return self._apply_providers(reg, dict(baseline))

    def disable(self, ext_id):
        """Remove everything ``ext_id`` registered, live.

        Providers, themes, the five registry dispatch tables, event
        listeners, UI slot contributions and override claims all lose
        exactly this extension's entries; TRANSLATORS is rebuilt so a
        provider the extension owned disappears from the service strip
        and the fallback chain without a restart. Returns True when the
        id was known (loaded or previously disabled this session).
        """
        own = self._owned.pop(ext_id, None)
        if own is None and ext_id not in self._manifests \
                and ext_id not in self._ext_folders:
            return False
        own = own or {"providers": {}, "replaces_bases": set(),
                      "themes": {}, "theme_bases": set(), "tables": {},
                      "ui": []}
        # Upstream's onDisable: the extension's unload hooks run before
        # its registrations are removed, fail-open like every hook
        # except on_load.
        self._fire_unload_hooks(ext_id)
        owned_names = set(own["providers"])
        removed_fns = {fn for fn, _r in own["providers"].values()}
        for name, (fn, _replaces) in own["providers"].items():
            if self._providers.get(name) is fn:
                self._providers.pop(name, None)
        # commit()'s alias propagation also writes the winner's callable
        # under the BUILT-IN names it replaced (``_providers['google'] =
        # ext_fn``), so popping the ext's own names is not enough: any
        # providers entry still pointing at a removed callable is put
        # back to its built-in baseline callable.
        for key, val in self._table_baseline.items():
            if self._providers.get(key) in removed_fns:
                self._providers[key] = val
        for base in own["replaces_bases"]:
            if self._replaces.get(base) in owned_names:
                self._replaces.pop(base, None)
        owned_theme_names = set(own["themes"])
        for name, (record, _replaces) in own["themes"].items():
            if self._themes.get(name) is record:
                self._themes.pop(name, None)
        for base in own["theme_bases"]:
            if self._theme_replaces.get(base) in owned_theme_names:
                self._theme_replaces.pop(base, None)
        for table_name, entries in own["tables"].items():
            table = getattr(self._rg, table_name, None)
            if table is None:
                continue
            for name, fn in entries.items():
                if table.get(name) is fn:
                    table.pop(name, None)
        for event in list(self._listeners):
            kept = [(e, f) for e, f in self._listeners[event]
                    if e != ext_id]
            if kept:
                self._listeners[event] = kept
            else:
                del self._listeners[event]
        if self._ui is not None:
            self._ui.remove_owner(ext_id)
        for base in list(self._claims):
            kept = [e for e in self._claims[base] if e != ext_id]
            if kept:
                self._claims[base] = kept
            else:
                del self._claims[base]
        self._rebuild()
        return True

    def enable(self, ext_id, importer=None, saved=None, disabled=None):
        """Re-run the folder's ``register(api)`` and rebuild the table.

        The inverse of ``disable``: the extension's folder is imported
        again through the same fail-open ``_load_one`` path the startup
        loader uses, so a bad extension disables itself with a reason
        instead of half-registering. Returns the load outcome dict, or
        None when the id is unknown to this manager.
        """
        folder = self._ext_folders.get(ext_id)
        if folder is None:
            return None
        importer = importer or import_entrypoint
        outcome = self._load_one(folder, None, importer,
                                 saved=read_saved_overrides() if saved is None
                                 else saved,
                                 disabled=disabled)
        # Keep the UI's report honest: swap this id's row for the new
        # outcome so the page shows loaded/disabled without a restart.
        self._last_report = [
            outcome if r.get("id") == ext_id else r
            for r in self._last_report] or [outcome]
        if outcome.get("status") == "loaded":
            self._rebuild()
        return outcome

    def install_folder(self, src, importer=None):
        """Copy an extension folder into the user extensions dir and
        load it live -- the port of upstream's PluginsPanel "Install
        plugin" action (a JAR there, a folder here).

        The manifest is validated BEFORE anything is copied; the copy
        lands under ``self._extensions_dir`` (unique-ified on a name
        clash), then goes through the same fail-open ``_load_one`` path
        startup uses. Returns the load outcome dict, or raises
        ``ManifestError``/``ValueError`` for an unusable source.
        """
        import shutil
        manifest = read_manifest(src)          # raises ManifestError
        ext_id = manifest["id"]
        if ext_id in self._ext_folders:
            raise ValueError(
                "Extension '%s' is already installed." % ext_id)
        base = self._extensions_dir
        if not base:
            raise ValueError("No extensions directory configured.")
        os.makedirs(base, exist_ok=True)
        name = os.path.basename(os.path.normpath(src)) or ext_id
        dest = os.path.join(base, name)
        n = 1
        while os.path.exists(dest):
            dest = os.path.join(base, "%s-%d" % (name, n))
            n += 1
        shutil.copytree(src, dest)
        importer = importer or import_entrypoint
        outcome = self._load_one(
            dest, None, importer,
            saved=read_saved_overrides(),
            disabled=read_disabled_extensions())
        self._last_report = list(self._last_report) + [outcome]
        if outcome.get("status") == "loaded":
            self._rebuild()
        return outcome

    # -- enablement -----------------------------------------------------
    def enabled(self):
        """Providers reachable through the configured order minus disabled.

        Mirrors ``registry.router_order`` semantics (ServicesOrder ids →
        names, TRANSLATORS-appended, deduped by callable identity per
        rule (b)) so the manager and the engine agree on what runs.
        """
        order = self._rg.router_order()
        return [n for n in order if n in self._providers]

    def strip(self):
        """Exact native strip order: ServicesOrder-minus-disabled, no extras.

        Delegates to ``App.ordered_services`` semantics via
        ``registry`` + config (stable when called headless: falls back to
        the default order on any read failure).
        """
        try:
            from qtranslate import config as _C
            ids = _C.services_order()
            try:
                dis = set(_C.load().get("DisabledServices", []))
            except Exception:
                dis = set()
            names = [_C.SERVICE_NAMES.get(i) for i in ids if i not in dis]
            return [n for n in names if n in self._providers]
        except Exception:
            return list(self.enabled())

    # -- overrides --------------------------------------------------------
    def active(self, name):
        """The callable that actually serves ``name`` (override or built-in).

        Rule (b): ``bing`` resolves to the ``microsoft`` callable — one
        object, never a second chain entry.
        """
        if name == "bing":
            name = "microsoft"
        winner = self._replaces.get(name, name)
        return self._providers.get(winner)

    def conflicts(self):
        """Declared overrides, for the user to review (D18)."""
        return dict(self._replaces)

    def active_theme(self, name=None):
        """Resolve a theme name to a record with native semantics (Slice 9a).

        Resolution order:
          1. an extension theme named ``name`` wins outright;
          2. a declared override of built-in ``name`` wins;
          3. otherwise the built-in ``theme.active_theme(name)`` (which
             itself falls back to ``default_theme()``, never ``None`` --
             ``FUN_0044b44f``).

        Unset slots are never materialised here: callers read colours
        through ``theme.slot()`` / ``state_colors()``, which already
        report ``UNSET`` for missing slots, so a partial extension
        record inherits the rest slot-by-slot exactly like a partial
        native theme file does.
        """
        if name in self._themes:
            return self._themes[name]
        winner = self._theme_replaces.get(name)
        if winner is not None and winner in self._themes:
            return self._themes[winner]
        from qtranslate import theme as _TH
        try:
            return _TH.active_theme(name or "")
        except Exception:
            return _TH.default_theme()

    def override_conflicts(self):
        """Providers claimed by more than one loaded extension (D18).

        Returns ``{base_id: [ext_id, ...]}`` for every provider with multiple
        claimants — the set the override UI presents for the user to pick a
        winner. Alias-equivalent claims (``microsoft``/``bing``) are merged by
        callable identity (rule (b)), so the user sees one row per provider.
        """
        table = self._rg.TRANSLATORS
        groups = {}
        for base, exts in self._claims.items():
            fn = table.get(base)
            key = id(fn) if fn is not None else base
            group = groups.setdefault(key, {"base": base, "exts": []})
            for ext in exts:
                if ext not in group["exts"]:
                    group["exts"].append(ext)
        return {g["base"]: g["exts"] for g in groups.values()
                if len(g["exts"]) > 1}

    def _alias_conflict_bases(self):
        """Override targets that collide because they are aliases (rule b).

        Two names resolving to the SAME callable (``microsoft``/``bing``) are
        one provider, so two ``replaces`` declarations on them are two claims
        on one implementation. Returns every base name involved, empty when
        there is no collision.
        """
        groups = {}
        for base in self._replaces:
            fn = self._providers.get(base)
            if fn is not None:
                groups.setdefault(fn, []).append(base)
        conflicted = set()
        for bases in groups.values():
            if len(bases) > 1:
                conflicted.update(bases)
        return conflicted

    def _alias_conflict_reason(self, conflicted):
        parts = ", ".join("%s (%s)" % (self._replaces[base], base)
                          for base in sorted(conflicted))
        return ("OverrideConflict: %s replace one provider: the user must "
                "pick the winner" % (parts,))

    def _drop_unresolved_alias_conflicts(self):
        """Apply no override to an alias-conflicted provider (rule 3 / D18).

        With no winner-selection UI yet, discovery order must not pick one, so
        every claim on the conflicted alias group is dropped and the built-in
        stays the callable behind each name. Returns the dropped base names.
        """
        conflicted = self._alias_conflict_bases()
        for base in conflicted:
            winner = self._replaces.pop(base, None)
            if winner is not None:
                self._providers.pop(winner, None)
        return conflicted

    def commit(self, registry=None):
        """Apply the loaded set to the registry's live dispatch table.

        Writes every registered provider into ``registry.TRANSLATORS`` **in
        place** — ``app.TRANSLATORS``/``engine``'s ``TRANSLATORS`` are aliases
        of that same dict, so the running app sees it without a re-import — and
        applies each declared override under the built-in id it replaces (so
        selecting that built-in actually calls the extension). The cached
        router is dropped so the next ``build_router()`` re-reads the table and
        appends extension-only names to the fallback chain, exactly as
        ``router_order`` already does for any table-only name.

        Rule (b) makes an override symmetric across aliases: an override of
        ``microsoft`` updates ``bing`` too (and the other way round), because
        every name that shared the replaced callable is the same provider —
        so the table, ``router_order()`` and ``active()`` all agree. An
        unresolved alias conflict (see ``_alias_conflict_bases``) applies no
        override at all, leaving the built-in.

        Returns the registry module used.
        """
        reg = registry if registry is not None else self._rg
        before = dict(reg.TRANSLATORS)
        self._apply_providers(reg, before)
        return reg

    # -- directory loading (Slice 7) ------------------------------------
    def load_dir(self, extensions_dir, api=None, importer=None, saved=None,
                 disabled=None):
        """Discover, validate and load every extension under a directory.

        Fail-open (``EXTENSION_SDK.md`` §7): one bad extension is disabled
        with a reason and the rest still load. Returns one outcome dict
        per discovered folder, sorted by folder name:
        ``{"path", "id", "status": "loaded"|"disabled", "reason"}``.

        ``saved`` is the user's persisted winner selection
        (``{base_id: extension_id}``, D18): an extension claiming a provider
        the user already assigned to a *different* extension is disabled with
        a "saved winner" reason before it can reach auto-resolution.

        Alias-equivalent override conflicts (two extensions claiming
        ``microsoft`` and ``bing``) are resolved **after** every folder is
        read and **before** any commit: no winner is guessed from load order,
        so neither claim is applied and the built-in stays (see
        ``_resolve_alias_conflicts``).

        ``api``/``importer`` are injectable so the loader is testable
        without touching the import machinery or a real folder.
        """
        importer = importer or import_entrypoint
        self._extensions_dir = extensions_dir   # the UI pages scan the SAME dir
        outcomes, claimed = [], []

        # Duplicate-id rejection BEFORE any code runs: two folders
        # declaring the same manifest id are both refused (the Kotlin
        # host reports PluginError.DuplicateId the same way) rather than
        # letting discovery order pick a silent winner.
        id_seen = {}
        dup_folders = set()
        manifests = {}
        for folder in discover(extensions_dir):
            try:
                m = read_manifest(folder)
            except ManifestError:
                m = None
            manifests[folder] = m
            if m is None:
                continue
            if m["id"] in id_seen:
                dup_folders.add(folder)
                dup_folders.add(id_seen[m["id"]])
            else:
                id_seen[m["id"]] = folder
        for folder in sorted(dup_folders):
            m = manifests.get(folder) or {}
            outcomes.append({"path": folder, "id": m.get("id"),
                             "status": "disabled",
                             "reason": "duplicate extension id"})

        for folder in discover(extensions_dir):
            if folder in dup_folders:
                continue
            known = set(self._replaces)
            # api=None (the real path): each folder gets its OWN
            # ExtensionAPI with its id bound, so its get_setting /
            # set_setting calls land in its own section forever -- not
            # in whichever extension loaded last. An injected api (the
            # tests) is used as-is.
            outcome = self._load_one(folder, api, importer, saved,
                                     disabled=disabled)
            outcomes.append(outcome)
            claimed.append((outcome, set(self._replaces) - known))
        self._resolve_alias_conflicts(claimed)
        self._last_report = outcomes
        return outcomes

    def _resolve_alias_conflicts(self, claimed):
        """Fail safe on alias-equivalent override conflicts (rule 3 / D18).

        ``claimed`` pairs each loaded extension's outcome with the ``replaces``
        bases it declared. An alias conflict applies **no** override — the
        built-in stays and both extensions are reported disabled — so load
        order never decides a winner.
        """
        conflicted = self._alias_conflict_bases()
        if not conflicted:
            return
        reason = self._alias_conflict_reason(conflicted)
        for base in conflicted:
            winner = self._replaces.pop(base, None)
            if winner is not None:
                self._providers.pop(winner, None)
        for outcome, bases in claimed:
            if bases & conflicted:
                outcome["status"] = "disabled"
                outcome["reason"] = reason

    def _saved_veto(self, ext_id, declared_bases, saved):
        """Veto reason if a saved winner pre-empts this extension (D18).

        ``saved`` is ``{base_id: extension_id}`` from Options.json. A saved
        winner is a user preference that pre-empts discovery-order conflict
        resolution: any *other* extension claiming the same provider — by the
        same id or an alias (rule (b) callable identity) — is disabled with
        this reason instead of reaching the auto-resolution path.
        """
        if not saved or not declared_bases:
            return None
        table = self._rg.TRANSLATORS
        for base in declared_bases:
            fn = table.get(base)
            if fn is None:
                continue
            for saved_base, winner in saved.items():
                if winner == ext_id:
                    continue
                if table.get(saved_base) is fn:
                    return ("saved winner for %r is %r: the user must pick "
                            "the winner" % (saved_base, winner))
        return None


    def _load_one(self, folder, api, importer, saved=None, disabled=None):
        try:
            manifest = read_manifest(folder)
        except ManifestError as exc:
            return {"path": folder, "id": None, "status": "disabled",
                    "reason": str(exc)}

        ext_id = manifest["id"]
        self._ext_folders[ext_id] = folder
        if disabled and ext_id in disabled:
            # The user's own switch (Options → Extensions). OFF means the
            # folder is not even imported: no code runs, no table is
            # written, and the reason says whose decision it was.
            return {"path": folder, "id": ext_id, "status": "disabled",
                    "reason": "user-disabled (Options → Extensions)"}
        self._manifests[ext_id] = manifest
        if api is None:
            api = ExtensionAPI(self, ext_id=ext_id)
        veto = self._saved_veto(ext_id, manifest.get("replaces", []), saved)
        if veto is not None:
            # A saved winner pre-empts this extension (D18); it never reaches
            # auto-resolution, so discovery order stays irrelevant.
            return {"path": folder, "id": ext_id, "status": "disabled",
                    "reason": veto}

        # Snapshot EVERY writable surface before register(api) runs --
        # providers, replaces, themes, the five live registry dispatch
        # tables, event listeners, UI slots, lifecycle hooks and the
        # handed-out api.  A failed or timed-out extension must leave
        # nothing behind (fail-open, §7).
        snap = {
            "providers": dict(self._providers),
            "replaces": dict(self._replaces),
            "themes": dict(self._themes),
            "theme_replaces": dict(self._theme_replaces),
            "tables": {t: dict(getattr(self._rg, t))
                       for t in ("DICT_EXT", "TTS_EXT", "OCR_EXT",
                                 "SPELL_EXT", "WORKFLOW_EXT")},
            "listeners": {e: list(v)
                          for e, v in self._listeners.items()},
            "ui": ({k: list(v) for k, v in self._ui._slots.items()}
                   if self._ui is not None else None),
            "hooks": {eid: {k: list(v) for k, v in slot.items()}
                      for eid, slot in self._hooks.items()},
            "apis": dict(self._ext_apis),
        }

        def _rollback():
            self._providers = snap["providers"]
            self._replaces = snap["replaces"]
            self._themes = snap["themes"]
            self._theme_replaces = snap["theme_replaces"]
            for t, tbl in snap["tables"].items():
                getattr(self._rg, t).clear()
                getattr(self._rg, t).update(tbl)
            self._listeners = snap["listeners"]
            if snap["ui"] is None:
                self._ui = None
            elif self._ui is not None:
                self._ui._slots = {k: list(v)
                                   for k, v in snap["ui"].items()}
            self._hooks = snap["hooks"]
            self._ext_apis = snap["apis"]
            self._manifests.pop(ext_id, None)
            self._owned.pop(ext_id, None)

        # The api this load hands out is remembered so ``on_unload``
        # hooks receive it on disable; a failed load rolls it back.
        self._ext_apis[ext_id] = api

        box = {}

        def _run():
            try:
                register = importer(folder, manifest)
                register(api)
                # Upstream's onEnable: load hooks run inside the same
                # timed window as register(), so a raising or hanging
                # hook fails the load through the normal path.
                self._fire_load_hooks(ext_id, api)
                box["ok"] = True
            except BaseException as exc:  # noqa: BLE001
                box["exc"] = exc

        import threading as _th
        th = _th.Thread(target=_run, daemon=True,
                        name="ext-load-%s" % ext_id)
        th.start()
        th.join(_REGISTER_TIMEOUT_S)
        if th.is_alive():
            # The extension is still running (hung import/register).
            # Python cannot kill the thread; seal its API so late
            # registrations raise, roll back everything it already
            # wrote, and report it disabled.
            _seal_api(api)
            _rollback()
            return {"path": folder, "id": ext_id, "status": "disabled",
                    "reason": "register() timed out after %ds"
                              % _REGISTER_TIMEOUT_S}
        if "exc" in box:
            _rollback()
            exc = box["exc"]
            return {"path": folder, "id": ext_id,
                    "status": "disabled",
                    "reason": "%s: %s" % (type(exc).__name__, exc)}
        for base in manifest.get("replaces", []):
            self._claims.setdefault(base, []).append(ext_id)
        return {"path": folder, "id": ext_id, "status": "loaded",
                "reason": None}


def discover_manifests(extensions_dir=None):
    """Every extension folder as (path, manifest-or-None), fail-open.

    The Extensions Options page reads this to list what is INSTALLED --
    including the folders that failed validation, which the page must
    still show (with the reason) rather than hide. A missing manifest
    comes back as ``None``; a folder that never existed yields nothing.
    """
    if extensions_dir is None:
        try:
            from qtranslate import platforms as _P
            extensions_dir = _P.current().extensions_dir()
        except Exception:                   # noqa: BLE001
            return []
    out = []
    for folder in discover(extensions_dir):
        try:
            out.append((folder, read_manifest(folder)))
        except Exception:                   # noqa: BLE001 -- ManifestError
            out.append((folder, None))
    return out


def read_disabled_extensions(cfg=None):
    """The extension ids the user switched OFF (Options → Extensions).

    ``Options.json → Extensions.Disabled``. Fails open to ``[]`` the
    same way ``read_saved_overrides`` does: a missing or unreadable
    config means everything is enabled, which is the state a fresh
    install has anyway.
    """
    if cfg is None:
        try:
            from qtranslate import config as _C
            cfg = _C.load()
        except Exception:
            return []
    if not isinstance(cfg, dict):
        return []
    section = cfg.get(EXTENSIONS_SECTION, {}) or {}
    disabled = section.get("Disabled", []) if isinstance(section, dict) \
        else []
    return [str(x) for x in disabled] if isinstance(disabled, list) else []


def write_disabled_extensions(disabled, cfg=None, path=None):
    """Persist the user's per-extension switches (the toggle's writer).

    ``disabled`` is the full list of OFF ids -- the page rewrites the
    whole list, so unchecking re-enables by removal. Saves the config
    and returns the list actually written.
    """
    from qtranslate import config as _C
    if cfg is None:
        cfg = _C.load(path)
    section = cfg.setdefault(EXTENSIONS_SECTION, {})
    section["Disabled"] = sorted(set(str(x) for x in disabled))
    _C.save(cfg, path)
    return section["Disabled"]


def read_saved_overrides(cfg=None):
    """Read the user's saved override winners from Options.json (D18).

    Returns ``{base_id: extension_id}``. Fails open to ``{}`` when the
    config cannot be read (no Options.json yet, or unreadable) — a missing
    selection simply means "no winner picked".
    """
    if cfg is None:
        try:
            from qtranslate import config as _C
            cfg = _C.load()
        except Exception:
            return {}
    if not isinstance(cfg, dict):
        return {}
    ov = cfg.get(OVERRIDES_SECTION, {})
    if not isinstance(ov, dict):
        return {}
    return {k: v for k, v in ov.items()
            if isinstance(k, str) and isinstance(v, str) and k and v}


def write_saved_overrides(overrides, cfg=None):
    """Persist the user's saved override winners to Options.json (D18).

    ``overrides`` is ``{base_id: extension_id}``. When ``cfg`` is a dict the
    section is merged into it and the updated dict is returned (test path);
    when ``cfg`` is ``None`` the live Options.json is loaded, updated, and
    saved. Never raises — a failed write leaves the previous selection.
    """
    overrides = {k: v for k, v in (overrides or {}).items()
                 if isinstance(k, str) and isinstance(v, str) and k and v}
    if cfg is None:
        try:
            from qtranslate import config as _C
            cfg = _C.load()
            if not isinstance(cfg, dict):
                cfg = {}
            cfg[OVERRIDES_SECTION] = dict(overrides)
            _C.save(cfg)
            return cfg
        except Exception:
            return {}
    if not isinstance(cfg, dict):
        return {}
    cfg[OVERRIDES_SECTION] = dict(overrides)
    return cfg


def load_user_extensions(manager=None, extensions_dir=None, registry=None,
                        saved=None, disabled=None):
    """Load the per-user extensions into Core's live dispatch table (D16).

    Resolves the folder through the ``Paths`` adapter when not given, loads
    it fail-open (``ExtensionManager.load_dir``), and **commits** the winners
    so an extension provider actually serves translations instead of only
    living in the manager's private dict. Returns the ``load_dir`` report
    (empty when the folder cannot be resolved); never raises for a bad
    folder or a bad extension.

    ``saved`` is the user's persisted winner selection
    (``{base_id: extension_id}``, D18). When ``None`` it is read from
    Options.json. A saved winner pre-empts discovery-order conflict
    resolution; a saved winner whose extension is no longer installed is
    cleared (the built-in stays).

    Wiring point for ``app.main``; kept here, not in ``app``, so it stays
    tkinter-free and testable headless.

    The manager the extensions were loaded into is available afterwards
    through ``last_manager()`` -- a host that renders UI contributions
    needs the registry the contributions live in, and the manager is
    created here. It is a module-level "last one loaded" handle, which
    is enough for a single front end per process.
    """
    manager = manager if manager is not None else ExtensionManager(registry)
    global _LAST_MANAGER
    _LAST_MANAGER = manager
    if extensions_dir is None:
        try:
            from qtranslate import platforms as _P
            extensions_dir = _P.current().extensions_dir()
        except Exception:
            return []
    if saved is None:
        saved = read_saved_overrides()
    if disabled is None:
        disabled = read_disabled_extensions()
    report = manager.load_dir(extensions_dir, saved=saved, disabled=disabled)
    if any(item.get("status") == "loaded" for item in report):
        manager.commit(registry)
    # Clear stale saved winners: a winner that is no longer installed must
    # not pin a provider to a missing extension (fall back to the built-in).
    loaded_ids = {item["id"] for item in report
                  if item.get("status") == "loaded"}
    valid = {b: w for b, w in saved.items() if w in loaded_ids}
    if valid != saved:
        write_saved_overrides(valid)
    return report


# The manager the last ``load_user_extensions`` call loaded into. A host
# that renders UI contributions reads ``manager.ui_slots`` from it.
_LAST_MANAGER = None


def last_manager():
    """The ExtensionManager the last load used, or None.

    A host needs it for the UI and theme slots: the contributions live
    in the manager's own registry, so without a handle to the manager
    the host cannot show what an extension registered.
    """
    return _LAST_MANAGER
