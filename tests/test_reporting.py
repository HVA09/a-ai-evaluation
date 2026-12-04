from a_ai_evaluation.models import EvaluationResult
from a_ai_evaluation.reporting import build_report, write_json_report


def test_report_summary_and_json_output(tmp_path):
    result = EvaluationResult(
        "a",
        "fake",
        "v1",
        True,
        1.0,
        "ok",
        10.0,
        {"non_empty": True},
        {"input_tokens": 3, "output_tokens": 2, "estimated_cost": 0.001},
    )
    report = build_report([result])
    assert report["summary"]["pass_rate"] == 1.0
    assert report["summary"]["input_tokens_total"] == 3
    assert report["summary"]["output_tokens_total"] == 2
    assert report["summary"]["estimated_cost_total"] == 0.001
    output = write_json_report([result], tmp_path / "nested" / "report.json")
    assert output.exists()
    assert '"schema_version": "1.0"' in output.read_text()


def test_report_does_not_present_partial_usage_as_complete_totals():
    known = EvaluationResult(
        "known", "fake", "v1", True, 1.0, "ok", 10.0, {},
        {"input_tokens": 3, "output_tokens": 2, "estimated_cost": 0.001},
    )
    unknown = EvaluationResult(
        "unknown", "gateway", "model-v1", True, 1.0, "ok", 12.0, {},
        {"input_tokens": None, "output_tokens": None, "estimated_cost": None},
    )

    summary = build_report([known, unknown])["summary"]

    assert summary["input_tokens_known"] == 1
    assert summary["input_tokens_total"] is None
    assert summary["output_tokens_known"] == 1
    assert summary["output_tokens_total"] is None
    assert summary["estimated_cost_known"] == 1
    assert summary["estimated_cost_total"] is None


def test_report_marks_usage_totals_unknown_when_no_results_exist():
    summary = build_report([])["summary"]

    assert summary["input_tokens_known"] == 0
    assert summary["input_tokens_total"] is None
    assert summary["estimated_cost_known"] == 0
    assert summary["estimated_cost_total"] is None
