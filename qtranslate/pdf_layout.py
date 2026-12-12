"""Layout-aware PDF translation — docs/PDF_LAYOUT.md strategy A.

Upstream (.tmp ``core/document``): ``PositionedTextStripper`` collects
every text run with its bbox and font metrics, ``groupPdfBlocks``
merges consecutive lines into paragraph-like blocks, each block's
source text is translated, the page is rendered to a raster, and the
translated text is fitted into each block's pixel bounds (wrap, shrink
to a floor, contrasting ink on the sampled local background) and
overlaid as vector text.

This port keeps the same contract with permissive-licence parts only:

* ``pdfplumber.extract_text_lines`` -> positioned lines (bbox, size,
  bold/italic, colour) grouped into paragraph blocks;
* ``pypdfium2`` renders each page to a raster background;
* ``reportlab`` writes the output PDF: page image + vector text,
  exactly upstream's "raster background, selectable text" shape.

Honest limits (same class as upstream's own): horizontal LTR text
only. Pages rotated by a multiple of 90 degrees are supported by
un-rotating every extracted line into the page's natural frame
(``_segments_unrotated``), un-rotating the raster the same way, and
carrying the page's ``/Rotate`` onto the output; arbitrary angles
still raise ``LayoutAwareUnavailable`` before any translation call is
spent. Blocks whose translation comes back empty keep the original
text visible (the background still shows it); blocks that cannot be
fitted are covered with the sampled background colour so no stale
glyphs show through.
"""
import os
import re
from dataclasses import dataclass

# -- block model ------------------------------------------------------------


@dataclass
class PdfLine:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    size: float
    bold: bool = False
    italic: bool = False
    mono: bool = False
    color: tuple = (0, 0, 0)


@dataclass
class PdfBlock:
    page: int                     # 0-based page index
    x0: float
    top: float
    x1: float
    bottom: float
    text: str                     # source text (lines joined by " ")
    size: float                   # dominant font size, points
    bold: bool = False
    italic: bool = False
    mono: bool = False
    color: tuple = (0, 0, 0)
    translated: str = ""


class LayoutAwareUnavailable(Exception):
    """The PDF cannot go through the layout-aware path (rotated pages,
    no extractable blocks, missing optional deps)."""


# -- extraction -------------------------------------------------------------

_BOLD_RE = re.compile(r"bold|black|heavy", re.I)
_ITALIC_RE = re.compile(r"italic|oblique", re.I)
_MONO_RE = re.compile(r"mono|courier|consol", re.I)
_BULLET_RE = re.compile(r"^\s*(?:[•·◦▪‣]|[-*–—]|\(?\d{1,2}[.)]|[a-zA-Z][.)])\s+")


def _color_of(chars):
    """First non-stroking colour, normalised to an (r, g, b) 0..1 tuple."""
    for ch in chars:
        c = ch.get("non_stroking_color")
        if c is None:
            continue
        try:
            if len(c) >= 3:
                return tuple(float(v) for v in c[:3])
            g = float(c[0])
            return (g, g, g)
        except Exception:
            continue
    return (0, 0, 0)


def _upright_chars(raw):
    return [c for c in (raw.get("chars") or [])
            if c.get("upright", True) and c.get("text", "").strip()]


def _line_bbox(chars):
    x0 = min(float(c.get("x0", 0)) for c in chars)
    x1 = max(float(c.get("x1", 0)) for c in chars)
    top = min(float(c.get("top", 0)) for c in chars)
    bottom = max(float(c.get("bottom", 0)) for c in chars)
    return x0, top, x1, bottom


def _text_span(text, start, count):
    """The substring of ``text`` covering non-space chars
    [start, start+count). pdfplumber inserts spaces between chars, so
    char-index k maps to the k-th non-space char of ``text``."""
    out = []
    seen = 0
    started = False
    for ch in text:
        if ch.isspace():
            if started:
                out.append(ch)
            continue
        if seen >= start + count:
            break
        if seen < start:
            seen += 1
            continue
        started = True
        seen += 1
        out.append(ch)
    return "".join(out).strip()


