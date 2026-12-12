"""Issue #36 part B: truncation honesty, detect/dictionary budgets,
OCR cloud consent + image cap, PDF layout partial reporting.

Mock-based, no network: providers/detectors/dictionaries/OCR stages
are stubs; the only files are temp fixtures. Config is isolated to a
temp Options.json before anything loads it (AGENTS.md).
"""
import io
import os
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qtranslate import config as _CFG  # noqa: E402
_TMP = tempfile.mkdtemp(prefix="qt-p1b-")
_CFG.DEFAULT_PATH = os.path.join(_TMP, "Options.json")
_CFG.save({})

fails = []
n = [0]


def ck(name, cond, detail=""):
    n[0] += 1
    if not cond:
        fails.append("%s -- %s" % (name, detail))


# ------------------------------------------------------------------
# 1. Truncation honesty
# ------------------------------------------------------------------
from qtranslate.core import Result  # noqa: E402
from qtranslate import reliability as R  # noqa: E402

ck("Result.truncated defaults False", Result("p", "t").truncated is False)
ck("Result.partial aliases truncated",
   Result("p", "t", truncated=True).partial is True)

seen = {}


def mk(name):
    def fn(text, src, tgt):
        seen[name] = text
        return "T:" + name
    return fn


# Requested provider would truncate (bing 1000), a fallback can take
# the full text (yandex 10000): full-text provider goes first.
pr = R.ProviderRouter({"bing": mk("bing"), "yandex": mk("yandex")},
                      order=["bing", "yandex"])
res = pr.translate("bing", "x" * 3000, "en", "vi")
ck("larger-limit fallback attempted first",
   res.provider_used == "yandex", repr(res))
ck("fallback received the FULL text", len(seen.get("yandex", "")) == 3000)
ck("full-text answer not flagged truncated", res.truncated is False)
ck("truncating provider not called", "bing" not in seen)

# No provider can take it whole: answer is flagged partial.
seen.clear()
pr = R.ProviderRouter({"google": mk("google")}, order=["google"])
res = pr.translate("google", "y" * 6000, "en", "vi")
ck("truncated answer flagged", res.truncated is True and res.partial)
ck("provider saw only its limit", len(seen["google"]) == 5000)
ck("note names the truncation with counts",
   "partial" in res.note and "5000" in res.note
   and "6000" in res.note, res.note)

# Chunking provider (mymemory, limit None) never truncates.
seen.clear()
pr = R.ProviderRouter({"mymemory": mk("mymemory")}, order=["mymemory"])
res = pr.translate("mymemory", "z" * 9000, "en", "vi")
ck("chunking provider gets full text, unflagged",
   len(seen["mymemory"]) == 9000 and res.truncated is False)

ck("provider limits measured from modules",
   R.provider_text_limit("bing") == 1000
   and R.provider_text_limit("yandex") == 10000
   and R.provider_text_limit("mymemory") is None
   and R.provider_text_limit("unknown-ext") == 5000)

# Document chunking under the limit, at sentence boundaries.
from qtranslate import document as D  # noqa: E402

sent = " ".join("Sentence number %d is here." % i for i in range(400))
chunks = D.split_segment(sent, 5000)
ck("chunks under limit", all(len(c) <= 5000 for c in chunks),
   str([len(c) for c in chunks]))
ck("chunking lossless", "".join(chunks) == sent)
ck("chunks end at sentence boundaries",
   all(c.rstrip().endswith(".") for c in chunks[:-1]),
   repr([c[-20:] for c in chunks]))
ck("single token hard-split under limit",
   all(len(c) <= 100 for c in D.split_segment("q" * 350, 100)))

src = os.path.join(_TMP, "long.txt")
out = os.path.join(_TMP, "long.out.txt")
open(src, "w").write(sent + "\n")
got_lengths = []


def tr(text, sl, tl):
    got_lengths.append(len(text))
    return "[%s]" % text


report = {}
D.translate_document(src, out, "en", "vi", tr, report=report)
ck("document segment chunked, never truncated",
   got_lengths and max(got_lengths) <= 5000
   and sum(got_lengths) == len(sent), str(got_lengths))
ck("document report counts chunks",
   report.get("chunked_segments") == 1
   and report.get("chunks", 0) > 1, str(report))
ck("document output holds every sentence",
   open(out).read().count("Sentence number") == 400)

# ------------------------------------------------------------------
# 2. Detect / dictionary budgets, Retry-After cap, error vs empty
# ------------------------------------------------------------------
from qtranslate import registry as RG  # noqa: E402

