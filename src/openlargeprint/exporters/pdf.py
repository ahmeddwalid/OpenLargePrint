"""Large-print PDF built from DocumentIR with ReportLab (OUT-003, OUT-005..009).

Text is set ragged-right in Atkinson Hyperlegible at the chosen size, with
headings, hanging-indent lists, answer lines, boxed notes, real tables and
pictures enlarged with the text. A thin rule and a label mark where each
original page begins, and the footer says which original pages a sheet holds.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A3, A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Flowable,
    Frame,
    HRFlowable,
    Image as PlatypusImage,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table as PlatypusTable,
    TableStyle,
)

from openlargeprint.ir.models import Block, BlockType, DocumentIR, PageMetadata, TableStructure, TextDirection
from openlargeprint.layout.table import TableTier, evaluate_table_fit, iter_visible_cells
from openlargeprint.security.isolation import log_safe_info
from openlargeprint.text.bidi import reorder_bidi_line, shape_arabic
from .base import BaseExporter, ExportOptions, PaperSize
from .common import (
    BLANK_TOKEN,
    caption_label,
    has_original_crop,
    is_retained_page,
    page_label,
    pages_by_number,
    picture_size,
    reader_note,
    split_marker,
    styled_segments,
    table_as_entries,
    table_note,
)
from .fonts import FontSet, markup, output_fonts
from .labels import document_language, label

# Kept for callers that size images against the frame.
FRAME_PADDING_PT = 0.0
IMAGE_HEIGHT_FRACTION = 0.86

INK = HexColor("#1A1A1A")
MUTED = HexColor("#4A4A4A")
RULE = HexColor("#8A8A8A")
SHADE = HexColor("#EDEDED")


class RtlText(str):
    """Right-to-left block text, still in logical (reading) order."""


class RtlParagraph(Flowable):
    """A right-to-left paragraph wrapped in reading order, then reordered line by line.

    ReportLab paints left to right and has no bidi algorithm, so the text must
    be put in visual order before drawing. Reordering a whole paragraph first
    and letting ReportLab wrap it puts the lines in reverse order and can split
    a Latin or number run across lines; wrapping the logical text first does not.
    """

    def __init__(self, text: str, style: ParagraphStyle, render):
        super().__init__()
        self.text = text
        self.style = style
        self._render = render
        self._inner: Optional[Paragraph] = None
        self.keepWithNext = getattr(style, "keepWithNext", 0)

    def _lines(self, width: float) -> List[str]:
        style = self.style
        room = max(10.0, width - style.leftIndent - style.rightIndent - max(0.0, style.firstLineIndent))
        lines: List[str] = []
        for hard_line in self.text.split("\n"):
            current: List[str] = []
            for word in hard_line.split(" "):
                trial = " ".join(current + [word])
                if current and stringWidth(shape_arabic(trial), style.fontName, style.fontSize) > room:
                    lines.append(" ".join(current))
                    current = [word]
                else:
                    current.append(word)
            lines.append(" ".join(current))
        return lines

    def _build(self, width: float) -> Paragraph:
        visual = [self._render(reorder_bidi_line(line, TextDirection.RTL), self.style.fontName)
                  for line in self._lines(width)]
        return Paragraph("<br/>".join(visual), self.style)

    def wrap(self, availWidth, availHeight):
        self._inner = self._build(availWidth)
        return self._inner.wrap(availWidth, availHeight)

    def split(self, availWidth, availHeight):
        return self._build(availWidth).split(availWidth, availHeight)

    def getSpaceBefore(self):
        return self.style.spaceBefore

    def getSpaceAfter(self):
        return self.style.spaceAfter

    def draw(self):
        self._inner.drawOn(self.canv, 0, 0)


class _OutlineEntry(Flowable):
    """A PDF bookmark at this point of the text, listed in the viewer's outline (OUT-010)."""

    def __init__(self, title: str, level: int, closed: bool):
        super().__init__()
        self.title = title
        self.level = level
        self.closed = closed
        self.keepWithNext = 1
        self.width = self.height = 0

    def wrap(self, availWidth, availHeight):
        return 0, 0

    def draw(self):
        key = f"olp-outline-{id(self)}"
        self.canv.bookmarkHorizontal(key, 0, 0)
        self.canv.addOutlineEntry(self.title, key, self.level, closed=self.closed)