def _lines_of(raw) -> list:
    """One extract_text_lines entry -> PdfLine(s).

    pdfplumber merges same-baseline text across arbitrarily wide x
    gaps, so a two-column row arrives as ONE line. Split at char gaps
    wider than a word space (> max(2.2*size, 22pt)) into separate
    lines; the column-band pass then sees the gutter.
    """
    chars = _upright_chars(raw)
    if not chars:
        return []
    text = (raw.get("text") or "").strip()
    if not text.strip():
        return []
    sizes = sorted(float(c.get("size") or 0) for c in chars
                   if c.get("size"))
    size = sizes[len(sizes) // 2] if sizes else 0.0
    if size <= 0:
        size = float(raw.get("bottom", 0)) - float(raw.get("top", 0))
    names = " ".join(str(c.get("fontname") or "") for c in chars)
    bold = bool(_BOLD_RE.search(names))
    italic = bool(_ITALIC_RE.search(names))
    mono = bool(_MONO_RE.search(names))
    color = _color_of(chars)

    # Only split when the text's non-space chars map 1:1 onto chars;
    # anything else (ligature expansion etc.) keeps the whole line.
    nonspace = sum(1 for ch in text if not ch.isspace())
    if nonspace != len(chars) or len(chars) < 2:
        x0, top, x1, bottom = _line_bbox(chars)
        return [PdfLine(text=text, x0=x0, top=top, x1=x1, bottom=bottom,
                        size=size, bold=bold, italic=italic, mono=mono,
                        color=color)]
    thr = max(2.2 * size, 22.0)
    cuts = [0]
    prev = chars[0]
    for i, c in enumerate(chars[1:], 1):
        try:
            gap = float(c.get("x0", 0)) - float(prev.get("x1", 0))
        except Exception:
            gap = 0.0
        if gap > thr:
            cuts.append(i)
        prev = c
    cuts.append(len(chars))
    if len(cuts) == 2:
        x0, top, x1, bottom = _line_bbox(chars)
        return [PdfLine(text=text, x0=x0, top=top, x1=x1, bottom=bottom,
                        size=size, bold=bold, italic=italic, mono=mono,
                        color=color)]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        seg = chars[a:b]
        seg_text = _text_span(text, a, b - a)
        if not seg_text:
            continue
        x0, top, x1, bottom = _line_bbox(seg)
        out.append(PdfLine(text=seg_text, x0=x0, top=top, x1=x1,
                           bottom=bottom, size=size, bold=bold,
                           italic=italic, mono=mono, color=color))
    return out


def _group_blocks(lines):
    """Merge consecutive lines into paragraph-like blocks.

    A new block starts on: a paragraph-sized vertical gap, a large font
    step (headings), an indentation jump, or after a heading/bullet
    line. Heuristics in the spirit of upstream ``groupPdfBlocks`` --
    same weakness on multi-column layouts is acceptable parity.
    """
    blocks = []
    cur = None
    cur_first = ""
    for ln in lines:
        if cur is None:
            cur = PdfBlock(0, ln.x0, ln.top, ln.x1, ln.bottom, ln.text,
                           ln.size, ln.bold, ln.italic, ln.mono, ln.color)
            cur_first = ln.text
            continue
        gap = ln.top - cur.bottom
        lead = max(cur.size, ln.size, 1.0)
        indent_jump = abs(ln.x0 - cur.x0) > 1.6 * lead
        size_jump = abs(ln.size - cur.size) > 0.35 * max(cur.size,
                                                        ln.size, 1.0)
        para_gap = gap > 1.45 * lead
        bullet = bool(_BULLET_RE.match(ln.text))
        cur_bullet = bool(_BULLET_RE.match(cur_first))
        # A change of face (bold/italic/size) closes the block --
        # headings and emphasised runs never merge into body text.
        heading = (cur.bold != ln.bold or cur.italic != ln.italic
                   or cur.mono != ln.mono or size_jump)
        same_para = (not para_gap and not indent_jump
                     and not size_jump and not bullet
                     and not cur_bullet)
        if same_para and not heading:
            cur.text += " " + ln.text
            cur.x1 = max(cur.x1, ln.x1)
            cur.bottom = max(cur.bottom, ln.bottom)
            cur.top = min(cur.top, ln.top)
            continue
        blocks.append(cur)
        cur = PdfBlock(0, ln.x0, ln.top, ln.x1, ln.bottom, ln.text,
                       ln.size, ln.bold, ln.italic, ln.mono, ln.color)
        cur_first = ln.text
    if cur is not None:
        blocks.append(cur)
    return blocks


def _column_bands(lines, page_w):
    """Split a page's lines into column bands on wide vertical gutters.

    ``_group_blocks`` merges by vertical proximity, so without this a
    two-column page interleaves left/right lines into one block and the
    translation unit becomes gibberish. A gutter is an x-range covered
    by at most ``len(lines)//8`` lines -- real column gutters are only
    crossed by rare full-width lines (headings), while ragged-right
    single-column tails are covered by many lines and never qualify.
    Returns a list of line-lists; the common case is ``[lines]``.
    """
    if len(lines) < 6 or page_w <= 0:
        return [lines]
    xs = sorted({l.x0 for l in lines} | {l.x1 for l in lines})
    min_gutter = max(20.0, 0.04 * page_w)
    thr = max(2, len(lines) // 8)
    lows = []
    for j in range(len(xs) - 1):
        a, b = xs[j], xs[j + 1]
        if b - a <= 0:
            continue
        mid = (a + b) / 2.0
        cover = sum(1 for l in lines if l.x0 <= mid < l.x1)
        if cover <= thr:
            lows.append((a, b))
    gutters = []
    for a, b in lows:
        if gutters and a <= gutters[-1][1] + 1e-6:
            gutters[-1] = (gutters[-1][0], b)
        else:
            gutters.append((a, b))
    gutters = [g for g in gutters if g[1] - g[0] >= min_gutter]
    if not gutters:
        return [lines]
    bounds = [(a + b) / 2.0 for a, b in gutters]
    bands = [[] for _ in range(len(bounds) + 1)]
    for ln in lines:
        cx = (ln.x0 + ln.x1) / 2.0
        i = 0
        while i < len(bounds) and cx > bounds[i]:
            i += 1
        bands[i].append(ln)
    bands = [b for b in bands if len(b) >= 3]
    return bands if len(bands) >= 2 else [lines]


# -- rotated pages ---------------------------------------------------------
#
# pdfplumber reports char/line boxes in the page's VISUAL frame (the
# orientation /Rotate displays), with the text direction baked into
# the char order -- which runs backwards on 180/270 pages and splits
# each visual line into a word-column on 90/270. The port instead works
# in the page's NATURAL frame (rotation 0): every segment is mapped
# back with the matching quarter-turn, segments of one natural line
# are clustered by their unrotated band and re-joined left-to-right,
# and a segment whose char order runs against +x is reversed (180/270
# pages store the glyphs right-to-left). The raster is un-rotated the
# same way and the output page keeps the source /Rotate, so the
# finished PDF displays exactly like the input.

_ROT_SUPPORTED = (0, 90, 180, 270)


def _raw_orientation_ok(raw, rot):
    """Does this extract_text_lines entry run the way the page
    rotation expects?

    On a rotated page pdfplumber reports EVERY text run with
    ``upright=False`` -- normal body text rotated by ``/Rotate`` AND
    genuinely sideways runs (vertical labels, watermarks turned by
    their own text matrix). The char ``matrix``'s angle tells them
    apart: body text sits at ``(-rot) % 360`` while a sideways run is
    ~90 degrees off. Skipping the mismatched runs leaves them in the
    raster untranslated instead of emitting garbage segments.
    """
    if rot == 0:
        return True
    import math
    expected = (-rot) % 360
    for c in (raw.get("chars") or []):
        m = c.get("matrix")
        if not m or len(m) < 4:
            continue
        try:
            ang = math.degrees(math.atan2(float(m[1]),
                                          float(m[0]))) % 360
        except Exception:
            return True
        d = abs(ang - expected)
        d = min(d, 360.0 - d)
        return d <= 25.0
    return True


def _unrot_bbox(x0, top, x1, bottom, w, h, rot):
    """A visual-frame box -> the page's natural (rotation-0) frame.

    ``w``/``h`` are the VISUAL page dims in points; the natural frame
    swaps them for quarter turns. All four cases are pure axis swaps,
    so transforming the two diagonal corners is exact.
    """
    if rot == 90:
        return top, w - x1, bottom, w - x0
    if rot == 180:
        return w - x1, h - bottom, w - x0, h - top
    if rot == 270:
        return h - bottom, x0, h - top, x1
    return x0, top, x1, bottom


def _unrot_point(x, y, w, h, rot):
    x0, top, x1, bottom = _unrot_bbox(x, y, x, y, w, h, rot)
    return (x0 + x1) / 2.0, (top + bottom) / 2.0


def _segments_unrotated(raw, w, h, rot):
    """One extract_text_lines entry -> natural-frame line segments.

    On 90/270 pages a visual 'line' is one word-column of the natural
    line, so each visual line becomes ONE segment; on 0/180 it is
    already a whole natural line. Text order is corrected per segment
    by comparing the unrotated x of its first and last char.
    """
    chars = [c for c in (raw.get("chars") or [])
             if c.get("upright", True) or rot != 0]
    chars = [c for c in chars if c.get("text", "").strip()]
    if not chars:
        return []
    text = (raw.get("text") or "").strip()
    if not text:
        return []
    sizes = sorted(float(c.get("size") or 0) for c in chars
                   if c.get("size"))
    size = sizes[len(sizes) // 2] if sizes else 0.0
    if size <= 0:
        size = (float(raw.get("bottom", 0)) - float(raw.get("top", 0)))
    names = " ".join(str(c.get("fontname") or "") for c in chars)
    x0, top, x1, bottom = _unrot_bbox(
        float(raw.get("x0", 0)), float(raw.get("top", 0)),
        float(raw.get("x1", 0)), float(raw.get("bottom", 0)), w, h, rot)
    if rot in (90, 270):
        # On quarter turns the visual 'size' is the glyph's rotated
        # height (its advance), not the font size; the natural-frame
        # font size is the visual char WIDTH instead.
        widths = sorted(float(c.get("x1", 0)) - float(c.get("x0", 0))
                        for c in chars
                        if c.get("x1") is not None and c.get("x0") is not None)
        if widths:
            size = widths[len(widths) // 2]
    seg_text = text
    if rot:
        # Char order follows the visual text direction; when that runs
        # against +x in the natural frame the stored string is the
        # mirror image (180/270 pages).
        try:
            c0, c1 = chars[0], chars[-1]
            cx0 = (float(c0.get("x0", 0)) + float(c0.get("x1", 0))) / 2
            cy0 = (float(c0.get("top", 0)) + float(c0.get("bottom", 0))) / 2
            cx1 = (float(c1.get("x0", 0)) + float(c1.get("x1", 0))) / 2
            cy1 = (float(c1.get("top", 0)) + float(c1.get("bottom", 0))) / 2
            _, ya = _unrot_point(cx0, cy0, w, h, rot)
            _, yb = _unrot_point(cx1, cy1, w, h, rot)
            xa, _ = _unrot_point(cx0, cy0, w, h, rot)
            xb, _ = _unrot_point(cx1, cy1, w, h, rot)
            if xb < xa:
                seg_text = text[::-1]
        except Exception:
            pass
    return [PdfLine(
        text=seg_text, x0=x0, top=top, x1=x1, bottom=bottom, size=size,
        bold=bool(_BOLD_RE.search(names)),
        italic=bool(_ITALIC_RE.search(names)),
        mono=bool(_MONO_RE.search(names)),
        color=_color_of(chars))]


def _merge_rot_lines(segments):
    """Cluster natural-frame segments into lines and order them.

    Segments whose unrotated bands overlap vertically belong to the
    same natural line (the word-columns of a 90/270 page); they are
    joined left-to-right. Everything is then sorted top->bottom,
    left->right like pdfplumber's own line order.
    """
    segments = sorted(segments, key=lambda l: (l.top, l.x0))
    lines = []
    cur = []
    for s in segments:
        if cur:
            top = min(g.top for g in cur)
            bottom = max(g.bottom for g in cur)
            # Same natural line: the word-columns share (nearly) the
            # same unrotated band, so their overlap is most of a line
            # height; distinct lines leave a real gap.
            overlap = min(s.bottom, bottom) - max(s.top, top)
            if overlap <= 0.4 * max(s.size, 1.0):
                lines.append(cur)
                cur = []
        cur.append(s)
    if cur:
        lines.append(cur)
    out = []
    for group in lines:
        group.sort(key=lambda l: l.x0)
        # One band can hold several natural lines side by side (a
        # rotated two-column row): split at x-gaps wider than a word
        # space, the same threshold _lines_of uses.
        thr = max(22.0, 2.2 * max(g.size for g in group))
        subs = [[group[0]]]
        for s in group[1:]:
            if s.x0 - subs[-1][-1].x1 > thr:
                subs.append([s])
            else:
                subs[-1].append(s)
        for sub in subs:
            first = sub[0]
            merged = PdfLine(
                text=" ".join(g.text for g in sub),
                x0=min(g.x0 for g in sub), top=min(g.top for g in sub),
                x1=max(g.x1 for g in sub), bottom=max(g.bottom for g in sub),
                size=max(g.size for g in sub),
                bold=any(g.bold for g in sub),
                italic=any(g.italic for g in sub),
                mono=all(g.mono for g in sub),
                color=first.color)
            out.append(merged)
    out.sort(key=lambda l: (l.top, l.x0))
    return out


def _crop_frame(page, rot, w_vis, h_vis):
    """-> (left, top, width, height): the visible CropBox expressed in
    the page's NATURAL frame with a top-origin y, in points.

    pdfplumber reports page boxes and line boxes in the VISUAL frame
    (rotation applied, bottom-origin y for the boxes) while pdfium
    renders only the crop box, so without this shift every overlay
    lands offset (and the raster is stretched) on cropped pages. The
    crop rect is first flipped to visual top-origin, then run through
    the same quarter-turn un-rotation as the lines.
    """
    w_nat = h_vis if rot in (90, 270) else w_vis
    h_nat = w_vis if rot in (90, 270) else h_vis
    try:
        cb = getattr(page, "cropbox", None)
        if cb is None:
            return 0.0, 0.0, w_nat, h_nat
        x0, y0, x1, y1 = (float(v) for v in cb)
        cw, ch = x1 - x0, y1 - y0
        if cw <= 0 or ch <= 0:
            return 0.0, 0.0, w_nat, h_nat
        # visual bottom-origin -> visual top-origin
        vtop, vbot = h_vis - y1, h_vis - y0
        if rot in (90, 180, 270):
            nx0, ntop, nx1, nbot = _unrot_bbox(
                x0, vtop, x1, vbot, w_vis, h_vis, rot)
        else:
            nx0, ntop, nx1, nbot = x0, vtop, x1, vbot
        return nx0, ntop, nx1 - nx0, nbot - ntop
    except Exception:
        return 0.0, 0.0, w_nat, h_nat


def iter_extract_blocks(path, report=None):
    """Yield ``(page_no, blocks, (w, h), rotation)`` one page at a
    time (issue #36 page streaming): the caller never holds every
    page's extraction at once unless it chooses to collect them.
    A page whose extraction raises yields no blocks and is counted
    in ``report["failed_pages"]`` instead of silently vanishing."""
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        for pno, page in enumerate(pdf.pages):
            w = float(page.width)
            h = float(page.height)
            try:
                rot = int(page.rotation or 0) % 360
            except Exception:
                rot = 0
            ox, oy, cw, ch = _crop_frame(page, rot, w, h)
            lines = []
            try:
                raws = page.extract_text_lines() or []
                if rot in (90, 180, 270):
                    segs = []
                    for raw in raws:
                        if not _raw_orientation_ok(raw, rot):
                            continue
                        segs.extend(_segments_unrotated(raw, w, h, rot))
                    lines = _merge_rot_lines(segs)
                else:
                    for raw in raws:
                        lines.extend(_lines_of(raw))
            except Exception:
                lines = []
                if report is not None:
                    report.setdefault("failed_pages", []).append(pno)
                    report["partial"] = True
            # mediabox -> crop-relative natural frame; ink outside the
            # crop box is invisible in the raster anyway
            kept = []
            for ln in lines:
                ln.x0 -= ox
                ln.x1 -= ox
                ln.top -= oy
                ln.bottom -= oy
                if ln.x1 > 0 and ln.x0 < cw and ln.bottom > 0 \
                        and ln.top < ch:
                    kept.append(ln)
            lines = kept
            lines.sort(key=lambda l: (l.top, l.x0))
            page_blocks = []
            for band in _column_bands(lines, cw):
                page_blocks.extend(_group_blocks(band))
            for b in page_blocks:
                b.page = pno
            yield pno, page_blocks, (cw, ch), rot


def extract_blocks(path, report=None):
    """-> (blocks, page_sizes, rotations). One list per page, plus each
    page's NATURAL-frame CropBox (width, height) in points and its
    /Rotate value. For quarter-turn pages the blocks are un-rotated
    into the natural frame and shifted into crop-relative coordinates;
    ``_render_pages`` un-rotates the raster to match and the writer
    carries /Rotate onto the output page. Collecting wrapper over
    ``iter_extract_blocks`` for callers that need every page."""
    blocks, sizes, rotations = [], [], []
    for _pno, page_blocks, size, rot in iter_extract_blocks(
            path, report=report):
        blocks.append(page_blocks)
        sizes.append(size)
        rotations.append(rot)
    if report is not None:
        report["pages"] = len(blocks)
    return blocks, sizes, rotations


# -- fonts ------------------------------------------------------------------

_FONT_CANDIDATES = {
    "regular": [
        r"C:\Windows\Fonts\arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
    ],
    "bold": [
        r"C:\Windows\Fonts\arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ],
    "italic": [
        r"C:\Windows\Fonts\ariali.ttf",
        "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Oblique.ttf",
    ],
    "mono": [
        r"C:\Windows\Fonts\cour.ttf",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
    ],
}

_fonts = {}
_STD14 = {"regular": "Helvetica", "bold": "Helvetica-Bold",
          "italic": "Helvetica-Oblique", "mono": "Courier"}

# CJK-capable faces tried, in order, when the block's own font cannot
# encode the translated text (``_covers``). TTC files need a
# subfontIndex -- 0 is the default face for every candidate here.
_CJK_CANDIDATES = [
    (r"C:\Windows\Fonts\simsun.ttc", 0),
    (r"C:\Windows\Fonts\msgothic.ttc", 0),
    (r"C:\Windows\Fonts\malgun.ttf", 0),
    ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", 0),
    ("/System/Library/Fonts/PingFang.ttc", 0),
    ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
    ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
    ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", 0),
]
_cjk_names = {}      # (path, subfontIndex) -> registered name or None


def _register_ttf(path, subfont_index, tag):
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    name = "QTLayout_%s_%s" % (
        tag, abs(hash(os.path.abspath(path) + "|%d" % subfont_index)))
    if name not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(
            TTFont(name, path, subfontIndex=subfont_index))
        pdfmetrics.registerFontFamily(
            name, normal=name, bold=name, italic=name, boldItalic=name)
    return name


def _font(kind="regular", bold=False, italic=False):
    """A reportlab font name for canvas.setFont.

    Prefers a system TTF (unicode-capable -- needed for Vietnamese/CJK
    translations); falls back to the standard-14 families, which raise
    UnicodeEncodeError on unencodable glyphs -- callers cover the block
    in that case rather than emit a corrupt PDF.
    """
    family = "mono" if kind == "mono" else \
        "bold" if bold else "italic" if italic else "regular"
    if family in _fonts:
        return _fonts[family]
    path = next((p for p in _FONT_CANDIDATES[family]
                 if os.path.isfile(p)), None)
    if path:
        try:
            _fonts[family] = _register_ttf(path, 0, family)
            return _fonts[family]
        except Exception:
            pass
    _fonts[family] = _STD14[family]
    return _fonts[family]


def _covers(font, text):
    """True when ``font`` can encode every non-space char of ``text``.

    TTF faces expose ``charToGlyph``; a missing entry means the glyph
    does not exist (the draw would drop the line). Standard-14 fonts
    have no such table -- return True and let drawString's own
    try/except be the judge, exactly like before.
    """
    try:
        from reportlab.pdfbase import pdfmetrics
        face = pdfmetrics.getFont(font).face
        cg = getattr(face, "charToGlyph", None)
        if cg is None:
            return True
        return all(cg.get(ord(c)) for c in text if not c.isspace())
    except Exception:
        return True


def _cjk_font_for(text):
    """First registered CJK face covering ``text``'s codepoints, or None."""
    need = {ord(c) for c in text if not c.isspace()}
    if not need:
        return None
    from reportlab.pdfbase import pdfmetrics
    for path, idx in _CJK_CANDIDATES:
        if not os.path.isfile(path):
            continue
        key = (path, idx)
        if key not in _cjk_names:
            try:
                _cjk_names[key] = _register_ttf(path, idx, "cjk")
            except Exception:
                _cjk_names[key] = None
        name = _cjk_names[key]
        if not name:
            continue
        face = pdfmetrics.getFont(name).face
        cg = getattr(face, "charToGlyph", None)
        if cg is not None and all(cg.get(c) for c in need):
            return name
    return None


def _font_for_text(kind, bold, italic, text):
    """The block's font, swapped for a CJK face when the translation
    carries glyphs the document font cannot encode (otherwise the
    overlay would silently drop those lines)."""
    font = _font(kind, bold, italic)
    if _covers(font, text):
        return font
    return _cjk_font_for(text) or font


def _string_width(text, font, size):
    from reportlab.pdfbase.pdfmetrics import stringWidth
    try:
        return stringWidth(text, font, size)
    except Exception:
        # A font that cannot encode the text at all (std-14 + CJK)
        # would crash the fitter; treat the run as wide glyphs so the
        # block still wraps and the draw path's own fallback decides.
        return len(text) * size


# -- fitting ----------------------------------------------------------------

_FLOOR = 0.68          # upstream's minimum shrink factor
_LEADING = 1.18


def fit_block(text, block, max_width, max_height):
    """-> (size_pt, [lines]) fitted into the block's box, or None when
    even the floor size cannot place a single line.

    Greedy word wrap at the block's font size, shrink toward
    ``size * _FLOOR``, clip lines that would overflow the block's
    height (upstream's "best-effort appearance" contract).
    """
    words = text.split()
    if not words:
        return None
    size = float(block.size) or 10.0
    floor = max(size * _FLOOR, 4.0)
    font = _font_for_text("mono" if getattr(block, "mono", False)
                          else "regular",
                          bold=block.bold, italic=block.italic, text=text)
    while size >= floor:
        lines, ok = _wrap(words, font, size, max_width)
        if lines and len(lines) * size * _LEADING <= max_height + 0.5:
            return size, lines
        size *= 0.92
    # last resort at the floor: take what fits, clip the rest
    size = floor
    lines, _ok = _wrap(words, font, size, max_width)
    fit = int(max_height // (size * _LEADING))
    lines = lines[:max(fit, 1)]
    return size, lines


def _wrap(words, font, size, max_width):
    lines = []
    cur = ""
    for w in words:
        cand = (cur + " " + w).strip()
        if cur and _string_width(cand, font, size) > max_width:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    if cur:
        lines.append(cur)
    return lines, bool(lines)


# -- background colour ------------------------------------------------------


def _bg_color(img, rect):
    """Dominant colour inside ``rect`` (x0, top, x1, bottom in image
    pixels) -- the local page background the translated ink sits on."""
    x0, top, x1, bottom = [int(round(v)) for v in rect]
    x0, top = max(0, x0), max(0, top)
    x1, bottom = min(img.width, x1), min(img.height, bottom)
    if x1 <= x0 or bottom <= top:
        return (1, 1, 1)
    crop = img.crop((x0, top, x1, bottom)).convert("RGB")
    # Downscale hard then take the modal colour: cheap and stable.
    small = crop.resize((max(1, crop.width // 8),
                         max(1, crop.height // 8)))
    counts = {}
    for r, g, b in small.getdata():
        key = (r // 24, g // 24, b // 24)
        counts[key] = counts.get(key, 0) + 1
    r, g, b = max(counts.items(), key=lambda kv: kv[1])[0]
    return ((r * 24 + 12) / 255.0, (g * 24 + 12) / 255.0,
            (b * 24 + 12) / 255.0)


def _ink_for(bg):
    """Contrasting ink: dark text on light backgrounds, light on dark
    (upstream samples the local bg and picks a contrasting colour)."""
    lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    return (0.05, 0.05, 0.05) if lum > 0.55 else (0.95, 0.95, 0.95)


# -- render + overlay ---------------------------------------------------------

_RENDER_SCALE = 216.0 / 72.0     # upstream renders at 216 DPI


def _iter_rendered_pages(path, count, rotations=None, report=None):
    """Yield ``(page_no, PIL image)`` one page at a time (issue #36
    page streaming: a long document's rasters are never all in RAM).
    A page pdfium cannot render yields ``(page_no, None)`` and is
    counted in ``report["render_failed_pages"]`` -- the caller draws
    that page without its background instead of failing the whole
    document or silently dropping the page.

    pdfium renders the VISUAL orientation; for quarter-turn pages the
    image is rotated back into the natural frame so it lines up with
    the un-rotated block coordinates. ``img.rotate(+r)`` undoes the
    clockwise ``/Rotate r`` pdfium applied (PIL angles are CCW)."""
    import pypdfium2 as pdfium
    rotations = rotations or [0] * count
    doc = pdfium.PdfDocument(path)
    try:
        for i in range(count):
            img = None
            if i < len(doc):
                page = doc[i]
                try:
                    img = page.render(scale=_RENDER_SCALE).to_pil() \
                        .convert("RGB")
                    rot = int(rotations[i]) if i < len(rotations) else 0
                    if rot:
                        img = img.rotate(rot, expand=True)
                except Exception:
                    img = None
                finally:
                    page.close()
            if img is None and report is not None:
                report.setdefault("render_failed_pages", []).append(i)
                report["partial"] = True
            yield i, img
    finally:
        doc.close()


def _render_pages(path, count, rotations=None):
    """All pages as a list -- collecting wrapper over
    ``_iter_rendered_pages`` (kept for existing callers/tests)."""
    return [img for _i, img in _iter_rendered_pages(path, count,
                                                    rotations)]


def _render_page_png(path, index):
    """Render ONE page to PNG bytes at _RENDER_SCALE -- the OCR
    fallback in document.py: rendering every page to OCR a few blank
    ones wastes the whole document's raster time. Unlike
    _render_pages this keeps pdfium's visual orientation: OCR wants
    the page as the reader sees it, not the un-rotated frame
    pdfplumber's block coordinates live in. Raises ImportError when
    pypdfium2/Pillow are absent (same honest failure as the layout
    path)."""
    import io
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path)
    try:
        page = doc[index]
        try:
            img = page.render(scale=_RENDER_SCALE).to_pil() \
                .convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            return buf.getvalue()
        finally:
            page.close()
    finally:
        doc.close()


def _translate_pdf_layout(path, out, translator, sl, tl,
                          on_progress, is_cancelled=None, report=None):
    """The LAYOUT_AWARE path: translate at block granularity, keep the
    page as a rendered background, overlay fitted vector text."""
    from .document import (_progress, _translate_segment,
                           DocumentTranslationError)
    try:
        import pdfplumber  # noqa: F401
        import pypdfium2  # noqa: F401
        import reportlab  # noqa: F401
        from PIL import Image  # noqa: F401  (pypdfium2 .to_pil())
    except ImportError as e:
        raise LayoutAwareUnavailable(
            "Layout-aware PDF translation needs pdfplumber, "
            "pypdfium2, reportlab and Pillow (%s)." % e)

    blocks_per_page, sizes, rotations = extract_blocks(
        path, report=report)
    bad = [r for r in rotations if r not in _ROT_SUPPORTED]
    if bad:
        # Arbitrary angles put pdfplumber's coords and the raster in
        # frames the quarter-turn un-rotation cannot reconcile; refuse
        # honestly rather than draw text sideways.
        raise LayoutAwareUnavailable(
            "Layout-aware translation does not support pages rotated "
            "by %s degrees; use Text-only mode." % bad[0])
    flat = [b for page in blocks_per_page for b in page
            if b.text.strip()]
    if not flat:
        raise DocumentTranslationError(
            "No selectable text was found in this PDF. Run OCR "
            "before translating it.")

    total = len(flat)
    _progress(on_progress, 0, total, "")
    for n, b in enumerate(flat):
        if is_cancelled and is_cancelled():
            from .document import DocumentCancelled
            raise DocumentCancelled()
        try:
            b.translated = _translate_segment(
                b.text, translator, sl, tl, report=report)
        except DocumentTranslationError:
            raise
        except Exception:
            b.translated = ""
        if not (b.translated or "").strip():
            # Left as the original text in the raster -- a partial
            # result, counted and reported, never silently dropped.
            if report is not None:
                report["failed_blocks"] = \
                    report.get("failed_blocks", 0) + 1
                report["partial"] = True
        _progress(on_progress, n + 1, total, b.text[:80])
    if report is not None:
        report["blocks"] = total

    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas as rl_canvas

    c = rl_canvas.Canvas(out)
    # Stream: render -> draw -> release, one page at a time.
    for pno, img in _iter_rendered_pages(path, len(sizes), rotations,
                                         report=report):
        (w_pt, h_pt) = sizes[pno]
        # reportlab's default page is A4; every page must be sized to
        # the source or the raster is stretched/clipped.
        c.setPageSize((w_pt, h_pt))
        # Blocks, raster and page box all live in the natural frame;
        # the source /Rotate rides onto the output below.
        if img is not None:
            c.drawImage(ImageReader(img), 0, 0, width=w_pt,
                        height=h_pt, preserveAspectRatio=False,
                        mask="auto")
        s = _RENDER_SCALE
        for b in blocks_per_page[pno]:
            if not b.translated or not b.translated.strip():
                continue
            # pixel rect for background sampling
            rect = (b.x0 * s, b.top * s, b.x1 * s, b.bottom * s)
            bg = _bg_color(img, rect) if img is not None else (1, 1, 1)
            ink = _ink_for(bg)
            bw, bh = (b.x1 - b.x0), (b.bottom - b.top)
            # cover the source glyphs with the local background
            c.setFillColorRGB(*bg)
            c.rect(b.x0, h_pt - b.bottom, bw, bh, stroke=0, fill=1)
            fit = fit_block(b.translated, b, bw, bh)
            if not fit:
                if report is not None:
                    report["failed_blocks"] = \
                        report.get("failed_blocks", 0) + 1
                    report["partial"] = True
                continue
            size, lines = fit
            if report is not None and \
                    len(" ".join(lines).split()) < \
                    len(b.translated.split()):
                # fit_block clipped lines that overflowed the block:
                # part of the translation is not shown -- partial.
                report["clipped_blocks"] = \
                    report.get("clipped_blocks", 0) + 1
                report["partial"] = True
            font = _font_for_text("mono" if b.mono else "regular",
                                  bold=b.bold, italic=b.italic,
                                  text=b.translated)
            c.setFillColorRGB(*ink)
            leading = size * _LEADING
            # first baseline: block top + ascent (~0.8 em)
            y = h_pt - b.top - size * 0.82
            for ln in lines:
                try:
                    c.setFont(font, size)
                    c.drawString(b.x0, y, ln)
                except Exception:
                    # unencodable glyphs: one more chance with a CJK
                    # face before the line is dropped rather than
                    # corrupting the output
                    alt = _cjk_font_for(ln)
                    if alt and alt != font:
                        try:
                            c.setFont(alt, size)
                            c.drawString(b.x0, y, ln)
                            y -= leading
                            continue
                        except Exception:
                            pass
                    if report is not None:
                        report["failed_blocks"] = \
                            report.get("failed_blocks", 0) + 1
                        report["partial"] = True
                y -= leading
        c.showPage()
    c.save()

    if any(rotations):
        # Everything above was drawn in the natural frame; stamp the
        # source /Rotate onto each output page so viewers display it
        # exactly like the input. pypdf's PageObject.rotate() adds to
        # any existing /Rotate (reportlab writes none).
        try:
            from pypdf import PdfReader, PdfWriter
            reader = PdfReader(out)
            writer = PdfWriter()
            for pno, page in enumerate(reader.pages):
                rot = int(rotations[pno]) if pno < len(rotations) else 0
                if rot:
                    page.rotate(rot)
                writer.add_page(page)
            tmp_out = out + ".rot"
            with open(tmp_out, "wb") as f:
                writer.write(f)
            os.replace(tmp_out, out)
        except Exception:
            # A failed rotation stamp degrades to an unrotated page --
            # ugly but readable; never lose the translated output.
            try:
                os.unlink(out + ".rot")
            except Exception:
                pass
