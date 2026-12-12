"""The dictionary lookup — native's dict-task builder (FUN_00414f54).

The lookup itself is not a view thing: it resolves the dictionary
language, asks the selected dictionary services, tries the offline
XDXF dictionaries, and renders the cards. The window around it (the
entry, the service strip, the result pane) is the view's.

It lives here, in Core, because the tkinter front end had it inside
its dictionary window and the PySide6 front end needs the same
behaviour — and because a headless test can now exercise it without
opening a window.

Evidence for the pieces:

* the dictionary language is ``General.LanguageDictionary``, a Google
  language INDEX (17 = "en"), and native overwrites the request's
  target with it when the target is "auto"
  (``docs/review/DICT_LANG_BUILDER_2026-10-15.md``);
* the offline dictionaries come first (native's OfflineDictionaries
  list), then the selected online ones;
* ``DictionaryExactSearch`` (options +0x181) makes the match exact;
  off, it is broadened to a substring match.
"""
from __future__ import annotations

# The dictionary services, by the key the registry uses. The display
# name in the strip is what the settings file names them by, and the
# registry's key is the first word of it in lower case.
SERVICE_KEYS = {
    "Google Search": "google-search",
    "Wikipedia": "wikipedia",
    "Multitran": "multitran",
    "ImTranslator": "imtranslator",
    "WordReference": "wordreference",
    "Babylon": "babylon",
    "Reverso": "reverso",
    "Urban Dictionary": "urban",
    "ABBYY Lingvo Live": "lingvo",
    "youdao": "youdao",
    "Oxford Learner Dictionary": "oxford",
}


def dictionary_language(cfg: dict | None = None) -> str:
    """The language the dictionary lookup runs in, as a code.

    ``General.LanguageDictionary`` holds a Google language INDEX (17 is
    "en"), the same table the main window's language pair uses. A
    language the table does not have falls back to "en", which is what
    native does.
    """
    try:
        if cfg is None:
            from qtranslate import config as _C
            cfg = _C.load() or {}
        from qtranslate import config as _D
        index = int((cfg.get("General", {}) or {}).get(
            "LanguageDictionary", _D.LANG_DEFAULTS["LanguageDictionary"]))
    except Exception:
        index = 17  # the native default; the table import path failed too
    try:
        from qtranslate.services.google_translate import SUPPORTED_LANGS
        table = list(SUPPORTED_LANGS)
    except Exception:
        table = []
    code = table[index] if 0 <= index < len(table) else "en"
    if code in (-1, "auto"):
        code = "en"
    return code


def parse_words(text: str, limit: int = 20) -> list:
    """The word split behind the dictionary chip strip (.tmp
    ``DictionaryChipController.parseWords``).

    The input is split on commas and whitespace; a token becomes a chip
    word only when it is at least two characters of letters,
    apostrophes and hyphens. Duplicates collapse (first occurrence
    wins) and the strip is capped at ``limit`` chips.
    """
    import re as _re
    out = []
    for tok in _re.split(r"[\s,]+", text or ""):
        w = tok.strip()
        if len(w) < 2:
            continue
        if not all(c.isalpha() or c in "'-" for c in w):
            continue
        if w not in out:
            out.append(w)
        if len(out) >= limit:
            break
    return out


def service_key(display_name: str) -> str:
    """The registry key for a dictionary service's display name."""
    # Extension dictionaries (``api.register_dictionary``) have no
    # display-name mapping -- their strip cell shows the key itself.
    try:
        from qtranslate import registry as _RG
        if display_name in getattr(_RG, "DICT_EXT", {}):
            return display_name
    except Exception:
        pass
    return SERVICE_KEYS.get(display_name, display_name.split()[0].lower()
                            if display_name else "")


def _enabled_dict_keys(cfg: dict | None = None):
    """The registry keys of the ENABLED dictionary services.

    ``DictionariesOrder`` ids minus ``DisabledDictionaries`` -- the same
    set ``qt/dictionary.py::_enabled_dict_ids`` computes for the strip.
    The settings file names dictionaries by numeric id and
    ``config.DICT_DISPLAY`` maps id -> display name, which
    ``service_key`` turns into the ``registry.DICTS`` key, so the filter
    lands on the same names ``search()`` iterates.

    Returns ``None`` when the config cannot be read: a broken settings
    file must not silently empty the lookup, so the caller then skips
    filtering entirely (every registry key stays eligible).
    """
    from qtranslate import config as _C
    try:
        if cfg is None:
            cfg = _C.load() or {}
        order = cfg.get("DictionariesOrder")
        if order is None:
            order = _C.DEFAULT_DICTIONARIES_ORDER
        disabled = set(cfg.get("DisabledDictionaries") or [])
        keys = set()
        for i in order:
            if i in disabled:
                continue
            name = _C.DICT_DISPLAY.get(i)
            if name:
                keys.add(service_key(name))
        return keys
    except Exception:
        return None


DICT_BUDGET_SECONDS = 20.0

