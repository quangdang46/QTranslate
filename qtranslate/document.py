"""Document translation -- port of core/document/*.

Formats (DocumentFormat): docx, pdf, txt, srt, vtt. PDF has two modes
upstream: TEXT_ONLY (per-page text -> .txt) and LAYOUT_AWARE (rendered
page images + overlaid vector text -> .pdf). LAYOUT_AWARE lives in
``qtranslate/pdf_layout.py`` (pdfplumber extraction + pypdfium2
raster + reportlab overlay, docs/PDF_LAYOUT.md strategy A); missing
optional deps or non-right-angle page rotation raise
``LayoutAwareUnavailable`` which surfaces as an honest
DocumentTranslationError.

translateIndexed equivalent: segments translate sequentially through
the caller's translator callable (our registry has no batch
translators), each with a 30s timeout like AppConstants.
TRANSLATION_TIMEOUT_MS, and progress callbacks (done, total, current).
"""
import os
import re
import tempfile

FORMATS = {
    "docx": "docx", "pdf": "pdf", "txt": "text",
    "srt": "srt", "vtt": "vtt",
}
PDF_MODES = ("text_only", "layout_aware")
SEGMENT_TIMEOUT = 30.0
# Issue #36: a segment longer than the provider's limit used to be
# silently truncated to a prefix by the router/provider. Segments are
# now chunked under the limit (sentence boundaries first) and the
# chunk translations reassembled, so no part of a document is dropped.
DEFAULT_SEGMENT_LIMIT = 5000

_SENTENCE_END = re.compile(r"(?<=[.!?…。！？])\s+")


def split_segment(text, limit=DEFAULT_SEGMENT_LIMIT):
    """Split ``text`` into chunks of at most ``limit`` chars.

    Sentence boundaries first, then whitespace, then a hard cut for a
    single over-limit token. Lossless: ``"".join(chunks) == text``
    (separators stay at the end of the preceding chunk), so joining
    the per-chunk translations preserves the segment's structure."""
    text = text or ""
    if not limit or len(text) <= limit:
        return [text]
    # Sentence pieces, each keeping its trailing whitespace.
    pieces = []
    pos = 0
    for m in _SENTENCE_END.finditer(text):
        pieces.append(text[pos:m.end()])
        pos = m.end()
    pieces.append(text[pos:])
    chunks = []
    cur = ""
    for piece in pieces:
        while len(piece) > limit:
            if cur:
                chunks.append(cur)
                cur = ""
            cut = piece.rfind(" ", 0, limit)
            cut = cut + 1 if cut > limit // 2 else limit
            chunks.append(piece[:cut])
            piece = piece[cut:]
        if cur and len(cur) + len(piece) > limit:
            chunks.append(cur)
            cur = piece
        else:
            cur += piece
    if cur:
        chunks.append(cur)
    return chunks or [text]


def _translator_limit(translator):
    """The per-request char limit a translator declares, else the
    conservative provider default (most providers cut at 5000)."""
    for attr in ("text_limit", "max_chars", "segment_limit"):
        v = getattr(translator, attr, None)
        if v:
            try:
                return int(v)
            except Exception:
                pass
    return DEFAULT_SEGMENT_LIMIT

SRT_TS = re.compile(
    r"\d{2}:\d{2}:\d{2},\d{3}\s+-->\s+\d{2}:\d{2}:\d{2},\d{3}")
VTT_TS = re.compile(
    r"(?:\d{2}:)?\d{2}:\d{2}\.\d{3}\s+-->\s+(?:\d{2}:)?\d{2}:\d{2}"
    r"\.\d{3}")
MARKUP = re.compile(r"<[^>]+>|\{\\[^}]+}")


class DocumentCancelled(Exception):
    """User cancelled mid-run (upstream ViewState.CANCELLED)."""


class DocumentTranslationError(Exception):
    pass


def format_of(path) -> str | None:
    ext = os.path.splitext(str(path))[1].lstrip(".").lower()
    return FORMATS.get(ext)


def default_output(input_path, fmt, pdf_mode="text_only") -> str:
    """Upstream naming: <name>.translated.<ext>; the extension is the
    input's own for non-PDF, .txt for PDF text-only, .pdf otherwise."""
    base = os.path.splitext(os.path.abspath(str(input_path)))[0]
    if fmt == "pdf":
        ext = "txt" if pdf_mode == "text_only" else "pdf"
    else:
        ext = {"text": "txt"}.get(fmt, fmt)
    return base + ".translated." + ext