_orig_detectors = RG.detectors
try:
    RG.detectors = lambda: (lambda t: time.sleep(2) or "en",
                            lambda t: "fr")
    t0 = time.monotonic()
    lang = RG.detect_language("hello", budget=0.3)
    elapsed = time.monotonic() - t0
    # "fr" is also a pass: on Windows the join can return a sliver
    # BEFORE the deadline (timer granularity), letting the instant
    # second detector answer inside the remaining budget -- that is
    # the budget working, not leaking. What must not happen is
    # waiting out the hung detector's 2s sleep.
    ck("detect budget time-boxes a hung detector",
       lang in ("auto", "fr") and elapsed < 1.5,
       "%s %.2fs" % (lang, elapsed))

    def boom(t):
        raise RuntimeError("down")
    RG.detectors = lambda: (boom, lambda t: "fr")
    ck("detect still falls through fast failures",
       RG.detect_language("hello", budget=2) == "fr")
finally:
    RG.detectors = _orig_detectors

from qtranslate import session as S  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402


class _429Opener:
    def open(self, req, timeout=None):
        raise urllib.error.HTTPError(
            req.full_url, 429, "rate", {"Retry-After": "600"}, None)


req = urllib.request.Request("https://example.invalid/x")
t0 = time.monotonic()
try:
    with S.deadline_scope(0.5):
        S._net_open(req, opener=_429Opener())
    ck("Retry-After beyond budget raises", False)
except urllib.error.HTTPError as e:
    elapsed = time.monotonic() - t0
    ck("Retry-After capped within budget (no 600s sleep)",
       elapsed < 2, "%.2fs" % elapsed)
    ck("Retry-After hint still stamped on error",
       getattr(e, "retry_after_seconds", None) == 600)

from qtranslate import dictionary_search as DS  # noqa: E402

_orig_dicts = dict(RG.DICTS)
try:
    def dict_boom(w, sl, tl):
        raise RuntimeError("service down")
    RG.DICTS["wikipedia"] = dict_boom
    RG.DICTS["oxford"] = dict_boom
    rep = {}
    cards, summary = DS.search(
        "hello", services=["Wikipedia", "Oxford Learner Dictionary"],
        cfg={}, report=rep)
    ck("dictionary error is not 'no results'",
       not cards and summary.startswith("Dictionary lookup failed")
       and "No results found" not in summary, summary)
    ck("dictionary report marks error state",
       rep.get("error") is True and len(rep.get("errors", [])) == 2,
       str(rep))

    RG.DICTS["wikipedia"] = lambda w, sl, tl: ""
    RG.DICTS["oxford"] = lambda w, sl, tl: ""
    rep = {}
    cards, summary = DS.search(
        "hello", services=["Wikipedia", "Oxford Learner Dictionary"],
        cfg={}, report=rep)
    ck("dictionary empty stays 'no results'",
       not cards and summary == "No results found for 'hello'.",
       summary)
    ck("dictionary empty report has no error",
       not rep.get("error") and not rep.get("errors"), str(rep))

    def dict_slow(w, sl, tl):
        time.sleep(2)
        return "frag"
    RG.DICTS["wikipedia"] = dict_slow
    RG.DICTS["oxford"] = dict_slow
    rep = {}
    t0 = time.monotonic()
    cards, summary = DS.search(
        "hello", services=["Wikipedia", "Oxford Learner Dictionary"],
        cfg={}, budget=0.3, report=rep)
    elapsed = time.monotonic() - t0
    ck("dictionary fan-out time-boxed",
       elapsed < 1.5 and rep.get("timed_out"), "%.2fs %s" % (elapsed, rep))
    ck("dictionary timeout reads as failure, not empty",
       summary.startswith("Dictionary lookup failed"), summary)
finally:
    RG.DICTS.clear()
    RG.DICTS.update(_orig_dicts)

# ------------------------------------------------------------------
# 3. OCR consent gate, image cap/downscale, demo-key warning
# ------------------------------------------------------------------
from qtranslate.services import ocr as OCR  # noqa: E402

ck("cloud consent defaults off", OCR.cloud_consent({}) is False)
ck("demo key warning surfaced",
   "helloworld" in OCR.demo_key_warning("helloworld")
   and OCR.demo_key_warning("real-key") == "")
ck("consent prompt carries demo warning",
   "helloworld" in OCR.consent_prompt_text("helloworld"))

_orig_stage, _orig_ext = OCR._ocr_stage, OCR._extension_ocr
stage_calls = []


def fake_stage(name, image_bytes, lang, api_key):
    stage_calls.append(name)
    return "cloud text" if name in OCR.CLOUD_STAGES else None


