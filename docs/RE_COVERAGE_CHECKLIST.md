# RE Coverage Checklist — QTranslate 6.10.0

> Status: **PHASE A — IN PROGRESS. THIS IS THE GATE ARTIFACT.**
> The Gate (`PROJECT_VISION.md` §0) does **not** open until every in-scope item
> below is `VERIFIED` on the RE axis (or `UNRECOVERABLE` with reason + impact).
> `INFERRED` and `UNKNOWN` block the Gate.

## State dictionary (fixed — every row uses exactly one of each)

Two **independent** axes (`PROJECT_VISION.md` §7a). Each row has exactly one
**RE state** and exactly one **Port state**. Never merge them.

**RE state** — what we know about the **native** behavior:

| State | Meaning | Counts for Gate? |
|-------|---------|------------------|
| `VERIFIED` | Proven by a concrete artifact: Ghidra address **+** decompile, JS source, asset bytes, or a behavioral test. | yes |
| `INFERRED` | Reasoned from a pointer (often only `NATIVE_ARCH.md`) but not directly proven. | no → must be promoted |
| `UNKNOWN` | Not yet investigated. | no |
| `UNRECOVERABLE` | The native artifact genuinely cannot be obtained (e.g. server-side logic that no longer exists). Reason **and** impact required. | yes, with reason+impact |

**Port / product state** — state of the **Python** side (and whether the feature
can actually run):

`not-started` · `analysed` · `persisted-only` · `ported` · `behaviour-verified` · `dead:<reason>`

`persisted-only` — the port writes/persists the setting but no runtime
consumer is evidenced (added 2026-11-09 for M21; distinct from `ported`,
which implies the behavior runs).

`dead:` reason slugs (fixed vocabulary — same slugs must appear in
`COMPATIBILITY_MATRIX.md`):

| Slug | Means |
|------|-------|
| `dead:host-retired` | server/host no longer exists (or cert chain dead) |
| `dead:needs-session-token` | anti-bot session token not obtainable with urllib |
| `dead:bot-walled` | consent/401/Cloudflare wall |
| `dead:native-unavailable` | native used an OS/engine feature we don't reproduce yet |

> **Correction applied in this revision:** an endpoint that is retired or
> token-walled is **not** an `UNRECOVERABLE` RE state — the native behavior is
> still readable. It is a **`dead:<reason>` port/product state**. The earlier
> draft wrongly wrote `UNRECOVERABLE` into the Port column of several rows; that
> is fixed here. Current count: **0**. J3 (native SAPI TTS) was reclassified to
> `VERIFIED` on 2026-10-09: it is a **proven negative** about native behavior,
> not an unobtainable artifact (see §J). `UNRECOVERABLE` is reserved for a
> native artifact that genuinely cannot be obtained.

**Provenance rule:** a row sourced only to `NATIVE_ARCH.md` is `INFERRED`, not
`VERIFIED`. A document is not self-validating. Promotion requires the artifact
(Ghidra decompile + address, JS line, asset hash, or test).

**Anti-scope-creep rule:** an item is never moved out of scope to make the Gate
pass. If it cannot be recovered it becomes `UNRECOVERABLE` with reason + impact.

**Waiver rule (approved exceptions).** A row that genuinely cannot be closed by
RE may carry an explicit, **approved** exception so the Gate can account for it
**without relabelling its honest RE state**. Format: a non-empty
`WAIVER: <reason>` token added to the row's Note cell. Rules:

- The reason is **mandatory**; an empty reason is a validator error.
- A waiver is valid **only** on an `INFERRED`/`UNKNOWN` row; waiving a
  `VERIFIED`/`UNRECOVERABLE` row is an error.
- Waived rows are reported **separately** and are **never** counted as
  `VERIFIED` — a waiver is not RE evidence.
- The validator **never assigns** a waiver; waivers exist only if a human adds
  them here (with approval recorded). Absent a valid waiver, an
  `INFERRED`/`UNKNOWN` row blocks the Gate.
- The tool supports this (`--selftest` covers it). **No waiver is currently
  assigned.** As of 2026-10-09 only **1** row is unresolved (`G9`), so the Gate
  stays `BLOCKED (1)`. (Earlier revisions said "5 open rows" — superseded.)

**Tooling:** Ghidra database loaded (~7946 functions). Promote
`FUN_004xxxxx` rows with `decompile_function_by_address`.

## Enumeration evidence (what the inventory granularity is based on)

Directly `ls`-ed on `C:\Program Files (x86)\QTranslate\` + `%APPDATA%`:

| Source | Count found on disk | Group | Granularity decision |
|--------|---------------------|-------|----------------------|
| `Services/*/` | **19** folders + `Common.js` | E | one item **per service** |
| `Plugins/History/*.js` | **4** | I | one item **per exporter** |
| `Themes/*.json` | **8** | N | **one group item** (N2) — themes are data, 8 files differ only in values |
| `Locales/*/` | **35** | O | **one group item** (O2) — 35 packs share one loader/format |
| `Resources/` | 1 (`XdxfArticle.xslt`) | H | covered by H3 |
| `Options.json` sections | **20** | M | one item **per section** |

Most granular where behavior differs (services, exporters, Options sections);
grouped where only data values differ (themes, locales). This closes the P2
"coverage completeness" sweeps of `Options.json`, `Services/`, `Plugins/`,
`Themes/`, `Locales/`.

## Coverage summary

> **Auto-generated by `tools/coverage_tally.py` from the tables below — do not
> edit by hand.** The tally is derived, so header counts cannot drift from rows.

<!-- TALLY:START -->
**Total items: 152**

| RE state (native) | Count | | Port state (Python) | Count |
|---|---|---|---|---|
| VERIFIED | 151 | | not-started | 2 |
| INFERRED |  | | analysed | 1 |
| UNKNOWN | 1 | | persisted-only | 1 |
| UNRECOVERABLE |  | | ported | 125 |
|  |  | | behaviour-verified | 14 |
|  |  | | dead:* | 9 |

| Group | Items |
|---|---|
| A | 9 |
| B | 6 |
| C | 10 |
| D | 11 |
| E | 22 |
| F | 13 |
| G | 9 |
| H | 8 |
| I | 9 |
| J | 7 |
| K | 4 |
| L | 4 |
| M | 23 |
| N | 4 |
| O | 4 |
| P | 3 |
| Q | 3 |
| R | 3 |

**Gate status: BLOCKED** — 1 rows still `INFERRED`/`UNKNOWN` without a valid waiver.
<!-- TALLY:END -->

---

## A. Startup · window · message loop

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| A1 WinMain/AppInit | `FUN_00435005`: builds app object (`FUN_0043C5D0`), parses `GetCommandLineW()` (`FUN_0043CD68`), single-instance `FUN_00435175`, `CoInitializeEx(…,2)` (STA) → `FUN_004350B8` | VERIFIED | ported | STA; `main` `qtranslate/qt/app.py` (the Qt entry point) |
| A2 Single-instance guard | `FUN_00435175`: switch `L"allow-multiple-instances"` (`FUN_0043CA85`); else `FindWindowW(L"QTranslate_ApplicationWindow")` + `PostMessage(0x111,0x8009)` to activate existing | VERIFIED | ported | 2nd launch focuses existing window |
| A3 Message loop | `FUN_00455061`: `GetMessageW` → walk PreTranslate filter array (`DAT_005491EC`) → `TranslateMessage`/`DispatchMessageW` | VERIFIED | ported | Tk mainloop |
| A4 PreTranslate chain | `FUN_004551D6`: registers a filter into the array (`DAT_005491EC`/`F0`/`F4`, grow ×2) | VERIFIED | ported | filter registrar, not routing |
| A5 Window tree ctor | `FUN_00416470`: builds `windows::ApplicationWindow` embedding `KeyboardWindow`, `WindowPopupIcons`, `ProgressWindow`, `LayoutIndicatorWindow`, `WorkerThread`, `common::HistoryAutosaver` | VERIFIED | ported | App + popup + subwindows |
| A6 Main window proc | `FUN_00411DEB` (MainWindow WndProc): `0x110` init, `2` destroy, `0x111` command, `0x4E` notify, `0xF` paint, `0x20A` mousewheel | VERIFIED | ported | RichEdit50W via msftedit |
| A7 WINDOWPLACEMENT restore | `FUN_00422DDD`: `GetWindowPlacement` (length 0x2C), `showCmd=5` if iconic, `flags\|=0x10`; saved/loaded via Options `Window*Placement` keys (`FUN_0045869F` +0x20/+0x4C/+0x78/+0xA4/+0xD0/+0xFC) | VERIFIED | ported | `qtranslate/placement.py` (moved out of app.py 2026-10-15) |
| A8 Startup pretranslate seed | `FUN_00455024`: finds a registered filter by pointer in `DAT_005491EC` and removes it (`FUN_004552DC` = unregister); the message loop from A3 uses this array for pretranslate | VERIFIED | ported | filter register/unregister |
| A9 Command-line args override | `FUN_00435005` parses `GetCommandLineW()` via `FUN_0043CD68` into a switch container; `FUN_0043CA85` queries switches (e.g. `allow-multiple-instances`) | VERIFIED | ported | **resolved from A2 trace** (switch `--key` model) |

### B — evidence: hotkey dispatch → task creation

`FUN_0041786B` is the **hotkey/key handler** (calls `GetGUIThreadInfo`, maps the
modifier VK to the packed 4-bit mask: Ctrl 0x11→2, Shift 0x10→4, Alt 0x12→1,
Win 0x5B/0x5C→8), then `FUN_00417DCE(entry, table)` against a list of bound
hotkeys, creating the matching **task object** per action:
`TaskShowMainWindow`, `TaskShowPopupWindow`, `TaskDictionary`,
`TaskListenText`, `TaskConvertTextLayout`, `TaskCopyTranslation`,
`TaskReplaceSelection`, `TaskTranslateClipboard` (RTTI-verified vftables). This
single function links group B (hotkey) to group D (orchestration) and the
exclusions check (`FUN_004631DE`/`FUN_004630C5`).

## B. Hotkeys

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| B1 17 global hotkeys register | `FUN_00405A17`: `RegisterHotKey(hwnd, id=word, mods=(word>>8)&0xF, vk=word&0xFF)`; pushes `id` into a list on success | VERIFIED | ported | `qtranslate/qt/hotkeys.py` `install()`; codec in `config.hotkey_combo` |
| B2 Hotkey decode | `config.decode_hotkey` + smoke vectors | VERIFIED | ported | id=low byte, mods=(word>>8)&0xF. Artifact: `tests/regress_hotkey_decode.py` (10 assertions) pins the byte layout |
| B3 Hotkey display string | `FUN_00403B48`: `"Double "` if bit15, then Ctrl(`FUN_00403D3C` 0x11)/Shift(0x10)/Alt(0x12)/Win, joined `" + "` (0x2B0020), then VK name — matches `config.format_hotkey` | VERIFIED | ported | "Double Ctrl + Q" |
| B4 Hotkey dispatch + double-press | `FUN_0041786B` handler (`GetGUIThreadInfo`, mod mask) → `FUN_00417DCE(entry, table)` → task objects; double-press via the packed-mask (bit15) | VERIFIED | ported | see B evidence. **2026-11 update (qt-xzg):** the DOUBLE-PRESS gesture is now DETECTED — `qt/hotkeys.py::DoubleCtrlDetector` ports .tmp's `DoubleCtrlDetector` state machine and is fed by the CGEventTap key observer (`macos_tap.set_key_observer`, flagsChanged→ctrl/other edges) or a `keyboard.hook` listener off-darwin; `HotKeyMainWindow=0x8000` fires `show_main_window` on a genuine double-tap only. Pinned by `tests/regress_double_ctrl.py`. Carbon-only fallback leaves it unbound (documented degradation) |
| B5 HotKeyCtrl capture | `FUN_00408456` (subclass/init ctor, style bits 2/4/8) + `FUN_0040AA88` (key handler): `GetKeyState` for Ctrl/Shift/Alt/Win; Del/Backspace/Enter/Esc clear; otherwise pack via `FUN_0040ABC3`; **double-press** if same key within `SetTimer(GetDoubleClickTime())` → sets bit15 (`0x8000`) | VERIFIED | ported | rebind UI + double-press capture. **2026-11-08:** the capture half is now ported too — `qt/options/hotkeys.py` records chords into the same `(mods<<8)|vk` packing, an identical chord repeated inside a 500 ms window re-saves with bit15 (native's `GetDoubleClickTime` path), and on the Show-main-window row two Ctrl taps inside the `DoubleCtrlDetector` threshold save the bare `0x8000`. The bit15 display half is ported (`format_hotkey` "Double …", plus the "Double Ctrl" row label in `_binding_label`) and the DETECTION half by `qt/hotkeys.py::DoubleCtrlDetector` + tap/`keyboard.hook` feed. Pinned by `tests/regress_hotkey_recorder.py` + `tests/regress_double_ctrl.py` |
| B6 In-window keys | `FUN_0042DC18` binds menu `0x8051` ("Reset") with accelerator string `L"Shift+Esc"` (`0051F43C`); RT_ACCELERATOR id 3 exists in `.rsrc` type dir 9 | VERIFIED | ported | menu-accelerator wiring confirmed; per-key global table parse not needed |

## C. Capture

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| C1 Capture dispatcher (mode 1/2/3) | `FUN_004052E4` switches on `this+8` (capture **source**, not `General.MouseMode`): mode 1 = copy `this+0xC` out (`FUN_0041B872` trims it first); mode 2 = `FUN_004543C6` else `FUN_00404901` (OLEACC); mode 3 = `FUN_0043BEB2` (clipboard). Fill half = `FUN_0040558F` (same `this+8`/`this+0xC`, mode 0 copies task-supplied text in). `General.MouseMode` is `DAT_005493F8` (`FUN_004183BD`). | VERIFIED | ported | re-read 2026-10-15 (`docs/review/MODE1_CAPTURE_SOURCE_2026-10-15.md`); `FUN_0041B872` is a trim helper, not the copy |
| C2 Mode 1 reuse-text | `FUN_004052E4` mode 1 copies the buffer filled by `FUN_0040558F` mode 0 (task-supplied text); `FUN_0041B872` only trims it | VERIFIED | ported | "supplied" = text the task struct carried in, not a previous capture |
| C3 Mode 2 mouse (OLEACC) | `FUN_00404901`: `GetCursorPos`→`AccessibleObjectFromPoint`→`get_accName` (else `get_accValue`) | VERIFIED | ported | **implemented 2026-10-10:** `mouse_capture.cursor_text()` (OLEACC name→value) + the Qt view routes mode 2 through `_capture_selection()`, clipboard fallback on an empty read. `tests/regress_mouse_capture.py` (34) |
| C4 Mode 3 clipboard viewer | `FUN_0043EBE0`: registers `QTranslateClipboardWindowClass` (`RegisterClassExW`+`CreateWindowExW`) as a clipboard viewer; read `FUN_0043BEB2`/open `FUN_0043BE07` | VERIFIED | ported | `qtranslate/clipboard.py` + `qtranslate/qt/app.py` `_clipboard_text` |
| C5 Clipboard copy + synth | `FUN_004543C6`→`FUN_0043BF30` reads clipboard; `FUN_0043BD5C` synthesizes the copy | VERIFIED | ported | keyboard.send |
| C6 Clipboard write-back | `FUN_0043BE56`: `FUN_0043BE07`(open)→`EmptyClipboard()`→`SetClipboardData(0xD=CF_UNICODETEXT, hmem)`; `hmem` from `FUN_0043C137` | VERIFIED | ported | replace path |
| C7 Capture exclusions | `FUN_004631DE`: foreground-class from `FUN_00450C50`, skips `QTranslate_HotKeyControl`, matches Disabled/Enabled list vs `FUN_004470B7` (wcsicmp) | VERIFIED | ported | exclusions.py |
| C8 RawInput mouse | `FUN_00417E4E`: `GetRawInputData` → normalize to `0x201`/`0x202` using `GetSystemMetrics(0x17)` handedness → `FUN_004193F6` | VERIFIED | ported |  **implemented 2026-10-10, mechanism substituted:** native uses **RawInput**; the port uses `WH_MOUSE_LL` because `SetWindowsHookExW` has 0 native callers and RawInput has no cross-platform path. **2026-10-21: the handedness rule is ported 1:1 as a pure function** (`mouse_capture.normalize_raw_button()`, 18 assertions) but the *hook* deliberately does NOT apply it: Windows applies the swap when a raw button byte becomes a window *message*, and RawInput sits below that layer -- so `WH_MOUSE_LL`, whose `wParam` **is** the message, already reports the primary button as `WM_LBUTTONDOWN`. The previous code double-swapped, so a left-handed user's trigger could **never fire**; that is fixed. The own-window skip now works (it compared a handle from a throwaway `Tk()` that could never match) and the exclusion list is consulted against the window **under the cursor**, as native does (`FUN_004193F6` -> `FUN_004631DE`), not only the foreground window. `tests/regress_mouse_capture_c8.py` (56) + `tests/regress_mouse_capture.py` (41) |
| C9 Click-to-capture | `FUN_004193F6`: down-hit-test (`FUN_00450DD2`) + exclusion + region `PtInRect`/`IntersectRect`; up posts WM_APP `0x8064`/`0x8069` to the main window (`PostMessageW(hwnd,0x8064/0x8069,0,0)`) | VERIFIED | ported | **RE-clarified 2026-10-09:** `0x8064`/`0x8069` here are posted to the app's own main window, whose WndProc `FUN_00415EED` routes **both** to the mouse-selection handler `FUN_004183bd` (fires `TaskShowIcons`/`TaskShowPopupWindow` per `MouseMode` 0/1/2 when `MouseModeOn`+0x1838 is set). The menu-command ids that happen to share these numbers (`0x8064`=Show-middle-pane, `0x8069`=Ctrl+Left service-prev, in `FUN_0042DF28` accel table) are a **different message class** — no conflict; the earlier row note was ambiguous |
| C10 Cursor-hook / mouse icon | **Corrected 2026-10-10 (evidence: `docs/review/C3_C8_C10_MOUSE_2026-10-10.md`).** The mouse-selection chain `FUN_00417E4E`(RawInput)→`FUN_004193F6`(click capture)→`FUN_00404901`(OLEACC text) contains **no** `SetCursor`, `LoadCursorW` or cursor-icon rendering — the earlier blanket "no SetCursor anywhere, only wndclass cursors" is **too strong** and is withdrawn: `SetCursor` has 14 callers and `LoadCursorW` 12, all clustered in the dialog/overlay region (`0x4373xx`/`0x50d4xx`, incl. the K2 capture overlay `FUN_004377CB`), never in the capture chain. Cursor changes there belong to dialog/window-class and overlay code. `SetWindowsHookExW`: 0 callers | VERIFIED | not-started | **supported claim narrowed** to "no cursor change on the capture path". The CHANGELOG-origin "cursor-hook mouse icon" is our-port absence, not a native feature; the port's `WH_MOUSE_LL` is a recorded mechanism substitution. **Row stays `not-started` deliberately:** the narrowed claim is a *proven negative about native*, so there is nothing to port. `not-started` here means "no feature to build", not "unfinished work" |

## D. Orchestration

> **Verified across passes 1–3** (Ghidra, `QTranslate.exe` 6.10.0, string
> `"6.10.0"` @ `00522758`). Decompiles read: `FUN_00404A12`, `FUN_0045CEDE`,
> `FUN_0045CC50`, `FUN_0045F6C1`, `FUN_0045F609`, `FUN_00465669`,
> `FUN_0045FDE8`, `FUN_00460354`, `FUN_00460467`, `FUN_00460580`,
> `FUN_004606BA`, `FUN_0040FB54`, `FUN_0045DAF5`, `FUN_0045AFDD`,
> `FUN_00405142`, `FUN_00414904`, `FUN_0045FD6D`, `FUN_0040A3A1`,
> `FUN_00465E36`, `FUN_0046021C`.
> Two label tensions are recorded, not silently "corrected". Struct + loop
> semantics are now resolved (pass 3); one uncertainty remains and is owned by
> group F (`services::Script` identity).

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| D1 Orchestrator dispatch | `FUN_00404A12` decompile: pick → seed → `FUN_004606BA` → `FUN_00460354`; caps gate `(*(in_EAX+4)&1)`; second entrance `FUN_0045FD6D` | VERIFIED | ported | entry struct resolved in pass 3 (see below); **2026-10-15:** the `AlwaysDetectLanguage` flag is `DAT_0054941f` (nav-menu 0x808e, `FUN_0042DC18`/`FUN_00430C52`), packed into `FUN_004606BA`'s `param_2` — `!= 0` forces detect (`FUN_0045FDE8`) even for a concrete source. `DAT_005494e6` is **RemoveLineBreaks** (drives `FUN_004046D6`), NOT the detect flag |
| D2 Service picker | `FUN_0045CEDE` = head of ordered set (`FUN_0045AFDD` bounds-check); `FUN_0045CC50` = by-id via `FUN_0045DAF5`→`FUN_0045DE73` map | VERIFIED | ported | head means "first in `ServicesOrder`" |
| D3 Executor / req loop | `FUN_00460354` (build→fetch→parse loop: `FUN_00460467`+`FUN_00460580`, no queue) + `FUN_00460467` (build+fetch) | VERIFIED | ported | **label tension:** `NATIVE_ARCH.md:1592` calls `FUN_0045F6C1` "task executor"; decompile shows it seeds options/tokens only (see D-uncertain #1) |
| D4 serviceHeader → caps | `FUN_00465669` reads IDispatch `name`/`info`/`capabilities`(+id), `VariantChangeType(…,0x16=VT_I4)` | VERIFIED | ported | caps bitmask common.py:23 |
| D5 Detect req/resp | `FUN_0045FDE8` (only if `caps&2`) → `FUN_0046009D` (req) + `FUN_0046021C` (resp) | VERIFIED | ported | detect_language `registry.detect_language` |
| D6 Translate req/resp | `FUN_00460467`→`FUN_00465D82` (req); `FUN_00460580`→`FUN_00465E36` (resp) | VERIFIED | ported | method==1 branch |
| D7 Dictionary req/resp | `FUN_00460467`→`FUN_00465EF7` (req); `FUN_00460580`→`FUN_00465FAB` (resp) | VERIFIED | ported | method==8 branch |
| D8 curl fetch / GET / POST | `FUN_00460467`→`FUN_00460006` (fetch), then `FUN_0045BCED` (GET) / `FUN_0045BF7D` (POST) | VERIFIED | ported | session._net_open |
| D9 Back-translation | `FUN_004606BA`: detect-if-needed (`FUN_0045FDE8`), swap langs via `FUN_0045FF70`, defaults `DAT_00549438/43c` (runtime UI lang state, not consts) | VERIFIED | ported | flag-gated |
| D10 Request/response loop (mislabeled "detect retry") | `FUN_00460354` decompile: build→fetch→parse loop (`FUN_00460467`+`FUN_00460580`), **no detect inside**; called from `FUN_00404A12`/`FUN_0045FF04`/`FUN_0045FD6D` after back-translation fails; returns `6` when the final result is empty | VERIFIED | ported | **native behavior of the loop is understood**; the label "detect-retry" is unsupported (recorded tension vs `NATIVE_ARCH.md:463`) |
| D11 Options bridge | `FUN_0045F6C1` per-service seed → `FUN_00465A92` (Options setter) into `services::UtilsDispatch` (`FUN_0045F609`) | VERIFIED | ported | add_option |

### D findings — dependency graph (from decompile, this pass)

```
FUN_00404A12  (orchestrator: pick -> seed -> translate/backtrans/detect)
 ├─ param_2 == 0 ? FUN_0045CEDE()          # head of ServicesOrder
 │                : FUN_0045CC50(id)       # by-id
 │                   ├─ FUN_0045AFDD(...)  # bounds-checked vector index (head)
 │                   └─ FUN_0045DAF5(...)  # map lookup -> FUN_0045DE73
 ├─ caps gate: (*(service+4) & 1)          # TRANSLATE bit, else bail
 ├─ FUN_0045F609(ctx)   # ctor: services::Script + services::UtilsDispatch
 ├─ FUN_0045F6C1(ctx, service, 1)          # PER-SERVICE OPTION/TOKEN SEED
 │     ├─ FUN_0043B777 / FUN_0043B8CE / FUN_0043B9BE  # invoke JS fns:
 │     │     "usesAutoDetectCode"(VT_BOOL), "codeFromLanguage"(2..0x4c)
 │     ├─ FUN_00465A92(ctx,"LanguageCode"/"PreferredDomain"/...)  # setOption
 │     ├─ if service.id == 5  -> SeedCtx(FUN_0045E68F) -> "BingCookie/Token/Key"
 │     ├─ if service.id == 0xc-> SeedCtx(FUN_0045EFC6) -> "PromtCookie/Xsrf/Paft"
 │     ├─ if service.id == 0x1c->SeedCtx(FUN_0045E24E) -> "BaiduCookie/Token/Gtk"
 │     ├─ if service.id == 0xb-> "YandexAppId" (FUN_0045EC8D)
 │     └─ else (1/10) -> "GoogleTkk" = FUN_0040FB54()   # parses /translate_a/element.js
 ├─ FUN_004606BA(ctx, entry, do_backtrans) # back-translation + detect-if-needed
 │     └─ FUN_0045FDE8(ctx,..) : detect (caps&2) -> FUN_0046009D + FUN_0046021C
 ├─ on fail -> FUN_00460354(ctx,1,entry)   # request/response LOOP
 │     └─ FUN_00460467 -> [method==1: FUN_00465D82 req] [==8: FUN_00465EF7]
 │                         -> FUN_00460006 fetch
 │                         -> FUN_0045BCED GET | FUN_0045BF7D POST
 │        FUN_00460580 -> [method==1: FUN_00465E36 resp] [==8: FUN_00465FAB]
 └─ FUN_00465669(service)  # caps tuple: JS name/info/capabilities (+id)
