import pytest

from a_ai_evaluation import (
    EvaluationCase,
    ModelResponse,
    register_dataset,
    run_registered_benchmark,
)
from a_ai_evaluation.experiments import list_experiments, load_experiment


class PipelineAdapter:
    def __init__(self, provider, model, output):
        self.provider = provider
        self.model = model
        self.output = output

    def generate(self, case):
        return ModelResponse(
            text=self.output,
            model=self.model,
            provider=self.provider,
            latency_ms=3.0,
            input_tokens=2,
            output_tokens=1,
        )


def _registered(tmp_path):
    from a_ai_evaluation import DatasetSnapshot

    snapshot = DatasetSnapshot(
        cases=(EvaluationCase("one", "say yes", "yes"), EvaluationCase("two", "say yes", "yes")),
        dataset_id="pipeline-smoke",
        version="v1",
    )
    registry = tmp_path / "datasets"
    register_dataset(snapshot, registry)
    return snapshot, registry


def test_registered_pipeline_runs_and_saves_one_experiment_per_adapter(tmp_path):
    snapshot, registry = _registered(tmp_path)
    store = tmp_path / "experiments"
    result = run_registered_benchmark(
        [
            PipelineAdapter("fake", "good", "yes"),
            PipelineAdapter("fake", "bad", "no"),
        ],
        "pipeline-smoke",
        "v1",
        registry,
        store,
        metadata={"purpose": "integration-test"},
        experiment_ids={"fake/good": "pipeline-good", "fake/bad": "pipeline-bad"},
    )

    assert result["dataset"]["fingerprint"] == snapshot.fingerprint
    assert result["comparison"]["report_type"] == "benchmark_comparison"
    assert [item["adapter"] for item in result["comparison"]["comparisons"]] == [
        "fake/good", "fake/bad"
    ]
    assert result["comparison"]["dataset"]["fingerprint"] == snapshot.fingerprint
    assert [item["experiment_id"] for item in result["experiments"]] == [
        "pipeline-good", "pipeline-bad"
    ]
    good = load_experiment("pipeline-good", store)
    bad = load_experiment("pipeline-bad", store)
    assert good["dataset"]["fingerprint"] == snapshot.fingerprint
    assert good["metadata"]["benchmark"]["adapter"] == "fake/good"
    assert good["metadata"]["user"]["purpose"] == "integration-test"
    assert good["report"]["summary"]["pass_rate"] == 1.0
    assert bad["report"]["summary"]["pass_rate"] == 0.0
    assert len(list_experiments(store)) == 2


def test_registered_pipeline_validates_adapter_id_mapping_before_saving(tmp_path):
    _, registry = _registered(tmp_path)
    store = tmp_path / "experiments"
    with pytest.raises(ValueError, match="unknown adapter"):
        run_registered_benchmark(
            [PipelineAdapter("fake", "good", "yes")],
            "pipeline-smoke",
            "v1",
            registry,
            store,
            experiment_ids={"other/model": "wrong"},
        )
    assert list_experiments(store) == []


def test_registered_pipeline_rejects_duplicate_experiment_ids_before_saving(tmp_path):
    _, registry = _registered(tmp_path)
    store = tmp_path / "experiments"
    adapters = [
        PipelineAdapter("fake", "one", "yes"),
        PipelineAdapter("fake", "two", "yes"),
    ]
    with pytest.raises(ValueError, match="unique"):
        run_registered_benchmark(
            adapters,
            "pipeline-smoke",
            "v1",
            registry,
            store,
            experiment_ids={"fake/one": "same", "fake/two": "same"},
        )
    assert list_experiments(store) == []



def test_registered_pipeline_rolls_back_new_records_if_a_later_save_collides(tmp_path):
    _, registry = _registered(tmp_path)
    store = tmp_path / "experiments"
    from a_ai_evaluation.experiments import save_experiment

    existing_report = {
        "schema_version": "1.0",
        "summary": {"total": 1, "passed": 0, "failed": 1, "pass_rate": 0.0},
        "results": [{"case_id": "one", "provider": "fake", "model": "two"}],
    }
    save_experiment(existing_report, store, experiment_id="reserved")

    with pytest.raises(FileExistsError, match="already exists"):
        run_registered_benchmark(
            [
                PipelineAdapter("fake", "one", "yes"),
                PipelineAdapter("fake", "two", "yes"),
            ],
            "pipeline-smoke",
            "v1",
            registry,
            store,
            experiment_ids={"fake/one": "new-first", "fake/two": "reserved"},
        )

    assert not (store / "new-first.json").exists()
    assert load_experiment("reserved", store)["report"] == existing_report