OCR._ocr_stage = fake_stage
OCR._extension_ocr = lambda *a, **k: None
try:
    stage_calls.clear()
    try:
        OCR.ocr_text(b"img", cloud_consent=False)
        ck("consent gate blocks cloud upload", False)
    except RuntimeError as e:
        ck("consent gate blocks cloud upload",
           "consent" in str(e).lower(), str(e))
    ck("no cloud stage ran without consent",
       not [c for c in stage_calls if c in OCR.CLOUD_STAGES],
       str(stage_calls))

    stage_calls.clear()
    out = OCR.ocr_text(b"img", cloud_consent=True)
    ck("consent allows cloud stage",
       out == "cloud text" and "ocrspace" in stage_calls,
       str(stage_calls))

    # Persisted flag: default off blocks, opt-in persists + allows.
    _CFG.save({})
    stage_calls.clear()
    try:
        OCR.ocr_text(b"img")
        ck("persisted default-off blocks cloud", False)
    except RuntimeError:
        ck("persisted default-off blocks cloud",
           not [c for c in stage_calls if c in OCR.CLOUD_STAGES])
    ck("set_cloud_consent persists",
       OCR.set_cloud_consent(True) and OCR.cloud_consent() is True)
    stage_calls.clear()
    ck("persisted consent allows cloud",
       OCR.ocr_text(b"img") == "cloud text")
    _CFG.save({})
finally:
    OCR._ocr_stage, OCR._extension_ocr = _orig_stage, _orig_ext

try:
    from PIL import Image
    noise = Image.frombytes(
        "RGB", (1600, 1600), os.urandom(1600 * 1600 * 3))
    buf = io.BytesIO()
    noise.save(buf, format="PNG")
    big = buf.getvalue()
    ck("fixture image is over the cap", len(big) > OCR.MAX_CLOUD_IMAGE_BYTES,
       str(len(big)))
    capped = OCR.prepare_cloud_image(big)
    ck("oversized image downscaled under cap",
       len(capped) <= OCR.MAX_CLOUD_IMAGE_BYTES, str(len(capped)))
    small = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(small, format="PNG")
    ck("small image passes through unchanged",
       OCR.prepare_cloud_image(small.getvalue()) == small.getvalue())
    wide = io.BytesIO()
    Image.new("RGB", (5000, 10), "white").save(wide, format="PNG")
    capped_wide = OCR.prepare_cloud_image(wide.getvalue())
    with Image.open(io.BytesIO(capped_wide)) as img:
        ck("dimension cap enforced",
           max(img.size) <= OCR.MAX_CLOUD_IMAGE_DIM, str(img.size))
except ImportError:
    ck("Pillow available for cap test", False, "Pillow missing")

# ocr_space itself caps + records the demo warning (mocked transport).
from qtranslate import common  # noqa: E402


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


captured = {}
_orig_open = common.http_open
common.http_open = lambda req: (
    captured.update(body=req.data)
    or _Resp(b'{"ParsedResults":[{"ParsedText":"hi"}]}'))
try:
    OCR.ocr_space(big, api_key="helloworld", lang="eng")
finally:
    common.http_open = _orig_open
ck("ocr_space upload body capped",
   len(captured.get("body", b"")) <= OCR.MAX_CLOUD_IMAGE_BYTES + 4096,
   str(len(captured.get("body", b""))))
ck("ocr_space records demo-key warning",
   "helloworld" in OCR.last_warning, OCR.last_warning)

# ------------------------------------------------------------------
# 4. PDF layout partial counted/reported + page streaming
# ------------------------------------------------------------------
try:
    from reportlab.pdfgen import canvas as rl_canvas
    from qtranslate import pdf_layout as PL

    pdf = os.path.join(_TMP, "two.pdf")
    c = rl_canvas.Canvas(pdf)
    c.drawString(72, 720, "Hello world this is page one.")
    c.showPage()
    c.drawString(72, 720, "Second page text lives here.")
    c.showPage()
    c.save()

    gen = PL._iter_rendered_pages(pdf, 2)
    ck("page renderer is a generator (streaming)",
       isinstance(gen, types.GeneratorType))
    pages = list(gen)
    ck("streamed pages rendered", [i for i, _ in pages] == [0, 1]
       and all(img is not None for _i, img in pages))

    rep = {}
    list(PL._iter_rendered_pages(pdf, 4, report=rep))
    ck("unrenderable pages counted, not dropped",
       rep.get("render_failed_pages") == [2, 3]
       and rep.get("partial") is True, str(rep))

    def flaky(text, sl, tl):
        if "Second" in text:
            raise RuntimeError("provider down")
        return "TRANSLATED " + text

    out_pdf = os.path.join(_TMP, "two.out.pdf")
    rep = {}
    D.translate_document(pdf, out_pdf, "en", "vi", flaky,
                         pdf_mode="layout_aware", report=rep)
    ck("layout output still produced", os.path.isfile(out_pdf))
    ck("failed block counted in report",
       rep.get("failed_blocks", 0) >= 1 and rep.get("partial") is True,
       str(rep))
    ck("partial summary reports the failure",
       "untranslated" in D.partial_summary(rep),
       D.partial_summary(rep))
    ck("report summary field filled",
       "Partial" in rep.get("summary", ""), str(rep))
except ImportError as e:
    ck("pdf layout deps available", False, str(e))

if fails:
    print("FAIL %d/%d" % (len(fails), n[0]))
    for f in fails:
        print("  -", f)
    raise SystemExit(1)
print("regress_p1_truncation_ocr_pdf: all checks ok (%d assertions)"
      % n[0])