```

### D evidence — what each artifact proves

- **D1** `FUN_00404A12`: explicit branch `param_2==0 → FUN_0045CEDE else FUN_0045CC50`;
  caps gate `(*service+4)&1`; then `FUN_004606BA`; on failure `FUN_00460354`.
  This is the pick→(seed)→translate→(back-trans/detect) control flow.
- **D2** `FUN_0045CEDE` returns `FUN_0045CC50(*FUN_0045AFDD(&DAT_005495c0,0))` = id of
  element 0 of the ordered set = **first in `ServicesOrder`**. `FUN_0045CC50` →
  `FUN_0045DAF5`→`FUN_0045DE73` = **id→service lookup**.
- **D4** `FUN_00465669`: calls `FUN_004661d1(service, L"name"/L"info"/L"capabilities")`
  and coerces with `VariantChangeType(...,0x16=VT_I4)` → caps tuple. Proves
  capabilities come from the **JS service object**, not a native table.
- **D5** `FUN_0045FDE8`: `if ((*(entry+0x10)>>1 & 1) != 0)` = caps&2; calls
  `FUN_0046009D` (detect request) then `FUN_0046021C` (detect response).
- **D6/D7/D8** `FUN_00460467`: `param_2==1`→`FUN_00465D82` (translate req);
  `param_2==8`→`FUN_00465EF7` (dict req); then `FUN_00460006` (fetch); then
  `FUN_0045BCED` (GET, method 1) / `FUN_0045BF7D` (POST, method 2).
  `FUN_00460580`: `param_2==1`→`FUN_00465E36` (translate resp); `==8`→`FUN_00465FAB`.
- **D9** `FUN_004606BA`: calls `FUN_0045FDE8` (detect), swaps `entry+8`/`entry+0x10`
  via `FUN_0045FF70`, uses the runtime UI language state `DAT_00549438`/`DAT_0054943c`
  as the from/to default (not constants).
- **D11** `FUN_0045F6C1` sets JS options via `FUN_00465A92` (Options setter) —
  and the host (`FUN_0045F609` ctor) contains `services::UtilsDispatch::vftable`
  and `services::Script::vftable`, plus registers the `"Utils"` dispatch.

### D — label tensions (recorded, not silently corrected)

1. **`FUN_0045F6C1` label tension (do not silently "correct").** The decompile
   shows it constructs a **fresh** context (`FUN_0045F609` ctor) and seeds
   options/tokens per service id, returning 0/2/0xb. Yet `NATIVE_ARCH.md:1592`
   calls it "task executor" and `:1444` "Options bridge" (consistent with seed).
   These are not necessarily contradictory — its side effect (populating
   `UtilsDispatch` options) may be *how* native "executes" a service — so this is
   recorded as an **open label question**, not a verified correction. What is
   certain: option/token seeding happens here; the request/response fetch loop is
   in `FUN_00460354`.
2. **`FUN_00460354` label.** `NATIVE_ARCH.md:463` calls it a "detect-retry loop".
   Pass 3 decompile settles it: it is a **build→fetch→parse loop over one
   response frame** (no queue, no detect call) — see pass 3 below. The
   "detect-retry" label is unsupported; the loop's native behavior is
   understood, so D10 is `VERIFIED` **as "request/response loop"** (the label is
   recorded as a tension, not a gap).

### D — uncertainty resolution (pass 2, decompile evidence)

Additional functions read this pass: `FUN_00405142`, `FUN_00414904`,
`FUN_0045FD6D`, `FUN_0040A3A1`. Resolutions:

- **[resolved] Entry struct** (`param_1`) — pass 3 restatement, with the earlier
  `entry[3]`/`entry+3` contradiction fixed. **`entry[3]` and `entry+3` are the
  same CString at offset 0x0c** — both names were mine; the earlier label
  "`entry[3]`=target language" and "`entry[3]`=output/definition" described one
  slot with two wrong/duplicate names. Evidence-backed layout:

  | Offset | Field | Evidence |
  |--------|-------|----------|
  | `+0x00` | job/context handle (dword) | `FUN_00404A12` `*param_1 = *(local_78+4)` |
  | `+0x04` | **source CString** (`entry[1]`) | `FUN_00405142` `param_1[1]`, len at `-0xc` |
  | `+0x08` | source lang (dword, `entry[2]`) | callers set `entry[2]=DAT_005493e8` |
  | `+0x0c` | **output CString** (`entry[3]`==`entry+3`) | `FUN_00401ec9(entry+3, entry+1)` copies source→out; `FUN_00460354` tests `*(entry+3-0xc)` for empty (code 6) |
  | `+0x10` | target lang (dword, `entry[4]`) | callers set `entry[4]=DAT_005493ec`; `FUN_004606BA` swaps `+8`↔`+0x10` |
  | `+0x14` | detected-lang CString (`entry+5`) | `FUN_00460580` `FUN_00402366(entry+0x14,…)`; cleared by `FUN_00404A12` `FUN_004033fc(entry+5)` |

  Word index = byte offset / 4 (`entry[3]`==`entry+3`==0x0c, `entry+5`==0x14).
  The CString fields (`+0x04` src, `+0x0c` out, `+0x14` detected) are 4-byte
  MFC/ATL pointers; the language fields (`+0x08`, `+0x10`) are dwords and form
  the source→target pair. **Correction logged:** an earlier draft said
  `+0x00`=source text and `+0x04`=non-empty guard — wrong; `+0x04` is the
  source CString and `+0x00` is a handle.
- **[resolved] `DAT_005493e8`/`DAT_00549438`/`DAT_0054943c`/`DAT_00549440` are
  NOT constants.** They are BSS (`.data`, bytes `00…`), **runtime set from the
  Options dialog combo boxes** (`FUN_0040A3A1`: reads GetDlgItem controls
  0x409/0x414/0x417/0x462/0x463/0x464 → writes `DAT_00549438/3c/40`,
  `DAT_00549404`, `DAT_0054941c/1d/1e`). They are **UI language/option state**
  (from/to/default), not compile-time literals. The earlier note "consts
  DAT_00549438/43c" in D9 is corrected.
- **[resolved] `FUN_00460354` semantics.** It is the **request→response loop**
  (`FUN_00460467` build+fetch, `FUN_00460580` parse, repeat while a buffer is
  non-empty), return `6` when the final result is empty. Its **callers** are
  `FUN_00404A12`, `FUN_0045FF04`, and `FUN_0045FD6D`. It is **not** a dedicated
  "detect retry": no detect call inside it. → D10 is `VERIFIED` as a
  **request/response loop** (translate/dict); the "detect-retry" label is
  recorded as an unsupported tension.
- **[new] Two orchestrator entrances.** `FUN_00404A12` (entry-first; builds its
  own context via `FUN_0045F609`) and `FUN_0045FD6D(this,entry,flags)`
  (context-first; `this+0x4c` = service) run the **same** core:
  caps gate → detect-if-needed (`FUN_004606BA`) → `FUN_00460354`.
  `FUN_00405142` is referenced from a **vtable** (`0051e5d0` DATA) → it is a
  **task handler** (this is the "task pipeline" entry). Note `FUN_0045FD6D`
  returns `8` cleanly for a non-TRANSLATE service, whereas `FUN_00404A12`'s
  `iVar1=8` is then overwritten (branch quirk retained in the decompile).
- **[resolved] Return codes** (observed, best-effort meaning):
  `0`=success · `2`=null/invalid entry · `8`=service lacks TRANSLATE cap
  (`caps&1==0`) · `0xb`=JS request-builder false · `5`=HTTP GET/POST transport
  failure · `4`=request pre-condition · `6`=empty final result · `0xc`=detect
  failed in backtrans · `0xd`=set-language failed · `0xe`=language validation
  failed. (Executed as `(char)` truthiness.)

### D — pass 3 (struct widths + the `FUN_00460354` loop) — decompile evidence

- **[resolved] `FUN_00460354` is a terminating build→fetch→parse loop, not a queue.**
  `FUN_00460467` runs once outside the loop (initial request build+fetch), then
  the do/while repeats `FUN_00460467`+`FUN_00460580` while a termination field is
  non-zero (`*(local_18-0xc)!=0`), yielding to `6` (empty result) / `0xd` / `0xe`.
  The "load" side is `FUN_004601ad`/`FUN_004601ec` (a request object), **not a
  queue**; the response is written into the entry by `FUN_00460580`
  (`FUN_00402366(entry+0x14,…)` CString assign). No enqueue/dequeue exists; the
  phrase "queue" in the earlier note was a misreading. → confirms D10 is not a
  detect-retry (no detect anywhere in the loop).
- **[resolved] CString vs int widths** (`FUN_00465E36`/`FUN_00460580` evidence):
  the language pair `entry+8`/`entry+0x10` are **dwords** (source/target, set by
  callers from UI state); the **CString fields are `entry+4` (source),
  `entry+0xc` (output) and `entry+0x14` (detected language)**. This **corrects**
  the pass-2 line "`entry[2]`=source lang, `entry[4]`=detected lang" — 0x08/0x10
  are the language pair (source/target), and 0x14 is the detected language.
- **[still open → group F]** whether `services::Script` is the `IActiveScript`
  host; the return-code → user-facing error mapping; the exact JS method names
  invoked at each stage. Deferred to F by design.

**Uncertainty status for D: 1 open item** (`services::Script` identity, owned by
F) + 1 label tension (`FUN_0045F6C1`, documented). No D row is promoted by pass 3.
3. **`FUN_0040FB54` = Google tkk provider.** It builds a URL from
   `L"/translate_a/element.js"`; it is the source of `Options.GoogleTkk`. This
   makes **E21** (`refresh_tkk`) partially understood, but the HTTP fetch of that
   URL is not in this function — the tkk *parse* path is still unconfirmed.
4. **Entry struct `param_1`** (fields +0x4 src, +0x8 tgt, +0x10 detected,
   +0x14 output) is inferred from field usage, not confirmed by a struct/ctor.
5. **Return codes** 2 / 0xb / 0xc / 0xd / 0xe are observed; their full meaning is
   not enumerated. `2` = invalid service/null; others pending.
6. **`services::Script` / `services::UtilsDispatch`**: RTTI confirmed as types;
   whether `Script` is the IActiveScript *host* (ties to group F) is inferred.



## E. Services (`Services/` — one item per folder + shared Common.js)

Enumerated directly from `C:\Program Files (x86)\QTranslate\Services\` (**19
folders** + `Common.js`). Earlier draft merged 8 dict services into one row —
that undercounted the inventory; fixed here.

| Item (SERVICE_ID) | Native evidence (artifact) | RE state | Port state | Note |
|-------------------|----------------------------|----------|------------|------|
| E1 Common.js (shared framework) | `Services/Common.js` | VERIFIED | ported | ported 1:1 → `common.py`. **2026-10-16: `removeAttributes`' pattern was wrong** — a Python raw string with `\\.` where native's regex is `\.` (escaped dot, not backslash-any). Diverged only on a backslash-quote inside a quoted value (`<a href="a\"b">t</a>`: native `<ab">t</a>`, port `<a>t</a>`), so it survived every earlier vector test. Fixed and pinned by `tests/regress_reg_exp_patterns.py` (12), which reads the pattern out of the recovered JS and captures the port's from the call it actually makes. `trim_string`/`strip_html`/`remove_empty_lines`/`string_find_sub`/`update_html_links` then differentially fuzzed over 150,060 inputs against a model transcribed from the JS (`tests/regress_common_fuzz.py`) — zero divergences |
| E2 Google Translate (1) | `Services/Google Translate/Service.js` | VERIFIED | behaviour-verified | tk()+gtx; live Win |
| E3 Microsoft Translator (5) | `Services/Microsoft Translator/Service.js` | VERIFIED | behaviour-verified | shared cookie jar; live Win. **Documented port-side divergence, recorded 2026-10-16:** the port's `_service_request` body carries `&tryFetchingGenderDebiasedTranslations=true`, which native's recovered body does **not** have (native: `text={}&fromLang={}&to={}&token={}&key={}`). This is a deliberate live fix — Bing hardened after the 6.10 JS shipped — and is documented in the docstring, not silently; pinned by `tests/regress_microsoft_request.py`. Native's detect chain (`serviceDetectLanguageRequest` → `serviceRequest` → `getResponseObj(a)` → `getSourceLanguage(a)`) and all three `getSourceLanguage` shapes (Google indexed `a[8][0][0]`, Microsoft `a.detectedLanguage.language`, DeepL keyed `a.result[b]`) match the port. **Session-scrape fixes 2026-10-16 (`tests/regress_session_markers.py`, 47):** the image spells `var params_RichTranslateHelper = [IG:"<ig>","<token>",<key>]` and `id="_paft"`/`id="_xsrf"`; this port looked for `params_AbusePreventionHelper=[(\d+),…]` and `name="aft"` — **neither exists in the image**, so both scrapes could only ever report "layout changed". It also read `key=group(1)` (the IG itself) and `token=group(2)`, i.e. the two slots swapped — invisible for eleven months because the old fixture put its numbers in the token slot. And unlike Baidu/Promt/Google it never honoured `BingCookie`/`BingToken`/`BingKey` from Options, so a saved session was ignored and re-scraped. All fixed; the provider's live state is unchanged |
| E4 DeepL (31) | `Services/DeepL/Service.js`: legacy `www2.deepl.com/jsonrpc` (`LMT_handle_jobs` translate — now returns an "update DeepL" wall; `LMT_split_into_sentences` detect, still live). **2026-11-08 re-ported to plugins/deepl-services**: official `api.deepl.com/v2` first when `General.DeeplApiKey` set, then free `oneshot-free.www.deepl.com/v1/translate` (Authorization: None, ≥2s pace, 10s backoff ×1 retry, 5000-char chunks) | VERIFIED | behaviour-verified | live: oneshot-free verified EN→VI |
| E5 Yandex (11) | `Services/Yandex/Service.js`: POST `/api/v1/tr.json/translate` (`.text.join`) + GET `/detect`; LISTEN `tts.voicetech.yandex.net`; `YandexModel` 600-char chunker; caps 7 | VERIFIED | ported | android variant; live Win. **2026-10-16: `_useDictionary` split wrong** — native is `3 >= a.split(/\s+/).length`, and JS `split(/\s+/)` keeps the empty member that leading/trailing whitespace produces, so `"   a b c"` has 4 members and native rejects it. The port's `str.split()` collapsed the run, saw 3 members, and took the dictionary branch native does not take. Fixed to `re.split(r"\s+", text)` and pinned for 14 probes in `tests/regress_translate_response_chain.py` (45) |
| E6 Naver/Papago (30) | `Services/Naver/Service.js`: POST `papago.naver.com/apis/{n2mt\|nsmt}/translate` + `/apis/langs/dect`; `buildAuthData()` HMAC-MD5 (key `v1.6.5_956d74858f`); caps TRANSLATE\|DETECT | VERIFIED | behaviour-verified | new API; live Win |
| E7 Baidu (28) | `Services/Baidu/Service.js`: POST `/v2transapi` (`sign(b,GoogleTkk)`+`BaiduToken`+`BaiduCookie`), `/langdetect`, LISTEN `tts.baidu.com`; caps 7 | VERIFIED | dead:needs-session-token | detect live. **2026-10-16:** the port read `Options.BaiduGtk`/`BaiduToken` but nothing ever FILLED them, so every request signed with the `0.0` seed — the port had no scraper for a page native definitely scrapes (`.rdata` carries `http://fanyi.baidu.com`, `BAIDUID`, and the page markers `token: '` / `gtk = '`). `session.baidu_session()` now does it and `baidu.translate` calls it when the seed is still default; pinned in `tests/regress_session.py` (24) + `tests/regress_session_markers.py` (51). The provider stays `dead:needs-session-token` — the scrape is wired and evidence-backed, but the endpoint's live acceptance still needs a real session |
| E8 Promt (12) | `Services/Promt/Service.js`: POST `/api/getTranslation` (`ghcs`/`ghcd` + `PromtPaft`/`Cookie`/`Xsrf`); caps TRANSLATE | VERIFIED | dead:needs-session-token | needs paft |
| E9 Youdao (26) | `Services/youdao/Service.js`: POST `fanyi.youdao.com/translate_o` (`md5` salt sign) + GET `dict.youdao.com/w/<q>`; caps 9 | VERIFIED | ported | translate_web live Win |
| E10 Babylon (13) | `Services/Babylon/Service.js`: GET `translation.babylon-software.com/translate/babylon.php` JSONP; caps TRANSLATE | VERIFIED | dead:host-retired | host dead |
| E11 Babylon Dictionary (20) | `Services/Babylon Dictionary/Service.js`: POST `dictionary.babylon-software.com/ajax.php`; caps DICTIONARY | VERIFIED | dead:host-retired | TLS handshake fail |
| E12 ImTranslator (18) | `Services/ImTranslator/Service.js`: GET `imtranslator.net/translation/dictionary/DicService.asmx/lookup`; caps DICTIONARY | VERIFIED | dead:host-retired | endpoint gone |
| E13 Reverso (22) | `Services/Reverso/Service.js`: GET `dictionary.reverso.net/<src>-<dst>/<q>`; caps **DICTIONARY** (id 22) | VERIFIED | behaviour-verified | **note: Service.js is dictionary-only; translate is our added API** |
| E14 ABBYY Lingvo Live (25) | `Services/ABBYY Lingvo Live/Service.js`: GET `lingvolive.com/{ui}/translate/{src}-{dst}/{q}`; caps DICTIONARY | VERIFIED | behaviour-verified | live Win |
| E15 Multitran (17) | `Services/Multitran/Service.js`: GET `multitran.com/m.exe?l1=&l2=&s=`; caps DICTIONARY | VERIFIED | behaviour-verified | live Win |
| E16 Oxford Learner (29) | `Services/Oxford Learner Dictionary/Service.js`: GET `oxfordlearnersdictionaries.com/search/english/?q=`; caps DICTIONARY | VERIFIED | behaviour-verified | live Win |
| E17 Urban Dictionary (24) | `Services/Urban Dictionary/Service.js`: GET `urbandictionary.com/define.php?term=`; caps DICTIONARY | VERIFIED | behaviour-verified | live Win |
| E18 Wikipedia (14) | `Services/Wikipedia/Service.js`: GET `{lang}.m.wikipedia.org/wiki/<q>`; caps DICTIONARY | VERIFIED | behaviour-verified | live Win |
| E19 WordReference (19) | `Services/WordReference/Service.js`: GET `wordreference.com/<src><dst>/<q>`; caps DICTIONARY | VERIFIED | behaviour-verified | headless Win |
| E20 Google Search (10) | `Services/Google Search/Service.js`: GET `google.com/search?q=` (`stringFindSub` main→footer); caps DICTIONARY | VERIFIED | dead:bot-walled | JS+consent blocked |
| E21 Google `refresh_tkk()` | `FUN_0040FB54` + `FUN_0040FEC9`: GET `https://translate.google.<domain>` (cp `0xFDE9`), then `CString::Find` + substring-extract between two markers = tkk parse. **Binary-verified 2026-10-10** from the recovered image (`docs/review/artifacts/QTranslate.6.10.0.exe`): marker literals in the wide-string table @`0x51d57c` `"_ctkk='"`, @`0x51d58c` `"';"`, @`0x51d5c4` `"TKK='"`, path `/translate_a/element.js`; decompile shows the alternate-marker retry after an empty primary slice and an hourly refresh guard | VERIFIED | behaviour-verified | **ported + binary-matched**: `_tkk_slice()` implements both marker pairs with the native empty-result retry; `tests/regress_tkk_markers.py` (17 checks) |
| E22 Bing `tlookupv3` dict | `Services/Microsoft Translator/Service.js`: `/tlookupv3` block driven by `nextRequestHandler` from the translate response (DICTIONARY bit unset) | VERIFIED | dead:bot-walled | **Port fix 2026-10-16:** the port used to decide the chain from the INPUT TEXT (a word-count heuristic in `_is_short_text`) instead of the response's `nextRequestHandler` -- an invention standing in for a signal the server actually sends. `microsoft.next_handler()` + `translate_full()` now read the response field, so a long text the server marks IS chained and a short one it does not mark is NOT. `_is_short_text` survives, labelled port-side. Test `tests/regress_microsoft_chain.py` (16 assertions). |

