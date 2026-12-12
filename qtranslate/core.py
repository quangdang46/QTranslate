"""Engine result value object — Phase 5 public type (review before code: done).

Settled design: ``docs/review/CORE_RESULT_SHAPE_2026-10-10.md``, reviewed in
``docs/review/CORE_RESULT_REVIEW_2026-10-10.md`` ("§2 agreed, code may be
written against it").

What this replaces, and why one type: ``do_translate`` returns ``str`` and
cannot express source language, phonetics, or which provider answered;
``reliability.Result`` has the right fields but is reliability's type;
``google_translate._ROMANIZATION`` carries J7's phonetics through module
state because the ``_t_*`` contract is a bare ``str``; ``common.ResponseData``
is the Common.js compatibility shim, not the contract. Two callers already
want different fields from the same place (J7 needs ``phonetics``, the
reliability adapter needs ``provider_used``/``failures``), so this is one
type, not a refactor of each.

Migration order (per the sketch §4, alias-first) — **all four steps landed**:
1. ~~``core.Result`` exists as a new type.`` ◆ landed 09e7edc
2. ~~``reliability.Result = core.Result`` as a name rebinding (not a
   subclass), only when both sides land together.~~ ◆ landed 45073e1 —
   rebinding moved to the top-of-file import (this commit).
3. ~~Move call sites — ``ProviderRouter.translate`` first, then
   ``do_translate``.~~ ◆ landed bbe9909 (router) + 5f18daa (do_translate).
4. ~~Delete the ``reliability.Result`` name only after nothing imports it.~~
   ◆ landed here: the dead ``class Result`` definition is gone; the
   ``Result = _CoreResult`` mid-file import and the ``R.Result`` import in
   tests were the last `reliability.Result` shape references.
"""
from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from qtranslate.reliability import Failure


# APPEND-ONLY RULE: new fields go at the END of this dataclass, after the
# existing fields, keyword-defaulted. ``ProviderRouter.translate`` builds a
# Result with six positional arguments, and a dataclass's positional
# construction validates arity and nothing else — so inserting a field
# anywhere before the end silently mis-binds every value (verified in the
# review §2: six-positional construction against an insert shape assigns
# requested=1, failures='n' with no exception). The position is part of the
# design, not a detail.
@dataclasses.dataclass(frozen=True)
class Result:
    # --- lifted verbatim from reliability.Result, in their existing order ---
    provider_used: str
    text: str
    requested: str = ""
    failures: tuple[Failure, ...] = ()
    attempts: int = 0
    note: str = ""
    # --- Phase 5 additions; APPENDED, so positional calls are unchanged ---
    phonetics: str = ""  # native entry[5]; Google's dt=rm fills it
    # PORT-side; no native slot (the slot that first looked like a language
    # code pair turned out to be formatter state — sketch §3a). The integer
    # index is the shared vocabulary across all five provider tables.
    source_language: int | None = None
    # Issue #36: the answering provider's text limit cut the input, so
    # ``text`` translates only a prefix of what the user asked for.
    # Appended last (append-only rule above); ``note`` carries the
    # human-readable counts for surfaces that only show the note.
    truncated: bool = False

    @property
    def partial(self) -> bool:
        """Alias for ``truncated``: a partial (prefix-only) answer."""
        return self.truncated

    @property
    def ok(self) -> bool:
        """True when some provider answered.

        ``provider_used`` is set to the fallback that answered, so ``ok``
        means "some provider answered" — the property ``do_translate``
        branches on. A route that exhausted its budget produces
        ``provider_used=''`` and a non-empty ``note``: not ok, correctly.
        """
        return bool(self.provider_used)

    @property
    def source_language_code(self) -> str:
        """The detected/concrete source as an ISO code (popup header needs
        the code, but the field stays an int index — the shared vocabulary
        across all five provider tables. ``""`` when unset, so call sites
        can fall back with ``or``."""
        if self.source_language is None:
            return ""
        try:
            from qtranslate.services.google_translate import SUPPORTED_LANGS
            code = SUPPORTED_LANGS[self.source_language]
            return "" if code == -1 else str(code)
        except Exception:
            return ""


@dataclasses.dataclass(frozen=True)
class TranslationRequest:
    """Phase 2 domain model (`IMPLEMENTATION_PLAN.md` Phase 2 deliverable).

    The request-side value object `ARCHITECTURE.md` §3.1 requires: the
    fallback guarantee "preserve the request across providers" is
    STRUCTURAL here (the same frozen object travels the whole chain), not
    a convention about passing seven positional arguments in order.
    `detect()`/`shaped()` return derived copies, so a provider that
    mutates `src` (auto-detect) cannot corrupt the original for the next
    fallback.
    """
    service: str = "google"
    text: str = ""
    target: str = "vi"
    src: str = "auto"
    auto_detect: bool = False
    back_translate: bool = False

    def with_src(self, src: str) -> "TranslationRequest":
        """A copy with the source replaced (post-detect)."""
        return dataclasses.replace(self, src=src)

    def shaped(self, text: str) -> "TranslationRequest":
        """A copy with request-shaping applied (RemoveLineBreaks + cut).

        Shaping changes text only; src/tgt pass through unchanged — the
        same invariant the router's `normalize_request` enforces.
        """
        return dataclasses.replace(self, text=text)