def _bounded_call(fn, timeout=SEGMENT_TIMEOUT):
    """Run ``fn()`` on a worker with a hard wall-clock bound.

    Upstream wraps every segment/batch call in
    ``withTimeoutOrNull(TRANSLATION_TIMEOUT_MS)``. A ThreadPoolExecutor
    context manager would JOIN the worker on exit, so a hung provider
    would hold the "timed out" call open anyway; ``shutdown(wait=False,
    cancel_futures=True)`` releases the caller while the straggler
    thread finishes in the background -- the same observable contract
    as upstream's cancelled coroutine.
    """
    import concurrent.futures
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        fut = ex.submit(fn)
        return fut.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        raise DocumentTranslationError(
            "Translation timed out while processing the document.")
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def _translate_segment(text, translator, sl, tl, report=None):
    """translateSegment: one segment through the translator callable
    with the 30s TRANSLATION_TIMEOUT_MS.

    Over-limit segments are chunked at sentence boundaries under the
    translator's limit and reassembled (issue #36) instead of being
    truncated to a prefix downstream. Each chunk gets its own 30s
    bound, like upstream's per-batch timeout."""
    chunks = split_segment(text, _translator_limit(translator))
    if report is not None:
        report["segments"] = report.get("segments", 0) + 1
        report["chunks"] = report.get("chunks", 0) + len(chunks)
        if len(chunks) > 1:
            report["chunked_segments"] = \
                report.get("chunked_segments", 0) + 1
    if len(chunks) == 1:
        return _bounded_call(lambda: translator(text, sl, tl))
    out = []
    for chunk in chunks:
        if not chunk.strip():
            out.append(chunk)
            continue
        out.append(_checked(
            _bounded_call(lambda c=chunk: translator(c, sl, tl)),
            chunk))
    return "".join(out)


def _progress(cb, done, total, current=""):
    if cb:
        try:
            cb(done, total, current)
        except Exception:
            pass


def _checked(result, source):
    """A segment result must be a non-empty string.

    An empty/None/non-string answer for a non-empty source is a
    provider failure, never a blank "translation" written into the
    document (the dialog used to write error strings and report
    Completed). Raising aborts the run before any output is written,
    so the final status is honestly Failed.
    """
    if source and str(source).strip():
        if not isinstance(result, str) or not result.strip():
            raise DocumentTranslationError(
                "Translation failed for a document segment "
                "(empty result); no output file was written.")
    return result if isinstance(result, str) else ""