# UI-facing failure string, deliberately distinct from
# dict_render.NO_RESULTS ("No results found for ..."): a lookup whose
# services errored/timed out must not read as "the word has no entry".
LOOKUP_FAILED = ("Dictionary lookup failed for '%s' — the dictionary "
                 "services could not be reached (%s). This does not "
                 "mean there are no results; check the connection "
                 "and try again.")


def _ask_one(fn, word, dsl, target, left):
    """One dictionary service under the remaining budget.

    Returns ``(frag, error)``: exactly one is meaningful. Runs on a
    daemon thread joined for ``left`` seconds inside a session
    deadline scope, so a hung service (or its Retry-After sleep)
    cannot outlive the fan-out budget; ``left=None`` = unbounded."""
    if left is None:
        try:
            return fn(word, dsl, target), None
        except Exception as exc:
            return None, exc
    if left <= 0:
        return None, TimeoutError("dictionary budget exhausted")
    import threading
    box = {}

    def work():
        try:
            from qtranslate import session as _S
            with _S.deadline_scope(left):
                box["frag"] = fn(word, dsl, target)
        except Exception as exc:
            box["error"] = exc

    t = threading.Thread(target=work, daemon=True, name="qt-dict")
    t.start()
    t.join(left)
    if t.is_alive():
        return None, TimeoutError(
            "timed out after %.1fs (dictionary budget)" % left)
    return box.get("frag"), box.get("error")


def search(word: str, exact: bool = True, services=None, target: str = "vi",
           cfg: dict | None = None, budget=DICT_BUDGET_SECONDS,
           report: dict | None = None):
    """Look ``word`` up. Returns ``(cards, summary)``.

    ``cards`` is the list the renderer takes -- ``(kind, title, text)``
    triples -- and ``summary`` is the plain text the result pane shows
    when the cards cannot be rendered as HTML.

    ``services`` is the list of display names to ask; None means every
    ENABLED dictionary the registry knows. ``DisabledDictionaries`` is
    honoured here too, not only in the Qt window: headless and direct
    callers used to fan out to every ``registry.DICTS`` entry and
    resurrect services the user unchecked on the Services page. An
    explicit ``services`` list is still honoured, but intersected with
    the enabled set -- a disabled id cannot be queried by name either.

    Issue #36: the fan-out is time-boxed to ``budget`` seconds TOTAL
    (``None`` = unbounded), and service errors/timeouts are distinct
    from an empty result: with no cards and at least one error the
    summary is ``LOOKUP_FAILED``, not "No results found". ``report``,
    when given, is filled with ``errors`` [(key, message)],
    ``timed_out`` [key], ``partial`` (cards AND errors) and
    ``budget_exhausted``.
    """
    import time as _time
    from qtranslate import dict_render as _DR
    from qtranslate import registry as _RG

    word = (word or "").strip()[:500]
    errors = []
    timed_out = []
    if report is not None:
        report.update(errors=errors, timed_out=timed_out,
                      partial=False, budget_exhausted=False)
    if not word:
        return [], ""

    dsl = dictionary_language(cfg)
    deadline = None if budget is None else _time.monotonic() + budget

    def left():
        return None if deadline is None else deadline - _time.monotonic()

    cards = []
    # The offline dictionaries first (native's OfflineDictionaries list).
    try:
        from qtranslate import config as _C
        from qtranslate import xdxf as _X
        offline = (_C.load() or {}).get("OfflineDictionaries", []) or []
        for path in offline:
            try:
                frag = _X.lookup(word, path, exact=exact)
                if frag:
                    cards.append(("xdxf",
                                  path.split("/")[-1].split("\\")[-1],
                                  frag[:8000]))
            except Exception as exc:
                errors.append(("xdxf", str(exc)[:200]))
    except Exception:
        pass

    enabled_keys = _enabled_dict_keys(cfg)
    # DICT_EXT entries have no DictionariesOrder id -- they are installed
    # deliberately, so they stay eligible unless the enabled filter is
    # unreadable (None), matching how id-less translate providers join
    # the strip. An extension entry wins over a built-in of the same
    # key, the same last-wins rule sdk.dict_lookup uses.
    ext = getattr(_RG, "DICT_EXT", {}) or {}
    if services is None:
        names = [k for k in _RG.DICTS
                 if enabled_keys is None or k in enabled_keys]
        names += list(ext)
    else:
        names = [service_key(n) for n in services]
    if enabled_keys is not None:
        names = [k for k in names
                 if k in enabled_keys or k in ext]
    def ask(keys):
        for key in keys:
            fn = ext.get(key) or _RG.DICTS.get(key)
            if fn is None:
                continue
            frag, exc = _ask_one(fn, word, dsl, target, left())
            if exc is not None:
                errors.append((key, str(exc)[:200]
                               or exc.__class__.__name__))
                if isinstance(exc, TimeoutError):
                    timed_out.append(key)
                if deadline is not None and left() <= 0:
                    if report is not None:
                        report["budget_exhausted"] = True
                    break
                continue
            if frag:
                cards.append((key, key, frag[:8000]))

    ask(names)

    if not cards and services is not None and len(names) == 1:
        # A single-service lookup that returns nothing must not end
        # the dictionary dead -- the old default (Google Search) did
        # exactly that for "hello" while Oxford answered in 2.2 s.
        # Fan out once to the remaining ENABLED dictionaries; a caller
        # that asked for the full set already tried them all, and a
        # multi-service caller chose its own scope.
        rest = [k for k in _RG.DICTS
                if k not in names
                and (enabled_keys is None or k in enabled_keys)]
        rest += [k for k in ext if k not in names]
        ask(rest)

    summary = "\n\n".join("===== %s =====\n%s" % (t, f[:800])
                          for _k, t, f in cards)
    if not summary:
        if errors:
            detail = "; ".join("%s: %s" % e for e in errors[:3])
            summary = LOOKUP_FAILED % (word, detail)
        else:
            summary = _DR.NO_RESULTS % word
    elif errors:
        summary += ("\n\n[partial: %d dictionary service(s) failed: %s]"
                    % (len(errors),
                       ", ".join(k for k, _m in errors)))
    if report is not None:
        report["partial"] = bool(cards and errors)
        report["error"] = bool(errors and not cards)
    return cards, summary


