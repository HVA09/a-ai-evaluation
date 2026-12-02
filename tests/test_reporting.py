from a_ai_evaluation.models import EvaluationResult
from a_ai_evaluation.reporting import build_report, write_json_report


def test_report_summary_and_json_output(tmp_path):
    result = EvaluationResult("a", "fake", "v1", True, 1.0, "ok", 10.0, {"non_empty": True})
    report = build_report([result])
    assert report["summary"]["pass_rate"] == 1.0
    output = write_json_report([result], tmp_path / "nested" / "report.json")
    assert output.exists()
    assert '"schema_version": "1.0"' in output.read_text()