class _NumberedCanvas(canvas.Canvas):
    """Two passes: page count is known only after layout (OUT-009)."""

    def __init__(self, *args, footer_size: float = 12.0, font: str = "Helvetica", language: str = "en",
                 arabic_font: str = "Helvetica", **kwargs):
        super().__init__(*args, **kwargs)
        self._saved: List[dict] = []
        self.olp_sources: set = set()
        self.olp_current: Optional[int] = None
        self._footer_size = footer_size
        self._footer_font = arabic_font if language == "ar" else font
        self._language = language

    def showPage(self):
        self._saved.append(dict(self.__dict__))
        self._startPage()
        self.olp_sources = {self.olp_current} if self.olp_current else set()

    def save(self):
        total = len(self._saved)
        for state in self._saved:
            self.__dict__.update(state)
            self._footer(total)
            super().showPage()
        super().save()

    def _footer(self, total: int) -> None:
        width, _ = self._pagesize
        pages = sorted(p for p in self.olp_sources if p)
        if not pages:
            source = ""
        elif len(pages) == 1:
            source = label(self._language, "original_page", page=pages[0])
        else:
            source = label(self._language, "original_pages", first=pages[0], last=pages[-1])
        sheet = label(self._language, "page_of", page=self._pageNumber, total=total)
        self.saveState()
        self.setFillColor(MUTED)
        self.setFont(self._footer_font, self._footer_size)
        margin = 18 * mm
        if self._language == "ar":
            # Right to left: the source pages start on the right, the sheet number ends on the left.
            if source:
                self.drawRightString(width - margin, 10 * mm, reorder_bidi_line(source, TextDirection.RTL))
            self.drawString(margin, 10 * mm, reorder_bidi_line(sheet, TextDirection.RTL))
        else:
            if source:
                self.drawString(margin, 10 * mm, source)
            self.drawRightString(width - margin, 10 * mm, sheet)
        self.restoreState()


class _Doc(BaseDocTemplate):
    def afterFlowable(self, flowable):
        page = getattr(flowable, "olp_page", None)
        if page:
            self.canv.olp_current = page
            self.canv.olp_sources.add(page)


