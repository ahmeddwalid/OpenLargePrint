"""The engine answers the exact JSON commands the desktop shell sends (DESIGN.md §9, UI-004, OUT-010).

Each command below is built the way `src-tauri/src/main.rs` builds it. The shell
keeps the job id from `start_conversion` and sends it back with every later
command; the UI never names a job.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

from reportlab.pdfgen import canvas

from openlargeprint.ir.models import Block, BlockType, DocumentIR, DocumentMetadata
from openlargeprint.sidecar.protocol import FlaggedPageReview
from openlargeprint.sidecar.runner import SidecarRunner

JOB = "job-18f3a2b4c5d6e7f8-1a2b-0"


def _two_page_pdf(path: Path) -> Path:
    c = canvas.Canvas(str(path))
    c.drawString(72, 750, "First page about offer and acceptance")
    c.showPage()
    c.drawString(72, 750, "Second page about promissory estoppel")
    c.showPage()
    c.save()
    return path


def _send(runner: SidecarRunner, command: dict) -> list[dict]:
    runner.out_stream = io.StringIO()
    runner.execute_command_str(json.dumps(command))
    return [json.loads(line) for line in runner.out_stream.getvalue().splitlines() if line.strip()]


def _convert(runner: SidecarRunner, source: Path, output: Path, job: str = JOB) -> list[dict]:
    return _send(runner, {
        "id": job,
        "command": "convert",
        "file_path": str(source),
        "output_path": str(output),
        "preset": "Large",
        "paper_size": "A4",
        "export_format": "pdf",
        "routing_mode": "automatic",
        "include_page_markers": True,
        "monochrome": False,
        "page_break_on_source_page": False,
    })


def test_shell_commands_after_a_conversion(tmp_path: Path):
    source = _two_page_pdf(tmp_path / "book.pdf")
    runner = SidecarRunner(in_stream=io.StringIO(), out_stream=io.StringIO())

    events = _convert(runner, source, tmp_path / "book-large.pdf")
    assert events[-1]["type"] == "success"
    assert events[-1]["job_id"] == JOB

    review = _send(runner, {"command": "get_review_data", "job_id": JOB})
    assert [e["type"] for e in review] == ["review_data"]
    assert review[0]["job_id"] == JOB

    retried = _send(runner, {"command": "retry_page", "job_id": JOB, "page_number": 2})
    assert [e["type"] for e in retried] == ["review_data"]
    assert retried[0]["page_number"] == 2
    texts = [b["text"] for b in retried[0]["page_blocks"] if b.get("text")]
    assert any("estoppel" in text for text in texts)
    assert {item["page_number"] for item in retried[0]["flagged_pages"]} == {2}

    block_id = next(item["block_id"] for item in retried[0]["flagged_pages"] if item["block_id"])
    exported = _send(runner, {
        "id": JOB,
        "command": "export",
        "job_id": JOB,
        "output_path": str(tmp_path / "book-reviewed.html"),
        "preset": "Large",
        "paper_size": "A4",
        "export_format": "html",
        "include_page_markers": True,
        "monochrome": False,
        "page_break_on_source_page": False,
        "text_edits": {block_id: "Second page, corrected by the reader"},
    })
    assert exported[-1]["type"] == "success"
    html = (tmp_path / "book-reviewed.html").read_text(encoding="utf-8")
    assert "Second page, corrected by the reader" in html
    assert "offer and acceptance" in html

    assert _send(runner, {"command": "cancel", "job_id": JOB}) == []
    assert runner._cancel_flags[JOB] is True


def test_retry_for_a_job_the_engine_never_saw_is_a_plain_error():
    runner = SidecarRunner(in_stream=io.StringIO(), out_stream=io.StringIO())
    events = _send(runner, {"command": "retry_page", "job_id": "active", "page_number": 1})
    assert [e["type"] for e in events] == ["error"]
    assert events[0]["code"] == "FILE_NOT_FOUND"


def test_retried_page_replaces_that_page_in_the_kept_document(tmp_path: Path):
    source = _two_page_pdf(tmp_path / "book.pdf")
    runner = SidecarRunner(in_stream=io.StringIO(), out_stream=io.StringIO())
    _convert(runner, source, tmp_path / "book-large.pdf")
    runner._review_stores[JOB] = [
        FlaggedPageReview(page_number=1, block_id="x1", reason="Low confidence", converted_text="a", confidence=0.6),
        FlaggedPageReview(page_number=2, block_id="x2", reason="Low confidence", converted_text="b", confidence=0.6),
        FlaggedPageReview(page_number=2, block_id="x3", reason="Low confidence", converted_text="c", confidence=0.6),
    ]
    new_page = DocumentIR(
        metadata=DocumentMetadata(title="book", source_file_name="book.pdf", page_count=1),
        blocks=[
            Block(id="p2_marker", type=BlockType.PAGE_MARKER, source_page=2, page_marker=2),
            Block(id="p2_r1", type=BlockType.PARAGRAPH, source_page=2, text="Recognised again", confidence=0.97),
        ],
    )
    runner._orchestrator.retry_page = lambda *args, **kwargs: new_page

    events = _send(runner, {"command": "retry_page", "job_id": JOB, "page_number": 2})

    kept = runner._ir_stores[JOB]
    page_two = [b.text for b in kept.blocks if b.source_page == 2 and b.type != BlockType.PAGE_MARKER]
    assert page_two == ["Recognised again"]
    assert [b.source_page for b in kept.blocks] == sorted(b.source_page for b in kept.blocks)
    assert any(b.source_page == 1 and b.text for b in kept.blocks)
    items = events[0]["flagged_pages"]
    assert [(i["page_number"], i["block_id"]) for i in items] == [(1, "x1"), (2, "p2_r1")]


def test_the_engine_keeps_only_the_last_two_books(tmp_path: Path):
    source = _two_page_pdf(tmp_path / "book.pdf")
    runner = SidecarRunner(in_stream=io.StringIO(), out_stream=io.StringIO())
    jobs = [f"job-{n}" for n in range(3)]
    for n, job in enumerate(jobs):
        assert _convert(runner, source, tmp_path / f"book-{n}.pdf", job)[-1]["type"] == "success"

    assert sorted(runner._ir_stores) == jobs[1:]
    assert sorted(runner._job_inputs) == jobs[1:]
    assert sorted(runner._review_stores) == jobs[1:]
    assert _send(runner, {"command": "retry_page", "job_id": jobs[0], "page_number": 1})[0]["type"] == "error"
    assert _send(runner, {"command": "retry_page", "job_id": jobs[1], "page_number": 1})[0]["type"] == "review_data"
