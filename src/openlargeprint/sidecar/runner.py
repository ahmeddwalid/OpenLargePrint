"""Sidecar runner processing JSON-Lines IPC commands with progress and checkpointing (DESIGN.md §9, UI-002..005)."""

from __future__ import annotations

import gc
import json
import sys
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, TextIO

from openlargeprint.exporters import (
    DocxExporter,
    ExportOptions,
    PaperSize,
    PdfExporter,
    PresetName,
    ReaderExporter,
    SearchablePdfExporter,
)
from openlargeprint.ir.models import BlockType, DocumentIR
from openlargeprint.ocr.router import RoutingMode
from openlargeprint.pipeline import PipelineOrchestrator
from openlargeprint.pipeline.orchestrator import parse_page_range
from openlargeprint.security import JobAssetStore, detect_file_type, log_safe_info
from openlargeprint.security.isolation import atomic_output
from openlargeprint.sidecar.progress import JobProgress
from openlargeprint.version import __version__ as ENGINE_VERSION
from openlargeprint.sidecar.protocol import (
    CancelledEvent,
    CheckpointEvent,
    CommandType,
    ErrorEvent,
    FlaggedPageReview,
    HealthCheckEvent,
    InspectResultEvent,
    ReviewDataEvent,
    SuccessEvent,
)


