import json

import pytest

from a_ai_evaluation.models import EvaluationResult
from a_ai_evaluation.regression import detect_regressions


def _result(case_id, passed=True, score=1.0, latency=10.0):
    return EvaluationResult(case_id, "fake", "v1", passed, score, "ok", latency, {})


def test_detects_quality_and_latency_regressions():
    baseline = [_result("a"), _result("b")]
    candidate = [_result("a", score=0.5, latency=15.0), _result("b", passed=False, score=0.0)]
    report = detect_regressions(baseline, candidate)

    assert report["schema_version"] == "1.0"
    assert report["report_type"] == "regression_comparison"
    assert report["regressed"] is True
    assert report["aggregate_regressions"] == [
        "pass_rate_drop", "mean_score_drop", "mean_latency_increase"
    ]
    assert {item["type"] for item in report["case_regressions"]} == {
        "score_drop", "latency_increase", "pass_to_fail"
    }


def test_thresholds_allow_expected_variation():
    baseline = [_result("a", score=0.9, latency=100.0)]
    candidate = [_result("a", score=0.85, latency=105.0)]
    report = detect_regressions(
        baseline,
        candidate,
        max_pass_rate_drop=0.0,
        max_mean_score_drop=0.06,
        max_latency_increase_ratio=0.10,
    )
    assert report["regressed"] is False
    assert report["case_regressions"] == []


def test_requires_identical_non_empty_case_order():
    with pytest.raises(ValueError, match="same case IDs"):
        detect_regressions([_result("a"), _result("b")], [_result("b"), _result("a")])
    with pytest.raises(ValueError, match="both contain"):
        detect_regressions([], [_result("a")])


@pytest.mark.parametrize("threshold", [-0.1, float("nan"), float("inf"), True])
def test_rejects_invalid_thresholds(threshold):
    with pytest.raises((TypeError, ValueError)):
        detect_regressions([_result("a")], [_result("a")], max_mean_score_drop=threshold)


def test_zero_baseline_latency_is_handled_without_division_error():
    report = detect_regressions([_result("a", latency=0.0)], [_result("a", latency=1.0)])
    assert report["summary"]["latency_increase_ratio"] is None
    json.dumps(report, allow_nan=False)
    assert "mean_latency_increase" in report["aggregate_regressions"]