class _SegmentRunner:
    """SegmentTranslation.translateIndexed port.

    When the translator exposes ``translate_batch`` (LibreTranslate's
    BatchTranslator), segments are packed greedily by ``batch_caps``
    (``max_batch_size`` / ``max_batch_characters``, chars summed by
    ``len``) and sent one request per pack; a count mismatch rejects the
    whole pack like upstream's DocumentTranslationException. Anything
    else keeps the sequential per-segment path with the 30s timeout.
    """

    def __init__(self, translator, sl, tl, report=None):
        self.fn = translator
        self.sl, self.tl = sl, tl
        self.report = report
        self.batch = getattr(translator, "translate_batch", None)
        caps = getattr(translator, "batch_caps", None) or {}
        self.max_size = int(caps.get("max_batch_size", 50) or 50)
        self.max_chars = int(caps.get("max_batch_characters", 50000)
                             or 50000)

    def _one(self, text):
        return _checked(_translate_segment(text, self.fn, self.sl,
                                           self.tl,
                                           report=self.report), text)

    def _pack(self, pack):
        """translateBatch: one packed request under the same 30s
        TRANSLATION_TIMEOUT_MS upstream applies per batch, then the
        response-count check (a short/long answer rejects the pack)."""
        texts = list(pack)
        res = _bounded_call(lambda: self.batch(texts, self.sl, self.tl))
        if not isinstance(res, (list, tuple)) or len(res) != len(texts):
            raise DocumentTranslationError(
                "%s returned %s translations for %s segments."
                % (getattr(self.fn, "__name__", "translator"),
                   len(res) if isinstance(res, (list, tuple)) else "?",
                   len(texts)))
        return [_checked(r, t) for r, t in zip(res, texts)]

    def _run_batch(self, texts):
        # Chunk over-limit segments first (issue #36): a batch pack
        # cap does not stop a single huge segment being truncated by
        # the provider, so split at sentence boundaries under the
        # batch character cap and reassemble per original segment.
        expanded = []          # (segment index, chunk)
        for idx, t in enumerate(texts):
            chunks = split_segment(t or "", self.max_chars)
            if self.report is not None:
                self.report["segments"] = \
                    self.report.get("segments", 0) + 1
                self.report["chunks"] = \
                    self.report.get("chunks", 0) + len(chunks)
                if len(chunks) > 1:
                    self.report["chunked_segments"] = \
                        self.report.get("chunked_segments", 0) + 1
            expanded.extend((idx, c) for c in chunks)
        flat = self._run_batch_flat([c for _i, c in expanded])
        out = [""] * len(texts)
        for (idx, _c), res in zip(expanded, flat):
            out[idx] += res
        return out

    def _run_batch_flat(self, texts):
        out, pack, chars = [], [], 0
        for t in texts:
            n = len(t or "")
            if pack and (len(pack) >= self.max_size
                         or chars + n > self.max_chars):
                out.extend(self._pack(pack))
                pack, chars = [], 0
            pack.append(t)
            chars += n
        if pack:
            out.extend(self._pack(pack))
        return out

    def run_indexed(self, keys, get_text, set_text, on_progress,
                    is_cancelled=None):
        """Translate ``keys`` through get/set accessors with progress."""
        total = len(keys)
        _progress(on_progress, 0, total, "")
        if self.batch is None:
            for n, k in enumerate(keys):
                if is_cancelled and is_cancelled():
                    raise DocumentCancelled()
                src = get_text(k)
                set_text(k, self._one(src))
                _progress(on_progress, n + 1, total, src[:80])
            return
        srcs = [get_text(k) for k in keys]
        results = self._run_batch(srcs)
        for n, (k, res, src) in enumerate(zip(keys, results, srcs)):
            if is_cancelled and is_cancelled():
                raise DocumentCancelled()
            set_text(k, res)
            _progress(on_progress, n + 1, total, src[:80])


# -- LineContent ---------------------------------------------------------

def _parse_lines(original: str):
    """LineContent.parse: normalize CRLF/CR, remember the dominant
    ending and whether the file ended with a newline."""
    ending = "\r\n" if "\r\n" in original else "\n"
    trailing = original.endswith("\n") or original.endswith("\r")
    lines = original.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if trailing and lines and lines[-1] == "":
        lines.pop()
    return lines, ending, trailing


def _render_lines(lines, ending, trailing):
    return ending.join(lines) + (ending if trailing else "")


# -- text -----------------------------------------------------------------

def _translate_text(path, out, translator, sl, tl, on_progress,
                    is_cancelled=None, report=None):
    original = open(path, encoding="utf-8", newline="").read()
    lines, ending, trailing = _parse_lines(original)
    idxs = [i for i, l in enumerate(lines) if l.strip()]
    total = len(idxs)
    runner = _SegmentRunner(translator, sl, tl, report=report)
    runner.run_indexed(
        idxs,
        lambda i: lines[i],
        lambda i, v: lines.__setitem__(i, v),
        on_progress, is_cancelled)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(_render_lines(lines, ending, trailing))


# -- subtitles -------------------------------------------------------------

def _protected(text):
    """stripAndRememberMarkup: inline markup/tts tags become tokens the
    translator cannot mangle; restore() puts them back verbatim."""
    tokens = []

    def sub(m):
        tokens.append(("__QT_MARKUP_%d__" % (len(tokens)), m.group(0)))
        return tokens[-1][0]

    stripped = MARKUP.sub(sub, text)
    return stripped, tokens


def _restore(text, tokens):
    for token, markup in tokens:
        text = text.replace(token, markup)
    return text


