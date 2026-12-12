"""GitHub Releases update check — the live feed the native app's
retired manifest endpoint was replaced by.

The Kotlin reference (``core/.../updater/Updater.kt`` in the upstream
QTranslate tree) checks
``GET https://api.github.com/repos/ahatem/qtranslate/releases/latest``
and compares the latest tag against the running version with semantic
ordering. This module is the Python port of that check: same endpoint,
same compare, typed result instead of exceptions. No credentials are
sent; the request carries only a descriptive User-Agent, which the
GitHub API requires.

``APP_VERSION`` is THIS PORT's own version (``qtranslate.__version__``,
the single source of truth): releases are published on this repository
(``quangdang46/QTranslate``) and tagged ``v0.x``, so the compare must
run against the port's version. ``NATIVE_VERSION`` is the native
QTranslate version the port replicates (6.10.0) -- it is only a label
for UI text that says which native version is being replicated, and
must never be compared against release tags: a port release tagged
``v0.1.0``/``v0.2.0`` will never compare newer than 6.10.0, so
comparing against it reports "up to date" forever. (The analogous trap
for the Kotlin repo's ``1.x`` tags is noted below; the same logic
applies to this repo's ``0.x`` tags.)
"""
from __future__ import annotations

import json
import platform as _platform
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from qtranslate import __version__ as _PORT_VERSION

# The port's own version -- what release tags are compared against.
APP_VERSION = _PORT_VERSION
# The native QTranslate version this port replicates. Label only: never
# a comparison operand (see the module docstring).
NATIVE_VERSION = "6.10.0"

RELEASES_URL = ("https://api.github.com/repos/quangdang46/QTranslate/"
                "releases/latest")
# Legacy explicit-budget value for check_for_update(timeout=...);
# the default (None) leaves Options.json Internet.Timeout in charge.
TIMEOUT_SECONDS = 10
_USER_AGENT = "qtranslate-re update-check"

# Release notes shown in the dialog are capped so a huge changelog
# cannot blow up the message box.
MAX_NOTES_CHARS = 4000

# The release JSON is read with a hard cap, streamed in chunks: a
# compromised / misbehaving endpoint must not be able to make the
# update worker buffer an unbounded body. A real GitHub release
# payload (notes + asset list) is far below this.
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_READ_CHUNK_BYTES = 64 * 1024

# The ONE default for Update.CheckForUpdates, shared by the auto-check
# gate, the Options Updates page, and the Help menu toggle. It matches
# qtranslate.config.default_config()'s seeded value (False): the UI
# and the gate used to default an ABSENT key to True while a fresh
# install's written Options.json carried False, so the checkbox, the
# menu, and the actual startup behaviour disagreed depending on
# whether the key happened to be present in the file.
AUTO_CHECK_DEFAULT = False


_SEMVER = re.compile(
    r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")


def _parse_version(raw: str):
    """``VersionInfo.parseVersion``: strict SemVer after stripping a
    leading ``v``/``V`` (``SEMVER.matchEntire``). Returns
    ``(major, minor, patch, prerelease-or-None)`` or ``None`` -- a tag
    like ``release-2025`` or ``1.2`` does NOT parse (upstream returns
    false for it, never a guess). Numeric prerelease identifiers with
    leading zeros invalidate the whole version, like upstream's check."""
    stripped = re.sub(r"^[vV]", "", raw or "", count=1)
    m = _SEMVER.fullmatch(stripped)
    if not m:
        return None
    pre = m.group(4)
    prerelease = pre.split(".") if pre else None
    if prerelease and any(len(p) > 1 and p[0] == "0"
                          and p.isdigit() for p in prerelease):
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)),
            prerelease)


def _version_key(v):
    """Orderable key for a parsed version -- SemVer precedence.

    Build-metadata is ignored by the regex; prerelease compares per
    SemVer §11: a version WITHOUT prerelease outranks one with it, and
    identifiers compare numerically when both numeric (shorter length
    first for equal-length-free comparison upstream does by length then
    lexically), numeric identifiers rank below alphanumeric ones, and a
    shorter prerelease list outranks a longer one when all shared
    identifiers are equal.
    """
    major, minor, patch, pre = v
    if pre is None:
        # stable outranks any prerelease of the same base: use a
        # sentinel that sorts AFTER every prerelease tag.
        return (major, minor, patch, (1,), ())
    ids = []
    for p in pre:
        ids.append((0, len(p), p) if p.isdigit() else (1, 0, p))
    return (major, minor, patch, (0,), tuple(ids))


