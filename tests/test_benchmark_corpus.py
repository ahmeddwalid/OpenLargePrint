"""Tests for evaluation metrics and rights-safe benchmark corpus runner (QA-001..003, PERF-002)."""

from pathlib import Path

import pytest

from openlargeprint.qa import (
    BenchmarkCorpusBuilder,
    BenchmarkReport,
    BenchmarkRunner,
    calculate_cer,
    calculate_reading_order_accuracy,
    calculate_table_structural_score,
    calculate_wer,
)


def test_cer_and_wer_metrics():
    """Verify Character Error Rate and Word Error Rate calculation."""
    # Exact match
    assert calculate_cer("Hello world", "Hello world") == 0.0
    assert calculate_wer("Hello world", "Hello world") == 0.0

    # Single character difference
    cer = calculate_cer("Hello world", "Hella world")
    assert 0.0 < cer <= 0.15

    # Single word substitution
    wer = calculate_wer("The court affirmed the decision", "The court reversed the decision")
    assert 0.15 <= wer <= 0.25

    # Empty cases
    assert calculate_cer("", "") == 0.0
    assert calculate_wer("", "") == 0.0
    assert calculate_cer("abc", "") == 1.0


def test_reading_order_and_table_metrics():
    """Verify reading order accuracy and table structural scoring."""
    ref_order = ["b1", "b2", "b3", "b4", "b5"]
    assert calculate_reading_order_accuracy(ref_order, ref_order) == 1.0
    # Reversed / swapped order
    permuted = ["b1", "b3", "b2", "b4", "b5"]
    assert calculate_reading_order_accuracy(ref_order, permuted) < 1.0

    ref_table = [
        ["Section", "Requirement"],
        ["§ 101", "Patentable subject matter"],
        ["§ 102", "Novelty requirement"],
    ]
    hyp_table_exact = [
        ["Section", "Requirement"],
        ["§ 101", "Patentable subject matter"],
        ["§ 102", "Novelty requirement"],
    ]
    assert calculate_table_structural_score(ref_table, hyp_table_exact) == 1.0

    hyp_table_diff = [
        ["Section", "Requirement"],
        ["§ 101", "Wrong text"],
    ]
    assert calculate_table_structural_score(ref_table, hyp_table_diff) <= 0.8


def test_benchmark_corpus_builder(tmp_path: Path):
    """Verify all 16 benchmark test cases are synthesized without copyright issues (QA-001)."""
    builder = BenchmarkCorpusBuilder(tmp_path)
    cases = builder.build_all()
    assert len(cases) == 16

    expected_keys = [
        "born_digital_english",
        "two_column_law",
        "legal_footnotes",
        "scanned_english",
        "arabic_scan",
        "mixed_bidi",
        "scanned_table",
        "images_captions",
        "rotated_page",
        "skewed_page",
        "low_res_scan",
        "mixed_digital_scan",
        "page_numbering",
        "malformed_pdf",
        "docx_sample",
        "pptx_sample",
    ]

    for key in expected_keys:
        assert key in cases
        assert cases[key].exists()
        assert cases[key].stat().st_size > 0


def test_benchmark_runner_end_to_end(tmp_path: Path):
    """Verify BenchmarkRunner executes and generates structured multi-metric report (QA-002, PERF-002)."""
    runner = BenchmarkRunner(corpus_dir=tmp_path / "corpus")
    # Generate and run the benchmark suite
    report = runner.run_benchmark(out_dir=tmp_path / "results")

    assert isinstance(report, BenchmarkReport)
    assert report.total_cases == 16
    assert report.passed_cases == 16
    assert report.failed_cases == 0

    # Ensure individual metrics are recorded
    assert "born_digital_english" in report.results
    res = report.results["born_digital_english"]
    assert res.success
    assert res.metrics.cer == 0.0
    assert res.metrics.reading_order_score == 1.0

    # Ensure table report formatting works
    md_table = report.to_markdown_table()
    assert "| Case Name | Format |" in md_table
    assert "born_digital_english" in md_table
    assert "PASS" in md_table
def test_benchmark_reports_expectation_mismatches(tmp_path: Path):
    """The corpus must gate document structure, not just report metrics (QA-001).

    BenchmarkCase.expected_* existed but nothing read it, so a case could lose
    pages, lose its table, or lose its text and still be reported as a pass.
    """
    from openlargeprint.qa.benchmark import _missing_models

    if _missing_models():
        pytest.skip("The accuracy gate needs the pinned models: run scripts/fetch_models.py")
    runner = BenchmarkRunner(corpus_dir=tmp_path / "corpus")
    report = runner.run_benchmark(out_dir=tmp_path / "results")

    assert report.expectation_failures == 0, [
        (name, result.expectation_mismatches)
        for name, result in report.results.items()
        if result.expectation_mismatches
    ]


def test_wrong_recognised_text_fails_the_gate():
    """A scanned case is checked against its text, not only its page count (QA-001, QA-002)."""
    from openlargeprint.qa.benchmark import _check_expectations
    from openlargeprint.qa.metrics import EvaluationMetrics

    def metrics(cer):
        return EvaluationMetrics(cer=cer, wer=cer, reading_order_score=1.0, table_score=1.0, image_retention=1.0,
                                 page_anchor_fidelity=1.0, speed_sec_per_page=1.0, peak_ram_mb=1.0)

    def check(case, cer, read=""):
        return _check_expectations(case, page_count=1, hyp_text=read, metrics=metrics(cer), was_rejected=False)

    assert check("skewed_page", 0.0) == []
    assert check("skewed_page", 1.0) == ["character error rate 1.000 is above the limit 0.10; read: ''"]
    # The failure says what was read, so a CI log is enough to see what went wrong.
    assert check("arabic_scan", 0.887, "عقد\nبيع") == ["character error rate 0.887 is above the limit 0.05; read: 'عقد بيع'"]
    assert check("scanned_english", None) == ["no reference transcript, so the recognised text could not be checked"]
    assert check("born_digital_english", 1.0) != []  # native text keeps its keyword check


def test_missing_models_fail_the_gate(monkeypatch, capsys):
    """Results without the pinned models do not describe the shipped pipeline (SEC-006, QA-003)."""
    import sys
    from openlargeprint import cli
    from openlargeprint.qa import benchmark

    report = BenchmarkReport(timestamp="t", total_cases=0, passed_cases=0, failed_cases=0,
                             missing_models=["arabic_PP-OCRv5_rec_mobile"])
    monkeypatch.setattr(benchmark.BenchmarkRunner, "run_benchmark", lambda self, out_dir=None: report)
    monkeypatch.setattr(sys, "argv", ["openlargeprint", "benchmark", "--fail-on-mismatch"])
    assert cli.main() == 1
    assert "arabic_PP-OCRv5_rec_mobile" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["openlargeprint", "benchmark"])
    assert cli.main() == 0
