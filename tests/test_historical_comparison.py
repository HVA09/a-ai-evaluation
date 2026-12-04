import pytest

from a_ai_evaluation.experiments import compare_experiments, save_experiment


def _report(model="model-v1", fingerprint="same-dataset"):
    return {
        "schema_version": "1.0",
        "summary": {
            "total": 2,
            "passed": 2,
            "pass_rate": 1.0,
            "mean_score": 0.9,
            "mean_latency_ms": 15.0,
            "input_tokens_total": None,
            "output_tokens_total": None,
            "estimated_cost_total": None,
        },
        "results": [
            {"case_id": "a", "provider": "test-provider", "model": model,
             "latency_ms": 10.0},
            {"case_id": "b", "provider": "test-provider", "model": model,
             "latency_ms": 20.0},
        ],
        "dataset": {"dataset_id": "smoke", "version": "1",
                    "fingerprint": fingerprint, "case_count": 2},
    }


def test_compare_saved_experiments_preserves_order_and_unknown_cost(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="run-a")
    save_experiment(_report(model="model-v2"), tmp_path, experiment_id="run-b")

    comparison = compare_experiments(["run-a", "run-b"], tmp_path)

    assert comparison["report_type"] == "historical_experiment_comparison"
    assert [item["experiment_id"] for item in comparison["comparisons"]] == [
        "run-a", "run-b"
    ]
    assert comparison["comparisons"][0]["summary"]["latency_p50_ms"] == 10.0
    assert comparison["comparisons"][0]["summary"]["latency_p95_ms"] == 20.0
    assert comparison["comparisons"][0]["summary"]["estimated_cost_total"] is None


def test_historical_comparison_requires_matching_dataset_content(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="run-a")
    save_experiment(_report(fingerprint="different"), tmp_path, experiment_id="run-b")

    with pytest.raises(ValueError, match="identical dataset content"):
        compare_experiments(["run-a", "run-b"], tmp_path)


def test_historical_comparison_rejects_duplicate_and_multi_model_runs(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="run-a")
    with pytest.raises(ValueError, match="unique"):
        compare_experiments(["run-a", "run-a"], tmp_path)

    multi_model = _report()
    multi_model["results"][1]["model"] = "other-model"
    save_experiment(multi_model, tmp_path, experiment_id="run-multi")
    with pytest.raises(ValueError, match="exactly one model"):
        compare_experiments(["run-a", "run-multi"], tmp_path)