def is_newer(tag: str, current: str = APP_VERSION) -> bool:
    """True when ``tag`` names a newer release than ``current``.

    Strict SemVer compare (``VersionInfo.isNewerThan``): unparseable
    tags compare as not-newer, never as a partial tuple."""
    new, old = _parse_version(tag), _parse_version(current)
    if new is None or old is None:
        return False
    return _version_key(new) > _version_key(old)


# ---------------------------------------------------------------------------
# Release asset selection -- the port of the Kotlin ``ReleaseAssets.kt``
# contract (``selectDownload``) plus ``Updater.downloadUrlFor``.
#
# A GitHub release carries the application alongside auxiliary files, and
# "first asset" is never the answer: GitHub lists assets alphabetically, so
# first has always meant an alphabetically-early non-app file. Matching is by
# name and deliberately narrow, per platform family. An asset this cannot
# identify is far more likely to be something else, so the caller falls back
# to the release page where a person can choose -- there is NO first-asset
# fallback and there must never be one.
#
# The preference lists are data-driven: each platform family tries its own
# package shape first, then the portable archive, then the bare app JAR
# (kept from the Kotlin contract for parity; this port ships no JARs).
# ---------------------------------------------------------------------------

# Asset names must match a preference shape IN FULL (fullmatch, never
# a substring search): "QTranslate-0.2.0-windows-x64.zip.backup",
# "evil-QTranslate-0.2.0-windows-x64.zip", and
# "QTranslate-0.2.0-windows-x64.zip.exe" are not the release asset,
# however much of the expected name they contain. The version segment
# is a real SemVer triple (optional prerelease/build), and any suffix
# after the platform token is dash-separated name tokens only.
# The prerelease segment must not swallow a platform/arch token:
# otherwise "QTranslate-6.11.0-windows-x64.zip" parses as version
# "6.11.0-windows-x64" + ".zip" and leaks onto darwin/linux as the
# portable archive.
_PLATFORM_TOKEN = (r"(?:windows|win64|win32|win|macos|mac|osx|linux|"
                   r"x64|arm64|aarch64|x86_64|amd64)")
_PRE_ID = (r"(?!%s(?:[.-]|$))[0-9A-Za-z]+"
           r"(?:-(?!%s(?:[.-]|$))[0-9A-Za-z]+)*"
           % (_PLATFORM_TOKEN, _PLATFORM_TOKEN))
_VER = r"\d+\.\d+\.\d+(?:[-+]%s(?:\.%s)*)?" % (_PRE_ID, _PRE_ID)
# A suffix token may not smuggle a second archive extension in
# ("...-x64.zip.exe" is not an .exe installer asset).
_SUFFIX = (r"(?:-[0-9A-Za-z_]+(?:[._](?!(?:zip|exe|7z|dmg|appimage|"
           r"deb|rpm|jar)(?:[._-]|$))[0-9A-Za-z_]+)*)*")

# `QTranslate-App-1.4.0.jar` -- the Kotlin app with no plugins, last resort.
_APP_ONLY = re.compile(r"QTranslate-App-%s\.jar" % _VER, re.IGNORECASE)

_ASSET_PREFERENCE = {
    # The port targets macOS first: a .dmg/.zip carrying "macos"/"mac"/"osx"
    # in the name wins, then any versioned portable archive.
    "darwin": [
        re.compile(r"QTranslate-%s-(?:macos|mac|osx)%s\.(?:dmg|zip)"
                   % (_VER, _SUFFIX), re.IGNORECASE),
        re.compile(r"QTranslate-%s\.(?:dmg|zip)" % _VER, re.IGNORECASE),
        _APP_ONLY,
    ],
    # Windows: the packaged build (bundled runtime / installer payload)
    # first, then the portable archive -- the Kotlin ordering.
    "windows": [
        re.compile(r"QTranslate-%s-(?:windows|win64|win32|win)%s"
                   r"\.(?:zip|7z|exe)" % (_VER, _SUFFIX), re.IGNORECASE),
        re.compile(r"QTranslate-%s\.zip" % _VER, re.IGNORECASE),
        _APP_ONLY,
    ],
    # Linux: AppImage/tarball/deb/rpm carrying "linux" in the name, then a
    # bare AppImage or portable zip.
    "linux": [
        re.compile(r"QTranslate-%s-linux%s"
                   r"\.(?:appimage|tar\.gz|zip|deb|rpm)"
                   % (_VER, _SUFFIX), re.IGNORECASE),
        re.compile(r"QTranslate-%s\.appimage" % _VER, re.IGNORECASE),
        re.compile(r"QTranslate-%s\.zip" % _VER, re.IGNORECASE),
        _APP_ONLY,
    ],
}