> **E coverage note (from source enumeration):** the 19 folders carry ids
> `1,5,10,11,12,13,14,17,18,19,20,22,24,25,26,28,29,30,31`. Ids `2,3,4,6,7,8,9,
> 15,16,21,23,27` are **not present** in the shipped `Services/` set — they are
> legacy/unassigned. `Yandex` and `Microsoft` expose a dictionary sub-request
> (`/dicservice.json/lookup`, `/tlookupv3`) **without** the DICTIONARY capability
> bit set — a real quirk to preserve.

## F. JS boundary / crypto / session

> **Verified this pass** (Ghidra). Decompiles read: `FUN_0043B777` (load+run
> script), `FUN_0043E32F` (create engine), `FUN_0043E37B` (teardown),
> `FUN_0043B8CE`/`FUN_0043B9BE`/`FUN_0043B942` (invoke-by-name wrappers),
> `FUN_00427AD4`/`FUN_0043E51E` (GetIDsOfNames+Invoke), `FUN_0043E471`
> (script-source concatenation), `FUN_00465A92` (calls JS `addOption`).
> GUIDs read as raw bytes at `00528DD8` (CLSID passed to CoCreateInstance) and
> `00528DB8`/`00528DC8` (IIDs). RTTI confirms classes `ActiveScript`,
> `ActiveScriptSite`, `IActiveScriptSite`, `IDispDynImpl<services::UtilsDispatch,
> GUID_NULL>`. **Method evidence (vtable offset + exact argument count at the
> call site) is used instead of recalling GUID names from memory** — a GUID's
> canonical name is not re-derived from training-data recall; identity is
> established by what the call site actually does with it.

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| F1 Engine creation | `FUN_0043E32F`: `CoCreateInstance(CLSID=00528DD8, …, IID=00528DB8, &ppv)` | VERIFIED | ported | replaced by urllib+regex; CLSID bytes = `60C214F4-C06A-CF11-B6D1-00AA00BBBB58` → canonical form `{F414C260-6AC0-11CF-B6D1-00AA00BBBB58}` = the well-known **CLSID_JScript** (classic JScript COM engine; actual backend **2026-10-16 byte-verified by `tests/regress_script_com_clsids.py` (23):** the GUID is stored little-endian, so `F414C260-6AC0-11CF-B6D1-00AA00BBBB58` appears in the image as `60c214f4c06acf11b6d100aa00bbbb58` — reading the bytes left-to-right yields a DIFFERENT GUID and is the silent inversion here. All three (IActiveScript, IActiveScriptParse, CLSID_JScript) sit 16 bytes apart in that order in one COM table. Also: **the names `JScript` / `CLSID_JScript` appear nowhere as strings** — they are the row's labels, not native's; only the 16 bytes are in the image — JScript5.8 vs Chakra — is an OS/registry choice, not decided by this binary) |
| F2 Engine interface (IActiveScript) | `FUN_0043E32F` calls slot `0xc` (1 arg = `SetScriptSite`) and slot `0x28` (2 args = `GetScriptDispatch`) on the `IID=00528DB8` pointer | VERIFIED | ported | IID bytes = `{BB1A2AE1-A4F9-11CF-8F20-00805F2CD064}`; arity match confirms this interface is **IActiveScript** (slot3=SetScriptSite(1), slot10=GetScriptDispatch(2)) — see F-label note below. **Port note 2026-10-10:** the port has no script engine, so this row can never claim one — what it claims is that the *hand port* of Common.js covers the same host-side surface, and that surface now has its first tests (`tests/regress_common_framework.py`, 73 checks; before it, `common.py` had **zero** coverage). Three cases were cross-checked against node before asserting, and all three confirmed the port was already right — the suite pins them, it does not newly-fix them |
| F3 Script parser (IActiveScriptParse) | `FUN_0043B777`: `QueryInterface(IID=00528DC8)` on the engine pointer, then slot `0xc` (0 args = `InitNew`) and slot `0x14` (9 args = `ParseScriptText`) | VERIFIED | ported | IID bytes = `{BB1A2AE2-A4F9-11CF-8F20-00805F2CD064}`; arity match confirms **IActiveScriptParse** (slot3=InitNew(), slot5=ParseScriptText(9 args)) |
| F4 Script source load | `FUN_0043B777`: hash-bucket walk + `FUN_0043E471` (concatenate named fragments) builds the parsed source | VERIFIED | ported | loads `Common.js` + per-service `Service.js` text into one script |
| F5 Script lifecycle | `FUN_0043E32F` → `SetScriptSite`→`GetScriptDispatch`; `FUN_0043B777` → `SetScriptState(2=CONNECTED)`; `FUN_0043E37B` teardown → `SetScriptState(2)` if state==5(INITIALIZED) → `SetScriptState(3=DISCONNECTED)` → `Close()`(0 args, slot7) → `Release` | VERIFIED | ported | matches textbook `IActiveScript` state machine |
| F6 Global dispatch (invoke-by-name) | `FUN_0043B8CE` (gate `this+0x40==2`) → `FUN_00427AD4`: slot5=`GetIDsOfNames`(1 name,1 arg5th param), slot6=`Invoke` | VERIFIED | ported | this is the mechanism behind every JS call (`serviceHeader`, `serviceTranslateRequest`, `usesAutoDetectCode`, `codeFromLanguage`, …) |
| F7 UtilsDispatch → JS `addOption` | `FUN_00465A92` calls `FUN_0043B8CE(this,L"addOption",…)` | VERIFIED | ported | **corrects D11 framing**: this is native **calling into** the JS-defined `addOption(a,b){Options[a]=b}` (matches `common.py` docstring exactly), not a native-side option setter being exposed to JS |
| F8 `services::UtilsDispatch` (native→JS exposed object) | RTTI: `IDispDynImpl<services::UtilsDispatch,&GUID_NULL>` | VERIFIED | ported | the **reverse direction**: a native `IDispatch` the *script* can call back into (registered as `"Utils"` in `FUN_0045F609`, group D) — distinct object from F6/F7 |
| F9 MD5 / signing (Baidu/Youdao/Promt) | crypto section; known-answer vectors | VERIFIED | ported | **The row named three providers and cited two suites — Youdao had none**, so its key was never compared against anything and a typo in `_SIGN_KEY` would have silently changed every request's signature. Closed 2026-10-16 with `tests/regress_youdao_sign.py` (18), which byte-verifies the key `Y2FYu%TNSbMCxc3t2u^XT` against the recovered `Utils.md5("fanyideskweb"+a+e+key)` and checks the digest against an independent reference. Artifacts: `tests/regress_baidu_sign.py` (29), `tests/regress_promt_hash.py` (25), `tests/regress_youdao_sign.py` (18) — each compares against an INDEPENDENT reference written inside the test, so a wrong port cannot pass |
| F10 Google `tk()` algo | `Service.js` | VERIFIED | ported | 1:1 + vector |
| F11 Cookie engine (curl) | group-D `FUN_00460467`/`FUN_00460580` + curl fetch wrappers `FUN_0045BCED`(GET)/`FUN_0045BF7D`(POST) + proxy/timeout; per-call opener | VERIFIED | ported | **recast:** evidence is the fetch wrappers + Options proxy, not a "shared jar" (the shared-jar claim was our port's inference) |
| F12 Google tkk seed | `FUN_0040FB54`/`FUN_0040FEC9` (same as E21): page fetch + `Find`-slice; seeded into JS via `GoogleTkk` in `FUN_0045F6C1`. **Binary-verified 2026-10-10** with E21 from the recovered image (both now share one evidence set) | VERIFIED | behaviour-verified | closes the tkk chain (JS `tk()` ← `Options.GoogleTkk` ← `FUN_0040FEC9` parse); port writes `Options["GoogleTkk"]` and the test pins cache + retry |
| F13 Script engine requested | Byte search: `CLSID_JScript {F414C260-6AC0-11CF-B6D1-00AA00BBBB58}` **present**; `Chakra/JScript9 {16D51579-A30B-4C8B-A276-0FF4DC41E755}` **absent**; no `Chakra`/`JScript`/`JavaScript`/`VBScript` strings | VERIFIED | not-started | **resolved:** native requests the `CLSID_JScript` engine and does **not** name Chakra. Which DLL backs that CLSID (classic JScript5.8 vs modern Chakra) is an **OS/registry** property, outside the binary — no engine version is claimed. **Row stays `not-started` deliberately:** the port is Python and its Extension SDK contract is a Python class (`docs/EXTENSION_SDK.md` §5), not a JS module — so there is no script engine to port, and the row records a **conscious architectural divergence**, not unfinished work. `common.py` is the compatibility shim; `docs/ARCHITECTURE.md:137` already says so |

### F — label corrections (superseding F1/F2 as originally drafted)

The original draft (before this pass) attributed `{F414C260-…}` to "Script site"
and `{BB1A2AE1-…}` to "IActiveScript host" — backwards and imprecise on both
counts:
- `F414C260-…` is **not a site GUID** — it is the **CLSID** passed directly to
  `CoCreateInstance` (the actual script engine, CLSID_JScript).
- `BB1A2AE1-…` is **not a CLSID / "host"** — it is an **IID** (interface
  identifier) requested *from* that CoCreateInstance call, and call-site
  argument arity identifies it as **IActiveScript**, not some separate "host".
- A third GUID, `BB1A2AE2-…`, was not in the original draft at all — it is the
  IID obtained via a subsequent `QueryInterface` for **IActiveScriptParse**.
- **Caution on GUID→name mapping:** standard references commonly label
  `BB1A2AE1` as `IID_IActiveScriptParse` and `BB1A2AE2` as `IID_IActiveScript`
  — the **opposite** of what the call-arity evidence here shows. This checklist
  trusts the call-site arity (a directly observable fact in this binary) over
  a recalled name table (not independently re-verified here). If a future pass
  finds an authoritative header/typelib confirming the reverse, this row must
  be revisited — but the arity evidence should not be overridden by memory alone.

## G. Rendering

> **Verified this pass** (Ghidra). Decompiles read: `FUN_0040C393`,
> `FUN_0040C475`, `FUN_004030AE`, `FUN_004266C6`, `FUN_0044FB11`,
> `FUN_0044B4F4`, `FUN_0044D1AC`, `FUN_00449707`, `FUN_0044E5EC`,
> `FUN_00402E7F`, `FUN_004072AA`. RTTI confirms `layout::LayoutRatioRule`,
> `controls::RichEditCtrl`, `windows::WindowPopupBase`.

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| G1 Popup text setter | `FUN_0040C393`: `SetWindowTextW(hwnd+4, [+0x3c])` (result), `SendMessage(WM_SETICON 0x80)`, subclass RichEdit `GetDlgItem(0x49e)`, `SetWindowTextW(hwnd+0x4c, [+0x40])` (aux), then `FUN_0044B4F4`(layout) + `FUN_0040C475`(rules) + `SetWindowPos(…,0x40b=SWP_NOSIZE\|NOZORDER\|SHOWWINDOW)` | VERIFIED | ported | show_popup; two text slots (main result + aux) |
| G2 Layout auto-fit | `FUN_0044B4F4`: `GetWindow` walk of children, classifies by class name (Button/Static/Edit/ListBox/SysListView32/SysTreeView32/RICHEDIT50W/RichEdit20W/msctls_hotkey32/ComboBox/ComboBoxEx32/SysLink/#32770), applies per-class layout + subclass | VERIFIED | ported | recursive for `#32770` (dialogs) |
| G3 RichEdit subclass + links | `FUN_004030AE` = subclass via `SetWindowLongW(GWL_WNDPROC=-4, _AtlThunk_DataToCode_4)`; `FUN_004266C6` = handle `L"qtdp:"` internal link (strip 5-char prefix, re-lookup) | VERIFIED | ported | tag_links |
| G4 Control classifier | `FUN_0044FB11`: `GetClassName` → kind 1=SysListView32, 2=SysTreeView32, 3=RICHEDIT50W/RichEdit20W; stored in per-control struct | VERIFIED | ported | drives which subclass/layout applies |
| G5 Per-control paint / double-buffer | `FUN_0044D1AC`: `GetClientRect`+style class → `FUN_0044D3C3`/`FUN_0044D502`/`FUN_0044D282`; memory DC via `FUN_0044A581` | VERIFIED | ported | Tk equivalents |
| G6 Shadow text | `FUN_00449707`: `SelectObject`+`SetBkMode(TRANSPARENT)`; if shadow≠0xFFFFFFFF → `OffsetRect(+1,+1)`+`DrawTextW` shadow, then `DrawTextW` foreground | VERIFIED | ported | 1px drop shadow |
| G7 Rounded corners | `FUN_0044E5EC`: `SetWindowRgn` with `CreateRoundRectRgn(…,0xb,0xb)` (type 2) or `CreatePolygonRgn` (type 1/3); gated on `DAT_005491e8+0x1c4` | VERIFIED | ported | corner style from theme |
| G8 Positioning (on-screen) | `FUN_00402E7F`: `MonitorFromWindow`+`GetMonitorInfoW(rcWork)` → center + clamp; `FUN_004072AA`: `MonitorFromPoint` clamp of a point to work area | VERIFIED | ported | keeps popup on the active monitor |
| G9 Visual fidelity to native | Split: **(a) native window spec is RE-recoverable and FULLY recovered 2026-10-16** (`G9_PART_A_CLOSED_2026-10-16.md`) — DLG129 `style 0x80cf0048` / `exStyle 0x00040000 (WS_EX_CONTROLPARENT)`, template geometry **`cx=340 cy=201` dialog units**, `cDlgItems=17`, font **`MS Shell Dlg` 8pt` (`DS_SETFONT`); all 17 controls parsed by `tools/dlg_parse.py`, incl. 1000/1001/1002/1004/1009/1015/1017/1018/1021/1022/1027/1028/1029/1030/1134/1135/1161 — `1001` **is** present as the source ComboBox (the 2026-10-10 "not in DLG129" was a walker bug: it read the 4-byte control id as 2), and the six icon buttons are 1021 `New`, 1022 `V`, 1029 `Fav`, 1030 `Speech`, 1027/1028 `Play` (all `BS_ICON` 0x40, not owner-draw); 19 RT_DIALOGs total, all parsed. **Three earlier claims corrected 2026-10-10 and re-confirmed:** `526×366` is a saved `WINDOWPLACEMENT` (no font metric at 8pt converts `340×201` to it — the DLU range is `510×326` Tahoma … `595×376` MS Sans Serif), `Tahoma 9` was wrong (`MS Shell Dlg` 8pt), and the "owner-draw" ids were style values misread as ids. **Cross-checked against the port:** all 13 ids in `win32app.py` (`ID_SRC=1017 … ID_HELP=1009`) agree — two independent derivations, pinned by `tests/regress_dlg129_spec.py` (87). **(b) the *fidelity comparison* (our Tk render vs native) is a runtime screenshot-diff — NOT an RE question** | UNKNOWN |  analysed | | **classification (unchanged):** (a) is complete, but (b) needs a real native-vs-port comparison that a human reviews (`G9_HARNESS.md` §3.1/§6: a `PASS` is only *eligible for* review, never proof the captures are real). Port note (historical, the tkinter `app.py` was deleted 2026-10-23) — that file's docstring said `340x201` (correct template) while the window opens at the saved runtime placement; template-vs-placement is a Phase 7 **decision**. Theme colours remain unmeasured; DLU→px is recorded as a RANGE, not a number, because the conversion needs the dialog font's real `GetTextMetrics`. **Measured 2026-10-21** (`docs/review/G9_DIFF_DECOMPOSITION_2026-10-21.md`, `docs/review/UI_FIDELITY_MAIN_WINDOW_2026-10-21.md`): the one real acceptance capture pair (native `QTranslate.exe` via WoW64 vs the port's Windows bundle, both 530x409) diffs **5.3508 %** whole-image, but **97.5 % of that is the window frame** — the native was captured with `PrintWindow` (frame rendered black) and the port by cropping the desktop (frame shows the desktop). The **client area** — the application's own pixels — matches at **0.2087 %**, and at **0.0262 %** excluding the caption (the native was captured unfocused, so Windows dimmed its caption text; measured luminance 131/150 vs the port's 78/53). The harness now measures the frame band, reports the client-area ratio, and refuses a pair whose `capture_method` or `focus` disagree (`tools/g9_screenshot_diff.py`, `G9_HARNESS.md` §3.3/§4 rules 6-7; `selftest` 24/24). Separately, the port's main window was **wrong off Windows in three measurable ways** — the service strip's buttons were character-sized (230 px each, 2334 px needed inside a 587 px window, 6 of 9 services off-screen), the Translate button was clipped off the tool row, and the source pane opened with a 3-line stub instead of native's help file. All three are fixed, with native's own assets recovered from the installer payload and the EXE's RT_ICON resources (`qtranslate/assets/`), and pinned by a fidelity suite of 43 assertions that was retired with the tkinter front end on 2026-10-23. **The row stays `UNKNOWN`:** the remaining 12 native surfaces still have no matching port capture, and the human review + waiver are still required. **The 0.21 % describes the port as it was on 2026-10-16, not as it is now** — since then the main window's band structure, the dictionary window's service strip, the virtual keyboard and the history window's bottom row have all been rebuilt against native's own captures (`docs/review/UI_FIDELITY_*.md`, 2026-10-21), so the pair needs re-taking before it means anything. The port side of every native surface is now captured and compared under one protocol; the NATIVE side needs the operator.

### G — evidence notes

- **G1 aux slot.** `FUN_0040C393` sets text on `hwnd+4` from `+0x3c` and on
  `hwnd+0x4c` from `+0x40` — i.e. the popup holds **two** text controls (main
  result and a secondary line), and `FUN_0040C393` is reachable from both the
  result path and the aux path.
- **G2 vs G4.** `FUN_0044B4F4` (layout dispatcher) calls `FUN_0044b4a3` (the
  same `GetClassName` helper used by `FUN_0044FB11`), so G4's classifier is the
  shared primitive behind G2's walk — evidence for the "Button vs Static walk".
- **G7 corner styles** map to the theme (`DAT_005491e8+8`: 0=square, 1/3=polygon,
  2=rounded 11 px); consistent with `theme.py` corner handling.
- **RTTI cross-check:** `layout::LayoutRatioRule::vftable` is written directly in
  `FUN_0040C475` (G1b), confirming the layout engine is the `layout::` subsystem.
- **No promotion for G9** — it stays `UNKNOWN` with an explicit reason rather
  than being forced closed (`PROJECT_VISION.md` §0 gate rule).

## H. Dictionaries / XDXF

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| H1 Dict providers (11) | the dictionary services are the `Service.js` set verified in group E (E11–E20: Babylon Dict, ImTranslator, Reverso, Lingvo, Multitran, Oxford, Urban, Wikipedia, WordReference, Google Search, youdao-dict) | VERIFIED | ported | mixed live; see E rows for endpoints |
| H2 XDXF offline loader | `FUN_00445BB9` (extension `.xdxf` check via `__wcsicmp`, open, else `FUN_0044600A`); `FUN_00447ED7` (map+validate container header); `FUN_0044600A` (parse `<ar>` articles) | VERIFIED | ported | container magic `0x49445451` version `1` (offsets +8/+0xC), then XDXF `<ar>` parse |
| H3 XdxfArticle.xslt (apply) | asset `Resources/XdxfArticle.xslt` loaded by `FUN_004151C3`/`FUN_0045B752`; transform via MSXML DOMDocument: `FUN_00448BEC` `CoCreateInstance({2933BF90-7B36-11D2-B20E-00C04F983E60}=CLSID_DOMDocument, IID_IUnknown)`+`OleRun`+QI`{2933BF81-…}=IXMLDOMDocument`; `FUN_00448D2B` (load source XML, slot 0xE8), `FUN_00448AAD` (loadXML stylesheet slot 0x104 → `transformNode` 0x8C → BSTR HTML) | VERIFIED | ported | **transform link closed:** MSXML DOMDocument applies the XSLT; output is the HTML article. (GUID value read from `.data`; name mapping per MSXML family — see note) |
| H4 RT_HTML-192 template | asset file | VERIFIED | ported | byte-identical. Artifacts: the template itself `qtranslate/dict_template.html` (the port's copy of resource id 192) + `tests/regress_dict_template.py` (6), whose byte-identity half is SKIPPED without `pefile`. **Correction 2026-10-16:** `COMPATIBILITY_MATRIX.md:150` cited `NATIVE_ARCH.md:1392` for this row — that line is the Youdao `Utils.md5` note, unrelated to resource 192. Fixed there to point at the template + test instead |
| H5 `qtdp:` internal links | FUN_00465574 | VERIFIED | ported | tags |
| H6 Dict cross-links | `FUN_004266C6` (uses `FUN_00401f21(L"qtdp:")` + `FUN_00454482` index search, strip 5-char prefix, `FUN_00426966` re-lookup) | VERIFIED | ported | same `qtdp:` prefix as H5; `FUN_00465574` is the standalone prefix test |
| H7 DictionaryHistory.json | `FUN_00419122` clears it on `ClearHistoryOnExit` (`DeleteFileW`); referenced by `FUN_0042274A`/`FUN_00422855` (dictionary-history load/save) | VERIFIED | ported | native persistence confirmed (absent only because no offline lookup happened) |
| H8 Dict service resolution order | `FUN_0045869F` (Options loader) maps `DictionariesOrder`→struct `+0x27C` (order list) + `ActiveDictionaryServices`→`+0x10`; `FUN_004561F0` (Order setting) xrefs `DictionariesOrder` @ `004582A0` | VERIFIED | ported | **reclassified UNKNOWN→VERIFIED:** dict priority is the `DictionariesOrder` list (loaded like `ServicesOrder`), not an unconfirmed rule |

### H — evidence: the offline-dictionary chain (data → lookup → parse → UI)

- **Format (H2/H3):** `FUN_00447ED7` maps the `.xdxf` file and validates the
  container header: `*(this+8)==0x49445451` (magic, ASCII **`"QTDI"`** stored
  little-endian), `*(this+0xC)==1` (version 1), and an index block whose size
  `*(this+0x14)` is a power-of-two. So the `.xdxf` file is a **QTDI v1
  container** (header + index table + compressed/offsets), not raw XDXF XML.
- **Article parse (H2):** `FUN_0044600A` reads the container in 1 MB chunks
  (boundary realign on `\r`/`\n`), then scans for `"<ar"` (the XDXF
  `<ar>` article element) and extracts fields from the packed strings at
  `00529680` (+0x14), `0052969C` (+0x18), `005296B8` (+0x1C), `005296D8`
  (+0x20), `005296E8`: `full_name`, `full_title`, `description`,
  `abbreviations` — the XDXF field set. Layout map (from `FUN_00445BB9`'s
  `FUN_00448843` pair-copies at `this+4/8/0xC/0x10`).
- **Article → HTML/XSLT (H3):** the resource **`XdxfArticle.xslt`** (`0051d794`)
  is the transform applied to each article to produce the display markup — this
  is where XDXF XML becomes HTML. **Invoke site now closed:** `FUN_004151C3`
  loads the stylesheet and calls the MSXML `DOMDocument` (`FUN_00448BEC`);
  `FUN_00448AAD` runs `loadXML`+`transformNode`. See "Transform invoke" below.
- **UI link handling (H5/H6):** rendered articles carry internal links with the
  `qtdp:` scheme (`FUN_00465574` tests the prefix; `FUN_004266C6` strips 5
  chars and re-invokes the lookup `FUN_00426966`). So a click re-enters the
  same dictionary lookup with the linked term.
- **Provider framing (H1/H4):** RTTI `dictionary::XdxfDictionary`, and the
  online dictionary providers live under `Services/*/` (H1); the offline path
  and online path both terminate in the same HTML result template (H4,
  `RT_HTML-192`).
- **Transform invoke (H3) — CLOSED.** `FUN_004151C3` (dictionary task) loads
  `Resources/XdxfArticle.xslt` and calls the XSLT engine `FUN_00448BEC`, which
  is an **MSXML DOMDocument** COM object (`CoCreateInstance` + `OleRun` +
  `QueryInterface`), created with no `grab_query_idents = 0x17`. `FUN_00448D2B`
  loads the **parsed article** as the source XML; `FUN_00448AAD` does
  `loadXML(stylesheet)` (slot 0x104) then `transformNode` (slot 0x8C) → BSTR
  HTML. So the stylesheet **is applied by MSXML**, producing the HTML article.
  Output flows to `FUN_00446EDA` (`<br/><br/>` join) → UI post (`0x8163`).
- **Chain statement:** `*.xdxf (QTDI v1) → FUN_00447ED7 validate → FUN_0044600A
  parse <ar> → IXMLDOMDocument.loadXML(article) + XdxfArticle.xslt +
  transformNode → BSTR HTML → FUN_00446EDA join → qtdp: links (FUN_004266C6
  re-lookup) → UI`. **End-to-end proven.**
- **GUID-name caveat (same rule as group F):** the CLSID value
  `{2933BF90-7B36-11D2-B20E-00C04F983E60}` and IID `{2933BF81-…}` are read
  from `.data` and match the MSXML `DOMDocument`/`IXMLDOMDocument` family; the
  *functional* proof is the `OleRun` + `loadXML`/`transformNode` COM call
  sequence, not the name recall.

### H — correction (do not propagate the old label)

- **"Dict cross-links = `FUN_0042C909`" is wrong.** `FUN_0042C909` is a
  **destructor** (`FUN_0042C844` cleanup + optional free) — it is not spell or
  dictionary logic. The dictionary cross-link is `FUN_004266C6` (above). The
  spell entry `FUN_0042C909/0042C844` listed in `NATIVE_ARCH.md:982` as "Spell"
  should be re-read as a `services::Spell*` object's dtor and spell/empty
  vtable slots; **spell itself was not exercised in this pass**.

## I. History / export

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| I1 History load + save | `FUN_004638D8` (load `History.json`→entries, cap `DAT_00544A5C`, favorite from element idx2 → `entry+0x14`); `FUN_00463B04` (save: JSON array of `{src:[…],fav}` via `json::Integer`/`json::Boolean`); `FUN_00419122` fires save at shutdown, honoring `ClearHistoryOnExit` | VERIFIED | ported | **both directions proven** |
| I2 DLG164 window | `.rsrc` RT_DIALOG: name-dir `0x0054B180` → id `0xA4`=**164** → data-entry chain → template @`00554E98` (style `0x10000000`=WS_CHILD child dialog, `cdit=1`, 0x20×0x68; 1st control BUTTON class `0x0080` id `0x20`); RTTI `windows::HistoryWindow`/`HistoryObserver`/`TopmostWindow` | VERIFIED | ported | **promoted:** dialog resource 164 exists with its template bytes; ATL-indirect construction doesn't remove the resource evidence. Direct `CreateDialog(164)` call mapping still unresolved (harmless for RE coverage) |
| I3 CSV order [a,c,b,e,d] | `Plugins/History/Csv.js` (read verbatim 2026-10-16) | VERIFIED | ported | **PORT BUG FIXED 2026-10-16:** `[a,c,b,e,d]` is `src, srcLang, service, trLang, tr` — all four plugins agree `a` is the SOURCE TEXT (Txt's begin prints it, Json's begin keys it `"src"`). The port emitted `service, srcLang, src, trLang, tr`, so columns 1 and 3 were swapped and a spreadsheet read the service name under the source column. Pinned in `tests/regress_history_export.py` |
| I4a Export `Plugins/History/Csv.js` | `Plugins/History/Csv.js` (read verbatim) | VERIFIED | ported | `[a,c,b,e,d]`, fixed as per I3 |
| I4b Export `Plugins/History/Html.js` | `Plugins/History/Html.js` (read verbatim) | VERIFIED | ported | `quoteHtml` + table rows |
| I4c Export `Plugins/History/Json.js` | `Plugins/History/Json.js` (read verbatim) | VERIFIED | ported | `escapeStr` ESC map. **NATIVE BUG, port-side fix, recorded 2026-10-16** in `docs/review/HISTORY_JSON_NATIVE_BUG_2026-10-16.md`: native writes the entry separator TWICE (once in `historyItem` via `g<f-1`, once in `historyItemEnd` via `b<a-1`), so its own 2+-entry export is invalid JSON. The port emits it once. Single-entry exports are byte-identical to native |
| I4d Export `Plugins/History/Txt.js` | `Plugins/History/Txt.js` (read verbatim) | VERIFIED | ported | — |
| I5 Favorites | persisted as `entry+0x14` bool (`FUN_00463B04` writes `json::Boolean`; `FUN_004638D8` reads element idx2); filter option `HistoryFilterFavorites` | VERIFIED | ported | separate field, same history file (not a separate store) |
| I6 History context menu | `FUN_004287B6` (right-click item menu; builder `FUN_00404055` `LoadMenuW`): Open `0x8028`, Copy text `0x806E`, Copy translation `0x8026`, Delete `0x8027`, Listen to text `0x8099` | VERIFIED | ported | `HistoryNavigationMenu` RTTI |

### I — evidence: the two-way history flow (UI/task ↔ storage ↔ exporter)

- **Storage (I1):** `History.json` (path via `FUN_0045B3D7`, under the app dir
  `History\`). **Loader** `FUN_004638D8` → per entry: `FUN_00463492` ctor (24 B),
  `FUN_0040380A` trs-item ctor; each trs-item is `{4 dwords from JSON array
  elements 0..2 + element 3}`; favorite = element idx 2 → `entry+0x14`; capped
  at `DAT_00544A5C`. **Saver** `FUN_00463B04` builds `{src:[trs…], fav}` with
  `json::Integer` (vftable) for the numeric fields and `json::Boolean` for the
  favorite, via the JSON object builder, then `FUN_0043E083` writes the file.
- **Lifecycle:** `FUN_00419122` (app shutdown/save-points) calls `FUN_004561F0`
  (persist Options) then either `FUN_00463B04` (save history) **or**
  `DeleteFileW` of `History.json`+`DictionaryHistory.json` when
  `ClearHistoryOnExit` (`DAT_0054941c`) is set — so clearing-on-exit is a real
  code path, not a UI toggle only.
- **UI → storage → UI:** the display list is a linked list at `DAT_00544A40`
  (head) with tail at `DAT_00544A30`; `FUN_0046412D` appends an entry
  (`entry+4` trs list, `entry+0x14` fav). So: a translate/history-add task
  appends here **and** `FUN_00463B04` serializes the same list to disk — writer
  and reader share one in-memory structure.
- **Storage → exporter (I3/I4):** the JS exporter API is invoked **by name**
  from native: `FUN_00427DA2` calls the script global `L"historyItem"` with a
  **7-element VARIANT array** (params a–g = service, src, srcLang, tr, trLang,
  index, total — matching `common.py`/`history.py`). The other exporter hooks
  (`historyHeader`/`historyItemBegin`/`historyItemEnd`/`historyFooter`/
  `historyFileExtension`/`historyFileDescription`) are present as invoked
  strings at `0051EFD8`…`0051F098`, xref'd from the export runners
  `FUN_00427ECA`/`FUN_00428483`/`FUN_0042856E`/`FUN_00429C6A`.
- **Favorites ≠ separate store (I5):** favorite is a **field on each history
  entry** (`entry+0x14`, serialized `json::Boolean`), filtered by
  `HistoryFilterFavorites`. It is **not** a separate file or lifecycle.
- **Export output:** `SaveHistoryPath` (Options) is the export directory; each
  exporter writes `<desc>.<ext>` using `historyFileDescription`/`Extension`.

**Chain statement:** `translate task → in-memory list (DAT_00544A40)
→ FUN_00463B04 → History.json` and `History.json → FUN_004638D8 → list → UI`,
with `list → FUN_00427DA2 (JS "historyItem" ×7 args) → export .csv/.html/.json/.txt`.
**Both directions proven.**

- **Save-as / export runner (I4a–I4d, refined):** `FUN_00429C6A` is the
  "Save history as" flow: it builds the export text via the JS exporter hooks
  (`FUN_0042856E`/`FUN_00428483`), picks the file via `GetSaveFileName`
  (`FUN_00450EEA`), calls the script's **`historyFileExtension`** by name
  (`FUN_0043B9BE`) with RTTI class `plugins::HistoryScript`, default dir
  `L"History"`, and remembers the last dir in `DAT_005494F0`. This confirms the
  exporter hook names are script globals invoked by name (matching
  `history.py`).
- **"Show history window" (I2/I6):** the string (`0051CECC`) is one of 17
  action names returned by `FUN_0040B806` (an `action-id → name` dispatch:
  0=Show main window … 3=Show history window … 16=Speech input). So the History
  window is opened through the **action-hotkey/tray** dispatch, not a bare
  dialog call — the concrete `CreateDialog(164)` site is ATL-indirect. I2 is
  `VERIFIED` via the dialog **resource template bytes** (row above); only the
  indirect call site is unmapped (harmless for RE coverage).
- **Dialog resource map (I2):** `.rsrc` type id 5 = `RT_DIALOG`; its name
  subdirectory (`0x0054B180`) has 19 entries. id `0xA4`=**164** is present —
  the History dialog resource exists in the exe.
- **Label tension (record, do not silently "fix"):** `NATIVE_ARCH.md:32` labels
  `FUN_004638D8` as "History save". The decompile shows it **reads**
  `History.json` into the entry list (length check + per-element parse) — it is
  the **loader**. The actual **writer** is `FUN_00463B04` (JSON serialize →
  `FUN_0043E083` write), invoked from `FUN_00419122`. Consistent with the
  group-D rule, this is logged as a tension, not edited into `NATIVE_ARCH.md`.

## J. TTS / audio / speech-in

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| J1 Online mp3 fetch | `FUN_004614BB` (listen task: seed options via `FUN_0045F6C1`, get service, guard `caps&4`→code 8, else `FUN_0046027C`); `FUN_0046606C` invokes JS `serviceListenRequest` (method 4) | VERIFIED | ported | tts.py; method 4 = LISTEN |
| J2 BASS playback | `FUN_00461642`: `FUN_00461691` free-old → `BASS_StreamCreateFile(mem=1)` → `BASS_ChannelSetSync(0x80000002=BASS_SYNC_END, cb FUN_004613EB)` → `BASS_ChannelPlay(restart=1)`; `FUN_00461691`=`BASS_StreamFree` | VERIFIED | ported | **exact 1:1 with `player.py` docstring** |
| J3 native SAPI TTS (claim) | Exhaustive byte/string search of `QTranslate.exe`: SpVoice CLSID `{29333BF9-7B36-11D2-B20E-00C04F983E60}` bytes **absent**; `SAPI.SpVoice`/`SpVoice`/`ISpVoice`/`sapi` strings **absent**; the only `"SAPI"` hit is inside `atlTraceISAPI`; all `"Speech"` strings are speech-INPUT (SpeechRecognizer/SpeechToText/Google full-duplex) | VERIFIED | ported | **VERIFIED — no native SAPI TTS evidence found in the inspected binary; `sapi.py` is the port's fallback, not a reconstructed native behavior.** (Decision 2026-10-09: negative-but-proven conclusion about native behavior, not an unobtainable artifact. `NATIVE_ARCH.md:1622` claim is false.) |
| J4 Slow TTS flag | `FUN_0046606C` passes arg3 = `(slow ^ 1) - 1` as a VARIANT BOOL to JS `serviceListenRequest`; slow comes from task `+0x35` ← Options `EnableSlowerListening` | VERIFIED | ported | slow maps to `ttsspeed`/`speed` in the provider JS |
| J5 Speech-in record | `FUN_0044555D` (`BASS_RecordStart(dev,1,0,cb FUN_00445606,ctx)`); `FUN_00445606` allocates a frame (`FUN_00444D94`), enqueues (`FUN_00445659`); `FUN_00441FEE` selects a record device (`BASS_RecordGetInput`/`SetDevice`); `FUN_004434FE` builds Google full-duplex `up`/`down` URLs, launches both (async `FUN_00442D92`), Content-Type **`audio/x-flac; rate=`** | VERIFIED | dead:native-unavailable | **reverse chain proven: mic(BASS record)→frame→FLAC upload→Google speech-api full-duplex**; our port blocked (needs key/FLAC) |
| J6 FLAC encode | init `FUN_00466509` (`void`; communicates via `*(undefined4 *)*param_3` — state **5** on success, **7** on bail; guards: channels 1..8, sample rate `0x15..0x9fff7`, block size ≤ `0x20`, a six-value size allow-list `{0x100,0x480,0xc0,0x240,0x900,0x1200}`, and a 4-byte tag compare against `DAT_0052db20`); **call site** `FUN_00445716` (init once behind a `param_3[5]` byte, then per frame: **int16→int32 widening**, `short` read into a 4-byte-per-sample `FUN_004b43f5` allocation, freed per frame); **encode** `FUN_00467437` (**block-wise, not one-frame-per-call** — keeps a partial block at `+0x1b8c`, clamps to the room left, `FUN_004c0200` de-interleaves per channel) — reached from the speech loop `FUN_004437F3`/`FUN_004439E6`. The encoder is **not QTranslate's own code**: `reference libFLAC 1.2.1 20070917` at file `0x12d220`, 69 `FLAC__*` enum names, `"fLaC"` at `0x123310` (RVA `0x524310`) — **statically linked libFLAC 1.2.1**. **Re-decompiled 2026-10-10** (`docs/review/J6_FLAC_DECOMPILE_2026-10-10.md`, via `tools/ghidra/DecompileNamed.java`), correcting the old Note's "returns codes 1..0xd" — the function is `void` and reports through `*param_3` | VERIFIED | ported | **encoder ported 2026-11-08** (`qtranslate/flac_encode.py`, operator decision): PCM int16 -> `fLaC` stream via `soundfile`'s bundled libsndfile (itself libFLAC-backed), one-shot `encode()` plus block-wise `FlacEncoder` for the `FUN_00467437` loop shape; native's `+0x1b8c` partial-block carry is subsumed by libsndfile's frame buffering. `speech_input.flac_payload` is the chain link returning `(bytes, "audio/x-flac; rate=<rate>")`. `soundfile` is an OPTIONAL dep (commented in requirements.txt) -- absent it raises `FlacUnavailableError`, never a fake stream. Bit-exact round-trip pinned by `tests/regress_flac_encode.py` (13 assertions). The upload half (J5) stays `dead:native-unavailable` upstream; the encoder now exists for whatever capture path lands |
| J7 Read-phonetically (display) | flag `DAT_00549414`: loader `FUN_0045869F` + saver `FUN_004561F0` (key `ReadPhonetically`); menu `0x802d` "Read phonetically" (`FUN_0042DF28`), toggled in `FUN_00430C52` case `0x802d`; **consumer** `FUN_0042ED3F`: when flag≠0 and the phonetics field (`entry[5]`) is non-empty, appends `"\r\r"` + string-resource `0xBA` + phonetics to the **result pane**. Gate 1 is `FUN_00403897` = `1 - (CString::Find(L"<Error>") != 0)`, i.e. the append needs **`<Error>` absent** (a *successful* result) — not "result empty" | VERIFIED | ported | **CLOSED + relabelled:** effect is **phonetics display**, NOT TTS modulation. The old "phonetic TTS/effect untraced" label was wrong. **Implemented 2026-10-10:** `qtranslate/phonetics.py` (`append_phonetics`, 3 gates), wired in `engine.translate` (`apply_phonetics`); **phonetics source = Google's `dt=rm`**, parsed by `_translate_response` (slot **index 3**, not 2 — a live-verified parse bug, `tests/regress_google_romanization.py`, 19 checks incl. 4 live langs). Other providers supply none, as natively. Resource 186 = `"Romanization: "` (UTF-16LE `0x158c00`), separator `"\r\r"` (`0x12184c`), `<Error>` (`0x121af0`) — evidence `docs/review/J7_PHONETICS_NATIVE_2026-10-10.md` |

### J — evidence: TTS / audio chains

- **Listen (text→mp3), reverse direction:** `FUN_004614BB` is the listen task —
  it seeds the script option context (`FUN_0045F609`/`FUN_0045F6C1`), resolves
  the service, requires `caps&4` (LISTEN) else returns code `8`, and calls
  `FUN_0046027C` (listen request: `FUN_0046606C` → JS `"serviceListenRequest"`
  with `method=4`). The returned mp3 lands at task `+0x20`.
- **Playback (J2):** `FUN_00461642` matches `player.py` exactly — in-memory
  stream, END sync via callback `FUN_004613EB`→`FUN_004613FA`, restart play,
  free-old-stream. **Byte-level behavior confirmed.**
- **Correction (J3):** the `NATIVE_ARCH.md:1622` claim (`offline SAPI fallback =
  FUN_00448BEC, CLSID {29333BF9-…} SpVoice`) is **wrong on both the address and
  the GUID**. `FUN_00448BEC` is the MSXML XSLT engine (group H); the SpVoice
  CLSID is not present; no `sapi`/`speech` import exists. So there is **no
  native SAPI-TTS evidence**. `sapi.py` is a port-side fallback only — keep it,
  but do not cite it as reconstructed native behavior. **Recorded as a tension
  against `NATIVE_ARCH.md:1622`; not edited there.**
- **Speech-in (J5), reverse chain proven:** mic → `BASS_RecordStart` → per-chunk
  frame callback `FUN_00445606`/`FUN_00445659` → FLAC container
  (`audio/x-flac`) → Google `speech-api/full-duplex/v1` `up` (upload) + `down`
  (results), with options `key=AIza…`, `lang=`, `pFilter`, `maxAlternatives=1`,
  `app=chromium`, `continuous`/`endpoint=1`. Device chosen by `FUN_00441FEE`.
- ~~**Left open:** J6 encoder call-site, J7 flag effect (both `INFERRED`, not
  forced). Native offline-SAPI (J3) → `UNKNOWN`.~~ **SUPERSEDED 2026-10-09:**
  J6 → `VERIFIED` (encoder init + call site traced), J7 → `VERIFIED` (consumer =
  phonetics display), J3 → `VERIFIED` (proven negative: no native SAPI TTS). See
  rows above and `RE_PROGRESS.md` §B.3.

## K. OCR

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| K1 OcrSpaceProvider | `FUN_00453C25` (entry: request→parse) → `FUN_00453C8B` (build params, POST, decode) → `FUN_00453E9B` (parse `ParsedResults[0].ParsedText`, else `ErrorMessage`); registered in a function-pointer table @ `00529D0C`; RTTI `OcrSpaceProvider`/`TaskOcr` | VERIFIED | ported | services/ocr.py; params `apikey`/`language`/`filetype=PNG`/`scale=true` |
| K2 Region select overlay | `windows::ScreenCaptureWindow` (`FUN_004377CB` key handler: `S`→save-as `FUN_0043845C`, `C`→copy `FUN_004383A2`, arrows adjust selection `OffsetRect`, Esc/Enter close, Delete; repaint `InvalidateRect`); selection → DC→HBITMAP (`FUN_00437A76`) → PNG `FUN_0044B269` → OCR `FUN_00453C25` | VERIFIED | ported | **glue closed:** overlay keys + save-as + DC→HBITMAP→PNG→OCR task all traced |
| K3 OcrApiKey from Options | `DAT_005494EC` ↔ `OcrApiKey`: written by Options dialog (`FUN_0041029F`), read by OCR request (`FUN_00453C8B`) and error dialog (`FUN_004188B0` help text) | VERIFIED | ported | `Options > Advanced > OCR API key` |
| K4 Native upload boundary strings | Exact multipart strings in `.rdata` and referenced from `FUN_0045C030` (OCR provider): `00529E10` field-with-file, `00529E90` field, `00529ED8` closing, `00529EF0` Content-Type+boundary | VERIFIED | ported | **reclassified UNKNOWN→VERIFIED:** format is byte-verified verbatim from the binary; matches `services/ocr.py` layout |

### K — evidence: the OCR chain (screen → upload → parse)

- **Request (K1):** `FUN_00453C8B` saves the captured bitmap to a temp
  `*.png` (`FUN_0044B269`: GDI+ `GdipCreateBitmapFromHBITMAP` +
  `GdipSaveImageToFile`, PNG encoder), builds a param map
  (`apikey`= OcrApiKey or fallback, `language`= `FUN_00453F92(lang)`,
  `filetype=PNG`, `scale=true`), and `POST`s to
  `https://api.ocr.space/parse/image` via the multipart builder `FUN_0045C030`
  (group H/K4). Response decoded as codepage `0xFDE9` (UTF-8).
- **Parse (K1):** `FUN_00453E9B` walks the response JSON:
  `ParsedResults` → `[0]` → `ParsedText` (success) else `ErrorMessage`.
  Names `ParsedResults`/`ParsedText`/`ErrorMessage` are verbatim strings.
- **Key (K3):** `DAT_005494EC` is `OcrApiKey`; the Options dialog writes it
  (`FUN_0041029F`) and the request reads it (`FUN_00453C8B`). Empty key still
  uploads (key=fallback) but triggers the help dialog `FUN_004188B0`.
- **Language map (K1):** `FUN_00453F92` maps a language index to the OCR
  language code (dispatch table). (Mapping table not fully expanded this pass.)
- **Correction:** `EVENT_STOP_CAPTURE` (found at `FUN_0044180D`/`FUN_00441C63`)
  is a **speech-recognizer FSM event** (`audio::SpeechEventTask`,
  `SpeechRecognizer::FSMEventArgs`; siblings EVENT_START/AUDIO_DATA/
  ENGINE_RESULT/…), **not** an OCR screen-capture event. Do not associate it
  with K2. This is a **tension against `NATIVE_ARCH.md:105`**, which grouped
  `EVENT_STOP_CAPTURE` with the OCR/TaskOcr area.
- ~~**Left open (K2):** … selection→bitmap→OCR invocation path is not traced →
  stays `INFERRED`.~~ **SUPERSEDED 2026-10-09:** K2 → `VERIFIED` via the overlay
  key handler `FUN_004377CB` + DC→HBITMAP→PNG (`FUN_0044B269`) → OCR
  (`FUN_00453C25`). See the K2 row.

## L. Tray

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| L1 Tray add | `FUN_00405C42`: fills `NOTIFYICONDATAW` (cbSize +0x3bc, hWnd +4, hIcon +0x14, uFlags +0xC=7, uCallbackMessage +0x10=0x80AA, szTip +0x18) → `Shell_NotifyIconW(0=NIM_ADD)` | VERIFIED | ported | QSystemTrayIcon (`qt/tray.py`) |
| L2 State sync | `FUN_00418B69`: builds `"%s %s"` tip, picks icon by state (0→199, 2→0x8A, else 0x84) via `FUN_00454396`; calls add (`FUN_00405C42`) or modify (`FUN_00405CB2`) | VERIFIED | ported | — |
| L3 Tray click | `FUN_00417F5B`: dispatch on msg — `0x201`(LButtonDown)/`0x203`(DblClk)→`FUN_00418E85` gated by `DAT_005494E8` (SwitchMouseModeOnTrayClick), `0x204`(RButtonUp)→`windows::TrayMenu` popup at cursor, `0x405`→post `0x8137` | VERIFIED | ported | — |
| L4 Tray icon states | `FUN_00418B69`: ids **199 / 0x84 / 0x8A** (icon resources) | VERIFIED | ported | matches `PIPELINE.md` + `qtranslate/tray_state.py` (`select_state`), which the app reads |

## M. Options / settings (`Options.json` — one item per section)

Enumerated from a real `%APPDATA%/QTranslate/Options.json` (**20 sections**).
Earlier draft had 6 items; section-level coverage is required so no key group
is silently dropped.

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| M1 Options saver | `FUN_004561F0` (writes all sections; xref `DictionariesOrder` @ 004582A0) | VERIFIED | ported | config.py |
| M2 Options pages | 9 `windows::Page<id>` RTTI (171-176, 179, 185, 205) → 9 pages | VERIFIED | ported | ids in RTTI; `qtranslate/qt/options/`, one module per page. **2026-10-21: the pages were rebuilt against native's own dialog templates.** The DLG→page mapping is 171 Basics, 172 Internet, 173 Services, 174 Languages, 175 Appearance, 176 Exceptions, 179 Hotkeys, 185 Advanced, 205 Updates -- and DLG190 is a SEPARATE top-level dialog (the language-pair manager), not the Options "Languages" page. The port's pages had drifted: the Win32 group boxes were bold Labels, the ComboBoxes were Entries, the Services page drew two EMPTY lists on a fresh config, the "Languages" page was a page native does not have, and **the English language pack was never loaded**, so every label was the dialog TEMPLATE's design-time string rather than the pack's runtime string (DLG175 `1159`: "Always activate" vs "Activate when opened"). `tests/regress_qt_features.py` (all nine pages build with native's client sizes and the DLG mapping above) + `docs/review/UI_FIDELITY_OPTIONS_2026-10-21.md` |
| M3 `General` (37 keys) | `FUN_0045869F` reads section `General` → offsets (ActiveServices +0, LanguageFrom +0x138, FontName +0x150, TextSize +0x154, MouseMode +0x148, …) | VERIFIED | ported | largest section |
| M4 `Appearance` (13 keys) | `FUN_0045869F`: `ThemeName` +0x1DC, `ColorBack` +0x1E8, `PopupIcons` +0x1FC, `Transparency` +0x1F4, … | VERIFIED | ported | theme/colors. **2026-10-16: there is no default theme FILE.** Byte search of the image finds `Blue`, `Metro` and `Holo` NOWHERE — native never names a theme file. The only theme-name-shaped strings are the combo entry **`"--- Default ---"`** (twice) and the option key `ThemeName`. So the Theme dropdown's default is a literal sentinel entry, and a suite claiming "Blue is the default theme" was asserting a guess. `theme.default_theme()` is native's `DefaultColorTheme` (`FUN_0044c9a6`) — the GetSysColor-derived palette used when no file loads, NOT a loaded Blue.json |
| M5 `Contents` (4 keys) | `FUN_0045869F`: `SaveOnExit` +0x170, `EditSource` +0x174, `EditTranslation` +0x178, `EditBackTranslation` +0x17C | VERIFIED | ported | panes default text |
| M6 `Advanced` (10 keys) | `FUN_0045869F`: `OcrApiKey` +0x23C, `DefaultBrowserId` +0x224, `CopyAction` +0x228, `PreferredDomain` +0x230, `EnableSlowerListening` +0x235, … | VERIFIED | ported | OCR key, browser |
| M7 `Application` (4 keys) | `FUN_0045869F`: `SaveHistoryPath` +0x240, `HistoryFilter` +0x244, `HistoryFilterFavorites` +0x248, `OptionsPageIndex` +0x24C | VERIFIED | ported | startup/history paths |
| M8 `Internet` (1 key) | `FUN_0045869F`: section `Internet` → `Timeout` +0x194 | VERIFIED | ported | — |
| M9 `Proxy` (6 keys) | `FUN_0045869F`: `ProxyType` +0x198, `Host` +0x19C, `Port` +0x1A0, `Username` +0x1A4, `Password` +0x1A8, `Scheme` +0x1B0 | VERIFIED | ported | password decoded (`FUN_004559E6`). **2026-11-08:** native 6.10 does persist `Proxy.Password` in Options.json, but `.tmp` keeps it in a SecretStore (`NetworkConfigMappingTest`); the port now follows `.tmp` — `qtranslate/secrets.py` (`network.proxy.password`, `secrets.json` 0600 beside Options.json), `config.load()` migrates legacy plaintext out, `session.py`/`qt/options/internet.py` use the store. The other 5 keys stay in Options.json |
| M10 `HotKeys` (18 keys) | `FUN_0045869F`: `EnableHotKeys` +0x1B4 + 17 `HotKey*` dwords +0x1B6..+0x1D6 | VERIFIED | ported | — |
| M11 `OfflineDictionaries` (list) | `FUN_0045869F`: `FUN_00440A08` array → `FUN_0041E3A3` into `+0x250` | VERIFIED | ported | empty on test box |
| M12 `Dictionary` (3 keys) | `FUN_0045869F`: `ShowServicesPane` +0x180, `DictionaryExactSearch` +0x181, `DictionaryZoom` +0x184 | VERIFIED | ported | — |
| M13 `DictionariesOrder` (11) | `FUN_0045869F`: array → vector `+0x27C` | VERIFIED | ported | dict priority |
| M14 `DisabledDictionaries` (list) | `FUN_0045869F`: array → `FUN_0045A6EE(…,1)` | VERIFIED | ported | — |
| M15 `Ocr` (2 keys) | `FUN_0045869F`: section `Ocr` (`&DAT_00522BAC`) → `OcrLanguage` +0x264, `SaveImagePath` +0x268 | VERIFIED | ported | OcrApiKey lives in Advanced (M6), not here |
| M16 `Exceptions` (3 keys) | `FUN_0045869F`: `FUN_00462B1F` into `+0x200`; `FUN_00462868` default | VERIFIED | ported | Disabled/Enabled/Mode |
| M17 `Update` (1 key) | `FUN_0045869F`: `CheckForUpdates` +0x260 | VERIFIED | ported | server retired (R1) |
| M18 `DisabledServices` (list) | `FUN_0045869F`: array → `FUN_0045A6EE(…,0)` | VERIFIED | ported | — |
| M19 `DisabledLanguages` (list) | `FUN_0045869F`: array → `FUN_0045A7C6` | VERIFIED | ported | — |
| M20 `LanguagePairs` (2 items) | `FUN_0045869F`: nested array pairs → `FUN_0043389B` into `+0x28C`; each must be exactly 2 | VERIFIED | ported | `[[57,17],[17,57]]` |
| M21 `AutoDetection` (3 keys) | `FUN_0045869F`: `LanguageFirst` +0x188, `LanguageSecond` +0x18C, `LanguageSpeechRecognition` +0x190 | VERIFIED | persisted-only | from/to/langs. **Consumer unrecovered (qt-q9g, 2026-11-07):** no xref to +0x188/+0x18C/+0x190 exists in the recovered decompiles (`FUN_0045fde8` detect invoker does not reference them) and `.tmp` has no `AutoDetection` equivalent at all (`Configuration.kt` carries only `preferredSourceLanguage`/`preferredTargetLanguage`). Options→Basics writes the keys; nothing reads them at runtime — inventing a bias would be guessing, so the section stays persisted-only until a consumer is evidenced. |
| M22 Change-tracker / apply | `FUN_00434577`: filters out non-edits (disabled buttons, HotKeyControl combo boxes), enables Apply (`GetDlgItem 0x419`); on OK/Apply posts parent `0x8001`/`0x8002` and calls `FUN_004561F0` (save) | VERIFIED | ported | dirty→apply wiring |
| M23 Binder (settings→controls) | `FUN_0040DD3B`: binds globals to dialog controls (`CheckDlgButton` 0x463/0x486-0x489, combo fill, `SetDlgItemInt` 0x478, icon buttons 0x472-0x475), subclasses RichEdits 0x444/0x443/0x442 via `FUN_004030AE` | VERIFIED | ported | — |

### M — evidence: Options.json loader `FUN_0045869F` (single artifact for M3–M21)

`FUN_0045869F` opens `Options.json` (via `FUN_0045B3D7`), parses it with the
`json::` object model (`FUN_0043DF32`/`FUN_0043F71A`), and walks **each section
by name**, assigning each key to a fixed struct offset. This is one traceable
artifact that verifies every section row at once. Offsets observed:

| Section | Keys → offsets |
|---------|----------------|
| `General` | ActiveServices +0, ActiveDictionaryServices +0x10, LanguageFrom +0x138, LanguageKeyboard +0x140, FontName +0x150, TextSize +0x154, MouseMode +0x148, PopupIcon-related +0x1E0.. |
| `Appearance` | ThemeName +0x1DC, PopupAutoSize +0x1E0, ColorBack +0x1E8, Transparency +0x1F4, PopupIcons +0x1FC |
| `Contents` | SaveOnExit +0x170, EditSource +0x174, EditTranslation +0x178, EditBackTranslation +0x17C |
| `Dictionary` | ShowServicesPane +0x180, DictionaryExactSearch +0x181, DictionaryZoom +0x184 |
| `AutoDetection` | LanguageFirst +0x188, LanguageSecond +0x18C, LanguageSpeechRecognition +0x190 |
| `Internet` | Timeout +0x194 |
| `Proxy` | ProxyType +0x198, Host +0x19C, Port +0x1A0, Username +0x1A4, Password +0x1A8, Scheme +0x1B0 |
| `HotKeys` | EnableHotKeys +0x1B4 + 17 HotKey* +0x1B6..+0x1D6 |
| `Exceptions` | `FUN_00462B1F` → +0x200 |
| `Advanced` | DefaultBrowserId +0x224, CopyAction +0x228, LayoutIndicator +0x22C, PreferredDomain +0x230, OcrApiKey +0x23C |
| `Application` | SaveHistoryPath +0x240, HistoryFilter +0x244, HistoryFilterFavorites +0x248, OptionsPageIndex +0x24C |
| (OCR) | OcrLanguage +0x264, SaveImagePath +0x268 |
| `Update` | CheckForUpdates +0x260 |
| arrays | OfflineDictionaries +0x250, ServicesOrder +0x26C, DictionariesOrder +0x27C, LanguagePairs +0x28C |

**Note:** `OcrApiKey` is under **`Advanced`** (+0x23C), not the `Ocr` section —
the `Ocr` section holds `OcrLanguage`/`SaveImagePath`. `LanguageTo` +0x13C too.
The saver `FUN_004561F0` mirrors these keys back out. M22 (`FUN_00434577`, the
change/apply filter) and M23 (`FUN_0040DD3B`, the settings→controls binder) are
now read and `VERIFIED` (see their rows).

## N. Theme

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| N1 Theme state dispatch | `FUN_0044C51C(this,state)`: returns the state block — state 1→this+0x14C, 3→+0x164, 4→+0x17C, else +0x134 | VERIFIED | ported | theme.py states |
| N2 8 themes JSONC | `Themes/*.json` | VERIFIED | ported | loadable |
| N3 GDI+ draw | `FUN_0040647F`: `GdipFillRectangle(graphics, brush, rect)` → fills a rect; returns the GDI+ status | VERIFIED | ported | Tk rebuild |
| N4 Brightness shift (HLS) | `FUN_0044A163` | VERIFIED | ported | vector test |

## O. i18n

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| O1 lang.json loader | `FUN_0045B716`: builds `Locales\<name>` path via `FUN_0045B1CF`/`FUN_0045B9D9` (loader `FUN_0045B29A`) | VERIFIED | ported | locale.py |
| O2 36 strings / 14 windows packs | `Locales/*/lang.json` (all 35 read 2026-10-16) | VERIFIED | ported | **PORT BUGS FIXED 2026-10-16:** 7 of 35 packs were unreadable (bare `json.load` vs the packs' trailing commas — Bulgarian/Mongolian additionally have a double comma), and `locale.t()` returned an `[id,text]` pair for Strings and a whole dialog object for Windows/Menus. Now 35/35 load and `t()` resolves by id; `window_caption()`/`menu_labels()` expose the other two shapes. `tests/regress_locale_packs.py` (167) |
| O3 help.txt default text | `FUN_0042F2CC`: default source = `"%s %s %s\n\n"` + `Locales\...\help.txt` text (or resource 199 fallback); set on the source pane. The three fields are the app-name resource `QTranslate`, the string-table entry **`"Version "` with its trailing space** (UTF-16 table @ `0x11E5C8`, right after the `\x08About` landmark), and `FileVersion` `6.10.0` — so the rendered header is `QTranslate Version  6.10.0` with **two** spaces. **The earlier "name+version+date" reading was wrong:** the third field is the version number, not a date — no date string exists near that resource table | VERIFIED | ported | **PORT BUG FIXED 2026-10-16:** the port emitted one space (`ui_match.py`'s check compared the port against its own hardcoded header, so it could not catch it; `screens.py`'s independent copy of the same help text already had two — the two renderers disagreed). `tests/regress_default_source_header.py` (11) |
| O4 English/lang.json pages | asset: file ends at `"Id": 10` (closing `}]}`), so the Windows section has fewer pages than other locales | VERIFIED | ported | **corrected twice.** Earlier "truncated mid-Items" was imprecise; then this row claimed the file is **valid JSON** — also wrong, and disproved 2026-10-16: strict `json.load` fails on English exactly as on 6 other packs, with a trailing comma before `"Id": 14` in the same Windows array that ends at Id 10. The ending-at-Id-10 fact and the trailing-comma defect are independent. `tests/regress_locale_packs.py` loads all 35 and asserts the 7 non-strict ones really are non-strict |

## P. Keyboard-layout convert

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| P1 Convert task | `windows::tasks::TaskConvertTextLayout::vftable` instantiated in the hotkey handler `FUN_0041786B`; per-char mapping `FUN_00404E09` | VERIFIED | ported | layout.py |
| P2 EN↔RU pairs + VkKeyScan fallback | `FUN_00404E09(ch, fromHKL, toHKL)`: explicit special pairs **RU(0x40D040D)→EN(0x4090409)** `'→w, ,→b′, .→/, /→q`; **EN→RU** `'→, /→., q→/, w→'`; else `VkKeyScanExW`+`ToUnicodeEx` | VERIFIED | ported | special pairs verified exactly (see note) |
| P3 Hotkey Ctrl+Alt+L | Options `HotKeyConvertTextLayout` (+0x1C4) bound in Options loader | VERIFIED | ported | Artifacts: `FUN_0045869F` (the Options loader that maps the key, same one as H8); port bound in `qtranslate/config.py:4283` + key list `qtranslate/config.py:57`; behaviour ported to `qtranslate/layout.py` (FUN_00404E09) |

