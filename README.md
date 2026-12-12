# QTranslate-re

An **unofficial, clean-room reimplementation** of **QTranslate 6.10** in
Python/PySide6, built for educational purposes: how a multi-provider
translation client works end to end (native hotkey/clipboard capture → JS
service plugins → public translate APIs → popup render + TTS).

> **Disclaimer.** This project is not affiliated with, endorsed by, or
> derived from the source code of the original QTranslate application or
> its author. "QTranslate" is used descriptively to identify the app whose
> behaviour is replicated. Bundled assets (UI locales, service icons) were
> recovered from a legitimately installed copy for interoperability and
> remain their owners' property — see `NOTICE`.

![Main window](screenshots/screens/main.png)
![Ctrl+Q popup](screenshots/screens/popup.png)
![Options](screenshots/screens/options.png)

## Layout

- `qtranslate/` — Python reimplementation (runs for real)
  - `common.py` — port of the `Common.js` framework (`RequestData`,
    `ResponseData`, capability bitmask, URL/length limits, HTML helpers)
  - `services/` — one module per provider, ported from `Services/*/Service.js`
  - `tts.py` — text-to-speech audio download (`translate_tts`, Yandex/Baidu TTS)
- `docs/` — analysis notes (native binary, PE, imports, hotkey/clipboard flow)
- `tests/` — live smoke tests against the real provider endpoints

## Install

### Windows (release build)

