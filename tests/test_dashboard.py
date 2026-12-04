import json

import pytest

from a_ai_evaluation import (
    DatasetSnapshot,
    EvaluationCase,
    ModelResponse,
    register_dataset,
    run_registered_benchmark,
)
from a_ai_evaluation.dashboard import (
    dashboard_compare,
    dashboard_datasets,
    dashboard_experiments,
    dashboard_overview,
    dashboard_rank,
    dashboard_regression,
)


class DashboardAdapter:
    def __init__(self, model, output, latency):
        self.provider = "fake"
        self.model = model
        self.output = output
        self.latency = latency

    def generate(self, case):
        return ModelResponse(
            text=self.output,
            model=self.model,
            provider=self.provider,
            latency_ms=self.latency,
            input_tokens=1,
            output_tokens=1,
        )


def _seed(tmp_path):
    snapshot = DatasetSnapshot(
        cases=(
            EvaluationCase("a", "prompt", "yes"),
            EvaluationCase("b", "prompt", "yes"),
        ),
        dataset_id="dashboard-data",
        version="v1",
    )
    registry, store = tmp_path / "datasets", tmp_path / "experiments"
    register_dataset(snapshot, registry)
    run_registered_benchmark(
        [
            DashboardAdapter("baseline", "yes", 5),
            DashboardAdapter("candidate", "no", 10),
        ],
        "dashboard-data",
        "v1",
        registry,
        store,
        experiment_ids={
            "fake/baseline": "baseline",
            "fake/candidate": "candidate",
        },
    )
    return registry, store


def test_dashboard_overview_and_grouped_datasets(tmp_path):
    registry, store = _seed(tmp_path)
    overview = dashboard_overview(registry, store)
    assert overview["dataset_count"] == 1
    assert overview["dataset_version_count"] == 1
    assert overview["experiment_count"] == 2
    assert overview["latest_experiment"]["experiment_id"] in {
        "baseline",
        "candidate",
    }
    assert dashboard_datasets(registry)[0]["dataset_id"] == "dashboard-data"


def test_dashboard_experiment_rows_are_compact(tmp_path):
    _, store = _seed(tmp_path)
    rows = dashboard_experiments(store)
    assert len(rows) == 2
    assert rows[0]["provider"] == "fake"
    assert rows[0]["dataset"]["dataset_id"] == "dashboard-data"


def test_dashboard_compare_and_rank_reuse_existing_contracts(tmp_path):
    _, store = _seed(tmp_path)
    comparison = dashboard_compare(["baseline", "candidate"], store)
    ranking = dashboard_rank(["baseline", "candidate"], store)
    assert comparison["report_type"] == "historical_experiment_comparison"
    assert ranking["report_type"] == "historical_experiment_ranking"


def test_dashboard_regression_detects_candidate_degradation(tmp_path):
    _, store = _seed(tmp_path)
    report = dashboard_regression("baseline", "candidate", store)
    assert report["report_type"] == "regression_comparison"
    assert report["regressed"] is True
    assert report["experiments"] == {
        "baseline": "baseline",
        "candidate": "candidate",
    }


def test_dashboard_regression_rejects_different_dataset_fingerprints(tmp_path):
    _, store = _seed(tmp_path)
    path = store / "candidate.json"
    record = json.loads(path.read_text())
    record["dataset"]["fingerprint"] = "different"
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="identical dataset"):
        dashboard_regression("baseline", "candidate", store)


def test_dashboard_queries_return_empty_shapes_for_new_workspace(tmp_path):
    registry, store = tmp_path / "datasets", tmp_path / "experiments"
    overview = dashboard_overview(registry, store)
    assert overview == {
        "schema_version": "1.0",
        "dataset_count": 0,
        "dataset_version_count": 0,
        "experiment_count": 0,
        "latest_experiment": None,
    }
    assert dashboard_datasets(registry) == []
    assert dashboard_experiments(store) == []


def test_dashboard_regression_rejects_missing_dataset_provenance(tmp_path):
    _, store = _seed(tmp_path)
    path = store / "candidate.json"
    record = json.loads(path.read_text())
    record["dataset"] = None
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="dataset provenance"):
        dashboard_regression("baseline", "candidate", store)