def _translate_subtitle(path, out, ts_re, translator, sl, tl,
                        on_progress, is_cancelled=None, report=None):
    original = open(path, encoding="utf-8", newline="").read()
    lines, ending, trailing = _parse_lines(original)
    targets = []
    in_cue = False
    for i, line in enumerate(lines):
        if ts_re.search(line):
            in_cue = True
        elif not line.strip():
            in_cue = False
        elif (in_cue and not line.startswith("NOTE")
              and not line.startswith("STYLE")
              and not line.startswith("REGION")):
            targets.append(i)
    cache = {}

    def get(i):
        if i not in cache:
            cache[i] = _protected(lines[i])
        return cache[i][0]

    def set_(i, v):
        stripped, tokens = cache[i]
        lines[i] = _restore(v, tokens)

    runner = _SegmentRunner(translator, sl, tl, report=report)
    runner.run_indexed(
        targets, get, set_, on_progress, is_cancelled)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(_render_lines(lines, ending, trailing))


# -- docx -------------------------------------------------------------------

def _docx_paragraphs(doc):
    """buildList order: body paragraphs, then tables recursively;
    headers and footers after the body."""
    paras = []

    def add_block_items(container):
        # python-docx: container.iter_inner_content() yields
        # Paragraph|Table in document order (body, cells, headers).
        for item in container.iter_inner_content():
            if item.__class__.__name__ == "Paragraph":
                paras.append(item)
            else:  # Table
                for row in item.rows:
                    for cell in row.cells:
                        add_block_items(cell)

    add_block_items(doc)
    for section in doc.sections:
        for part in (section.header, section.footer,
                     section.first_page_header,
                     section.first_page_footer,
                     section.even_page_header,
                     section.even_page_footer):
            try:
                if part.is_linked_to_previous:
                    continue
                add_block_items(part)
            except Exception:
                continue
    return paras


def _p_text(p):
    return "".join(r.text for r in p.runs)


def _replace_paragraph_text(p, translated):
    """replaceParagraphText: proportional redistribution across the
    original text runs so per-run formatting survives."""
    runs = [r for r in p.runs if r.text]
    if not runs:
        return
    orig_len = max(1, sum(len(r.text) for r in runs))
    orig_off = 0
    trans_off = 0
    for idx, run in enumerate(runs):
        orig_off += len(run.text)
        if idx == len(runs) - 1:
            end = len(translated)
        else:
            end = int(len(translated) * orig_off / orig_len)
            end = max(trans_off, min(end, len(translated)))
        run.text = translated[trans_off:end]
        trans_off = end


def _translate_docx(path, out, translator, sl, tl, on_progress,
                    is_cancelled=None, report=None):
    from docx import Document
    doc = Document(path)
    paras = [p for p in _docx_paragraphs(doc) if _p_text(p).strip()]
    total = len(paras)
    runner = _SegmentRunner(translator, sl, tl, report=report)
    runner.run_indexed(
        paras,
        _p_text,
        lambda p, v: _replace_paragraph_text(p, v),
        on_progress, is_cancelled)
    doc.save(out)


# -- pdf --------------------------------------------------------------------