### P — evidence: layout converter pairs (`FUN_00404E09`)

`FUN_00404E09` takes a char + source/target HKL (layout handles
`0x40D040D`=RU, `0x4090409`=EN). Explicit pairs (returned as VK then re-mapped
by the task):
- **RU→EN:** `'`→0x77 (`w`), `,`→0x27 (`'`), `.`→0x2F (`/`), `/`→0x71 (`q`)
- **EN→RU:** `'`→0x2C (`,`), `/`→0x2E (`.`), `q`→0x2F (`/`), `w`→0x27 (`'`)
- otherwise: `VkKeyScanExW` + `ToUnicodeEx` walk (generic fallback).

So the ambiguous-key set is `q w ' , . /` — the checklist's earlier
"`q<->/, w<->', ','<->', '.'<->/`" was **imprecise on the comma** (RU `,`→EN
`'`, not `,`↔`,`). The full Cyrillic map is derived by the generic
`VkKeyScanExW`/`ToUnicodeEx` path (matches `layout.py`).

## Q. Crash reporter

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| Q1 Reporter | `FUN_00462C03`: reads `Exceptions.json`, applies via `FUN_00462A82`, then `DeleteFileW` (once-report consume) | VERIFIED | ported | hook |
| Q2 Exceptions.json read | `FUN_00462C03` opens/parses/deletes `Exceptions.json` | VERIFIED | ported | — |
| Q3 Fail-fast | `FUN_0040345B(code)`: maps `-0x7FF8FFF2`→`0xC0000017` (out-of-memory), else `0xC000001D`, calls `FUN_00403446` (`__fastfail`/terminate) — no return. **Import table settles the mechanism 2026-10-16:** `RaiseFailFastException` is ABSENT from the image while `TerminateProcess` + `UnhandledExceptionFilter` are both imported — so it is a TERMINATE, not a `__fastfail`, and the property that matters is "does not return" (no unwinding, no crash-report hook) | VERIFIED | ported | **PORTED 2026-10-16 — this row claimed `ported` while nothing in the port implemented it at all.** New `qtranslate/crash.py`: `resolve_code` maps the negative literal to `0xC0000017` and anything else to `0xC000001D`; `fail_fast` terminates with `os._exit` (the only Python call that skips `finally`, `atexit` AND `sys.excepthook` — `sys.exit()` would run all three, inverting the behaviour). Its NTSTATUS argument is narrowed with `& 0xFF` because `os._exit` takes a C `int` and `0xC0000017` overflows it — a raw pass raises `OverflowError` where native produces silence. `qtranslate/qt/app.py`'s `main()` routes `MemoryError` to `fail_fast` and leaves every other exception to the Q1 reporter hook. `tests/regress_crash_failfast.py` (20) |