class SidecarRunner:
    """Manages the lifecycle of the desktop sidecar engine over JSON-Lines IPC."""

    def __init__(
        self,
        in_stream: Optional[TextIO] = None,
        out_stream: Optional[TextIO] = None,
    ):
        # Configure unbuffered line output for sub-10ms IPC progress delivery (UI-002)
        if hasattr(sys.stdout, "reconfigure"):
            try:
                sys.stdout.reconfigure(line_buffering=True)
            except Exception:
                pass

        self.in_stream = in_stream or sys.stdin
        self._health_ready: bool | None = None
        self._health_lock = threading.Lock()
        self.out_stream = out_stream or sys.stdout
        self._cancel_flags: Dict[str, bool] = {}
        self._review_stores: Dict[str, List[FlaggedPageReview]] = {}
        self._job_inputs: Dict[str, str] = {}
        # Last built DocumentIR per job, so re-exports never re-extract or re-OCR (OUT-002).
        self._ir_stores: Dict[str, DocumentIR] = {}
        # Jobs whose books are still held, oldest first (see _hold_job).
        self._held_jobs: List[str] = []
        self._orchestrator = PipelineOrchestrator()
        self._output_lock = threading.Lock()

    def emit_event(self, event) -> None:
        """Write single JSON-Lines event to output stream and flush immediately."""
        raw_json = event.model_dump_json()
        with self._output_lock:
            self.out_stream.write(raw_json + "\n")
            self.out_stream.flush()

    def run_loop(self) -> None:
        """Continuous event loop reading JSON-Lines until EOF."""
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = None
            for line in self.in_stream:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    data = json.loads(line_str)
                except ValueError:
                    self.execute_command_str(line_str)
                    continue
                if isinstance(data, dict) and data.get("command") in ("cancel", "health"):
                    self.execute_command_str(line_str)
                elif pending is not None and not pending.done():
                    self.emit_event(ErrorEvent(message="A document is already being processed. Cancel it or wait for it to finish.", code="BUSY"))
                else:
                    pending = worker.submit(self.execute_command_str, line_str)
            if pending is not None:
                pending.result()

    def execute_command_str(self, json_line: str) -> None:
        """Parse and execute a single JSON-Lines command."""
        try:
            cmd_data = json.loads(json_line)
        except Exception:
            self.emit_event(
                ErrorEvent(
                    message="Invalid JSON command received by sidecar engine.",
                    code="INVALID_JSON",
                )
            )
            return

        if not isinstance(cmd_data, dict):
            self.emit_event(ErrorEvent(message="The command must be a JSON object.", code="INVALID_COMMAND"))
            return
        command_name = cmd_data.get("command")
        cmd_id = cmd_data.get("id", str(uuid.uuid4())[:8])

        try:
            if command_name == CommandType.HEALTH.value:
                self._handle_health()
            elif command_name == CommandType.INSPECT.value:
                self._handle_inspect(cmd_data, cmd_id)
            elif command_name == CommandType.CONVERT.value:
                self._handle_convert(cmd_data, cmd_id)
            elif command_name == CommandType.EXPORT.value:
                self._handle_export(cmd_data, cmd_id)
            elif command_name == CommandType.CANCEL.value:
                self._handle_cancel(cmd_data)
            elif command_name == CommandType.GET_REVIEW_DATA.value:
                self._handle_get_review(cmd_data)
            elif command_name == CommandType.RETRY_PAGE.value:
                self._handle_retry_page(cmd_data)
            else:
                self.emit_event(
                    ErrorEvent(
                        job_id=cmd_id,
                        message=f"Unrecognized command: {command_name}",
                        code="UNKNOWN_COMMAND",
                    )
                )
        except Exception as err:
            self._handle_error(err, cmd_id)

    def _handle_health(self) -> None:
        """Respond to health check request."""
        from openlargeprint.ocr.paddle_engine import PaddleRapidOcrEngine
        with self._health_lock:
            if self._health_ready is None:
                probe = PaddleRapidOcrEngine(use_gpu=False)
                try:
                    probe._get_engine()
                    self._health_ready = True
                except Exception:
                    self._health_ready = False
                finally:
                    probe.close()
        self.emit_event(
            HealthCheckEvent(
                status="ready" if self._health_ready else "unavailable",
                engine_version=ENGINE_VERSION,
                ocr_available=bool(self._health_ready),
            )
        )

    def _handle_inspect(self, data: dict, cmd_id: str) -> None:
        """Inspect document structure and classification without converting."""
        file_path = Path(data.get("file_path", "")).resolve()
        if not file_path.exists():
            raise FileNotFoundError(f"Input file not found: {file_path}")

        fmt = detect_file_type(file_path)
        title = file_path.stem.replace("_", " ").title()
        page_count = 1
        classification_summary: dict[str, int] = {}

        if fmt == "pdf":
            try:
                import pypdfium2 as pdfium

                from openlargeprint.importers.pdf.classifier import classify_pdf_page

                pdf = pdfium.PdfDocument(file_path)
                page_count = len(pdf)
                for idx in range(len(pdf)):
                    try:
                        meta = classify_pdf_page(pdf[idx], idx + 1)
                        key = meta.classification.value
                    except Exception:
                        key = "scanned"
                    classification_summary[key] = classification_summary.get(key, 0) + 1
                pdf.close()
            except Exception:
                pass
        else:
            # For Office formats, use inspect to determine pages and structure
            try:
                doc_ir = self._orchestrator.inspect(file_path)
                page_count = doc_ir.metadata.page_count
                title = doc_ir.metadata.title or title
            except Exception:
                pass

        self.emit_event(
            InspectResultEvent(
                file_name=file_path.name,
                detected_format=fmt,
                page_count=page_count,
                title=title,
                classification_summary=classification_summary,
                warnings=[],
            )
        )

    def _hold_job(self, job_id: str) -> None:
        """Keep the books of this job and the one before it, and forget older ones.

        The shell only ever works on its current job; the previous one is kept so
        a conversion started over a running one cannot lose its book midway. A
        long book's IR and review previews are large, so a session that converts
        many books would otherwise keep all of them in memory.
        """
        self._held_jobs = [j for j in self._held_jobs if j != job_id] + [job_id]
        for old in self._held_jobs[:-2]:
            for store in (self._ir_stores, self._review_stores, self._job_inputs, self._cancel_flags):
                store.pop(old, None)
        self._held_jobs = self._held_jobs[-2:]

    def _handle_convert(self, data: dict, job_id: str) -> None:
        """Run document conversion with per-page progress and checkpointing (UI-002, UI-003)."""
        input_path = Path(data.get("file_path", "")).resolve()
        output_path = Path(data.get("output_path", "")).resolve()
        preset_str = data.get("preset", "Large")
        paper_size_str = data.get("paper_size", "A4")
        export_format = data.get("export_format", "docx")
        page_range = data.get("page_range")
        include_markers = data.get("include_page_markers", True)

        if self._cancel_flags.get(job_id, False):
            self.emit_event(CancelledEvent(job_id=job_id))
            return
        self._cancel_flags[job_id] = False
        self._hold_job(job_id)
        self._review_stores[job_id] = []
        self._job_inputs[job_id] = str(input_path)

        try:
            preset_enum = PresetName(preset_str)
        except ValueError:
            preset_enum = PresetName.LARGE

        try:
            paper_size_enum = PaperSize(paper_size_str)
        except ValueError:
            paper_size_enum = PaperSize.A4

        monochrome = bool(data.get("monochrome", False))

        custom_body_pt = data.get("custom_body_pt")
        custom_line_spacing = data.get("custom_line_spacing")
        options = ExportOptions(
            preset=preset_enum,
            paper_size=paper_size_enum,
            include_page_markers=include_markers,
            monochrome=monochrome,
            custom_body_pt=custom_body_pt,
            custom_line_spacing=custom_line_spacing,
            page_break_on_source_page=bool(data.get("page_break_on_source_page", False)),
        )

        # "Automatic" genuinely means native-first with escalation, not Maximum accuracy.
        routing_mode_raw = str(data.get("routing_mode", "automatic")).lower().strip()
        if routing_mode_raw in ("native_only", "native-only", "native text only"):
            routing_enum = RoutingMode.NATIVE_ONLY
        elif routing_mode_raw == "fast":
            routing_enum = RoutingMode.FAST
        elif "max" in routing_mode_raw or "acc" in routing_mode_raw:
            routing_enum = RoutingMode.MAXIMUM_ACCURACY
        elif routing_mode_raw in ("automatic", "auto", ""):
            routing_enum = RoutingMode.AUTOMATIC
        else:
            try:
                routing_enum = RoutingMode(data.get("routing_mode", RoutingMode.AUTOMATIC.value))
            except ValueError:
                routing_enum = RoutingMode.AUTOMATIC

        orchestrator = PipelineOrchestrator(routing_mode=routing_enum)

        # Persist extracted media outside the disposable workspace (IMG-001)
        asset_store = JobAssetStore(job_id=job_id)
        try:
            asset_store.prune()
        except Exception:
            pass

        def on_progress(curr: int, total: int, stage: str, msg: str) -> None:
            progress.update(curr, total, stage, msg)

        def on_checkpoint(p_num: int, classif, has_warn: bool, warn_msg: Optional[str]) -> None:
            cls_str = classif.value if hasattr(classif, "value") else str(classif)
            self.emit_event(
                CheckpointEvent(
                    job_id=job_id,
                    page_number=p_num,
                    classification=cls_str,
                    flagged_for_review=has_warn,
                    warning=warn_msg,
                )
            )
            if has_warn:
                self._review_stores[job_id].append(
                    FlaggedPageReview(
                        page_number=p_num,
                        reason=warn_msg or f"Page {p_num} required layout review",
                        converted_text="",
                        confidence=0.75,
                    )
                )
            # Reclaim uncompressed page raster buffers to bound memory footprint (PERF-001, UI-003)
            gc.collect()

        def cancel_check() -> bool:
            return self._cancel_flags.get(job_id, False)

        try:
            with JobProgress(job_id, self.emit_event) as progress:
                res = orchestrator.convert(
                    input_path=input_path,
                    output_path=output_path,
                    options=options,
                    export_format=export_format,
                    page_range=page_range,
                    progress_callback=on_progress,
                    cancel_check=cancel_check,
                    checkpoint_callback=on_checkpoint,
                    asset_store=asset_store,
                )
                # Retain the built DocumentIR so later exports skip extraction/OCR (OUT-002).
                self._ir_stores[job_id] = res.document_ir

                flagged_list = []
                for flagged in self._review_stores.get(job_id, []):
                    matching = [block for block in res.document_ir.blocks
                                if block.source_page == flagged.page_number
                                and block.type != BlockType.PAGE_MARKER and block.text]
                    if not matching:
                        flagged_list.append(flagged)
                    for block in matching:
                        flagged_list.append(flagged.model_copy(update={
                            "block_id": block.id,
                            "converted_text": block.text,
                            "confidence": block.confidence,
                        }))
                self._review_stores[job_id] = flagged_list
                previews = {}
                if detect_file_type(input_path) == "pdf" and flagged_list:
                    import base64
                    import io
                    import pypdfium2 as pdfium
                    from openlargeprint.security.validator import bounded_pdf_scale

                    with pdfium.PdfDocument(input_path) as source:
                        for page_number in dict.fromkeys(item.page_number for item in flagged_list):
                            page = source[page_number - 1]
                            try:
                                width, height = page.get_size()
                                scale = min(bounded_pdf_scale(width, height, 96), 1200 / max(width, height))
                                bitmap = page.render(scale=scale)
                                try:
                                    with io.BytesIO() as buffer:
                                        bitmap.to_pil().convert("RGB").save(buffer, format="JPEG", quality=80)
                                        previews[page_number] = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
                                finally:
                                    bitmap.close()
                            except Exception:
                                pass
                            finally:
                                page.close()

                from openlargeprint.ir.serialization import document_to_ui_dict

                success_event = SuccessEvent(
                        job_id=job_id,
                        output_path=str(res.output_path),
                        format=res.format,
                        page_count=len(res.document_ir.pages),
                        flagged_count=len(flagged_list),
                        warnings=res.warnings,
                        document_ir=document_to_ui_dict(res.document_ir),
                        review_items=flagged_list,
                        review_previews=previews,
                )
        except InterruptedError:
            self.emit_event(CancelledEvent(job_id=job_id))
            return

        self.emit_event(success_event)

    def _handle_export(self, data: dict, job_id: str) -> None:
        """Re-render an already-built DocumentIR without re-extraction or OCR (OUT-002, OUT-010).

        This is the "export just this chapter, bigger" path: it reuses the IR built by the
        preceding conversion, so changing size, paper, monochrome, or page selection is a pure
        re-style rather than a fresh parse.
        """
        doc_ir = self._ir_stores.get(job_id)
        if doc_ir is None:
            self.emit_event(
                ErrorEvent(
                    job_id=job_id,
                    message="The converted document is no longer loaded. Convert it again before exporting.",
                    code="NO_IR",
                )
            )
            return

        output_path = Path(data.get("output_path", "")).resolve()
        source_path = self._job_inputs.get(job_id)
        if source_path and output_path == Path(source_path).resolve():
            raise ValueError("The output cannot replace the original document.")
        export_format = str(data.get("export_format", "pdf")).lower()
        if export_format not in {"pdf", "docx", "html", "htm", "reader", "searchable_pdf"}:
            raise ValueError("Unsupported export format.")
        edits = data.get("text_edits", {})
        if not isinstance(edits, dict):
            raise ValueError("Invalid review corrections.")
        editable = {block.id: block for block in doc_ir.blocks
                    if block.text is not None and block.type not in {BlockType.TABLE, BlockType.PAGE_MARKER}}
        if any(key not in editable or not isinstance(value, str) or len(value) > 1_000_000
               for key, value in edits.items()):
            raise ValueError("Invalid review corrections.")
        doc_ir = doc_ir.model_copy(deep=True)
        for block in doc_ir.blocks:
            if block.id in edits:
                block.text = edits[block.id]

        try:
            preset_enum = PresetName(data.get("preset", "Large"))
        except ValueError:
            preset_enum = PresetName.LARGE
        try:
            paper_size_enum = PaperSize(data.get("paper_size", "A4"))
        except ValueError:
            paper_size_enum = PaperSize.A4

        options = ExportOptions(
            preset=preset_enum,
            paper_size=paper_size_enum,
            include_page_markers=bool(data.get("include_page_markers", True)),
            monochrome=bool(data.get("monochrome", False)),
            custom_body_pt=data.get("custom_body_pt"),
            custom_line_spacing=data.get("custom_line_spacing"),
            page_break_on_source_page=bool(data.get("page_break_on_source_page", False)),
        )

        # Apply an optional source-page selection against the retained IR (OUT-010).
        target_ir = doc_ir
        page_range = data.get("page_range")
        selected = None
        if page_range:
            total = doc_ir.metadata.page_count
            selected = parse_page_range(page_range, total)
            if selected:
                target_ir = doc_ir.slice_by_source_pages_set(selected)

        with atomic_output(output_path) as temporary:
            if export_format == "searchable_pdf":
                source = self._job_inputs.get(job_id)
                if not source or not Path(source).is_file():
                    raise FileNotFoundError("The original document is unavailable for this export.")
                SearchablePdfExporter().export(
                    Path(source), temporary, ocr_engine=self._orchestrator.pdf_importer.ocr_engine,
                    selected_pages=selected, cancel_check=lambda: self._cancel_flags.get(job_id, False)
                )
                result_format = "searchable_pdf"
            elif export_format == "pdf":
                PdfExporter().export(target_ir, temporary, options)
                result_format = "pdf"
            elif export_format in ("reader", "html", "htm"):
                ReaderExporter().export(target_ir, temporary, options)
                result_format = "reader"
            else:
                DocxExporter().export(target_ir, temporary, options)
                result_format = "docx"

        self.emit_event(
            SuccessEvent(
                job_id=job_id,
                output_path=str(output_path),
                format=result_format,
                page_count=len(target_ir.pages),
                flagged_count=0,
                warnings=[],
                document_ir=None,
                review_items=[],
            )
        )

    def _handle_cancel(self, data: dict) -> None:
        """Cancel an active conversion job (UI-002)."""
        job_id = data.get("job_id", "")
        if job_id:
            self._cancel_flags[job_id] = True
            log_safe_info(f"Received cancel command for job: {job_id}")

    def _handle_get_review(self, data: dict) -> None:
        """Return review data for flagged pages (UI-004, UI-005)."""
        job_id = data.get("job_id", "")
        flagged = self._review_stores.get(job_id, [])
        summary = (
            f"{len(flagged)} pages may need review"
            if flagged
            else "All pages converted cleanly"
        )
        self.emit_event(
            ReviewDataEvent(
                job_id=job_id,
                total_flagged=len(flagged),
                flagged_pages=flagged,
                summary_message=summary,
            )
        )

    def _handle_retry_page(self, data: dict) -> None:
        """Recognise a flagged page again at maximum accuracy and keep the result (UI-004).

        The new blocks replace that page in the retained DocumentIR, so the Reader
        and every later export use them, and the page's review items are rebuilt
        from the new blocks.
        """
        job_id = data.get("job_id", "")
        page_num = int(data.get("page_number", 1))

        input_path = self._job_inputs.get(job_id, "")
        if not input_path or not Path(input_path).is_file():
            self.emit_event(ErrorEvent(job_id=job_id, message="The original document is unavailable. Reopen it to retry this page.", code="FILE_NOT_FOUND"))
            return
        try:
            retried = self._orchestrator.retry_page(
                input_path, page_number=page_num, routing_mode=RoutingMode.MAXIMUM_ACCURACY
            )
        except Exception as error:
            self._handle_error(error, job_id)
            return

        document = self._ir_stores.get(job_id)
        if document is not None:
            self._ir_stores[job_id] = _replace_page(document, retried, page_num)

        page_items = [
            FlaggedPageReview(
                page_number=page_num,
                block_id=block.id,
                reason="; ".join(block.warnings) or "Page recognised again. Compare it with the original before accepting.",
                converted_text=block.text,
                confidence=block.confidence,
            )
            for block in retried.blocks
            if block.type != BlockType.PAGE_MARKER and block.text
        ] or [
            FlaggedPageReview(
                page_number=page_num,
                reason="No text was found on this page when it was recognised again. The original page is kept.",
                converted_text="",
                confidence=0.0,
                can_retry=False,
            )
        ]
        flagged = self._review_stores.get(job_id, [])
        first = next((i for i, item in enumerate(flagged) if item.page_number == page_num), len(flagged))
        others = [item for item in flagged if item.page_number != page_num]
        flagged = others[:first] + page_items + others[first:]
        self._review_stores[job_id] = flagged

        from openlargeprint.ir.serialization import document_to_ui_dict

        self.emit_event(
            ReviewDataEvent(
                job_id=job_id,
                total_flagged=len(flagged),
                flagged_pages=flagged,
                summary_message=f"{len(flagged)} pages may need review",
                page_number=page_num,
                page_blocks=document_to_ui_dict(retried)["blocks"],
            )
        )

    def _handle_error(self, err: Exception, job_id: Optional[str] = None) -> None:
        """Format plain-language error message (UI-005)."""
        err_type = type(err).__name__
        err_msg = str(err)

        if "File format not recognized" in err_msg:
            plain_msg = "The file could not be recognized. Please provide a genuine PDF or Office document."
            code = "UNSUPPORTED_FORMAT"
        elif "File exceeds maximum allowed size" in err_msg:
            plain_msg = "The file exceeds the 500 MB size limit."
            code = "FILE_TOO_LARGE"
        elif "FileNotFoundError" in err_type:
            plain_msg = "The specified file could not be found."
            code = "FILE_NOT_FOUND"
        elif "PermissionError" in err_type:
            plain_msg = "Unable to open or save the file due to system permission restrictions."
            code = "PERMISSION_DENIED"
        elif "TimeoutError" in err_type:
            plain_msg = "The operation timed out. For large files, try selecting a smaller page range."
            code = "TIMEOUT"
        elif isinstance(err, ValueError):
            plain_msg = "The document or conversion settings are invalid. Check the file, page selection, text size, and spacing."
            code = "INVALID_INPUT"
        else:
            plain_msg = "The document could not be converted. The original is unchanged. Try a smaller page range or another output format."
            code = "CONVERSION_ERROR"

        self.emit_event(
            ErrorEvent(
                job_id=job_id,
                message=plain_msg,
                code=code,
            )
        )


def _replace_page(document: DocumentIR, retried: DocumentIR, page_number: int) -> DocumentIR:
    """Return ``document`` with every block of ``page_number`` swapped for ``retried``'s."""
    first = next((i for i, block in enumerate(document.blocks) if block.source_page == page_number), None)
    kept = [block for block in document.blocks if block.source_page != page_number]
    if first is None:
        first = next((i for i, block in enumerate(kept) if block.source_page > page_number), len(kept))
    new_pages = {page.page_number: page for page in retried.pages}
    return document.model_copy(update={
        "blocks": kept[:first] + list(retried.blocks) + kept[first:],
        "pages": [new_pages.get(page.page_number, page) for page in document.pages],
    })