def _pdf_pages_text(path, report=None):
    """PDFTextStripper(sortByPosition=True) per page, trimEnd each.

    A page whose extraction raises is counted in ``report``
    (``failed_pages``/``partial``) instead of silently becoming a
    blank page in the output (issue #36)."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    pages = []
    for i, page in enumerate(reader.pages):
        try:
            pages.append((page.extract_text() or "").rstrip())
        except Exception:
            pages.append("")
            if report is not None:
                report.setdefault("failed_pages", []).append(i)
                report["partial"] = True
    if report is not None:
        report["pages"] = len(pages)
    return pages, reader


def partial_summary(report):
    """One-line human summary of a partial document run, or "".

    Shared by the dialog status line and tests so a partial result
    is reported the same way everywhere."""
    if not report:
        return ""
    bits = []
    for key, label in (("failed_pages", "page(s) could not be read"),
                       ("failed_blocks", "block(s) left untranslated"),
                       ("clipped_blocks", "block(s) clipped to fit"),
                       ("render_failed_pages",
                        "page(s) rendered without background")):
        v = report.get(key)
        n = len(v) if isinstance(v, (list, tuple)) else (v or 0)
        if n:
            bits.append("%d %s" % (n, label))
    if not bits:
        return ""
    return "Partial result: " + "; ".join(bits) + "."


def _pdf_page_has_images(page) -> bool:
    """Per-page variant of _pdf_has_images: the OCR fallback only
    renders pages that actually carry an image to read."""
    try:
        res = page.get("/Resources") or {}
        xo = res.get("/XObject") or {}
        for name, obj in xo.items():
            try:
                if obj.get_object().get("/Subtype") == "/Image":
                    return True
            except Exception:
                continue
    except Exception:
        return False
    return False


def _pdf_has_images(reader) -> bool:
    return any(_pdf_page_has_images(p) for p in reader.pages)


def _require_pdf_text(pages, has_images):
    if any(p.strip() for p in pages):
        return
    msg = ("This PDF appears to contain scanned pages without "
           "selectable text. Run OCR before translating it."
           if has_images else
           "No selectable text was found in this PDF. Run OCR "
           "before translating it.")
    raise DocumentTranslationError(msg)


def _ocr_error_message(detail, page_no):
    """Honest DocumentTranslationError for a failed OCR run: name
    what is missing (rate-limit / tesseract / unreachable) instead
    of claiming the page was read."""
    if "consent" in detail.lower():
        return ("Cloud OCR consent not given for page %d: the page "
                "image was not uploaded. Allow cloud OCR when "
                "prompted, or install tesseract for offline OCR."
                % page_no)
    if "429" in detail:
        return ("OCR service rate-limited (HTTP 429) on page %d. "
                "Wait a minute or set your own OCR API key in "
                "Options → Advanced → OCR API key." % page_no)
    if "tesseract is not installed" in detail:
        return ("OCR unavailable on page %d: tesseract is not "
                "installed and the OCR service could not be reached. "
                "Install tesseract, or set a valid OCR API key in "
                "Options → Advanced → OCR API key." % page_no)
    return ("OCR unavailable on page %d (%s). Install tesseract, or "
            "set a valid OCR API key in Options → Advanced → OCR "
            "API key." % (page_no, detail))


def _ocr_blank_pages(path, pages, reader, sl, ocr_api_key, ocr_lang,
                     on_progress, is_cancelled=None,
                     cloud_consent=None, report=None):
    """Per-page OCR fallback for scanned pages (text-only mode).

    Only pages with no extractable text AND embedded images are
    OCRed; a page whose OCR returns "" stays blank, and a page with
    no images is left alone (nothing to read). ``ocr_lang`` is an
    ocr.space 3-letter code; when ``sl`` is a real source code it
    wins (mapped via ocr_language), when ``sl`` is "auto" the passed
    ``ocr_lang`` is used -- OCR cannot auto-detect through this API.
    """
    from qtranslate.services.ocr import ocr_language, ocr_text
    blank = [i for i, p in enumerate(pages)
             if not p.strip()
             and _pdf_page_has_images(reader.pages[i])]
    if not blank:
        return
    if sl in (None, "", "auto", "AUTO"):
        lang = ocr_lang or "eng"
    else:
        lang = ocr_language(sl)
    total = len(pages)
    for n, i in enumerate(blank):
        if is_cancelled and is_cancelled():
            raise DocumentCancelled()
        _progress(on_progress, n, len(blank),
                  "OCR page %d/%d…" % (i + 1, total))
        try:
            from qtranslate import pdf_layout as _PL
            png = _PL._render_page_png(path, i)
        except ImportError as e:
            raise DocumentTranslationError(
                "OCR needs pypdfium2 and Pillow to render the "
                "scanned page (%s)." % e)
        try:
            kw = {} if cloud_consent is None else {
                "cloud_consent": cloud_consent}
            text = ocr_text(png, api_key=ocr_api_key, lang=lang, **kw)
        except RuntimeError as e:
            raise DocumentTranslationError(
                _ocr_error_message(str(e), i + 1))
        if text and text.strip():
            pages[i] = text.strip()
        elif report is not None:
            # OCR ran but read nothing: the page stays blank in the
            # output -- counted, not silently dropped (issue #36).
            report.setdefault("failed_pages", []).append(i)
            report["partial"] = True
        _progress(on_progress, n + 1, len(blank),
                  "OCR page %d/%d…" % (i + 1, total))


def _translate_pdf_text_only(path, out, translator, sl, tl,
                             on_progress, is_cancelled=None,
                             ocr_fallback=False,
                             ocr_api_key="helloworld",
                             ocr_lang="eng", report=None,
                             cloud_consent=None):
    pages, reader = _pdf_pages_text(path, report=report)
    if ocr_fallback:
        _ocr_blank_pages(path, pages, reader, sl, ocr_api_key,
                         ocr_lang, on_progress, is_cancelled,
                         cloud_consent=cloud_consent, report=report)
    _require_pdf_text(pages, _pdf_has_images(reader))
    idxs = [i for i, p in enumerate(pages) if p.strip()]
    total = len(idxs)
    runner = _SegmentRunner(translator, sl, tl, report=report)
    runner.run_indexed(
        idxs,
        lambda i: pages[i],
        lambda i, v: pages.__setitem__(i, v),
        on_progress, is_cancelled)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\n\x0c\n".join(pages))


# -- entry point -------------------------------------------------------------

def translate_document(input_path, output_path, sl, tl,
                       translator, fmt=None, pdf_mode="text_only",
                       on_progress=None, is_cancelled=None,
                       ocr_fallback=False, ocr_api_key="helloworld",
                       ocr_lang="eng", report=None,
                       cloud_consent=None):
    """DocumentTranslationUseCase.invoke.

    ``translator`` is a ``fn(text, sl_code, tl_code) -> str`` callable
    (the registry's ``_t_*`` shape). ``sl``/``tl`` are language codes;
    ``tl`` must not be AUTO upstream -- enforced here too.
    ``ocr_fallback`` (PDF text-only only) runs OCR on blank pages
    that carry images; ``ocr_lang`` is an ocr.space 3-letter code
    used when ``sl`` is "auto". Default False so a scanned PDF keeps
    its honest refusal unless the caller opts in. Layout-aware mode
    keeps refusing scanned PDFs -- the dialog falls back to
    text-only + OCR there, because a scanned page has no text blocks
    to overlay. ``report`` (issue #36), when given, is filled with
    segment/chunk counts and any partial-result counts (failed pages
    or blocks, clipped blocks); ``partial_summary(report)`` renders
    it for the user. ``cloud_consent`` gates the OCR cloud upload
    (None = the persisted opt-in flag)."""
    if tl in (None, "", "auto", "AUTO"):
        raise DocumentTranslationError(
            "Target language cannot be Auto Detect.")
    if not input_path or not os.path.isfile(input_path):
        raise DocumentTranslationError(
            "Input file does not exist: %s" % input_path)
    if os.path.abspath(input_path) == os.path.abspath(output_path):
        raise DocumentTranslationError(
            "Choose a different output file to keep the original "
            "unchanged.")
    fmt = fmt or format_of(input_path)
    if fmt is None:
        raise DocumentTranslationError(
            "Unsupported file type: .%s"
            % os.path.splitext(str(input_path))[1].lstrip("."))
    if fmt == "pdf":
        expected = "txt" if pdf_mode == "text_only" else "pdf"
        actual = os.path.splitext(str(output_path))[1].lstrip(
            ".").lower()
        if actual != expected:
            raise DocumentTranslationError(
                "%s PDF translations must be saved as %s."
                % ("Text-only" if pdf_mode == "text_only"
                   else "Layout-aware", expected.upper()))

    out_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(out_dir, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".qtranslate-", suffix=".tmp",
                               dir=out_dir)
    os.close(fd)
    try:
        kw = dict(on_progress=on_progress, is_cancelled=is_cancelled,
                  report=report)
        if fmt == "docx":
            _translate_docx(input_path, tmp, translator, sl, tl, **kw)
        elif fmt == "pdf":
            if pdf_mode == "layout_aware":
                from qtranslate import pdf_layout as _PL
                try:
                    _PL._translate_pdf_layout(
                        input_path, tmp, translator, sl, tl, **kw)
                except _PL.LayoutAwareUnavailable as e:
                    raise DocumentTranslationError(str(e))
            else:
                _translate_pdf_text_only(input_path, tmp, translator,
                                         sl, tl, ocr_fallback=ocr_fallback,
                                         ocr_api_key=ocr_api_key,
                                         ocr_lang=ocr_lang, cloud_consent=cloud_consent, **kw)
        elif fmt == "text":
            _translate_text(input_path, tmp, translator, sl, tl, **kw)
        elif fmt == "srt":
            _translate_subtitle(input_path, tmp, SRT_TS, translator,
                                sl, tl, **kw)
        elif fmt == "vtt":
            _translate_subtitle(input_path, tmp, VTT_TS, translator,
                                sl, tl, **kw)
        os.replace(tmp, output_path)
        if report is not None:
            report["partial"] = bool(
                report.get("partial") or partial_summary(report))
            report["summary"] = partial_summary(report)
        return output_path
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