## R. Updater

| Item | Native evidence (artifact) | RE state | Port state | Note |
|------|----------------------------|----------|------------|------|
| R1 Checker | `FUN_00461A26`: `GET https://quest-app.appspot.com/update?v=6.10.0` (codepage `0xFDE9`) → `FUN_00461ADE` | VERIFIED | dead:host-retired | server retired 2022; NATIVE_ARCH.md:1376 |
| R2 Parser | `FUN_00461ADE`: parses manifest `{urls:[{href,provider}], version, date, changelog}` → global arrays. **Binary-verified 2026-10-10** — decompile reads exactly `L"urls"`, `L"href"`, `L"provider"`, `L"version"`, `L"date"`, `L"changelog"` and no other keys | VERIFIED | behaviour-verified | **ported — of the PARSER only.** `updater.parse_manifest` matches that key set and both branches; `tests/regress_updater.py` is an offline parse test. **Proviso:** the update *flow* is **not** behaviour-verified — the native host is `dead:host-retired` (R1), so no live round-trip exists or can exist. Do not read this row as "checking for updates works" |
| R3 Proxy modes | `FUN_0045BCED` (GET) / `FUN_0045BF7D` (POST) drive the fetch and honor `Options.Proxy*` + `Internet.Timeout` | VERIFIED | ported | session.net_options |

