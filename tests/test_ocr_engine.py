"""OCR engine abstraction and the bundled PP-OCR adapter (OCR-001, OCR-002, OCR-004, OCR-006)."""

import pytest
from PIL import Image, ImageDraw, ImageFont

from openlargeprint.ocr import (
    CancellationToken,
    DocumentOcrEngine,
    EngineCapabilities,
    OcrRouter,
    PaddleRapidOcrEngine,
    RoutingMode,
)


def _text_image(text: str, size=(900, 120)) -> Image.Image:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 36)
    except OSError:
        from openlargeprint.exporters.fonts import bundled_font_dir
        font = ImageFont.truetype(str(bundled_font_dir() / "DejaVuSans.ttf"), 36)
    draw.text((20, 35), text, fill="black", font=font)
    return image


def test_paddle_engine_conforms_to_protocol():
    engine = PaddleRapidOcrEngine()
    try:
        assert isinstance(engine, DocumentOcrEngine)
        caps = engine.capabilities()
        assert isinstance(caps, EngineCapabilities)
        assert caps.supports_confidence is True
        assert "en" in caps.supported_languages
        assert caps.is_gpu_accelerated is False
    finally:
        engine.close()


def test_recognition_keeps_word_spacing_and_word_boxes():
    engine = PaddleRapidOcrEngine()
    try:
        result = engine.analyze_page(_text_image("Judicial review of public bodies"), page_num=1)
    finally:
        engine.close()
    text = " ".join(line.text for line in result.lines)
    assert "Judicial review" in text and "public bodies" in text
    assert all(line.confidence > 0.8 for line in result.lines)
    words = [word for line in result.lines for word in line.words]
    assert len(words) >= 5
    assert all(word.polygon for word in words)


def test_router_returns_one_cpu_engine_per_script():
    router = OcrRouter()
    try:
        english = router.get_engine(RoutingMode.AUTOMATIC)
        assert router.get_engine(RoutingMode.FAST) is english
        assert router.get_engine(RoutingMode.MAXIMUM_ACCURACY) is english
        arabic = router.get_engine(RoutingMode.AUTOMATIC, language="ar")
        assert arabic is not english
        assert arabic.language == "ar"
        assert english.use_gpu is False and arabic.use_gpu is False
    finally:
        router.close()


def test_router_closes_each_recognizer_once():
    closed = []

    class Engine:
        def close(self):
            closed.append(self)

    router = OcrRouter()
    router._engines = {"en": Engine(), "ar": Engine()}
    engines = list(router._engines.values())
    router.close()
    assert closed == engines
    router.close()
    assert closed == engines


def test_cancelled_token_skips_recognition():
    token = CancellationToken()
    token.cancel()
    engine = PaddleRapidOcrEngine()
    try:
        result = engine.analyze_page(Image.new("RGB", (500, 120), "white"), page_num=1, cancellation=token)
    finally:
        engine.close()
    assert result.cancelled is True
    assert result.lines == []


def test_arabic_recognition_has_its_reading_order_dependency():
    # RapidOCR reorders every Arabic line with python-bidi and raises without it,
    # which used to leave Arabic scans empty.
    from rapidocr.utils.utils import reorder_bidi_for_display

    assert reorder_bidi_for_display(("مالس", "2024 ماع")) == ("سلام", "عام 2024")


def test_arabic_lines_are_not_reversed_twice(monkeypatch):
    class Result:
        boxes = (((10, 10), (200, 10), (200, 40), (10, 40)),)
        txts = ("عقد بيع ابتدائي",)  # RapidOCR returns Arabic in reading order
        scores = (0.97,)
        word_results = ((("يئادتبا", 0.9, [[10, 10], [80, 10], [80, 40], [10, 40]]),),)

    engine = PaddleRapidOcrEngine(language="ar")
    monkeypatch.setattr(engine, "_get_engine", lambda: lambda *a, **k: Result())
    try:
        result = engine._analyze_page(Image.new("RGB", (220, 60), "white"), page_num=1)
    finally:
        engine.close()
    assert [line.text for line in result.lines] == ["عقد بيع ابتدائي"]
    assert result.lines[0].words == []


