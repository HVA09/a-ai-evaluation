import json

import pytest

from a_ai_evaluation.experiments import (
    list_experiments,
    load_experiment,
    save_experiment,
)


def _report(case_id="case-1"):
    return {
        "schema_version": "1.0",
        "summary": {"total": 1, "passed": 1, "pass_rate": 1.0},
        "results": [{"case_id": case_id, "passed": True}],
        "dataset": {
            "dataset_id": "smoke",
            "version": "1",
            "fingerprint": "abc123",
            "case_count": 1,
        },
    }


def test_save_load_and_list_experiments_with_dataset_provenance(tmp_path):
    record = save_experiment(
        _report(),
        tmp_path,
        experiment_id="baseline-001",
        metadata={"model": "fake-v1", "purpose": "baseline"},
    )

    loaded = load_experiment("baseline-001", tmp_path)
    history = list_experiments(tmp_path)

    assert loaded == record
    assert loaded["report"] == _report()
    assert loaded["dataset"]["fingerprint"] == "abc123"
    assert loaded["metadata"]["model"] == "fake-v1"
    assert [item["experiment_id"] for item in history] == ["baseline-001"]


def test_experiment_ids_cannot_escape_store_or_overwrite_records(tmp_path):
    save_experiment(_report(), tmp_path, experiment_id="fixed-id")

    with pytest.raises(FileExistsError, match="already exists"):
        save_experiment(_report("different"), tmp_path, experiment_id="fixed-id")
    for invalid in ("../outside", "/absolute", "with space", ""):
        with pytest.raises(ValueError, match="experiment_id"):
            save_experiment(_report(), tmp_path, experiment_id=invalid)

    assert load_experiment("fixed-id", tmp_path)["report"] == _report()


def test_store_rejects_non_json_and_non_finite_values(tmp_path):
    with pytest.raises(TypeError, match="finite JSON"):
        save_experiment(
            {"schema_version": "1.0", "value": float("nan")}, tmp_path
        )
    with pytest.raises(TypeError, match="metadata"):
        save_experiment(_report(), tmp_path, metadata={"bad": object()})
    with pytest.raises(ValueError, match="schema_version"):
        save_experiment({"results": []}, tmp_path)


def test_missing_history_and_missing_experiment_are_explicit(tmp_path):
    assert list_experiments(tmp_path / "not-created") == []
    with pytest.raises(FileNotFoundError, match="not found"):
        load_experiment("missing", tmp_path)


def test_list_detects_corrupt_record(tmp_path):
    (tmp_path / "corrupt.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        list_experiments(tmp_path)



def test_export_import_round_trip_preserves_records(tmp_path):
    from a_ai_evaluation.experiments import export_experiments, import_experiments

    source = tmp_path / "source"
    target = tmp_path / "target"
    first = save_experiment(_report(), source, experiment_id="run-a", metadata={"tag": "baseline"})
    second = save_experiment(_report("case-2"), source, experiment_id="run-b")

    bundle_path = tmp_path / "backup" / "runs.json"
    result = export_experiments(["run-a", "run-b"], source, bundle_path)
    assert result["count"] == 2
    assert result["experiment_ids"] == ["run-a", "run-b"]
    assert import_experiments(bundle_path, target) == ["run-a", "run-b"]
    assert load_experiment("run-a", target) == first
    assert load_experiment("run-b", target) == second


def test_export_refuses_to_overwrite_existing_bundle(tmp_path):
    from a_ai_evaluation.experiments import export_experiments

    store = tmp_path / "store"
    save_experiment(_report(), store, experiment_id="run-a")
    output = tmp_path / "backup.json"
    output.write_text("keep", encoding="utf-8")

    with pytest.raises(FileExistsError, match="export file already exists"):
        export_experiments(["run-a"], store, output)
    assert output.read_text(encoding="utf-8") == "keep"


def test_import_refuses_overwrite_and_rolls_back_prior_records(tmp_path):
    from a_ai_evaluation.experiments import export_experiments, import_experiments

    source = tmp_path / "source"
    target = tmp_path / "target"
    save_experiment(_report(), source, experiment_id="run-a")
    save_experiment(_report("case-2"), source, experiment_id="run-b")
    bundle = tmp_path / "bundle.json"
    export_experiments(["run-a", "run-b"], source, bundle)

    target.mkdir()
    save_experiment(_report("existing"), target, experiment_id="run-b")
    with pytest.raises(FileExistsError, match="already exists during import"):
        import_experiments(bundle, target)

    assert not (target / "run-a.json").exists()
    assert load_experiment("run-b", target)["report"] == _report("existing")


@pytest.mark.parametrize(
    "payload",
    [
        '{"bundle_schema_version":"2.0","experiments":[]}',
        '{"bundle_schema_version":"1.0","experiments":[]}',
        '{"bundle_schema_version":"1.0","experiments":[],"experiments":[]}',
        '{"bundle_schema_version":"1.0","experiments":[{"x":NaN}]}',
    ],
)
def test_import_rejects_invalid_bundle_json_and_schema(tmp_path, payload):
    from a_ai_evaluation.experiments import import_experiments

    bundle = tmp_path / "invalid.json"
    bundle.write_text(payload, encoding="utf-8")
    with pytest.raises(ValueError):
        import_experiments(bundle, tmp_path / "store")


def test_import_rejects_duplicate_ids_inside_bundle(tmp_path):
    from a_ai_evaluation.experiments import export_experiments, import_experiments

    source = tmp_path / "source"
    save_experiment(_report(), source, experiment_id="run-a")
    bundle = tmp_path / "bundle.json"
    export_experiments(["run-a"], source, bundle)
    data = json.loads(bundle.read_text(encoding="utf-8"))
    data["experiments"].append(data["experiments"][0])
    bundle.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="bundle experiment IDs must be unique"):
        import_experiments(bundle, tmp_path / "target")
    assert not (tmp_path / "target").exists()