### N/O/P/Q/R — evidence notes

- **N (theme):** `FUN_0044C51C` is a state **selector** returning a struct
  sub-block by state id (1/3/4/else) — the value `theme.py` consumes. `FUN_0040647F`
  is a GDI+ `GdipFillRectangle` wrapper (fill rect with brush).
- **O (i18n):** `FUN_0045B716` composes `Locales\<dir>` (loader `FUN_0045B29A`);
  `FUN_0042F2CC` builds the default source text: a `"%s %s %s"` header
  (app name+version+date) + `help.txt` content (resource 199 fallback), matching
  the `ui_match` default-source check.
- **Q (crash):** `FUN_00462C03` reads+applies+**deletes** `Exceptions.json`
  (one-shot consume). `FUN_0040345B` is the fail-fast: picks `0xC0000017`
  (OOM) / `0xC000001D` and calls `FUN_00403446`, never returning.
- **R (updater):** `FUN_00461A26` = `GET https://quest-app.appspot.com/update?v=6.10.0`
  → `FUN_00461ADE` parses the manifest (`urls[{href,provider}]`, `version`,
  `date`, `changelog`). Host retired, so R1 port = `dead:host-retired`.

---

## Gate checklist (must all be true before Phase C)

- [ ] Every row has RE state ∈ {`VERIFIED`, `UNRECOVERABLE`}. No `INFERRED`/`UNKNOWN` remaining. — **NOT MET: G9 is `UNKNOWN`.** Its part (a) is complete (window spec, all 19 dialog templates, 8 themes, DLU→px), but part (b) is a runtime screenshot-diff this machine cannot produce: native is i386 and the port cannot be screenshotted under the current ban. Tooling exists (`docs/review/G9_HARNESS.md`) and is not the blocker.
- [x] Every `UNRECOVERABLE` row states **reason + impact** and appears in `COMPATIBILITY_MATRIX.md`. — **vacuous: there are 0 `UNRECOVERABLE` rows.** The 9 `dead:*` rows each carry a reason slug + evidence, and all 9 appear in the Matrix.
- [x] Every `VERIFIED` row cites a concrete artifact (Ghidra address **with decompile**, JS source, asset hash, or test) — not a doc line. — **`tools/gate_artifact_audit.py`: 147/147.** Writing it found 14 rows whose only citation was a doc pointer; 8 were fixed by recognising artifact classes the Gate already names (CLSID byte searches, `file.py:NNN` refs, payload asset globs), 4 by adding the real citation (B2, F9, H4, P3), and it corrected one **wrong** citation (`H4` pointed at the Youdao `Utils.md5` line).
- [x] Cross-document consistency pass done; no contradictions with D1–D20. — **`tools/docs_consistency.py`: 91 files, 0 findings**, with `tests/regress_docs_consistency.py` proving it detects drift rather than merely reporting clean. Five classes checked: dead test/port/doc citations, stale suite counts in living docs, and TALLY disagreement between the docs that quote it.
- [x] The working-tree `app.py` change is preserved and its behavior decision recorded. — no uncommitted diff in `app.py`; the `svc, _, tgt, src = app.current()` line is committed and recorded.
- [ ] User has **explicitly** approved the Gate. (Document agreement ≠ Gate approval.) — **NOT MET, and it is the one item that cannot be self-served.**

**Gate: still `BLOCKED`.** Three of six items are now tool-verified; the two that remain are G9's uncapturable runtime comparison and an explicit approval that only the user can give.

---

## 2026-10-16 — the Service.js reading pass is closed

