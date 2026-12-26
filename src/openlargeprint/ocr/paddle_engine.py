"""PaddleOCR recognition on the CPU through RapidOCR 3 (OCR-001, OCR-002, OCR-006).

Latin-script text uses PP-OCRv6 small detection and recognition, which ship
inside the RapidOCR wheel. Arabic uses the PP-OCRv5 Arabic recognizer with the
same detector. Every model file is checked against the pinned manifest before
it is loaded (SEC-006), and recognition runs in an isolated worker process that
cannot open network connections (SEC-008, SEC-009).
"""

from __future__ import annotations

import math
import os
import time
import unicodedata
from typing import List, Optional, Tuple

from PIL import Image

from openlargeprint.security.isolation import log_safe_info
from openlargeprint.security.validator import MAX_IMAGE_DIMENSION
from .base import CancellationToken, EngineCapabilities, EnginePageResult, OcrDetectedLine, OcrWord
from .worker import OcrWorker

MAX_CPU_THREADS = 8
LOW_CONFIDENCE = 0.60


#: Blank space kept above and below the letters, as a share of their height.
INK_MARGIN = 0.06


def trim_to_ink(crop):
    """Cut a line crop down to its letters, plus a small margin.

    The line detector grows each box by about half a line height, and the
    recogniser scales every crop to 48 px tall. On a long line the extra white
    space leaves the letters a few pixels high, and the Arabic model then drops
    whole letters (CI: "الطرفين" read as "اين"). Trimming only top and bottom
    keeps the width, so word positions measured along the line stay right.
    """
    import numpy as np

    if crop is None or crop.ndim < 2 or crop.shape[0] < 8 or crop.shape[1] < 8:
        return crop
    gray = crop.mean(axis=2) if crop.ndim == 3 else crop.astype(float)
    low, high = float(gray.min()), float(gray.max())
    if high - low < 40:  # no clear letters to measure against
        return crop
    middle = (low + high) / 2
    ink = gray < middle if float(np.median(gray)) >= middle else gray > middle  # light text on dark too
    rows = np.flatnonzero(ink.sum(axis=1) >= max(1, crop.shape[1] // 500))
    if rows.size == 0:
        return crop
    margin = max(2, round(INK_MARGIN * (rows[-1] - rows[0] + 1)))
    top, bottom = max(0, rows[0] - margin), min(crop.shape[0], rows[-1] + margin + 1)
    if bottom - top < 8 or bottom - top >= crop.shape[0]:
        return crop
    return crop[top:bottom]


class PaddleRapidOcrEngine:
    """CPU recogniser adapter; the heavy work happens in the isolated worker."""

    def __init__(self, use_gpu: bool = False, language: str = "en",
                 rec_model_path: Optional[str] = None, rec_keys_path: Optional[str] = None):
        if language not in ("en", "ar"):
            raise ValueError("Unsupported recognition language.")
        self.use_gpu = False  # CPU only: the default path never depends on a GPU (PERF-001)
        self.language = language
        self.rec_model_path = rec_model_path
        self.rec_keys_path = rec_keys_path
        self._engine = None
        self._worker = OcrWorker(use_gpu=False, language=language)

    def close(self) -> None:
        self._worker.close()

    def capabilities(self) -> EngineCapabilities:
        return EngineCapabilities(
            engine_name="PP-OCRv5 Arabic" if self.language == "ar" else "PP-OCRv6",
            supports_layout=False,
            supports_confidence=True,
            supported_languages=["ar"] if self.language == "ar" else ["en", "fr", "de", "es", "it", "pt", "zh"],
            is_gpu_accelerated=False,
        )

    # -- worker side -----------------------------------------------------
    def _get_engine(self):
        if self._engine is not None:
            return self._engine
        from openlargeprint.models import model_manager
        from rapidocr import LangCls, LangRec, ModelType, OCRVersion, RapidOCR

        det = model_manager.get_model_path("PP-OCRv6_det_small", verify=True)
        cls = model_manager.get_model_path("ch_ppocr_mobile_v2.0_cls", verify=True)
        threads = min(MAX_CPU_THREADS, max(1, (os.cpu_count() or 4) - 1))
        params = {
            "Global.log_level": "error",
            "Global.use_cls": True,
            # Detection finds lines on a copy at most 2000 px long ("max" mode);
            # the lines are then cut from the page as rendered. RapidOCR's
            # default shrinks the whole page to 2000 px first, which reads a
            # 300 dpi A4 scan at about 170 dpi and loses Arabic dots.
            "Global.max_side_len": MAX_IMAGE_DIMENSION,
            "Det.limit_type": "max",
            "Det.model_path": str(det),
            "Det.ocr_version": OCRVersion.PPOCRV6, "Det.model_type": ModelType.SMALL,
            "Cls.model_path": str(cls),
            "Cls.ocr_version": OCRVersion.PPOCRV4, "Cls.model_type": ModelType.MOBILE,
            "Cls.lang_type": LangCls.CH,
            "EngineConfig.onnxruntime.intra_op_num_threads": threads,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        }
        if self.language == "ar":
            rec = model_manager.get_model_path("arabic_PP-OCRv5_rec_mobile", verify=True)
            params.update({"Rec.model_path": str(rec), "Rec.ocr_version": OCRVersion.PPOCRV5,
                           "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.ARABIC})
        else:
            rec = model_manager.get_model_path("PP-OCRv6_rec_small", verify=True)
            params.update({"Rec.model_path": str(rec), "Rec.ocr_version": OCRVersion.PPOCRV6,
                           "Rec.model_type": ModelType.SMALL})
        log_safe_info(f"Initializing CPU recognizer ({threads} threads)")

        class InkTrimmedOCR(RapidOCR):
            detected = 0

            def crop_text_regions(self, img, det_boxes):
                self.detected = len(det_boxes)
                return [trim_to_ink(crop) for crop in super().crop_text_regions(img, det_boxes)]

        self._engine = InkTrimmedOCR(params=params)
        return self._engine

    def analyze_page(self, image: Image.Image, *, page_num: int,
                     language_hints: Tuple[str, ...] = ("en",),
                     cancellation: Optional[CancellationToken] = None) -> EnginePageResult:
        return self._worker.analyze_page(image, page_num=page_num,
                                         language_hints=language_hints, cancellation=cancellation)

    def _analyze_page(self, image: Image.Image, *, page_num: int,
                      language_hints: Tuple[str, ...] = ("en",),
                      cancellation: Optional[CancellationToken] = None) -> EnginePageResult:
        if cancellation is not None and cancellation.is_cancelled():
            return EnginePageResult(lines=[], cancelled=True)
        import numpy as np

        engine = self._get_engine()
        start = time.perf_counter()
        engine.detected = 0
        result = engine(np.asarray(image.convert("RGB")), return_word_box=True)
        boxes, texts, scores = result.boxes, result.txts, result.scores
        if boxes is None or texts is None or scores is None:
            return EnginePageResult(lines=[], elapse_seconds=time.perf_counter() - start,
                                    unread_lines=engine.detected)
        if not len(boxes) == len(texts) == len(scores):
            raise RuntimeError(f"Recognition returned incomplete results on page {page_num}.")
        word_results = list(result.word_results or ())
        lines: List[OcrDetectedLine] = []
        warnings: List[str] = []
        for index, (box, text, score) in enumerate(zip(boxes, texts, scores)):
            polygon = [(float(p[0]), float(p[1])) for p in box]
            confidence = float(score)
            if len(polygon) != 4 or not all(math.isfinite(v) for p in polygon for v in p):
                continue
            clean = unicodedata.normalize("NFC", str(text)).strip()
            if not clean:
                continue
            words: List[OcrWord] = []
            # RapidOCR puts Arabic lines into reading order (python-bidi) but leaves
            # their word boxes in image order, so Arabic lines are split by width later.
            if self.language != "ar" and index < len(word_results):
                for item in word_results[index] or ():
                    try:
                        word_text, word_score, word_box = item
                        words.append(OcrWord(text=str(word_text),
                                             polygon=[(float(p[0]), float(p[1])) for p in word_box],
                                             confidence=float(word_score)))
                    except (TypeError, ValueError):
                        continue
            lines.append(OcrDetectedLine(text=clean, polygon=polygon,
                                         confidence=max(0.0, min(1.0, confidence)), words=words))
            if confidence < LOW_CONFIDENCE:
                warnings.append(f"Low confidence recognition on page {page_num}")
        return EnginePageResult(lines=lines, warnings=warnings,
                                elapse_seconds=time.perf_counter() - start,
                                unread_lines=max(0, engine.detected - len(lines)))