def test_arabic_line_words_start_at_the_right_edge():
    from openlargeprint.importers.pdf.scanned import ocr_words
    from openlargeprint.ocr.base import EnginePageResult, OcrDetectedLine

    line = OcrDetectedLine(text="عقد بيع ابتدائي", polygon=[(0, 0), (300, 0), (300, 30), (0, 30)],
                           confidence=0.95, words=[])
    words = ocr_words(EnginePageResult(lines=[line]), scale=1.0)
    assert [w.text for w in sorted(words, key=lambda w: -w.x0)] == ["عقد", "بيع", "ابتدائي"]


def test_sideways_scans_are_turned_upright():
    from openlargeprint.importers.pdf.scanned import recognised_quarter
    from openlargeprint.ocr.base import EnginePageResult, OcrDetectedLine, OcrWord

    def line(step_x, step_y):
        words = [OcrWord(text=f"w{i}", confidence=0.9,
                         polygon=[(i * step_x, i * step_y), (i * step_x + 20, i * step_y),
                                  (i * step_x + 20, i * step_y + 20), (i * step_x, i * step_y + 20)])
                 for i in range(4)]
        return EnginePageResult(lines=[OcrDetectedLine(text="w0 w1 w2 w3", polygon=words[0].polygon,
                                                       confidence=0.9, words=words)])

    assert recognised_quarter(line(40, 0)) == 0   # upright
    assert recognised_quarter(line(0, 40)) == 3   # text runs down the page
    assert recognised_quarter(line(0, -40)) == 1  # text runs up the page
    assert recognised_quarter(line(-40, 0)) == 2  # upside down
    assert recognised_quarter(EnginePageResult(lines=[])) == 0


def test_lines_are_read_from_the_full_resolution_page():
    # A 300 dpi A4 page is 2481 x 3508 px; it must not be shrunk before lines
    # are cut out, while detection keeps working on a smaller copy.
    engine = PaddleRapidOcrEngine(language="en")
    try:
        rapid = engine._get_engine()
        assert rapid.max_side_len >= 3508
        assert rapid.text_det.get_preprocess(3508).limit_side_len <= 2000
    finally:
        engine.close()


def _line_image(height: int, top: int, bottom: int, *, dark_on_light: bool = True):
    import numpy as np

    paper, ink = (250, 30) if dark_on_light else (20, 235)
    crop = np.full((height, 400, 3), paper, dtype=np.uint8)
    crop[top:bottom, 20:380] = ink
    return crop


@pytest.mark.parametrize("dark_on_light", [True, False])
def test_line_crop_is_trimmed_to_its_letters(dark_on_light):
    from openlargeprint.ocr.paddle_engine import trim_to_ink

    crop = _line_image(122, 30, 90, dark_on_light=dark_on_light)
    trimmed = trim_to_ink(crop)
    margin = round(0.06 * 60)
    assert trimmed.shape == (60 + 2 * margin, 400, 3)  # width kept, so word positions stay right


def test_blank_or_flat_crop_is_left_alone():
    import numpy as np
    from openlargeprint.ocr.paddle_engine import trim_to_ink

    blank = np.full((60, 300, 3), 240, dtype=np.uint8)
    assert trim_to_ink(blank) is blank
    faint = blank.copy()
    faint[20:40, 10:290] = 225  # too little contrast to tell letters from paper
    assert trim_to_ink(faint) is faint


def test_tight_crop_is_not_grown():
    from openlargeprint.ocr.paddle_engine import trim_to_ink

    crop = _line_image(40, 0, 40)
    assert trim_to_ink(crop) is crop


def test_latin_reader_counts_the_arabic_line_it_cannot_read(tmp_path):
    from openlargeprint.qa.corpus_builder import BenchmarkCorpusBuilder

    builder = BenchmarkCorpusBuilder(tmp_path)
    page = Image.new("RGB", (1100, 400), color=(252, 250, 246))
    draw = ImageDraw.Draw(page)
    draw.text((70, 80), "Bilingual Agreement", font=ImageFont.load_default(size=34), fill=(20, 20, 20))
    draw.text((70, 220), builder._arabic_display("تم الاتفاق بين الطرفين على شروط العقد"),
              font=builder.arabic_font(34), fill=(20, 20, 20))
    engine = PaddleRapidOcrEngine(language="en")
    try:
        result = engine._analyze_page(page, page_num=1)
    finally:
        engine.close()
    assert [line.text for line in result.lines] == ["Bilingual Agreement"]
    assert result.unread_lines == 1