_ARCH_ALIASES = {
    "x64": "x64", "x86_64": "x64", "x86-64": "x64", "amd64": "x64",
    "intel64": "x64",
    "arm64": "arm64", "aarch64": "arm64",
    "x86": "x86", "i386": "x86", "i686": "x86", "win32": "x86",
    "universal": "universal", "universal2": "universal",
    "noarch": "universal", "any": "universal",
}
_ARCH_IN_NAME = (
    ("x64", re.compile(r"(?<![a-z0-9])(?:x86[_-]64|amd64|x64)"
                       r"(?![a-z0-9])")),
    ("arm64", re.compile(r"(?<![a-z0-9])(?:arm64|aarch64)"
                         r"(?![a-z0-9])")),
    ("x86", re.compile(r"(?<![a-z0-9])(?:i386|i686|x86|win32)"
                       r"(?![a-z0-9])")),
    ("universal", re.compile(r"(?<![a-z0-9])(?:universal2?|noarch)"
                             r"(?![a-z0-9])")),
)


def _normalise_arch(arch) -> str:
    return _ARCH_ALIASES.get(str(arch or "").strip().lower(), "")


def _host_arch() -> str:
    try:
        return _normalise_arch(_platform.machine())
    except Exception:
        return ""


def _asset_arch(name: str) -> str:
    low = str(name).lower()
    for arch, rx in _ARCH_IN_NAME:
        if rx.search(low):
            return arch
    return ""


def _arch_rank(name: str, host_arch: str) -> int:
    """Preference rank of an asset's architecture for this host.

    GitHub lists assets alphabetically, so "...-arm64.zip" sorts
    before "...-x64.zip" and a plain first-match handed x64 users
    the arm64 build. Within one preference shape: the host's own
    arch first, then universal/arch-less, then a foreign arch (an
    arm64 mac can still run the x64 build under Rosetta, so foreign
    is a fallback, not a rejection). An unknown host arch prefers
    x64 over arm64, the overwhelmingly common desktop build.
    """
    arch = _asset_arch(name)
    if host_arch:
        if arch == host_arch:
            return 0
        if arch in ("", "universal"):
            return 1
        return 2
    if arch == "x64":
        return 0
    if arch in ("", "universal"):
        return 1
    return 2


def _platform_key(platform: str | None = None) -> str:
    """Normalise a platform hint (or the running platform) to a key of
    ``_ASSET_PREFERENCE``. Unknown hints fall through to "linux" -- the
    conservative non-Windows/non-macOS branch, matching the Kotlin
    ``onWindows`` boolean's else arm."""
    if platform:
        p = platform.strip().lower()
        if p in ("darwin", "mac", "macos", "osx"):
            return "darwin"
        if p in ("win", "windows", "win32"):
            return "windows"
        return "linux"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform in ("win32", "cygwin"):
        return "windows"
    return "linux"


def select_download_asset(asset_names, platform: str | None = None,
                          arch: str | None = None) -> str | None:
    """The asset name a user on this platform should be given, or ``None``
    when none is recognisable (caller falls back to the release page).

    ``platform``/``arch`` are injectable for tests; ``None`` means the
    running platform / host architecture (an explicit ``arch=""``
    means "unknown", which prefers x64 over arm64). Names must match
    a preference shape in full; the first shape with a match wins,
    and within a shape the host-architecture build wins over a
    foreign-arch one (see ``_arch_rank``), with the release's own
    asset order breaking remaining ties.
    """
    prefs = _ASSET_PREFERENCE.get(_platform_key(platform),
                                  _ASSET_PREFERENCE["linux"])
    host_arch = _host_arch() if arch is None else _normalise_arch(arch)
    names = [str(n) for n in (asset_names or [])]
    for rx in prefs:
        matches = [n for n in names if rx.fullmatch(n)]
        if matches:
            # Stable sort: arch rank decides, asset order breaks ties.
            matches.sort(key=lambda n: _arch_rank(n, host_arch))
            return matches[0]
    return None