def render(cards, word: str) -> str:
    """The HTML page of the cards (native writes ``dict_last.html``)."""
    from qtranslate import dict_render as _DR
    try:
        return _DR.render_cards(cards, word)
    except Exception:
        return ""


# ------------------------------------------------------------------
# Inline definition (.tmp FetchInlineDefinitionUseCase): a one-line
# gloss that sits under a single-word translation. It is a glance,
# not a lookup -- quick, quiet, and every failure ends the same way:
# no definition and nothing said about it.
# ------------------------------------------------------------------

_FIRST_SENSE_BUDGET = 120      # Kotlin FIRST_SENSE_BUDGET
_SECOND_SENSE_THRESHOLD = 60   # Kotlin SECOND_SENSE_THRESHOLD
_TOTAL_BUDGET = 150            # Kotlin TOTAL_BUDGET
_SENTENCE_ENDINGS = set(".!?۔؟…")


def _plain(frag: str) -> str:
    """HTML fragment -> visible text (tags out, entities in, ws flat)."""
    import html as _h
    import re as _re
    txt = _re.sub(r"<[^>]+>", " ", frag or "")
    txt = _h.unescape(txt)
    return _re.sub(r"\s+", " ", txt).strip()


def _senses(frag: str):
    """Per-entry blocks of a dictionary fragment -> plain-text senses.

    Fragments are per-service HTML; <li>/<div> blocks are the closest
    thing to the Kotlin response's ``definitions`` list. Blocks that
    strip to nothing (headers, scripts) are dropped, and the caller
    keeps at most three.
    """
    import re as _re
    out = []
    # <li> entries are senses; <div> blocks are only a fallback --
    # service fragments also wrap headers/metadata in divs, and those
    # are not definitions.
    for pattern in (r"<li[^>]*>(.*?)</li>", r"<div[^>]*>(.*?)</div>"):
        for m in _re.finditer(pattern, frag or "", _re.S | _re.I):
            txt = _plain(m.group(1))
            if txt:
                out.append(txt)
            if len(out) >= 3:
                break
        if out:
            break
    if out:
        return out
    # No block markup: the whole fragment is one blob of text.
    txt = _plain(frag)
    return [txt] if txt else []


def _elide(text: str, budget: int) -> str:
    """Kotlin elide: cut at a word boundary, drop dangling punctuation."""
    if len(text) <= budget:
        return text
    cut = text[:budget]
    boundary = cut.rfind(" ")
    kept = cut[:boundary] if boundary > budget // 2 else cut
    return kept.rstrip(" ,;:.،؛") + "…"


def _within_budget(meanings):
    """Kotlin withinBudget: first sense always, a second only when it
    still fits -- the difference between a glance and a paragraph."""
    if not meanings:
        return ""
    first = _elide(meanings[0], _FIRST_SENSE_BUDGET)
    if len(meanings) == 1 or len(first) > _SECOND_SENSE_THRESHOLD:
        return first
    sep = " " if first[-1:] in _SENTENCE_ENDINGS else " · "
    combined = first + sep + meanings[1]
    return combined if len(combined) <= _TOTAL_BUDGET else first


def inline_definition(word: str, src: str = "", tgt: str = "") -> str:
    """The one-line gloss for ``word``, or "".

    ``word`` must already be a single token -- the caller decides which
    side of the translation to ask about (Kotlin's Candidate order:
    translated word first, source word as fallback). The lookup fans
    out through the same ``search`` the dictionary window uses, so
    enabled dictionaries, offline XDXF and extension dictionaries all
    answer; the first non-empty card wins.
    """
    word = (word or "").strip()
    if len(word) < 2 or any(c.isspace() for c in word):
        return ""
    try:
        cards, _summary = search(word, exact=True,
                                 target=(tgt or "vi"))
    except Exception:
        return ""
    for _kind, _title, frag in cards:
        try:
            senses = _senses(frag)
        except Exception:
            continue
        if senses:
            out = _within_budget(senses)
            if out:
                return out
    return ""
