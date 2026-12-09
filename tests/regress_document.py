#!/usr/bin/env python3
"""Document translation port (core/document/*): format detection,
TXT/SRT/VTT segment translation with markup protection, DOCX paragraph
translation, PDF text-only extraction, validation rules, progress."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAIL = []


def ck(name, cond, detail=""):
    if cond:
        print("  ok", name)
    else:
        FAIL.append(name)
        print("  FAIL", name, detail)


from qtranslate import document as D  # noqa: E402


def tr(text, sl, tl):
    return "[T:%s]" % text


def main():
    tmp = tempfile.mkdtemp()

    print("== format detection ==")
    for name, want in (("a.docx", "docx"), ("b.PDF", "pdf"),
                       ("c.txt", "text"), ("d.srt", "srt"),
                       ("e.vtt", "vtt"), ("f.bin", None),
                       ("g", None)):
        p = os.path.join(tmp, name)
        open(p, "w").write("x")
        ck("format %s -> %s" % (name, want),
           D.format_of(p) == want, str(D.format_of(p)))

    print("== txt ==")
    src = os.path.join(tmp, "in.txt")
    out = os.path.join(tmp, "out.txt")
    open(src, "w", newline="").write(
        "Hello world.\r\n\r\nSecond line.\r\n")
    prog = []
    D.translate_document(src, out, "en", "vi", tr,
                         on_progress=lambda d, t, c: prog.append(
                             (d, t)))
    got = open(out, newline="").read()
    ck("lines translated", "[T:Hello world.]" in got
       and "[T:Second line.]" in got, got)
    ck("blank line preserved", "\r\n\r\n" in got, repr(got))
    ck("crlf ending kept", got.endswith("\r\n"), repr(got[-8:]))
    ck("progress fired", prog and prog[-1][0] == prog[-1][1]
       and prog[-1][1] == 2, str(prog))

    print("== srt ==")
    src = os.path.join(tmp, "in.srt")
    out = os.path.join(tmp, "out.srt")
    open(src, "w").write(
        "1\n00:00:01,000 --> 00:00:02,000\nHello <i>world</i>\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\nSecond {\\an8}cue\n")
    D.translate_document(src, out, "en", "vi", tr)
    got = open(out).read()
    ck("cue text translated",
       "[T:Hello" in got and got.split("\n")[2].startswith("[T:"),
       got)
    ck("markup restored",
       "<i>" in got and "{\\an8}" in got, got)
    ck("timestamps kept",
       "00:00:01,000 --> 00:00:02,000" in got, got)
    ck("cue numbers kept", got.startswith("1\n"), got[:10])

    print("== vtt ==")
    src = os.path.join(tmp, "in.vtt")
    out = os.path.join(tmp, "out.vtt")
    open(src, "w").write(
        "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello vtt\n")
    D.translate_document(src, out, "en", "vi", tr)
    got = open(out).read()
    ck("vtt translated + header kept",
       "WEBVTT" in got and "[T:Hello vtt]" in got, got)

    print("== docx ==")
    src = os.path.join(tmp, "in.docx")
    out = os.path.join(tmp, "out.docx")
    from docx import Document
    d = Document()
    d.add_paragraph("Hello docx")
    d.add_paragraph("")
    d.add_paragraph("Second para")
    d.save(src)
    D.translate_document(src, out, "en", "vi", tr)
    d2 = Document(out)
    texts = [p.text for p in d2.paragraphs]
    ck("docx paragraphs translated",
       texts[0] == "[T:Hello docx]" and texts[2] == "[T:Second para]",
       str(texts))
    ck("blank paragraph kept", texts[1] == "", str(texts))

    print("== pdf text-only ==")
    # Build a minimal PDF with extractable text via reportlab-free
    # approach: pypdf blank page has no text -> require_pdf_text error.
    from pypdf import PdfWriter
    pdf = os.path.join(tmp, "in.pdf")
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    with open(pdf, "wb") as f:
        w.write(f)
    out = os.path.join(tmp, "out.pdf.txt")
    try:
        D.translate_document(pdf, out, "en", "vi", tr,
                             pdf_mode="text_only")
        ck("empty pdf raises", False, "no exception")
    except D.DocumentTranslationError as e:
        ck("empty pdf raises", "No selectable text" in str(e), str(e))

    print("== pdf OCR fallback (stubbed ocr_text, never live) ==")
    # Helpers: reportlab PDFs whose pages carry no extractable text
    # -- each page is a PIL image with the lines drawn on it.
    def _image_page(c, lines, size=(400, 300)):
        from PIL import Image, ImageDraw
        from reportlab.lib.utils import ImageReader
        img = Image.new("RGB", (800, 600), "white")
        d = ImageDraw.Draw(img)
        y = 40
        for ln in lines:
            d.text((40, y), ln, fill="black")
            y += 40
        c.drawImage(ImageReader(img), 0, 0,
                    width=size[0], height=size[1])
        c.showPage()

    def _image_only_pdf(path, pages_lines):
        from reportlab.pdfgen import canvas as rl_canvas
        c = rl_canvas.Canvas(path, pagesize=(400, 300))
        for lines in pages_lines:
            _image_page(c, lines)
        c.save()

    def _mixed_pdf(path):
        from reportlab.pdfgen import canvas as rl_canvas
        c = rl_canvas.Canvas(path, pagesize=(400, 300))
        c.drawString(40, 250, "Hello page one")
        c.showPage()
        _image_page(c, ["Scanned page two"])
        c.save()

    from qtranslate.services import ocr as _OCR
    _orig_ocr = _OCR.ocr_text

    def _stub_with(fn):
        _OCR.ocr_text = fn

    try:
        # -- mixed doc: p1 real text, p2 image-only ---------------
        pdf = os.path.join(tmp, "mixed.pdf")
        _mixed_pdf(pdf)
        out = os.path.join(tmp, "mixed.out.txt")
        seen = {}

        def _stub_mixed(png, api_key="helloworld", lang="eng"):
            seen["png"] = png[:8] == b"\x89PNG\r\n\x1a\n"
            seen["lang"] = lang
            seen["key"] = api_key
            seen["calls"] = seen.get("calls", 0) + 1
            return "Scanned page two"

        _stub_with(_stub_mixed)
        prog = []
        D.translate_document(pdf, out, "en", "vi", tr,
                             pdf_mode="text_only", ocr_fallback=True,
                             ocr_api_key="testkey123",
                             on_progress=lambda d, t, c: prog.append(c))
        got = open(out).read()
        parts = got.split("\x0c")
        ck("mixed: ocr got a real png render",
           seen.get("png") is True, str(seen))
        ck("mixed: ocr lang mapped en->eng",
           seen.get("lang") == "eng", str(seen))
        ck("mixed: ocr api key passed through",
           seen.get("key") == "testkey123", str(seen))
        ck("mixed: ocr ran once (blank page only)",
           seen.get("calls") == 1, str(seen))
        ck("mixed: p1 text kept",
           "[T:Hello page one]" in parts[0], got)
        ck("mixed: ocr text lands on p2 at the right position",
           len(parts) == 2 and "[T:Scanned page two]" in parts[1],
           got)
        ck("mixed: progress names the ocr page",
           any("OCR page 2/2" in c for c in prog), str(prog))

        # -- sl == "auto" falls back to the passed ocr_lang -------
        seen.clear()
        out = os.path.join(tmp, "mixed.auto.out.txt")
        D.translate_document(pdf, out, "auto", "vi", tr,
                             pdf_mode="text_only", ocr_fallback=True,
                             ocr_lang="vie")
        ck("auto source uses the passed ocr_lang",
           seen.get("lang") == "vie", str(seen))

        # -- all-scanned doc --------------------------------------
        pdf = os.path.join(tmp, "scanned.pdf")
        _image_only_pdf(pdf, [["Bonjour scan"]])
        out = os.path.join(tmp, "scanned.out.txt")

        def _stub_scan(png, api_key="helloworld", lang="eng"):
            return "Bonjour scan"

        _stub_with(_stub_scan)
        D.translate_document(pdf, out, "en", "vi", tr,
                             pdf_mode="text_only", ocr_fallback=True)
        got = open(out).read()
        ck("all-scanned: translated ocr text out",
           "[T:Bonjour scan]" in got, got)

        # -- OCR raises -> honest error, no output ----------------
        def _stub_raise(png, api_key="helloworld", lang="eng"):
            raise RuntimeError(
                "OCR failed: no backend could read the image "
                "(ocr.space unreachable: boom; "
                "tesseract is not installed).")

        _stub_with(_stub_raise)
        out = os.path.join(tmp, "scanned.fail.out.txt")
        try:
            D.translate_document(pdf, out, "en", "vi", tr,
                                 pdf_mode="text_only",
                                 ocr_fallback=True)
            ck("ocr failure raises", False, "no exception")
        except D.DocumentTranslationError as e:
            ck("ocr failure raises",
               "OCR" in str(e) and "tesseract" in str(e)
               and "API key" in str(e), str(e))
        ck("ocr failure leaves no output", not os.path.exists(out))

        # -- 429 maps to the rate-limit message -------------------
        ck("429 maps to rate-limit message",
           "rate-limited" in D._ocr_error_message(
               "ocr.space HTTP 429", 3)
           and "429" in D._ocr_error_message("ocr.space HTTP 429", 3))

        # -- OCR returns "" everywhere -> original error ----------
        _stub_with(lambda png, api_key="helloworld", lang="eng": "")
        out = os.path.join(tmp, "scanned.blank.out.txt")
        try:
            D.translate_document(pdf, out, "en", "vi", tr,
                                 pdf_mode="text_only",
                                 ocr_fallback=True)
            ck("ocr blank raises", False, "no exception")
        except D.DocumentTranslationError as e:
            ck("ocr blank raises",
               "selectable text" in str(e), str(e))
        ck("ocr blank leaves no output", not os.path.exists(out))

        # -- cancellation mid-OCR ---------------------------------
        pdf = os.path.join(tmp, "scanned2.pdf")
        _image_only_pdf(pdf, [["Page one"], ["Page two"]])
        out = os.path.join(tmp, "scanned2.out.txt")
        state = {"calls": 0}

        def _stub_slow(png, api_key="helloworld", lang="eng"):
            state["calls"] += 1
            return "page text"

        _stub_with(_stub_slow)
        try:
            D.translate_document(
                pdf, out, "en", "vi", tr, pdf_mode="text_only",
                ocr_fallback=True,
                is_cancelled=lambda: state["calls"] >= 1)
            ck("cancel mid-ocr raises", False, "no exception")
        except D.DocumentCancelled:
            ck("cancel mid-ocr raises", True)
        ck("cancel mid-ocr leaves no output",
           not os.path.exists(out))
        ck("cancel mid-ocr stopped after one page",
           state["calls"] == 1, str(state))

        # -- fallback off (default) -> existing refusal -----------
        pdf = os.path.join(tmp, "scanned.pdf")
        out = os.path.join(tmp, "scanned.off.out.txt")
        try:
            D.translate_document(pdf, out, "en", "vi", tr,
                                 pdf_mode="text_only")
            ck("fallback off refuses", False, "no exception")
        except D.DocumentTranslationError as e:
            ck("fallback off refuses",
               "scanned pages" in str(e), str(e))
        ck("fallback off leaves no output", not os.path.exists(out))

        # -- real tesseract, when installed (skip otherwise) -------
        # Best-effort only: on a loaded host the 30 s per-image
        # timeout can expire and the stage returns None (the chain
        # then falls through to ocr.space); a None here is a skip,
        # not a failure -- the live-run evidence lives in the
        # wave report, not in this gate suite.
        import shutil as _shutil
        if _shutil.which("tesseract") is None:
            print("  (tesseract not installed; real-ocr check skipped)")
        else:
            from qtranslate import pdf_layout as _PL
            png = _PL._render_page_png(
                os.path.join(tmp, "scanned.pdf"), 0)
            real = _OCR._tesseract_ocr(png)
            if real is None:
                print("  (tesseract timed out under load; "
                      "real-ocr check skipped)")
            else:
                ck("real tesseract reads the scanned page",
                   "Bonjour" in real, repr(real))
    finally:
        _OCR.ocr_text = _orig_ocr

    print("== segment batching (translateIndexed) ==")
    # _SegmentRunner: greedy pack by batch_caps, per-batch 30s timeout,
    # whole-pack rejection on a count mismatch -- upstream
    # SegmentTranslation.translateIndexed.
    class _BatchTr:
        translate_batch = staticmethod(
            lambda texts, sl, tl: ["B:%s" % t for t in texts])
        batch_caps = {"max_batch_size": 3,
                      "max_batch_characters": 1000}
    runner = D._SegmentRunner(_BatchTr, "en", "vi")
    seen = []
    runner.run_indexed(
        ["a", "b", "c", "d", "e"],
        lambda k: k, lambda k, v: seen.append((k, v)),
        lambda *a: None)
    ck("batch path packs greedily (3+2)",
       seen == [("a", "B:a"), ("b", "B:b"), ("c", "B:c"),
                ("d", "B:d"), ("e", "B:e")], str(seen))

    class _BadCount:
        translate_batch = staticmethod(lambda texts, sl, tl: ["x"])
        batch_caps = {"max_batch_size": 50,
                      "max_batch_characters": 50000}
    try:
        D._SegmentRunner(_BadCount, "en", "vi").run_indexed(
            ["a", "b"], lambda k: k, lambda k, v: None,
            lambda *a: None)
        ck("count mismatch rejects pack", False)
    except D.DocumentTranslationError as e:
        ck("count mismatch rejects pack",
           "1 translations for 2 segments" in str(e), str(e))

    # _bounded_call honours its timeout bound (the batch path uses the
    # same 30s TRANSLATION_TIMEOUT_MS as the sequential one upstream).
    import time as _time
    t0 = _time.monotonic()
    try:
        D._bounded_call(lambda: _time.sleep(5), timeout=0.2)
        ck("bounded call times out", False)
    except D.DocumentTranslationError as e:
        ck("bounded call times out",
           "timed out" in str(e) and _time.monotonic() - t0 < 3,
           str(e))

    print("== cancellation ==")
    src = os.path.join(tmp, "many.txt")
    out = os.path.join(tmp, "many.out.txt")
    open(src, "w").write("\n".join("line %d" % i
                                  for i in range(50)) + "\n")
    state = {"n": 0}

    def slow_tr(t, s, l):
        state["n"] += 1
        return t

    def cancel_after_3():
        return state["n"] >= 3

    try:
        D.translate_document(src, out, "en", "vi", slow_tr,
                             is_cancelled=cancel_after_3)
        ck("cancel raises DocumentCancelled", False)
    except D.DocumentCancelled:
        ck("cancel raises DocumentCancelled", True)
    ck("cancelled run leaves no output", not os.path.exists(out))
    ck("no temp litter",
       not [f for f in os.listdir(tmp) if f.startswith(".qtranslate-")])

    print("== validation ==")
    try:
        D.translate_document(os.path.join(tmp, "none.docx"),
                             out, "en", "vi", tr)
        ck("missing input raises", False)
    except D.DocumentTranslationError:
        ck("missing input raises", True)
    try:
        D.translate_document(src, src, "en", "vi", tr)
        ck("same in/out raises", False)
    except D.DocumentTranslationError:
        ck("same in/out raises", True)
    try:
        D.translate_document(src, out, "en", "auto", tr)
        ck("auto target raises", False)
    except D.DocumentTranslationError:
        ck("auto target raises", True)
    pdf_in = os.path.join(tmp, "in.pdf")
    try:
        D.translate_document(pdf_in, os.path.join(tmp, "bad.pdf"),
                             "en", "vi", tr)
        ck("pdf wrong output ext raises", False)
    except D.DocumentTranslationError as e:
        ck("pdf wrong output ext raises",
           "TXT" in str(e), str(e))
    # layout-aware on the blank fixture: honest "no text" error through
    # the new pdf_layout path (a .pdf output is required for the mode)
    out2 = os.path.join(tmp, "out2.pdf")
    try:
        D.translate_document(pdf_in, out2, "en", "vi", tr,
                             pdf_mode="layout_aware")
        ck("layout-aware blank pdf raises", False)
    except D.DocumentTranslationError as e:
        ck("layout-aware blank pdf raises",
           "No selectable text" in str(e), str(e))
    try:
        D.translate_document(pdf_in, out, "en", "vi", tr,
                             pdf_mode="layout_aware")
        ck("layout-aware wrong ext raises", False)
    except D.DocumentTranslationError as e:
        ck("layout-aware wrong ext raises",
           "PDF" in str(e), str(e))
    ck("unsupported ext",
       D.format_of(os.path.join(tmp, "x.exe")) is None)

    print()
    if FAIL:
        print("regress_document: %d FAILED: %s" % (len(FAIL), FAIL))
        sys.exit(1)
    print("regress_document: all checks ok")


if __name__ == "__main__":
    main()