def is_trusted_github_url(url) -> bool:
    """True for an https URL on a GitHub host, safe to hand to the OS.

    The download/release URLs come from a network response; opening
    whatever string it carries would let a compromised or spoofed
    reply send the user to an arbitrary site (or a ``file:`` /
    custom-scheme handler) under an "update available" banner.
    Only https on github.com / *.github.com /
    *.githubusercontent.com (where release assets actually live),
    with no embedded credentials and no non-standard port.
    """
    try:
        parts = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return False
    if parts.scheme != "https" or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    try:
        if parts.port not in (None, 443):
            return False
    except ValueError:
        return False
    host = parts.hostname.lower().rstrip(".")
    return (host == "github.com" or host.endswith(".github.com")
            or host.endswith(".githubusercontent.com"))


def _download_url_for(data: dict, platform: str | None = None,
                      arch: str | None = None) -> str:
    """The ``browser_download_url`` of the selected asset, or ``""``.

    Port of ``Updater.downloadUrlFor``: when no asset is recognisable the
    result is empty and the dialog offers the release page instead -- an
    unrecognised name is far more likely to be a plugin or auxiliary file
    than the application, and handing someone that while calling it an
    update is worse than asking them to choose. Assets whose download
    URL is not a trusted GitHub https URL are not candidates at all,
    so a same-shaped asset with a genuine URL still wins over one
    pointing elsewhere.
    """
    assets = data.get("assets")
    if not isinstance(assets, list):
        return ""
    by_name = {}
    for a in assets:
        if isinstance(a, dict):
            name = str(a.get("name") or "").strip()
            url = str(a.get("browser_download_url") or "").strip()
            if name and url and is_trusted_github_url(url):
                by_name[name] = url
    chosen = select_download_asset(list(by_name), platform=platform,
                                   arch=arch)
    return by_name.get(chosen, "") if chosen else ""


def _error(message: str) -> dict:
    return {"status": "error", "error": message,
            "version": "", "notes": "", "url": "", "download_url": ""}


class _ResponseTooLarge(Exception):
    pass


def _read_bounded(resp, cap: int | None = None) -> bytes:
    """Stream ``resp`` in chunks, refusing a body over ``cap`` bytes.

    The cap is enforced WHILE reading (never ``resp.read()`` on the
    whole body first), and a declared Content-Length over the cap is
    rejected before a single byte is pulled.
    """
    if cap is None:
        cap = MAX_RESPONSE_BYTES
    try:
        declared = int((getattr(resp, "headers", None) or {}).get(
            "Content-Length") or 0)
    except (TypeError, ValueError, AttributeError):
        declared = 0
    if declared > cap:
        raise _ResponseTooLarge(
            "declared %d bytes over the %d cap" % (declared, cap))
    chunks = []
    total = 0
    while True:
        want = min(_READ_CHUNK_BYTES, cap + 1 - total)
        try:
            chunk = resp.read(want)
        except TypeError:
            # A minimal test double whose read() takes no size: the
            # body is already materialised there, so the cap can
            # only be checked after the fact. Real urllib responses
            # always accept a size and take the streaming path.
            chunk = resp.read()
            if chunk and len(chunk) > cap:
                raise _ResponseTooLarge(
                    "%d bytes over the %d cap" % (len(chunk), cap))
            if chunk:
                chunks.append(chunk)
            break
        if not chunk:
            break
        total += len(chunk)
        if total > cap:
            raise _ResponseTooLarge(
                "body over the %d-byte cap" % cap)
        chunks.append(chunk)
    return b"".join(chunks)


