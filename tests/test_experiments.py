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
