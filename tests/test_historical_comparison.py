import pytest

from a_ai_evaluation.experiments import compare_experiments, rank_experiments, save_experiment


def _report(model="model-v1", fingerprint="same-dataset", *, pass_rate=1.0, latency=15.0, cost=None):
    return {
        "schema_version": "1.0",
        "summary": {
            "total": 2,
            "passed": 2,
            "pass_rate": pass_rate,
            "mean_score": 0.9,
            "mean_latency_ms": latency,
            "input_tokens_total": None,
            "output_tokens_total": None,
            "estimated_cost_total": cost,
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



def test_ranking_excludes_incomplete_cost_and_renormalizes_weights(tmp_path):
    save_experiment(
        _report("model-a", pass_rate=0.8, latency=20.0, cost=0.02),
        tmp_path, experiment_id="run-a",
    )
    save_experiment(
        _report("model-b", pass_rate=0.9, latency=30.0, cost=None),
        tmp_path, experiment_id="run-b",
    )
    save_experiment(
        _report("model-c", pass_rate=1.0, latency=10.0, cost=0.01),
        tmp_path, experiment_id="run-c",
    )

    result = rank_experiments(["run-a", "run-b", "run-c"], tmp_path)

    assert result["criteria"] == ["quality", "speed"]
    assert result["weights"]["quality"] == pytest.approx(0.625)
    assert result["weights"]["speed"] == pytest.approx(0.375)
    assert result["cost_excluded_reason"] is not None
    assert result["ranking"][0]["experiment_id"] == "run-c"


def test_ranking_uses_cost_when_every_experiment_has_it(tmp_path):
    save_experiment(
        _report("model-a", pass_rate=0.9, latency=20.0, cost=0.03),
        tmp_path, experiment_id="run-a",
    )
    save_experiment(
        _report("model-b", pass_rate=0.9, latency=20.0, cost=0.01),
        tmp_path, experiment_id="run-b",
    )

    result = rank_experiments(["run-a", "run-b"], tmp_path)

    assert result["criteria"] == ["quality", "speed", "cost"]
    assert result["ranking"][0]["experiment_id"] == "run-b"
    assert result["ranking"][0]["components"]["cost"] == 1.0


def test_ranking_rejects_invalid_weights(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="run-a")
    save_experiment(_report("model-b"), tmp_path, experiment_id="run-b")

    with pytest.raises(ValueError, match="weight"):
        rank_experiments(["run-a", "run-b"], tmp_path, weights={"quality": -1})



def test_historical_comparison_rejects_duplicate_case_ids(tmp_path):
    duplicate_cases = _report()
    duplicate_cases["results"][1]["case_id"] = "a"
    save_experiment(duplicate_cases, tmp_path, experiment_id="run-duplicate")
    save_experiment(_report("model-b"), tmp_path, experiment_id="run-b")

    with pytest.raises(ValueError, match="unique case IDs"):
        compare_experiments(["run-duplicate", "run-b"], tmp_path)


def test_historical_comparison_rejects_non_finite_latency(tmp_path):
    import math

    save_experiment(_report(), tmp_path, experiment_id="run-infinite")
    record_path = tmp_path / "run-infinite.json"
    record = record_path.read_text(encoding="utf-8").replace('"latency_ms": 10.0', '"latency_ms": Infinity')
    record_path.write_text(record, encoding="utf-8")
    save_experiment(_report("model-b"), tmp_path, experiment_id="run-b")

    with pytest.raises(ValueError, match="finite and non-negative"):
        compare_experiments(["run-infinite", "run-b"], tmp_path)


def test_ranking_rejects_explicit_empty_weights(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="run-a")
    save_experiment(_report("model-b"), tmp_path, experiment_id="run-b")

    with pytest.raises(ValueError, match="weights"):
        rank_experiments(["run-a", "run-b"], tmp_path, weights={})
