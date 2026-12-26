"""Words the outputs add follow the book's language (LANG-001, OUT-005, OUT-009)."""

from __future__ import annotations

from pathlib import Path

import docx
import pikepdf
import pypdfium2 as pdfium

from openlargeprint.exporters import DocxExporter, ExportOptions, PdfExporter, ReaderExporter
from openlargeprint.exporters.labels import document_language
from openlargeprint.ir.models import (
    Block,
    BlockType,
    DocumentIR,
    DocumentMetadata,
    PageClassification,
    PageMetadata,
    TextDirection,
)

ARABIC = "يخضع هذا العقد لأحكام القانون المدني المصري، ولا يجوز تعديله إلا باتفاق الطرفين."


def _book(language: str, text: str, direction: TextDirection) -> DocumentIR:
    return DocumentIR(
        metadata=DocumentMetadata(title="book", page_count=1),
        pages=[PageMetadata(page_number=1, width=595, height=842, classification=PageClassification.NATIVE,
                            details={"printed_page": "39"})],
        blocks=[
            Block(id="p1_marker", type=BlockType.PAGE_MARKER, source_page=1, page_marker=1),
            Block(id="b1", type=BlockType.PARAGRAPH, source_page=1, text=text, language=language,
                  text_direction=direction),
            Block(id="b2", type=BlockType.CAPTION, source_page=1, text="ISO 27001", role="figure_text",
                  language="en"),
        ],
    )


def test_document_language_is_the_language_of_most_of_the_text():
    assert document_language(_book("ar", ARABIC, TextDirection.RTL)) == "ar"
    assert document_language(_book("en", "Consideration must move from the promisee.", TextDirection.LTR)) == "en"
    assert document_language(_book("fr", "Le contrat est la loi des parties.", TextDirection.LTR)) == "en"


def test_arabic_book_gets_arabic_labels_in_every_output(tmp_path: Path):
    book = _book("ar", ARABIC, TextDirection.RTL)

    html = ReaderExporter().render(book, ExportOptions())
    assert '<html lang="ar" dir="rtl"' in html
    assert "الصفحة الأصلية 1 (رقمها المطبوع 39)" in html
    assert "في الصورة" in html
    assert "Original page" not in html and "In the picture" not in html
    assert 'aria-label="حجم النص"' in html

    DocxExporter().export(book, tmp_path / "book.docx", ExportOptions())
    word = docx.Document(str(tmp_path / "book.docx"))
    marker = next(p for p in word.paragraphs if "الصفحة الأصلية" in p.text)
    assert marker._p.pPr.find(docx.oxml.ns.qn("w:bidi")) is not None
    assert not any("Original page" in p.text for p in word.paragraphs)
    footer = word.sections[0].footer.paragraphs[0].text
    assert "صفحة" in footer and "Page" not in footer

    PdfExporter().export(book, tmp_path / "book.pdf", ExportOptions())
    pdf = pdfium.PdfDocument(tmp_path / "book.pdf")
    text = pdf[0].get_textpage().get_text_range()
    assert "Original page" not in text and "Page 1 of 1" not in text
    with pikepdf.open(tmp_path / "book.pdf") as raw:
        assert str(raw.Root.Lang) == "ar"


def test_english_book_keeps_english_labels(tmp_path: Path):
    book = _book("en", "Consideration must move from the promisee.", TextDirection.LTR)
    html = ReaderExporter().render(book, ExportOptions())
    assert '<html lang="en" data-theme' in html
    assert "Original page 1 (printed 39)" in html
    PdfExporter().export(book, tmp_path / "book.pdf", ExportOptions())
    text = pdfium.PdfDocument(tmp_path / "book.pdf")[0].get_textpage().get_text_range()
    assert "Original page 1" in text and "Page 1 of 1" in text