class PdfExporter(BaseExporter):
    """Renders DocumentIR into a single-column large-print PDF."""

    def export(self, doc: DocumentIR, output_path: Path, options: Optional[ExportOptions] = None) -> Path:
        options = options or ExportOptions()
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        log_safe_info(f"Writing large-print PDF at {options.body_pt}pt on {options.paper_size.value}")

        if options.paper_size == PaperSize.A3:
            page_size, margin = A3, 22 * mm
        else:
            page_size, margin = A4, 18 * mm
        bottom = margin + 8 * mm  # room for the footer
        fonts = output_fonts()
        language = document_language(doc)
        template = _Doc(
            str(output_path), pagesize=page_size, leftMargin=margin, rightMargin=margin,
            topMargin=margin, bottomMargin=bottom,
            title=doc.metadata.title or label(language, "untitled"), author="OpenLargePrint", lang=language,
            displayDocTitle=True,
            subject=f"Large print, {options.body_pt:g} pt. Print at 100% (actual size).",
            creator="OpenLargePrint",
        )
        frame = Frame(margin, bottom, page_size[0] - 2 * margin, page_size[1] - margin - bottom,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="body")
        template.addPageTemplates([PageTemplate(id="page", frames=[frame])])
        self._prepare(options, frame._width, frame._height, pages_by_number(doc), language)

        story: List[object] = []
        if doc.metadata.title:
            story.append(Paragraph(markup(doc.metadata.title, fonts), self._styles["doc_title"]))
        story.append(self._label(label(language, "print_reminder"), "note"))
        story.append(Spacer(1, options.body_pt * 0.4))
        blocks = doc.blocks
        for index, block in enumerate(blocks):
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            flowables = self._block(block, following)
            for item in flowables:
                item.olp_page = block.source_page
            story.extend(flowables)
        if not blocks:
            story.append(self._label(label(language, "no_content"), "body"))

        footer = max(12.0, options.body_pt * 0.6)
        template.build(story, canvasmaker=lambda *a, **k: _NumberedCanvas(
            *a, footer_size=footer, font=fonts.regular, arabic_font=fonts.arabic, language=language, **k))
        return output_path

    def _prepare(self, options: ExportOptions, width: float, height: float,
                 pages: Optional[Dict[int, PageMetadata]] = None, language: str = "en") -> None:
        """Fonts, styles and frame size used while building flowables."""
        self._open_headings: List[int] = []  # heading levels the outline is currently inside
        self._lang = language
        self._fonts = output_fonts()
        self._styles = self._make_styles(options, self._fonts)
        self._options = options
        self._width = width
        self._height = height
        self._pages = pages or {}

    # ------------------------------------------------------------------
    def _make_styles(self, options: ExportOptions, fonts: FontSet) -> Dict[str, ParagraphStyle]:
        b = options.body_pt
        lead = b * options.line_spacing
        small = max(14.0, b * 0.82)
        base = dict(fontName=fonts.regular, textColor=INK, allowWidows=0, allowOrphans=0)

        def style(name, **kw):
            merged = dict(base)
            merged.update(kw)
            return ParagraphStyle(name, **merged)

        styles = {
            "doc_title": style("DocTitle", fontName=fonts.bold, fontSize=b * 1.7, leading=b * 2.05,
                               spaceAfter=b * 0.3),
            "h1": style("H1", fontName=fonts.bold, fontSize=b * 1.55, leading=b * 1.9,
                        spaceBefore=b * 1.0, spaceAfter=b * 0.45, keepWithNext=1),
            "h2": style("H2", fontName=fonts.bold, fontSize=b * 1.3, leading=b * 1.62,
                        spaceBefore=b * 0.9, spaceAfter=b * 0.4, keepWithNext=1),
            "h3": style("H3", fontName=fonts.bold, fontSize=b * 1.1, leading=b * 1.42,
                        spaceBefore=b * 0.75, spaceAfter=b * 0.35, keepWithNext=1),
            "body": style("Body", fontSize=b, leading=lead, spaceAfter=b * 0.6),
            "list": style("List", fontSize=b, leading=lead, spaceAfter=b * 0.35),
            "caption": style("Caption", fontName=fonts.italic, fontSize=max(small, b * 0.9),
                             leading=max(small, b * 0.9) * 1.35, spaceBefore=b * 0.2, spaceAfter=b * 0.7,
                             textColor=MUTED),
            "footnote": style("Footnote", fontSize=small, leading=small * 1.4, spaceAfter=b * 0.35),
            "note": style("Note", fontName=fonts.italic, fontSize=small, leading=small * 1.35,
                          textColor=MUTED, spaceAfter=b * 0.5),
            "aside": style("Aside", fontSize=b, leading=lead),
            "marker": style("Marker", fontName=fonts.bold, fontSize=max(12.0, b * 0.65),
                            leading=max(12.0, b * 0.65) * 1.3, textColor=MUTED, spaceAfter=b * 0.5,
                            keepWithNext=1),
            "cell": style("Cell", fontSize=max(small, b * 0.88), leading=max(small, b * 0.88) * 1.3),
            "cell_head": style("CellHead", fontName=fonts.bold, fontSize=max(small, b * 0.88),
                               leading=max(small, b * 0.88) * 1.3),
        }
        for key in list(styles):
            rtl = ParagraphStyle(f"{styles[key].name}Rtl", parent=styles[key], alignment=TA_RIGHT,
                                 fontName=fonts.arabic)
            styles[f"{key}_rtl"] = rtl
        return styles

    def _text(self, text: str, rtl: bool, block: Optional[Block] = None, offset: int = 0) -> str:
        if rtl:
            # Kept in logical order: RtlParagraph wraps it first and reorders each line.
            return RtlText(text)
        else:
            result = "".join(
                f"{''.join(f'<{t}>' for t in tags)}{markup(segment, self._fonts)}{''.join(f'</{t}>' for t in reversed(tags))}"
                for segment, tags in styled_segments(text, block.styles if block else [], offset))
        return result.replace(BLANK_TOKEN, "<u>" + "&nbsp;" * 12 + "</u>").replace("\n", "<br/>")

    def _render_line(self, visual: str, font: str) -> str:
        # Check glyphs against the paragraph's own (Arabic) font: checking them against
        # the Latin face set Arabic in the wider fallback font, so lines measured in
        # the Arabic font overflowed and their first word wrapped onto a line of its own.
        return markup(visual, self._fonts, base=font).replace(BLANK_TOKEN, "<u>" + "&nbsp;" * 12 + "</u>")

    def _paragraph(self, text: str, style: ParagraphStyle, **kwargs):
        if isinstance(text, RtlText):
            return RtlParagraph(str(text), style, self._render_line)
        return Paragraph(text, style, **kwargs)

    def _style(self, key: str, rtl: bool) -> ParagraphStyle:
        return self._styles[f"{key}_rtl" if rtl else key]

    def _label(self, text: str, key: str):
        """The app's own words (markers, notes), set in the book's direction."""
        rtl = self._lang == "ar"
        return self._paragraph(self._text(text, rtl), self._style(key, rtl))

    def _block(self, block: Block, following: Optional[Block]) -> List[object]:
        options = self._options
        rtl = block.text_direction == TextDirection.RTL
        b = options.body_pt
        out: List[object] = []

        if block.type == BlockType.PAGE_MARKER:
            if not options.include_page_markers or block.page_marker is None:
                return out
            if options.page_break_on_source_page and block.page_marker > 1:
                out.append(PageBreak())
            else:
                out.append(CondPageBreak(b * 6))
            marker_text = page_label(block.page_marker, self._pages.get(block.page_marker), self._lang)
            # Original pages are listed under the heading they fall in.
            out.append(_OutlineEntry(marker_text, len(self._open_headings), closed=False))
            out.append(HRFlowable(width="100%", thickness=0.8, color=RULE, spaceBefore=b * 0.8, spaceAfter=b * 0.25))
            out.append(self._label(marker_text, "marker"))
            return out

        if block.type in (BlockType.TITLE, BlockType.HEADING):
            level = 1 if block.type == BlockType.TITLE else max(1, min(3, block.level or 2))
            style = self._style(f"h{level}", rtl)
            title = " ".join((block.text or "").split())
            entry = None
            if title:
                # A heading closes the open headings of its own level or deeper and
                # nests in the rest, so a skipped level never skips an outline level.
                while self._open_headings and self._open_headings[-1] >= level:
                    self._open_headings.pop()
                entry = _OutlineEntry(title, len(self._open_headings), closed=True)
                self._open_headings.append(level)
            if following is not None and following.type in (BlockType.TABLE, BlockType.IMAGE):
                # Chaining a heading to a whole table or picture can push both to the
                # next sheet and leave a near-empty page; reserve room instead.
                out.append(CondPageBreak(style.leading * 2 + b * 8))
                style = ParagraphStyle(f"{style.name}Free", parent=style, keepWithNext=0)
            if entry:
                out.append(entry)
            out.append(self._paragraph(self._text(block.text or "", rtl), style))
            return out

        if block.type == BlockType.LIST:
            marker, rest = split_marker(block)
            style = self._style("list", rtl)
            indent = block.indent_level * b * 1.7
            if marker:
                marker_font = self._fonts.bold if block.role == "dialogue" else self._fonts.regular
                hang = max(b * 1.7, stringWidth(marker, marker_font, b) + b * 0.6)
                style = ParagraphStyle(f"List{block.id}", parent=style, leftIndent=indent + hang,
                                       bulletIndent=indent, bulletFontName=marker_font, bulletFontSize=b)
                if rtl:
                    para = self._paragraph(self._text(block.text or "", rtl, block), style)
                else:
                    para = self._paragraph(self._text(rest, rtl, block, len(block.text or "") - len(rest)), style,
                                           bulletText=marker)
            else:
                para = self._paragraph(self._text(block.text or "", rtl, block), style)
            out.append(para)
            self._note(block, out)
            return out

        if block.type == BlockType.CAPTION:
            lead = caption_label(block, self._lang)
            text = self._text(block.text or "", rtl, block)
            if lead and (rtl or self._lang == "ar"):
                lead_rtl = self._lang == "ar"
                lead_style = ParagraphStyle("CaptionLabel", parent=self._style("caption", lead_rtl), keepWithNext=1,
                                            spaceAfter=0)
                if not lead_rtl:
                    lead_style.fontName = self._fonts.bold_italic
                out.append(self._paragraph(self._text(lead.strip(), lead_rtl), lead_style))
                out.append(self._paragraph(text, self._style("caption", rtl)))
            elif lead:
                lead_markup = f'<font name="{self._fonts.bold_italic}">{markup(lead, self._fonts)}</font>'
                out.append(Paragraph(lead_markup + text, self._style("caption", rtl)))
            else:
                out.append(self._paragraph(text, self._style("caption", rtl)))
            return out

        if block.type == BlockType.FOOTNOTE:
            out.append(HRFlowable(width="30%", thickness=0.6, color=RULE, hAlign="RIGHT" if rtl else "LEFT",
                                  spaceBefore=b * 0.4, spaceAfter=b * 0.2))
            out.append(self._paragraph(self._text(block.text or "", rtl, block), self._style("footnote", rtl)))
            return out

        if block.type == BlockType.ASIDE:
            if block.role == "page_note":
                out.append(self._paragraph(self._text(block.text or "", rtl), self._style("note", rtl)))
                return out
            box = PlatypusTable([[self._paragraph(self._text(block.text or "", rtl, block), self._style("aside", rtl))]],
                                colWidths=[self._width])
            box.setStyle(TableStyle([
                ("BOX", (0, 0), (-1, -1), 1.0, RULE),
                ("LEFTPADDING", (0, 0), (-1, -1), b * 0.6), ("RIGHTPADDING", (0, 0), (-1, -1), b * 0.6),
                ("TOPPADDING", (0, 0), (-1, -1), b * 0.4), ("BOTTOMPADDING", (0, 0), (-1, -1), b * 0.5),
            ]))
            out.extend([box, Spacer(1, b * 0.6)])
            return out

        if block.type == BlockType.TABLE and block.table_structure:
            return self._table(block, rtl)

        if block.type == BlockType.IMAGE and block.image_asset:
            asset = block.image_asset
            if not asset.file_path or not Path(asset.file_path).exists():
                return out
            retained = is_retained_page(block)
            if retained:
                self._note(block, out)
            width, height = picture_size(block, self._width, self._height, b, retained=retained)
            image = PlatypusImage(self._picture_path(asset.file_path), width=width, height=height)
            image.hAlign = "CENTER"
            if following is not None and following.type == BlockType.CAPTION:
                image.keepWithNext = 1
            out.extend([Spacer(1, b * 0.3), image, Spacer(1, b * 0.4)])
            return out

        out.append(self._paragraph(self._text(block.text or "", rtl, block), self._style("body", rtl)))
        self._note(block, out)
        return out

    def _note(self, block: Block, out: List[object]) -> None:
        note = reader_note(block, self._lang)
        if note:
            out.append(self._label(note, "note"))
        asset = block.image_asset
        if has_original_crop(block) and asset.file_path and Path(asset.file_path).exists():
            width, height = picture_size(block, self._width, self._height, self._options.body_pt)
            image = PlatypusImage(self._picture_path(asset.file_path), width=width, height=height)
            image.hAlign = "RIGHT" if self._lang == "ar" else "LEFT"
            out.extend([image, Spacer(1, self._options.body_pt * 0.5)])

    def _picture_path(self, path: str) -> str:
        if not self._options.monochrome:
            return path
        try:
            from PIL import Image, ImageOps
            source = Path(path)
            target = source.with_name(f"{source.stem}_mono.png")
            if not target.exists():
                with Image.open(source) as image:
                    ImageOps.autocontrast(image.convert("L"), cutoff=1).save(target)
            return str(target)
        except Exception:
            return path

    # ------------------------------------------------------------------
    def _table(self, block: Block, rtl: bool) -> List[object]:
        table = block.table_structure
        options = self._options
        b = options.body_pt
        out: List[object] = []
        if not table or not table.rows:
            return out
        cell_pt = max(14.0, b * 0.88)
        fit = evaluate_table_fit(table, available_width=self._width, font_pt=cell_pt, min_readable_pt=14.0)
        notes = [w for w in [reader_note(block, self._lang), table_note(fit, self._lang)] if w]
        for note in dict.fromkeys(notes):
            out.append(self._label(note, "note"))
        if block.image_asset and block.image_asset.file_path and Path(block.image_asset.file_path).exists():
            width, height = picture_size(block, self._width, self._height, b)
            out.append(PlatypusImage(self._picture_path(block.image_asset.file_path), width=width, height=height))
            out.append(Spacer(1, b * 0.4))
        caption_style = ParagraphStyle("TableCaption", parent=self._style("caption", rtl), keepWithNext=1)
        if fit.tier == TableTier.LINEARIZE:
            if table.caption:
                out.append(self._paragraph(self._text(table.caption, rtl), caption_style))
            lead_style = ParagraphStyle("TableLead", parent=self._style("body", rtl), fontName=self._fonts.bold,
                                        spaceAfter=b * 0.15, keepWithNext=1)
            detail_style = ParagraphStyle("TableDetail", parent=self._style("list", rtl), leftIndent=b * 1.4)
            for lead, details in table_as_entries(table):
                if lead:
                    out.append(self._paragraph(self._text(lead, rtl), lead_style))
                for label, value in details:
                    if rtl:
                        out.append(self._paragraph(self._text(f"{label}: {value}" if label else value, rtl),
                                                   detail_style))
                        continue
                    text = self._text(value, rtl)
                    if label:
                        text = f"<b>{markup(label, self._fonts)}:</b> {text}"
                    out.append(Paragraph(text, detail_style))
                out.append(Spacer(1, b * 0.4))
            return out
        parts = fit.split_tables if fit.tier == TableTier.SPLIT and fit.split_tables else [table]
        for part in parts:
            widths = fit.column_widths if part is table and fit.column_widths and len(fit.column_widths) == part.column_count else None
            flow = self._grid(part, rtl, widths)
            if part.caption:
                out.append(self._paragraph(self._text(part.caption, rtl), caption_style))
            if flow is not None:
                out.extend([flow, Spacer(1, b * 0.7)])
        return out

    def _grid(self, table: TableStructure, rtl: bool, widths: Optional[List[float]]) -> Optional[PlatypusTable]:
        columns = table.column_count
        if not columns:
            return None
        data: List[List[object]] = []
        for r, row in enumerate(table.rows):
            header = r == 0 and table.has_header
            cells = [self._paragraph(self._text(row[c].text if c < len(row) else "", rtl),
                               self._style("cell_head" if header else "cell", rtl)) for c in range(columns)]
            if rtl:
                cells.reverse()
            data.append(cells)
        if rtl:
            # Reversing a row moves a merged cell's text to the far end of its span;
            # ReportLab draws the span's first cell, so move the text back there.
            for r, c, _cell, _rs, cs in iter_visible_cells(table):
                if cs > 1:
                    anchor, start = columns - c - 1, columns - c - cs
                    data[r][start], data[r][anchor] = data[r][anchor], data[r][start]
        if widths:
            scale = self._width / max(1.0, sum(widths))
            col_widths = [w * min(1.0, scale) for w in widths]
            if sum(col_widths) < self._width * 0.98:
                extra = (self._width - sum(col_widths)) / columns
                col_widths = [w + extra for w in col_widths]
        else:
            col_widths = [self._width / columns] * columns
        if rtl:
            col_widths.reverse()
        grid = PlatypusTable(data, colWidths=col_widths, repeatRows=1 if table.has_header else 0, splitInRow=1)
        pad = self._options.body_pt * 0.35
        style = [
            ("GRID", (0, 0), (-1, -1), 0.75, RULE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), pad), ("RIGHTPADDING", (0, 0), (-1, -1), pad),
            ("TOPPADDING", (0, 0), (-1, -1), pad * 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
        ]
        if table.has_header:
            style.append(("BACKGROUND", (0, 0), (-1, 0), SHADE))
        for r, c, _cell, rs, cs in iter_visible_cells(table):
            if rs > 1 or cs > 1:
                start = columns - c - cs if rtl else c
                end = columns - c - 1 if rtl else c + cs - 1
                style.append(("SPAN", (start, r), (end, r + rs - 1)))
        grid.setStyle(TableStyle(style))
        return grid
