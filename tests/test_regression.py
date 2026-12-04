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


def test_dataset_provenance_requires_matching_snapshots_and_content():
    from a_ai_evaluation.dataset import DatasetSnapshot
    from a_ai_evaluation.models import EvaluationCase

    baseline_dataset = DatasetSnapshot((EvaluationCase("a", "same"),), "suite", "1")
    same_content_new_version = DatasetSnapshot((EvaluationCase("a", "same"),), "suite", "2")
    changed_dataset = DatasetSnapshot((EvaluationCase("a", "changed"),), "suite", "3")

    report = detect_regressions(
        [_result("a")],
        [_result("a", score=0.9)],
        baseline_dataset=baseline_dataset,
        candidate_dataset=same_content_new_version,
    )
    assert report["dataset"]["baseline"]["version"] == "1"
    assert report["dataset"]["candidate"]["version"] == "2"

    with pytest.raises(ValueError, match="provided together"):
        detect_regressions(
            [_result("a")], [_result("a")], baseline_dataset=baseline_dataset
        )
    with pytest.raises(ValueError, match="identical fingerprints"):
        detect_regressions(
            [_result("a")],
            [_result("a")],
            baseline_dataset=baseline_dataset,
            candidate_dataset=changed_dataset,
        )


def test_regression_detector_rejects_duplicate_ids_and_dataset_order_mismatch():
    from a_ai_evaluation.dataset import DatasetSnapshot
    from a_ai_evaluation.models import EvaluationCase

    with pytest.raises(ValueError, match="unique"):
        detect_regressions(
            [_result("a"), _result("a")], [_result("a"), _result("a")]
        )

    dataset = DatasetSnapshot((EvaluationCase("b", "prompt"),), "suite", "1")
    with pytest.raises(ValueError, match="match the supplied dataset"):
        detect_regressions(
            [_result("a")], [_result("a")],
            baseline_dataset=dataset, candidate_dataset=dataset,
        )
