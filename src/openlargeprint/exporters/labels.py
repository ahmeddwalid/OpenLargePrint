"""Words the outputs add around the book's own text, in the book's language (LANG-001).

Page markers, notes, picture descriptions and the Reader page's own controls
follow the language most of the book is written in, so an Arabic book is not
interrupted by English labels.
"""

from __future__ import annotations

from collections import Counter

from openlargeprint.ir.models import BlockType, DocumentIR

_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "original_page": "Original page {page}",
        "original_page_printed": "Original page {page} (printed {printed})",
        "original_pages": "Original pages {first}–{last}",
        "page_of": "Page {page} of {total}",
        "page_word": "Page",
        "of_word": "of",
        "print_reminder": "To keep the text this size, print at 100% (actual size), not “fit to page”.",
        "hard_to_read_lines": "Some words were hard to read, so the original lines are shown below.",
        "hard_to_read_check": "Check against original page {page}: some words were hard to read.",
        "in_picture": "In the picture: ",
        "formula": "Formula: ",
        "original_lines_alt": "The original lines from page {page}",
        "picture_alt": "Picture from page {page}",
        "table_alt": "Original table from page {page}",
        "no_content": "This document has no readable content.",
        "table_split": "This table is shown in parts so it stays large enough to read.",
        "table_rows": "This table is too wide for the page at this text size, so each row is listed on its own.",
        "untitled": "Large print",
        "blank": "blank",
        "reader_settings": "Reading settings",
        "text_size": "Text size",
        "size": "Size",
        "smaller": "Smaller text",
        "larger": "Larger text",
        "line_spacing": "Line spacing",
        "spacing": "Spacing",
        "colours": "Colours",
        "light": "Light",
        "sepia": "Sepia",
        "dark": "Dark",
        "line_length": "Line length",
        "width": "Width",
        "narrow": "Narrow",
        "medium": "Medium",
        "wide": "Wide",
        "print": "Print",
    },
    "ar": {
        "original_page": "الصفحة الأصلية {page}",
        "original_page_printed": "الصفحة الأصلية {page} (رقمها المطبوع {printed})",
        "original_pages": "الصفحات الأصلية {first}–{last}",
        "page_of": "صفحة {page} من {total}",
        "page_word": "صفحة",
        "of_word": "من",
        "print_reminder": "ليبقى النص بهذا الحجم، اطبع بنسبة 100% (الحجم الفعلي) وليس «ملاءمة للصفحة».",
        "hard_to_read_lines": "بعض الكلمات صعبة القراءة، لذلك تظهر الأسطر الأصلية أدناه.",
        "hard_to_read_check": "قارن بالصفحة الأصلية {page}: بعض الكلمات صعبة القراءة.",
        "in_picture": "في الصورة: ",
        "formula": "معادلة: ",
        "original_lines_alt": "الأسطر الأصلية من الصفحة {page}",
        "picture_alt": "صورة من الصفحة {page}",
        "table_alt": "الجدول الأصلي من الصفحة {page}",
        "no_content": "لا يحتوي هذا المستند على نص مقروء.",
        "table_split": "يظهر هذا الجدول على أجزاء ليبقى كبيرًا بما يكفي للقراءة.",
        "table_rows": "هذا الجدول أعرض من الصفحة بهذا الحجم، لذلك يظهر كل صف وحده.",
        "untitled": "طباعة بخط كبير",
        "blank": "فراغ",
        "reader_settings": "إعدادات القراءة",
        "text_size": "حجم النص",
        "size": "الحجم",
        "smaller": "تصغير النص",
        "larger": "تكبير النص",
        "line_spacing": "تباعد الأسطر",
        "spacing": "التباعد",
        "colours": "الألوان",
        "light": "فاتح",
        "sepia": "ورق دافئ",
        "dark": "داكن",
        "line_length": "طول السطر",
        "width": "العرض",
        "narrow": "ضيق",
        "medium": "متوسط",
        "wide": "عريض",
        "print": "طباعة",
    },
}


def document_language(doc: DocumentIR) -> str:
    """The language most of the book's text is in, if the outputs have labels for it."""
    weight: Counter[str] = Counter()
    for block in doc.blocks:
        if block.text and block.type != BlockType.PAGE_MARKER:
            weight[block.language or "en"] += len(block.text)
    language = weight.most_common(1)[0][0] if weight else "en"
    return language if language in _LABELS else "en"


def label(language: str, key: str, **values: object) -> str:
    return _LABELS.get(language, _LABELS["en"])[key].format(**values)