Download **`QTranslate-<version>-windows.zip`** from the
[latest GitHub Release](https://github.com/quangdang46/QTranslate/releases/latest),
verify it against the release's `SHA256SUMS`, unzip anywhere and run
`QTranslate.exe` — no installer, no admin rights. The bundle is
**unsigned** (no code-signing certificate yet), so SmartScreen will
warn on first run: "More info" → "Run anyway", after checking the
checksum. Updates are offered in-app via Help → Check for updates
(or Options → Updates), which reads the same GitHub Releases feed.

### Prerequisites

- **Python 3.10+** — check with `python --version` (the launcher also
  checks and exits with a friendly message on older Pythons).
- **git** — to clone the repository.

```bash
git clone https://github.com/quangdang46/QTranslate.git
cd QTranslate
python -m venv .venv
# Windows:   .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -I start_qt.py        # run from the repo root
```

### Per-OS notes

- **Windows:** global hotkeys (Ctrl+Q) work from a source checkout;
  no admin rights needed. A frozen `.exe` bundle can be built with
  `python -I tools/build_bundle.py` (needs PyInstaller; Windows-only).
- **macOS:** `pyobjc-framework-Quartz` / `pyobjc-framework-Cocoa` are
  commented out in `requirements.txt` — install them separately for
  the CGEventTap global-hotkey backend:
  `pip install pyobjc-framework-Quartz pyobjc-framework-Cocoa`.
  Ctrl+Q also needs an Accessibility grant (System Settings →
  Privacy & Security → Accessibility). System `python3` typically
  lacks `_tkinter`, which only matters for the kept reference
  renderer (`qtranslate/screens.py`), not the app itself.
- **Linux:** PySide6 wheels bundle Qt, but a minimal install still
  needs system libraries, or `start_qt.py` dies at import with
  `ImportError: libEGL.so.1` / "Could not load the Qt platform plugin
  xcb". Install them first:
  ```bash
  sudo bash tools/install-linux-deps.sh
  # (or: sudo apt install libegl1 libgl1 libxkbcommon0
  #  libxkbcommon-x11-0 libxcb-cursor0 libdbus-1-3 xclip)
  ```
  Global hotkeys and Ctrl+Q selection capture work on **X11** (via
  python-xlib, installed from `requirements.txt` on Linux);
  **Wayland is not supported** — the X11 backend has no Wayland path
  yet (see issue #18). X11 is the tested session type; on a desktop
  without a system tray, the tray-only toggles (mouse mode, hotkeys)
  are mirrored in the main window menu.

## Quick start

```bash
python -I qtranslate/services/google_translate.py "Hello world" vi
python -I qtranslate/tts.py "Xin chào" vi google.mp3
# Full native-like UI (main + popup + Options 9/9 + History + Dictionary
# + tray + hotkeys from your real Options.json):
python -I start_qt.py
```

> **Running the test suites.** `python -I` (isolated mode) strips the current
> directory from `sys.path`. Every suite now bootstraps the repo root relative
> to its own file, so `python -I tests/<suite>.py` works from any directory.
>
> Two failures are environmental, not test failures:
>
> - **`No module named '_tkinter'`** — only the suites that touch
>   `qtranslate/screens.py` (the kept tkinter reference renderer, e.g.
>   `regress_screens.py`) need Tcl/Tk; the app itself and every other
>   suite are Qt-only. On macOS use a Homebrew `python@3.x`; system
>   `python3` typically lacks it.
> - **A Windows `%APPDATA%` path** — `smoke_dict.py` looks for
>   `~/AppData/Roaming/QTranslate/Options.json`, which only exists on Windows.
>
> The suites that hardcoded `sys.path.insert(0, "C:/Users/ADMIN/qtranslate-re")`
> (10 files, the original Windows-authored set) were converted to the
> `os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` form on
> 2026-10-10; the `PYTHONPATH=. python3 …` workaround is no longer needed.

## Extensions

The app loads **extensions** from a per-user folder at startup — no
rebuild, no admin rights, and a broken extension is disabled with a
reason instead of stopping the app.

| Platform | Extensions directory |
|---|---|
| Windows | `%APPDATA%\QTranslate\extensions` |
| macOS | `~/.config/QTranslate/extensions` |

Copy a folder that carries a `manifest.json` into that directory and
restart the app. `examples/extensions/` holds worked examples: the
three one-capability demos (`hello_provider`, `custom_theme`,
`custom_ui`), `power_suite` (all eight capabilities with the fail-open
patterns a real extension needs), `studio` (a multi-module extension),
and service ports (`wiktionary`, `csv_dictionary`, `google_lens_ocr`).

| Example | Capability | What it does |
|---|---|---|
| `hello_provider/` | `provider` | registers a provider, `hello`, that needs no network |
| `custom_theme/` | `theme` | registers a theme, `paper` |
| `custom_ui/` | `ui` | contributes to the system-tray menu and the top panel |

```bash
# Windows
cp -r examples/extensions/hello_provider "%APPDATA%/QTranslate/extensions/"
# macOS
mkdir -p ~/.config/QTranslate/extensions
cp -r examples/extensions/hello_provider ~/.config/QTranslate/extensions/
python -I start_qt.py            # restart: the provider is live
```

Pick `hello` in the main window's service list and translate; the result
is "Hello, <your text>". Rename `ext.py` and restart again: the app
starts normally and the built-in providers still work.

The contract is `docs/EXTENSION_SDK.md`; the example is pinned by
`tests/regress_example_extension.py`.

## Test suites (last verified 2026-12-12 — offline only: **213 regress suites, 0 failed**)

> These counts are **verified offline results, not a live claim**. Live suites
> (`live_providers`, `live_bass`) were last run 2026-12-09; see
> `tests/LIVE_RESULTS.md` for per-endpoint results and `docs/TEST_STRATEGY.md`
> for why live suites are not merge gates. The 2026-12-09 live sweep is NOT
> 31/31: Google/Yandex detect broke, MyMemory is 429-walled, Mozhi/PROMT
> time out, Naver is flaky, WordReference returns a content-free fragment.
>
> Counts, verified by counting files (2026-12-09): **198** `tests/regress_*.py`
> files; `tools/run_suites.py` runs those plus `smoke_dict.py` and `ui_match.py`,
> i.e. **200 suites** total. Older numbers in the history below (120/120,
> 196/196) are stale growth milestones, not current totals — do not quote them.
> Two suites (`regress_screens`, `regress_tray_menu`) open a Tk window and
> are run only in a GUI session — see `docs/review/HEADLESS_SWEEP_RULE_2026-10-15.md`.)

> **Use `python -I tools/run_suites.py` for the sweep**, not a shell loop that
> greps the last line for `FAIL`. Three stale known-answer vectors (as of
> 2026-10-16) lived in exactly that blind spot: each suite aborted with a
> traceback before reaching its own `FAIL n/m` summary, so a grep sweep read
> the traceback's last line, saw no `FAIL`, and called it green. The tool
> checks exit codes and prints the failing suite's last line.

```bash
python -I tests/ui_match.py        # Qt-view checks, offscreen (GUI session only;
                                   #   rerun before release)
python -I tests/smoke_dict.py      # PASS exit 0 (offline)
python -I tests/regress_*.py       # 213 regress suites (see above); PASS = exit 0
                                   #   check the EXIT CODE, not a "FAIL" grep
                                   #   (suites print FAIL n/m without a colon)
python -I tools/coverage_tally.py --selftest   # PASS 6/6
python -I tools/coverage_tally.py --check      # structure valid (gate BLOCKED:
                                             #   1 unresolved UNKNOWN row, human)
python -I tools/gate_artifact_audit.py         # 147/147 VERIFIED rows cite
                                             #   concrete artifacts (2026-11-09)
python -I tools/docs_consistency.py            # 0 findings (2026-11-09)
python -I tools/audit_ui_spec.py               # 53 checks, 0 drift (2026-11-09)
python -I tools/audit_ui_labels.py             # 5 captions vs English pack (2026-11-09)
python -I tools/run_suites.py      # 215 suites, 0 failed by EXIT CODE
                                   #   (2026-11-09, ~325s, 22 environmental SKIP)
python -I tests/live_providers.py  # live sweep 2026-12-09: core Ctrl+Q path
                                   # (Google/DeepL/Bing/Yandex translate
                                   # EN<->VI) live; Google+Yandex detect
                                   # broken, MyMemory 429, Mozhi/PROMT
                                   # timeout, Naver flaky, WordReference
                                   # empty -- see tests/LIVE_RESULTS.md
```

## Provider status

| Provider | Translate | Detect | Listen | Dictionary | Status |
|----------|-----------|--------|--------|------------|--------|
| Google Translate | ✅ | ❌ | ✅ | — | translate live 2026-12-09 (EN↔VI, "Xin chào thế giới"); **detect broken — HTTP 400** (gtx 429 → dict-chrome-ex fallback) |
| Google TTS | — | — | ✅ | — | live-tested (MP3 downloads, ffprobe-verified 2026-12-09) |
| DeepL | ✅ | ✅ | — | — | **live OK** (detect + translate, 2026-10-07; re-verified translate 2026-12-09, keyless web path) |
| Microsoft (Bing) | ✅ | ✅ | — | — | **live OK** (shared jar + live data-iid; standalone tlookupv3 dict 401-walled, translate chaining unaffected; re-verified EN↔VI 2026-12-09) |
| Yandex | ✅ | ❌ | ✅ | — | translate live OK via Android variant (`srv=android` + ucid, re-verified 2026-12-09); **detect broken — returns -1 (UNKNOWN)** |
| Baidu | ❌ | ✅ | ✅ | Suggest ✅ | detect + `/sug` suggest live OK; **translate token-walled** (`/transapi` needs `acsToken` JS challenge — returns `""`); AIT endpoint needs per-session auth (995) |
| Naver (Papago) | ⚠️ | ⚠️ | ✅ | ✅ | new `/api/text/*`, `/api/tts/*`, `/api/dictionary/*` — no auth; **flaky 2026-12-09** (2× 45s timeout + 1 empty result, then all OK on re-probe) |
| Promt | ❌ | — | — | — | **unreachable 2026-12-09** — session scrape itself times out (45.7s); previously "service temporarily unavailable" |
| Youdao | ✅ | — | — | ✅ | **live OK** (`jsonapi_s` translate + `/w/` dictionary, no sign needed, 2026-10-07; re-verified 2026-12-09, output noisy with ~30 alt lines) |
| Reverso | ✅ | — | — | ⚠️ | `services/reverso.py` translate live OK 2026-12-09; dictionary path HTTP 403 now; free endpoint flapping (403/echo — port raises honestly) |
| MyMemory | ❌ | — | — | — | **429-walled 2026-12-09** (curl confirms HTTP 429 in 1.6s; in-process call burns ~60s of retries before failing) |
| Mozhi | ❌ | — | — | — | **dead/slow 2026-12-09** (timeout 15s) |
| ImTranslator | ✅ | — | — | — | ported; ASMX retired (was Google/MS wrapper — no live API left) |
| WordReference | — | — | — | ⚠️ | returns a **content-free 357-char fragment, no entry** 2026-12-09 (live suite scored it LIVE-OK only because it checks `bool(out)`) |
| Google dictionary card | — | — | — | ❌ | `google_dict.lookup` returns `""` 2026-12-09 (was "verified live" 2026-11-08) |
| Oxford Learner | — | — | — | ✅ | **live OK** |
| Multitran | — | — | — | ✅ | **live OK** (anchor-table slice fix, 2026-10-07) |
| Babylon translate | ✅ | — | — | — | ported 1:1 (ID 13, JSONP); endpoint SSL dead (server retired) |
| Babylon Dictionary | — | — | — | ✅ | ported (ID 20); dict TLS-handshake-fail (server retired) |
| ABBYY Lingvo Live | — | — | — | ✅ | ported; server unstable/down 2026-11-08 (timeouts + conn resets) |
| Urban Dictionary | — | — | — | ✅ | **live OK** |
| Wikipedia | — | — | — | ✅ | **live OK** (Vector-skin fallback slice) |
| Google Search | — | — | — | ✅ | ported; JS-render + consent wall (urllib + headless both blocked) |

## Disclaimer

Clean-room reimplementation for interoperability research and education.
All provider endpoints belong to their respective owners; use at your own risk
and respect their terms of service.

## License

This project is licensed under the **Mozilla Public License 2.0 (MPL-2.0)** —
see [LICENSE](LICENSE) for the full text.

- You may fork, modify, add features, and use commercially.
- Modified MPL-covered files must keep their source available.
- Your own new files may use a different license.
- This license covers only the code written in this repo; it grants no
  rights over QTranslate itself or any third-party binaries, assets,
  keys, or data referenced for interoperability research.