def check_for_update(timeout: float | None = None,
                     platform: str | None = None,
                     arch: str | None = None) -> dict:
    """Query the latest GitHub release.

    Returns a dict::

        {"status": "update" | "current" | "no-releases" | "error",
         "version": latest tag (e.g. "v1.5.0"),
         "notes":   release notes body (may be ""),
         "url":     release page URL (trusted GitHub https only),
         "download_url": platform-appropriate release asset URL, or ""
                        when no asset is recognisable / its URL is not
                        a trusted GitHub https URL (the dialog then
                        offers the release page instead),
         "error":   safe human-readable message on "error"}

    Never raises for network/parse failures — the caller is a UI
    thread-adjacent worker and must always get a result to display.

    ``timeout`` (seconds), when given, is a hard wall-clock budget
    for the whole check (connect + retries + body read) via the
    shared net layer's deadline scope; it caps -- never extends --
    the configured Options.json Internet.Timeout. ``None`` leaves
    the configured timeout in charge. The argument used to be
    accepted and silently ignored.
    """
    if timeout is not None:
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            return _error("the update check timeout was invalid")
        if timeout <= 0:
            return _error("the update check timeout was invalid")
    req = urllib.request.Request(
        RELEASES_URL,
        headers={"Accept": "application/vnd.github+json",
                 # Updater.fetchRelease sends both GitHub API headers.
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": _USER_AGENT})
    try:
        # Route through the shared net layer so the check honors
        # Options.json Internet.Timeout and Proxy like every other
        # request (the update-check audit: a raw urlopen ignored both,
        # so a configured proxy or short timeout never applied here).
        # The deadline scope is how an explicit timeout reaches that
        # layer: _net_open caps each attempt at the remaining budget
        # and refuses a retry sleep that would outlive it.
        from qtranslate import common as _common
        from qtranslate import session as _session
        scope = (_session.deadline_scope(timeout)
                 if timeout is not None else _null_scope())
        with scope:
            with _common.http_open(req) as resp:
                raw = _read_bounded(resp)
    except _ResponseTooLarge:
        return _error("the update server sent an oversized reply")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            # GitHub answers 404 when the repo has never published a
            # release -- that is not a broken update server, it is "no
            # releases yet". Report it as its own status so the dialog
            # says so instead of scaring the user with a failure.
            return {"status": "no-releases", "error": "",
                    "version": "", "notes": "",
                    "url": "", "download_url": ""}
        return _error("the update server answered HTTP %d" % exc.code)
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        return _error("could not reach the update server (%s)" % reason)
    except (TimeoutError, OSError) as exc:
        return _error("the update check timed out or failed (%s)" % exc)

    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return _error("the update server sent an unreadable reply")
    if not isinstance(data, dict):
        return _error("the update server sent an unreadable reply")

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return _error("the update server reply had no version tag")

    notes = str(data.get("body") or "").strip()
    if len(notes) > MAX_NOTES_CHARS:
        notes = notes[:MAX_NOTES_CHARS].rstrip() + "\n…"
    url = str(data.get("html_url") or "").strip()
    if not is_trusted_github_url(url):
        url = ""
    download_url = _download_url_for(data, platform=platform, arch=arch)

    if is_newer(tag):
        return {"status": "update", "version": tag, "notes": notes,
                "url": url, "download_url": download_url, "error": ""}
    return {"status": "current", "version": tag, "notes": notes,
            "url": url, "download_url": download_url, "error": ""}


def _null_scope():
    import contextlib
    return contextlib.nullcontext()


# ---------------------------------------------------------------------------
# Startup auto-check, the shared result dialog, and the tray's manual check.
#
# The Kotlin reference checks on EVERY start (``MainStore.init`` calls
# ``checkForUpdates()``, gated only by the auto-check setting); this port
# adds the once-per-interval throttle the feature calls for. The last
# attempt time lives in the ``Update`` config section under
# ``LAST_CHECK_KEY`` (epoch seconds) so a fresh install or a toggled
# setting still checks promptly while a checked-recently install stays
# quiet.
# ---------------------------------------------------------------------------

AUTO_CHECK_INTERVAL_DAYS = 7
LAST_CHECK_KEY = "LastCheckAt"
# A tray-resident app can run for weeks: the startup hook also arms
# a periodic poll so the interval check (and a user enabling the
# setting mid-session) actually fires without a restart. Polling is
# cheap -- auto_check_due() is a config read -- and a failed check
# is not retried more often than _AUTO_RETRY_SECONDS.
AUTO_CHECK_POLL_MS = 6 * 60 * 60 * 1000
_AUTO_RETRY_SECONDS = 60 * 60

_auto_started = False
_auto_timer = None
_last_auto_attempt = 0.0
_bridge = None
_active_app = None


def _update_section() -> dict:
    try:
        from qtranslate import config as _C
        return (_C.load() or {}).get("Update", {}) or {}
    except Exception:
        return {}


def auto_check_due(now: float | None = None,
                   section: dict | None = None) -> bool:
    """True when the startup auto-check should run now.

    Respects the same ``Update.CheckForUpdates`` switch the Options page
    checkbox and the Help menu toggle write. An absent key means
    ``AUTO_CHECK_DEFAULT`` -- the same default the UI shows and
    ``config.default_config()`` seeds -- and the interval since
    ``LAST_CHECK_KEY`` was stamped must have elapsed.
    """
    upd = _update_section() if section is None else section
    if not isinstance(upd, dict):
        upd = {}
    if not bool(upd.get("CheckForUpdates", AUTO_CHECK_DEFAULT)):
        return False
    try:
        last = float(upd.get(LAST_CHECK_KEY) or 0.0)
    except (TypeError, ValueError):
        last = 0.0
    now = time.time() if now is None else now
    return (now - last) >= AUTO_CHECK_INTERVAL_DAYS * 86400


def _mark_checked(now: float | None = None) -> None:
    # int epoch: config sanitisation treats a float here as invalid
    # and would reset the stamp to 0, defeating the throttle.
    stamp = int(time.time() if now is None else now)
    try:
        from qtranslate import config as _C
        # Locked load-modify-save: this runs on the update worker
        # thread, and a bare load()/save() here could lose a setting
        # the UI thread wrote in between.
        _C.update(lambda cfg: cfg.setdefault(
            "Update", {}).__setitem__(LAST_CHECK_KEY, stamp))
    except Exception:
        pass


def _parent_widget(app):
    """The dialog's parent: a QWidget is used as-is (the Options page
    passes itself), otherwise the app's main window, else None (a
    parentless modal still blocks correctly)."""
    try:
        from PySide6.QtWidgets import QWidget
        if isinstance(app, QWidget):
            return app
    except Exception:
        pass
    win = getattr(app, "win", None)
    if win is None:
        return None
    try:
        from PySide6.QtWidgets import QWidget as _W
        return win if isinstance(win, _W) else None
    except Exception:
        return None


def show_update_result(app, res: dict) -> None:
    """The result dialog, shared by the Options page, the tray's manual
    check, and the startup auto-check. ``app`` is the QtApp (or anything
    with a ``win`` widget / nothing at all)."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox

    parent = _parent_widget(app)
    status = res.get("status")
    if status == "update":
        notes = res.get("notes") or "(no release notes)"
        box = QMessageBox(parent)
        box.setWindowTitle("Updates")
        box.setText(
            "A new version %s is available "
            "(you have %s).\n\n%s"
            % (res.get("version", "?"), APP_VERSION, notes))
        # Mirrors the Kotlin UpdateDialog: "Download" opens the
        # platform-appropriate release asset (present only when
        # check_for_update recognised one), "Open release page" is the
        # fallback -- and the only option when no asset matched.
        dl_btn = None
        open_btn = None
        # Defence in depth: check_for_update already filters these,
        # but the dialog is the last point before QDesktopServices
        # hands a string to the OS, so it re-validates -- only a
        # trusted GitHub https URL is ever offered or opened.
        download_url = res.get("download_url") or ""
        if not is_trusted_github_url(download_url):
            download_url = ""
        page_url = res.get("url") or ""
        if not is_trusted_github_url(page_url):
            page_url = ""
        if download_url:
            dl_btn = box.addButton("Download", QMessageBox.AcceptRole)
        if page_url:
            open_btn = box.addButton(
                "Open release page", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        clicked = box.clickedButton()
        if dl_btn is not None and clicked is dl_btn:
            QDesktopServices.openUrl(QUrl(download_url))
        elif open_btn is not None and clicked is open_btn:
            QDesktopServices.openUrl(QUrl(page_url))
    elif status == "current":
        QMessageBox.information(
            parent, "Updates",
            "QTranslate %s is up to date." % APP_VERSION)
    elif status == "no-releases":
        QMessageBox.information(
            parent, "Updates",
            "No releases have been published for QTranslate yet, so "
            "there is nothing to update to.")
    else:
        QMessageBox.warning(
            parent, "Updates",
            "Update check failed: %s"
            % res.get("error") or "unknown error")


def _ensure_bridge():
    """The QObject that carries the worker's result onto the UI thread.

    Must be called on the UI thread (``maybe_auto_check`` /
    ``check_now`` are): emitting ``result`` from the daemon thread then
    lands in ``_on_result`` as a queued call, the same pattern
    ``QtApp.invoke`` and the Options page's ``_UpdateBridge`` use.
    """
    global _bridge
    if _bridge is not None:
        return _bridge
    from PySide6.QtCore import QObject, Signal

    class _Bridge(QObject):
        result = Signal(object)   # (result dict, auto: bool)

    _bridge = _Bridge()
    _bridge.result.connect(_on_result)
    return _bridge


def _on_result(payload) -> None:
    res, auto = payload
    # The auto-check is silent unless an update is actually available;
    # the manual checks (Options page, tray) always show the outcome.
    if auto and res.get("status") != "update":
        return
    show_update_result(_active_app, res)


def _spawn_check(auto: bool) -> None:
    def work():
        try:
            res = check_for_update()
        except Exception as exc:            # noqa: BLE001 -- belt+braces
            res = _error("the update check failed (%s)" % exc)
        # Stamp AFTER a successful check, not before the network call:
        # a failed check must not consume the 7-day throttle, or it is
        # not retried until the interval elapses.
        if res.get("status") != "error":
            _mark_checked()
        try:
            _ensure_bridge().result.emit((res, auto))
        except Exception:                   # noqa: BLE001
            pass

    thread = threading.Thread(target=work, daemon=True,
                              name="qtranslate-update-check")
    thread.start()
    return thread


def _ensure_auto_timer() -> None:
    """Arm the periodic auto-check poll (UI thread, once).

    Without it the check only ever ran at startup: a tray-resident
    process that outlived the 7-day interval -- or a user who
    enabled the setting mid-session -- never checked again until
    the next launch, which for a tray app may be weeks away.
    """
    global _auto_timer
    if _auto_timer is not None:
        return
    try:
        from PySide6.QtCore import QCoreApplication, QTimer
        if QCoreApplication.instance() is None:
            return
        timer = QTimer(_ensure_bridge())
        timer.setInterval(AUTO_CHECK_POLL_MS)
        timer.timeout.connect(lambda: maybe_auto_check(_active_app))
        timer.start()
        _auto_timer = timer
    except Exception:
        pass


def maybe_auto_check(app) -> bool:
    """The startup/schedule hook: run the throttled auto-check when due.

    Call on the UI thread once the app is up. ``app.py``'s ``main``
    calls this explicitly after the tray/hotkeys are built (so the
    check triggers even when no system tray exists -- it used to
    hang off ``Tray.show`` alone), and ``Tray.show`` calls it too;
    the attempt guard makes the double call spawn one check. The
    first call also arms the periodic poll (``_ensure_auto_timer``).
    Returns True when a check was started. Silent unless an update
    is found; the timestamp is stamped after a successful check
    (see ``_spawn_check``), so a failed check retries on a later
    poll/launch instead of waiting out the interval -- but not more
    often than ``_AUTO_RETRY_SECONDS``.
    """
    global _auto_started, _active_app, _last_auto_attempt
    if app is not None:
        _active_app = app
    _auto_started = True
    _ensure_bridge()
    _ensure_auto_timer()
    if not auto_check_due():
        return False
    now = time.monotonic()
    if _last_auto_attempt and \
            (now - _last_auto_attempt) < _AUTO_RETRY_SECONDS:
        return False
    _last_auto_attempt = now
    _spawn_check(auto=True)
    return True


def check_now(app) -> None:
    """The tray's "Check for updates..." entry: an unconditional check
    whose result (up-to-date, new version, or error) is always shown."""
    global _active_app
    _active_app = app
    _ensure_bridge()
    _spawn_check(auto=False)