The open item in `PLUGIN_JS_VERIFIED_AGAINST_PORT_2026-10-11.md` ("the files are
recovered and 2 providers are read; 14 dictionary providers and the translate
providers are unread") is **done**: all 19 recovered `Service.js` files have now
been read against the port. See `DICT_RESPONSE_CHAINS_2026-10-16.md`.

Two suites, both headless:

* `tests/regress_dict_response_chain.py` (50) — slice markers, inclusive flags,
  `remove*` argument lists, `updateHtmlLinks` placement and the style wraps for
  the dictionary providers, plus youdao's chain.
* `tests/regress_service_capabilities.py` (19) — the capability mask of all 19
  services from each header's own last argument.

No new port bug was found. Two **false findings** produced while writing the
suites are pinned so they are not repeated: `h[3-6]` in Google Search's
`removeTags` is a character class (expanding it is extensionally equivalent, so
it is fidelity rather than a fix), and the 11-vs-4 dictionary count is the
measured screen contract plus a user-mutable service list, not a missing
feature.

The four `not-started` rows (C10, F13, G9, J6) are unchanged and deliberate —
two proven negatives about native, one uncapturable runtime comparison, one new
dependency. **G9 remains `UNKNOWN`, so the Gate remains `BLOCKED (1)`.**


---

## 2026-10-16 (second pass) — session scrapes, OCR, spell, Retry-After

Continuing the same method (read the recovered artifact, compare, fix): six
more port bugs, all in code that had *looked* wired.

| Where | What was wrong | Pinned by |
|---|---|---|
| `session.py` Bing scrape | looked for `params_AbusePreventionHelper=[(\d+),…]` — a name the image does not contain; native's helper array's first member is the `IG:"` marker itself. Also read `key=group(1)` (the IG) and `token=group(2)`, i.e. the two slots **swapped** — invisible for eleven months because the old fixture put its numbers in the token slot | `regress_session_markers.py` (51) |
| `session.py` Promt scrape | looked for `name="aft"` where the image spells `id="_paft"` — wrong attribute AND wrong value, so paft was always empty | same |
| `session.py` Baidu | read `Options.BaiduGtk`/`BaiduToken` but **nothing ever filled them**, so every request signed with the `0.0` seed. Native definitely scrapes this page: `.rdata` carries `http://fanyi.baidu.com`, `BAIDUID`, `token: '` and `gtk = '` | `regress_session.py` (24) |
| `microsoft.py` | never honoured `BingCookie`/`BingToken`/`BingKey` from Options, unlike every other provider — a saved session was silently ignored and re-scraped | same |
| `ocr.py` multipart | the **file part came last**; native's format strings emit it first (0x529e10), then one field part each (0x529e90), then the closer (0x529ed8) | `regress_ocr_multipart.py` (20) |
| `ocr.py` languages | 8 of native's 24 codes; Turkish/Polish/Greek/Czech/Croatian… all fell to `eng`. Native's list is one NULL-separated run right after `ErrorMessage` | `regress_ocr_languages.py` (71) |
| `spell.py` Yandex | GET with `?text=` where native **POSTs a form body** — settled by reading `.rdata` (the `text=` literal sits beside a urlencoded header and the path has no `?`), closing the row's last open question | `regress_spell_request.py` (15) |
| `reliability.py` `parse_retry_after` | `float(text)` accepted `1e3` (→ 1000 s), `+5`, `inf`, `nan`. delta-seconds is an integer grammar; libcurl's `"Retry-After:"` string is in the image at `1249348` | `regress_reliability.py` (74) |

**G9 and the Gate are unchanged** — `UNKNOWN`, `BLOCKED (1)`. The four
`not-started` rows stay deliberate. Phase C still not started.

---

## .tmp feature-parity pass — service presets, role prefs, local hotkeys

Audit of `.tmp/QTranslate` core use cases and plugins against the port;
every remaining functional gap found was ported or recorded as a
deliberate divergence.

| .tmp source | Port | Where |
|---|---|---|
| `ServicePreset`/`PresetManager` + `ServicesPanel` preset row | `General.ServicePresets`/`ActivePresetId`/`ActiveService`; preset = {translator, comparison set} (the port's only two user-picked roles — TTS/spell/OCR pin via PreferredServices, dict order via DictionariesOrder) | `qtranslate/presets.py`, `qt/options/services.py`, `QtApp.apply_preset` |
| `HotkeyBinding` scope=LOCAL + `HotkeyPresets` defaults | Window-scoped QShortcuts built from the stored HotKeys dwords (rebindable on the Hotkeys Options page, Global/Local groups): Ctrl+Enter translate, Ctrl+, options, Ctrl+Shift+S swap, Ctrl+Shift+H history, Ctrl+Shift+D document, Ctrl+Shift+C copy result, Ctrl+Shift+X clear input, Ctrl+L cycle target, Alt+1/2/3 focus panes; globals SHOW_IMAGES (Ctrl+Shift+Q) + AI rewrite/summary (unbound) registered by hotkeys.install() | `qt/main_window.py`, `qt/hotkeys.py` (LOCAL_ACTIONS), `qt/options/hotkeys.py` |
| Per-role `selectedServices` (TTS/spell/OCR) | `General.PreferredServices` — preferred-first inside each fallback chain; "system" TTS bypasses online fetches | `services/ocr.py`, `player.py`, `qt/app.py::_run_spell_check`, Services page combos |
| `google-services` plugin roles | translator, TTS, dictionary (DICT_EXT), spell, Cloud-Vision OCR — all present via service modules | `services/{google_translate,tts,google_dict,google_spell,google_vision}.py` |
| `system-services` plugin roles | Vision/tesseract OCR, `say`-voice TTS (`system_tts.py` + VoiceLocaleMapper), NSSpellChecker | `services/{ocr,system_tts,system_spell}.py`, `player.py` |
| `deepl-services` plugin | official + web-free DeepL paths | `services/deepl.py` |
| `ai-services` plugin | translator, vision OCR, spell, dict, summarize, rewrite | `services/ai_translate.py` + Extra Output pane |
| `bing-services` plugin | translator (microsoft alias), TTS, spell | `services/{microsoft,tts,bing_spell}.py` |
| `wikimedia-reference` plugin | Commons image search + Wiktionary dict | `services/commons_images.py`, examples ext |

**Deliberate divergences (recorded, not gaps):**
- `LocalizationManager` / UI i18n: PARTIALLY ported -- the 35 native
  `lang.json` packs now drive the chrome: window captions (Windows
  section ids 1/2/3/5), the Options sidebar page names + footer
  buttons (ids 10-18, dialog-2 Controls 1/2/1049), every native page's
  control labels (`OptionsBase._localize_page`, English-text match per
  dialog id), tray menu (Menus id 5) and all context menus
  (`context_menus.pack_labels`). Form-field labels the port re-worded
  and port-owned surfaces stay English; `.tmp`'s TOML packs + dotted
  keys remain unported (different string table).
- Layout presets (`classic`/`side_by_side`/`comparison`) and
  service-selector style/appearance: `.tmp`'s main window is a new
  JPanel composition; the port clones native 6.10's fixed window, so
  there is no layout engine to preset. Comparison output lives in the
  extra pane's "Compare" mode instead.
- Quick-translate dictionary popup settings: `.tmp`'s dictionary hotkey
  opens a floating popup; the port's dictionary is a persistent window
  (native 6.10 model). Evaluated for popup-mode conversion in the
  "QuickDictionaryDialog evaluation" pass below — divergence confirmed,
  `quickDictionary*` fields stay unported.
- `deepl-services`/`google-services` plugin *manifest* form: roles are
  registered by the service modules directly (the port has no plugin
  runtime for first-party providers); extension plugins use the
  manifest system.
- `.tmp` `PluginContext` extras (GAP_AUDIT_2 item 5): the portable
  subset landed 2026-11-07/08 — `api.data_dir`
  (`<app data>/extensions_data/<id>/`), `api.notify` (host hook or lazy
  `qtranslate.notify`), `api.http_get`/`http_post` (over
  `session._net_open`, user proxy/timeout/retry apply), the
  `api.on_load`/`on_unload`/`on_settings_changed` lifecycle hooks,
  `api.secrets_*` (per-extension `secrets.json` in the data dir at
  0600, outside Options.json), and `api.tr` (extension-folder
  `localization/<tag>.toml` bundles, active-language chain with
  fallback; divergences in `qtranslate/ext_i18n.py`). Still unported:
  JAR fingerprint integrity (`PluginFingerprintRepository` —
  extensions are Python source folders, nothing signed to
  fingerprint), upstream's host-strings-first `DisplayText`
  resolution, the plugin-code `validate()` hook with host timeout
  (`PluginValidateTimeoutTest` — GAP_AUDIT_3 row 3), per-plugin scoped
  HTTP client isolation (the port shares the app's single
  `session._net_open` policy rather than a per-plugin KtorHttpClient),
  `SettingType` richness (schema kinds remain bool/number/string), and
  `@reference`/`[meta]` TOML handling. Pinned by
  `tests/regress_ext_api.py` and `tests/regress_ext_secrets_i18n.py`.
- PDF layout-aware translation: **ported 2026-11-08** —
  `qtranslate/pdf_layout.py` (pdfplumber positioned extraction →
  paragraph-block grouping → per-block translate → pypdfium2 216 DPI
  raster background + reportlab vector-text overlay, upstream's
  raster+vector shape). Quarter-turn `/Rotate` pages (90/180/270),
  multi-column layouts, CropBox offsets and CJK fonts are handled;
  arbitrary angles, intrinsically sideways runs (left raster-only)
  and missing optional deps fail honestly. Pinned by
  `tests/regress_pdf_layout.py`; design note in `docs/PDF_LAYOUT.md`.
- Windows/Linux OCR/spell/TTS backends: Windows SAPI TTS +
  ISpellCheckerFactory spell and Linux espeak/aspell are WRITTEN.
  **Windows spell VERIFIED live 2026-11-08**: `system_spell.check`
  returns real corrections via ISpellCheckerFactory (fixed a fatal
  vtable bug -- `IEnumSpellingError::Next` is a 1-out-param method,
  not the standard 3-arg enumerator; the wrong signature AV'd and
  `check()` swallowed it into None). Windows SAPI voice discovery +
  locale mapping also verified live (fixed: SAPI `Language` attr is
  a HEX LCID string, and `LocaleNameFromLCID` is absent on some
  kernels -> `LCIDToLocaleName` fallback). Audible `speak()` and the
  remaining Linux/macOS real-device passes are still pending.
  `.tmp`'s Windows.Media.Ocr port remains future work.
  Corollary (GAP_AUDIT_3 row 10): upstream's `OcrLineOrder` visual→
  logical reorder exists ONLY for `Windows.Media.Ocr`, which reports
  words in visual order; the port has no such backend, so there is no
  visual-order input to reorder. Affects **Windows** (tesseract is the
  offline fallback there; a future Windows.Media.Ocr port MUST carry
  `OcrLineOrder` for Arabic+embedded-Latin lines) and is **UNVERIFIED
  on macOS Vision** (`ocr.py` joins `topCandidates_(1).string()`
  verbatim — whether Vision emits logical or visual order for
  mixed-direction text was not tested). tesseract/cloud/AI stages
  return engine reading order; no upstream contract applies.
- Donation nudge: promotional dialog, not a translation feature.

Pinned by `tests/regress_presets.py`, `tests/regress_local_hotkeys.py`,
`tests/regress_role_prefs.py` (171 suites green).

Follow-up in the same pass: `selectionReadSource` (SOURCE reads the
captured selection immediately in the source language; TRANSLATION keeps
the result read-aloud) is `General.SelectionReadSource` with a Languages
page combo; pinned by `tests/regress_read_source.py`.

## .tmp settings-parity pass — popup/image-search/interface fields

Remaining `.tmp` `Configuration` fields audited and ported where the
port's architecture supports them.

| .tmp source | Port | Where |
|---|---|---|
| `imageSearchAutoPositionEnabled`/`imageSearchTransparencyPercentage`/`imageSearchLastKnownPosition`/`imageSearchLastKnownSize` | `ImageSearch.{AutoPosition,Transparency,LastKnownPosition,LastKnownSize}` — opacity `(100-pct)/100` clamped 5-50%, geometry restored only when auto-position is off, persisted on close, malformed geometry falls back to 580x500 | `qtranslate/qt/image_search.py`, Appearance page "Image search" group |
| `closePopupsOnClickOutside` | `Appearance.ClosePopupsOnClickOutside` (default on), read live per outside click; pinned popups and non-active instances unaffected | `qtranslate/qt/popup.py`, Appearance page checkbox |
| `uiScale` (JSpinner 75-300 step 25) | `Appearance.UiScale` → `QT_SCALE_FACTOR` set before QApplication creation; env var wins; takes effect next start (Qt reads it once — upstream applies live via FlatLaf UIScale) | `qtranslate/qt/app.py::_apply_ui_scale`, Appearance page "Interface" group |
| `popupIdleTimeoutSeconds` | `Appearance.PopupTimeout` auto-hide delay combo (native key, seconds) | `qt/options/appearance.py`, `qt/popup.py` |
| `popupTransparencyPercentage`/`isPopupAutoSizeEnabled`/`isPopupAutoPositionEnabled` | `Appearance.Transparency` (0-255 alpha), `PopupAutoSize`, `PopupAutoPos` | native keys, same panel |
| `uiFontConfig`/`editorFontConfig`/`editorFallbackFontConfig` | Single-font contract: `General.FontName`/`TextSize` resolve through `qtranslate.fonts.resolve_font` for BOTH controls (`qtranslate_style._ui_font`) and panes (`_pane_font`) | `qtranslate/fonts.py`, Basics page font rows — divergence: `.tmp` splits UI/editor/fallback fonts; the port keeps native 6.10's one font |
| `quickDictionary*` popup fields (`isQuickDictionaryAutoPositionEnabled`, `isQuickDictionaryPinned`, `quickDictionaryIdleTimeoutSeconds`, `quickDictionaryLastKnownPosition/Size`, `quickDictionaryTransparencyPercentage`) | N/A — `.tmp` dictionary hotkey is a floating popup; the port's is a persistent window (native 6.10 model). Conversion evaluated and rejected — see "QuickDictionaryDialog evaluation" pass below | recorded divergence |
| `serviceSelectorAppearance`, `toolbarVisibility.isHistoryBarVisible`/`isLanguageBarVisible`/`isServicesPanelVisible` | `General.ServiceSelectorAppearance` (ICONS_ONLY/ICONS_AND_TEXT/TEXT_ONLY -- main-window strip cells AND the popup's hover strip, with .tmp's no-icon name fallback), `General.ShowHistoryBar`/`ShowLanguageBar`/`ShowServicesPane` (back/forward pair, tool row, provider strip) | `qtranslate/config.py::service_selector_appearance`, `qt/main_window.py::apply_pane_visibility`, `qt/popup.py::_set_hover`, `qt/options/basics.py` Toolbars/Service selector groups, `qtranslate/migrate.py` both directions |
| `isDictionaryAutoPopupEnabled`, `donationNudgeShown`, `interfaceLanguage`, `layoutPresetId`, `serviceSelectorStyle`, `toolbarVisibility.isStatusBarVisible`, `showDictionaryPanel` | recorded divergences (promo/i18n/layout-engine/selector-style/status-bar/dictionary-window — see table above) | — |

Pinned by `tests/regress_image_search_prefs.py` (image-search
geometry/opacity + uiScale env bridge), `tests/regress_qt_features.py`
(page sizes), `tests/regress_options_roundtrip.py` — **173 suites
green**.

## .tmp settings-parity pass 2 -- editor font split + UI i18n chrome

| .tmp source | Port | Where |
|---|---|---|
| `editorFontConfig`/`editorFallbackFontConfig` (AppearancePanel fonts_group) | `General.EditorFontName`/`EditorTextSize` -- editor font for the text panes and the quick popup's result/definition; empty inherits the UI font (`General.FontName`/`TextSize`). Qt's own per-glyph fallback covers `editorFallbackFontConfig` (no manual per-run fallback needed) | `qtranslate/fonts.py::resolve_editor_font`, `qt/main_window._pane_font`, `qt/popup.py`, Appearance page "Interface" group |
| `interfaceLanguage` + `LocalizationManager` packs | `General.LocaleFoderName` now drives captions/sidebar/buttons/page labels/tray+context menus via `locale.ui_pack`/`ui_caption`/`ui_page_caption`/`ui_control_caption` | `qtranslate/locale.py`, `qt/options/base.py::_localize_page`, `qt/tray.py::_ml`, `qt/context_menus.pack_labels`, window `setWindowTitle`s |

Pinned by `tests/regress_ui_i18n.py` (Vietnamese chrome offscreen),
`tests/regress_fonts.py` (editor-font resolution), `tests/regress_locale.py`
(ui_pack/caption helpers) — **174 suites green**.

## Legacy menu pass -- toggles 60-62, startup action 85-88, Help submenu

| Native item | Port | Where |
|---|---|---|
| Menu 181 "Clear input on Drag && Drop" (`0x8063`) | `General.ClearInputOnDragDrop` (default on) -- drop replaces source text when on, appends with newline when off | `qt/main_window._drop_text` |
| "Auto-cleanup of translation" (`0x8077`) | `General.AutoCleanupTranslation` (default off) -- clears output/back panes when source becomes empty, except while browsing history | `qt/main_window._maybe_auto_cleanup` |
| "Save contents on exit" (`0x8075`) | `General.SaveContentsOnExit` (default on) -- gates `Contents.EditSource/EditTranslation/EditBackTranslation` persist+restore | `qt/main_window._contents_enabled` |
| "On startup" radio group (`0x806F`-family, ids 85-88) | `General.MainWindowStartupAction` int 0/1/2 (show / minimize to tray / restore previous state) + `General.LastWindowVisible` persisted on quit; legacy `MainWindowShowOnLoad` kept coherent and used as fallback for configs that predate the key | `qt/main_window._set_startup_action`, `qt/app._persist_window_state`, startup derivation |
| Menu 181 "Extended" (`0x802D`) | **left disabled -- semantics unrecoverable.** Neither this binary's decompile nor `.tmp` (`Configuration`) defines what the flag controls; guessing would fake behavior | `qt/main_window` dead entry |
| Menu 181 "Help" (`0x8130`-family) | submenu matching `.tmp` `OptionsPopupMenu.helpSubmenu`: How to use (bundled `help.txt`), Contact us (project page), Check for updates (`update_check.check_now`), auto-check toggle (`Update.CheckForUpdates`, same key as the Updates page) | `qt/main_window._build_nav_menu`, `_show_help`, `_contact_us`, `_set_auto_update` |

`_build_nav_menu` was split from `_nav_menu` so tests can inspect the menu
without entering the modal `exec` loop. Pinned by
`tests/regress_menu_toggles_60_62.py` (28 assertions: toggle checkability,
drag/drop replace-vs-append, auto-cleanup, save-on-exit gating, startup
radio group + legacy fallback, Help submenu) -- **175 suites green**.

## .tmp AutoLookupCoordinator pass -- dictionary auto-popup flag + panel refresh

| .tmp source | Port | Where |
|---|---|---|
| `isDictionaryAutoPopupEnabled` (`dictAutoPopupCheck`, "Show floating popup for single words") | `General.DictionaryAutoPopup` (default true) -- gates the WHOLE auto-lookup exactly like upstream's coordinator filter: inline gloss AND dictionary refresh both stop when off | `qt/app._inline_pick`, Languages page checkbox |
| `dictionaryAutoSource` UI (`dictAutoLookupCheck` + "Look up:" radios, OFF/TRANSLATED/SOURCE) | `General.DictionaryAutoSource` was already consumed by `_inline_pick` but had NO options UI -- now exposed: checkbox "Automatically look up single-word translations" + "Look up: Translation/Source" combo (disabled when off, upstream `dictAutoUseTranslated/Source.isEnabled` rule) | `qt/options/languages.py` |
| AutoLookupCoordinator panel refresh (`panelVisible && mainVisible` -> `setDictionarySearchWord` + `LookupWord`, same-word dedup, never opens) | `_auto_dict_refresh`: an already-visible DictionaryWindow gets `inp` set + `do_search()`; hidden/absent window untouched; `_auto_dict_word` dedups repeats | `qt/app._auto_dict_refresh`, called from `_refresh_inline_definition` |

The port's "popup" is the inline definition strip (the quick-popup gloss),
so the upstream label is rendered "Show dictionary popup for single
words". Pinned by `tests/regress_inline_definition.py` (+8 assertions:
flag gating, hidden/absent/dedup refresh) — LanguagesPage.SIZE is now
(644, 468).

Additional Configuration.kt fields audited this pass: `showDictionaryPanel`
is .tmp's docked dictionary panel (LayoutPanel checkbox) -- the port's
dictionary is a separate window (native 6.10 model), so the field maps to
"no equivalent; the auto-refresh above covers its lookup role". The
remaining fields (`mainWindowSize/Position` -> `General.WindowGeometry`,
`clearHistoryOnExit` -> `General.ClearHistoryOnExit`, `network` ->
`Proxy.*`, fonts/theme/selector/layout fields) were already ported or
recorded as deliberate divergences above.

## MainStore policy pass -- lookup sessions, quick comparison, input cleaning

| .tmp source | Port | Where |
|---|---|---|
| `LookupSessions.DictionaryLookupSession` / `ImageLookupSession` (new search cancels prior delivery) | generation counters: `_search_gen` in DictionaryWindow.do_search and image_search.search drop stale results | `qt/dictionary.py`, `qt/image_search.py` |
| `MainTranslationPolicy.prepareInputText` via `UpdateInputText` (visible pane cleaned: \n->space, \r dropped, one "  "->" " pass, trim) | `_maybe_remove_line_breaks` on `src.textChanged`; request layer already did the same via `reliability.normalize_request`. Flag cached against Options.json mtime so a normal keystroke costs a stat, not a parse | `qt/main_window.py` |
| `SPELL_CHECK_DEBOUNCE_MS` = 750 (was 800) | aligned | `qt/app._schedule_spell_check` |
| `PerformSpellCheckUseCase.resolveSpellCheckLanguage` user-locale fallback (full tag then base) | `_spell_lang` falls back to `locale.getlocale()` when source=AUTO and nothing detected | `qt/app._spell_lang` |
| `HandleTextToSpeechUseCase` `TextSource.ExtraOutput` + `determineLanguage` (Input->source/detected, Output->target) | `_speak_extra` + 🔊 button on the extra-output bar | `qt/app._speak_extra`, `qt/main_window` extra bar |
| `quickTranslationComparisonPolicy` (quick compares whenever >=2 effective translators, independent of layout) | `_popup_compare`: same untracked-daemon fan-out + generation guard as `_run_comparison` (fetch shared via `_compare_fetch`), rows render into the popup's new compare strip (`PopupWindow.compare`, capped ~8 lines, cleared per translation) | `qt/app._popup_compare`, `qt/popup.py` |

Pinned by `tests/regress_comparison.py` (+5 popup assertions),
`tests/regress_extra_output.py` (+5 listen assertions),
`tests/regress_menu_toggles_60_62.py` (+4 RemoveLineBreaks pane
assertions, incl. Kotlin's single-pass "  "->" " semantics).

## QuickTranslateDialog parity pass -- language row, shortcuts, listen source

| .tmp source | Port | Where |
|---|---|---|
| `QuickTranslateDialog` top panel: source `LanguageComboBox`, swap button, target `LanguageComboBox` | `_lang_bar` row (LANG_ROW_H=22) between header and body: `cmb_src` (incl. Auto-Detect) / passive `btn_swap` QLabel / `cmb_tgt` (no auto); combos repopulate from `source_names()`/`target_names()` so pinned/disabled languages filter applies | `qt/popup.py`, `qt/app.popup_lang_changed` |
| `onSourceLanguageSelected`/`onTargetLanguageSelected` -> update pair, persist preferred*, `RetranslateQuickTranslate` | `popup_lang_changed`: sets `self.source`/`self.target`, `_persist_language` (LanguageFrom/To == preferred pair), `_refresh_language_combos`, `_refresh_detected_label`, `_popup_retranslate` -> `_translate_captured` on `_popup_src_full` | `qt/app.py` |
| `onSwapLanguages` -> `SwapLanguages` + `RetranslateQuickTranslate` (AUTO resolves to detected) | `popup_swap`: same auto->detected rule as `on_swap`, clears `_detected_src`, persists, syncs combos, retranslates | `qt/app.py` |
| popup keyboard shortcuts (WHEN_IN_FOCUSED_WINDOW): Ctrl+C copy / Ctrl+E listen / Ctrl+S swap / Ctrl+P pin | `QShortcut` WindowShortcut x4 on the popup; swap is a passive QLabel (ui_match popup-no-buttons invariant kept) | `qt/popup.py` |
| `ListenToText(TextSource.Input)` -- popup listen reads the SOURCE text with source/detected language | `_icon_listen` uses `_source_text` + explicit-or-detected source lang, not the result | `qt/popup.py` |

Pinned by `tests/regress_popup_smoke.py` (+10 assertions: combo
population, auto exclusion, delegation, shortcut registration).

## QuickDictionaryDialog evaluation -- popup vs persistent window (qt-v4m)

Question: should the port's `DictionaryWindow` gain a floating-popup
mode behind a setting, matching `.tmp`'s `QuickDictionaryDialog`?

**What `.tmp` actually does.** `.tmp` ships THREE dictionary surfaces:
`DictionaryPanel` (docked in the main window, `showDictionaryPanel`),
`DictionaryDialog` (a persistent `JDialog` opened from menus), and
`QuickDictionaryDialog` — the floating popup that IS the dictionary
hotkey target: `HotkeyAction.SHOW_DICTIONARY` (Ctrl+D, GLOBAL) is
labelled "open floating dictionary popup" (`HotkeyBinding.kt:18`) and
`MainAppFrame.onShowDictionary` dispatches `MainIntent.ShowQuickDictionary`
with the mouse-captured `selectedText`. The popup is a
`FloatingPopupBehavior` window: undecorated, always-on-top,
auto-positions near the cursor, idle-hides with a fade unless pinned,
draggable/resizable, with the six `quickDictionary*` Configuration
fields (auto-position, pinned, idle timeout, last position/size,
transparency). Its content is a REDUCED UI: a service `JComboBox`, word
chips, and `DictionaryResultView` — no history walk, no service strip,
no strip/":" menus.

**Why popup mode was rejected for the port.**

- `DictionaryWindow` (`qt/dictionary.py`) is a native 6.10 clone: every
  widget is `put()` at absolute coordinates measured off capture 2132
  inside a fixed `Base` window. It cannot be reparented into a frameless
  auto-hide shell — a popup variant would be a SECOND layout duplicating
  the module, not a mode of the same window.
- The popup mechanics the port already has (frameless/tool-window flags,
  `WA_MacAlwaysShowToolWindow`, cursor placement with screen flip,
  pin/drag/idle-hide, `WindowPopupPlacement` persistence, outside-click
  dismissal) live inside `PopupWindow` (`qt/popup.py`) entangled with
  translate state — `_fill`, the provider strip, the compare board,
  `Appearance.Popup*` keys. There is no shared `FloatingPopupBehavior`
  equivalent to reuse; extracting one is a refactor beyond this bead,
  and duplicating ~300 lines for a second consumer is exactly the
  abstraction the agent guide warns against.
- The port's dictionary workflows have NO popup counterpart: the `<`/`>`
  search-history walk (`_queries`/`_step_query`), the service strip with
  "Show info"/"Remove dictionary" menus, the ":" menu -> History window,
  and free resize. `.tmp`'s popup itself lacks all of these — porting it
  would DROP features, not wrap them.
- `.tmp` keeps BOTH surfaces (popup for the hotkey, `DictionaryDialog`
  for menus); the port's single persistent window already covers the
  persistent role, and the quick-translate popup already carries the
  adjacent quick-lookup affordance (the one-line inline-definition
  gloss plus the book icon seeding `_dict_word` -> `open_dictionary`).
- Trigger mismatch: `.tmp`'s hotkey is fed by mouse-capture selection;
  the port's `HotKeyDictionary` opens bare and `HotKeyDictionaryClipboard`
  seeds from the clipboard. Matching `.tmp` would need the selection
  pipeline wired into the dictionary hotkey first — plumbing for a
  surface that was rejected anyway.

**Net:** the divergence stands and is final for this pass. The port
keeps the native 6.10 persistent-window model; `quickDictionary*`
fields remain unported (recorded above). If a floating dictionary is
wanted later, the clean path is extracting a shared popup-behavior base
from `PopupWindow` and building a purpose-laid-out popup — a feature
proposal, not a parity gap.

## NetworkConfig pass -- shared retry policy + per-host timeouts

| .tmp source | Port | Where |
|---|---|---|
| `NetworkConfig.retryEnabled`/`maxRetries`/`retryInitialDelaySeconds` (KtorHttpClient HttpRequestRetry) | `Internet.RetryEnabled`/`MaxRetries`/`RetryDelayMs`; `_net_open` retries 429 (any method) + 5xx (idempotent only) + transport errors, exponential backoff `base*2^i` + jitter | `qtranslate/session.py`, Internet page "Retries" group |
| `HttpRequestRetry` Retry-After honour (delta-seconds + HTTP-date) | `_retry_after_seconds`, capped at upstream's `MAX_RETRY_AFTER_SECONDS=600` | `qtranslate/session.py` |
| `hostTimeoutSeconds` per-host overrides | `Internet.HostTimeouts` {host: seconds}; `_host_timeout` overrides the shared `Internet.Timeout` per request URL | `qtranslate/session.py`, `qtranslate/config.py` |
| `connectTimeoutSeconds`/`socketTimeoutSeconds` split | Divergence: urllib exposes one timeout; `Internet.Timeout` (native key) covers the whole request | recorded |
| `maxConnectionsPerHost`/`maxConnectionsTotal` | Divergence: urllib has no connection pool; nothing to cap | recorded |
| `proxyUrl`/`proxyUsername`/secret-store password | `Proxy.*` native keys (type/host/port/user/pass) already on the Internet page | `qt/options/internet.py` |

Pinned by `tests/regress_network_retry.py` (24 assertions).

## Configuration.kt field-by-field audit (68 fields)

Every `Configuration.kt` val was cross-checked against the port. The last
gaps closed in this pass:

| .tmp field | Port | Where |
|---|---|---|
| `summaryLength` / `rewriteStyle` (`StandardOptions.SUMMARY_LENGTH`/`REWRITE_STYLE`, TranslationPanel combos) | `General.SummaryLength` (SHORT/MEDIUM/LONG) + `General.RewriteStyle` (FORMAL/CASUAL/CONCISE/DETAILED/SIMPLIFIED); `_extra_output` already passed them to `ai_translate.summarize/rewrite` -- only the config keys and UI were missing | `qtranslate/config.py`, Languages page bottom row (SIZE 512) |
| `network` (`NetworkConfig`) | `Internet.RetryEnabled`/`MaxRetries`/`RetryDelayMs`/`HostTimeouts` + `_net_open` retry loop | see NetworkConfig pass above |

Fields confirmed already mapped in earlier passes: `activeServicePresetId`,
`servicePresets`, `autoCheckForUpdates`, `autoCopyTranslation`,
`clearHistoryOnExit`, `closeButtonBehavior`, `closePopupsOnClickOutside`,
`dictionaryAutoSource`, `disabledServices`, `editorFontConfig` (partial --
see font-split row), `extraOutputSource`, `extraOutputType`,
`hotkeys`, `imageSearch*`, `isDictionaryAutoPopupEnabled`,
`isGlobalHotkeysEnabled` (`HotKeys.EnableHotKeys`), `isHistoryEnabled`
(`General.EnableHistory`), `isInstantTranslationEnabled`,
`isPopupAutoPositionEnabled`/`isPopupAutoSizeEnabled`/
`popupTransparencyPercentage`/`popupIdleTimeoutSeconds` (native keys),
`isRemoveLineBreaksEnabled`, `isSpellCheckingEnabled`
(`General.SpellChecking`), `launchOnSystemStartup` (OS-level
registry/LaunchAgent via `startup_entry()`), `mainWindowSize`/
`mainWindowPosition` (`saveGeometry`/`restoreGeometry` blob),
`minimizeButtonBehavior` (`MinimizeToTrayOnMinimize`),
`pinnedLanguages`, `popupLastKnownPosition`/`Size`
(`WindowPopupPlacement`), `preferredSourceLanguage`/
`preferredTargetLanguage` (`LanguageFrom`/`To`), `selectionBehavior`,
`selectionReadSource`, `showDictionaryPanel` (see divergence),
`themeId`, `translationRules`, `uiScale`, `uiFontConfig` (partial),
`useUnifiedTitleBar` (N/A -- Swing-only), `configVersion`/`type`
(serialization internals).

Recorded divergences (architectural, not gaps):
- `layoutPresetId`, `serviceSelectorStyle` -- .tmp's composable
  layout engine and its ENHANCED selector (per-role dropdown pickers,
  `TranslatorSelector.rebuildEnhanced`) have no counterpart in the
  native-6.10-clone window. The port's provider strip IS .tmp's
  CLASSIC arrangement, so `serviceSelectorAppearance` and the
  `toolbarVisibility` bar flags ported cleanly
  (`General.ServiceSelectorAppearance`, `ShowHistoryBar`,
  `ShowLanguageBar`, `ShowStatusBar`; `isServicesPanelVisible` was
  already `ShowServicesPane`). `isStatusBarVisible` landed with
  `qtranslate/qt/statusbar.py`: the port's status bar is the
  notification half of upstream's `StatusBar` -- latest bus
  notification chip (severity glyph + title/body, "Ready" when
  empty) plus a click-to-list history menu standing in for
  `NotificationPopover`; upstream's status-message pipeline
  (`StatusCode`/`UpdateStatusBar`) and the loading progress bar
  have no port counterpart and stay divergent. Still divergent:
  `showDictionaryPanel` (the dictionary
  is a separate window -- see below).
  **ENHANCED evaluated (qt-ldc, round 3): divergence confirmed, no
  code.** `rebuildEnhanced` renders three labelled combos --
  Translate / Dictionary / Voice -- each writing the active preset's
  `selectedServices[role]`, plus a per-combo configure gear. Every
  role's selection is already reachable in the port without a new
  main-window widget: TRANSLATOR is the provider strip itself (main
  window AND the popup's hover strip -- a combo would duplicate the
  buttons one row up); TTS is the Options > Services "Preferred
  services" combo (`General.PreferredServices.tts`, consumed by
  `player.py`) -- the same page also covers spell and OCR, roles
  ENHANCED does not even show inline; DICTIONARY has no honest
  counterpart because .tmp picks ONE active dictionary plugin
  (`LookupWordUseCase` -> `getActiveService<Dictionary>`) while the
  port's `dictionary_search._enabled_dict_keys` fans out over every
  enabled dictionary (`DictionariesOrder` minus
  `DisabledDictionaries`), so the enable/order controls on the same
  Options page are the equivalent -- there is no single-active-dict
  slot for a picker to fill. `.tmp`'s own default IS ENHANCED
  (`Configuration.kt` serviceSelectorStyle), but the port's strip is
  a deliberate presentation choice matching its native-6.10 chrome;
  building inline combos would add a redundant second way to set
  values Options already owns.
- `quickDictionary*` fields and `showDictionaryPanel` -- .tmp's
  dictionary is a popup/dock; the port's is a separate window (native
  6.10 model). The auto-refresh coordinator still only touches a
  VISIBLE dictionary, matching upstream.
- `iconSetId` -- .tmp ships named icon packs ("lucide"); the port's
  chrome uses the native captures' own glyphs.
- `legacySelectionIconEnabled` -- one-shot v6->v7 migration field,
  already consumed upstream; the port starts at the migrated shape.
- `donationNudgeShown` -- promo bookkeeping, not a feature.
- `interfaceLanguage` + TOML locale packs -- port chrome is localized
  through the native lang.json packs (see ui_i18n pass); .tmp's dotted
  keys are a different string table.
- `editorFallbackFontConfig` -- Qt per-glyph fallback covers it.

## SettingsSearch pass -- Options dialog search field

| .tmp source | Port | Where |
|---|---|---|
| `SettingsSearchController` (field above page list, NAV_TREE/NAV_RESULTS/NAV_EMPTY cards, Down-to-results, hit -> navigate + anchor) | `_search` QLineEdit in the sidebar chrome; typing swaps page rows for a `QListWidget` of hits ("page › section" tooltip path); Enter activates the first hit; no-hits card names the query; clearing restores rows | `qt/options/base.py` |
| `SettingsSearchIndex` (lazy build once per dialog, panels built on first search) | `_search_index()` visits every page through `_show_page` on first query, caches on the shell; `Extensions` excluded like upstream's PluginsPanel | `qt/options/base.py` |
| `SettingsPanel.SettingEntry` collected via instrumented addCheckbox/addRow/registerSearchEntry | `_collect_search()` scans the built page: body QLabels heading a row + QCheckBoxes are entries; unlabelled controls register by tooltip (the proxy rows' "Proxy host" etc. -- upstream's registerSearchEntry equivalent) | `qt/options/base.py` |
| Hit anchor reveal | `_flash_anchor()` highlights the widget at the recorded dialog coords for ~900ms (pages fit whole, so no scroll needed) | `qt/options/base.py` |

Bugs found and fixed while building the indexer:
- `UpdatesPage.build` connected `self._show_result`/`self._check_now` --
  page-class methods that do not exist on the Options shell
  (`cls.build(self)` runs with the shell as self): navigating to
  Updates CRASHED. Now module-level `_check_now(shell)`/`_show_result(shell)`.
- `InternetPage`/`ServicesPage` grew SIZE without CHROME: the footer
  rule/buttons stayed at the 362px coordinates and the new groups
  overlapped them. Both now carry the grown-page CHROME.
- The Languages page's two dictionary-auto checkboxes used
  `QCheckBox(self, text)` (wrong arg order -> empty caption) + `move()`
  in client coords (26px low, overlapping the rows beneath). Now
  `QCheckBox(text)` + `put()` screenshot coords.
- The Internet page's "Retry failed requests" checkbox was created
  without `show()` -- invisible. Now uses the `check()` helper.

Pinned by `tests/regress_options_search.py` (16 assertions).

## Remaining .tmp surfaces audit -- dialogs, recorder, snipping tool

| .tmp surface | Port | Verdict |
|---|---|---|
| `SnippingToolDialog` + `ScreenCaptureController` (region select -> OCR, keys S/C/Enter/arrows/Esc/Delete) | `qt/ocr_pick.py` RegionPicker + `app.py` OCR flow | ported (native 6.10 keys, same single `_grab_png` path) |
| `HotkeyRecorderDialog` (modal recorder: special-key buttons, live modifier preview, conflict check) | `qt/options/hotkeys.py` `_Recorder` eventFilter + `_conflicting_key` dialog + armed-state chip strip | equivalent coverage: same key coverage (F1-F24, arrows, nav keys, Esc-arm, Delete-unbind), conflict prompt, enable toggle, bit15 double-press capture, Double-Ctrl tap on the main row. **2026-11-08:** the convenience half landed too — while a binding is armed the hint line swaps for a chip strip (Ctrl/Alt/Shift/Win pending-modifier toggles, Esc/Tab/Ent/Spc/Bksp/arrows key chips, Cancel) and the row shows a live held+pending modifier preview. Residual divergence: .tmp's recorder is a separate modal dialog; the port records inline on the row |
| `InfoDialog` (About) | `QtApp.show_about` via tray | ported |
| `UpdateDialog` | `update_check.show_update_result` shared by tray/manual/startup auto-check; platform-asset "Download" button (`select_download_asset`, port of `ReleaseAssets.kt`) | ported |
| `LanguageEditorDialog` (disabled languages) | Languages page disabled-language UI | ported |
| `DynamicPluginSettingsDialog` | Extensions page generic ext settings | ported |
| `QuickDictionaryDialog` | `qt/dictionary.py` DictionaryWindow (native 6.10 window model) | divergence recorded |

Every .tmp UI surface, use case, plugin role, and Configuration field
is now either ported or recorded as an architectural divergence.
