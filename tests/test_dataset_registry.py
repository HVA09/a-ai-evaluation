import json

import pytest

from a_ai_evaluation.dataset import DatasetSnapshot
from a_ai_evaluation.dataset_registry import (
    diff_registered_datasets,
    list_registered_datasets,
    load_registered_dataset,
    register_dataset,
)
from a_ai_evaluation.models import EvaluationCase


def _snapshot(version, cases=None, dataset_id="support"):
    values = cases if cases is not None else [EvaluationCase("greeting", "Say hello", "Hello")]
    return DatasetSnapshot(tuple(values), dataset_id, version)


def test_registry_round_trip_and_deterministic_listing(tmp_path):
    store = tmp_path / "registry"
    first = _snapshot("1.0")
    second = _snapshot("2.0", [
        EvaluationCase("greeting", "Say hello politely", "Hello"),
        EvaluationCase("farewell", "Say goodbye", "Goodbye"),
    ])
    saved_first = register_dataset(first, store)
    saved_second = register_dataset(second, store)

    assert saved_first["fingerprint"] == first.fingerprint
    assert load_registered_dataset("support", "1.0", store) == first
    assert [item["version"] for item in list_registered_datasets(store)] == ["1.0", "2.0"]
    assert saved_second["case_count"] == 2


def test_registry_versions_are_immutable_and_conflicts_do_not_change_content(tmp_path):
    store = tmp_path / "registry"
    original = _snapshot("1.0")
    register_dataset(original, store)

    with pytest.raises(FileExistsError, match="already registered"):
        register_dataset(_snapshot("1.0", [EvaluationCase("other", "different")]), store)

    assert load_registered_dataset("support", "1.0", store).fingerprint == original.fingerprint


def test_registry_diff_compares_registered_versions(tmp_path):
    store = tmp_path / "registry"
    register_dataset(_snapshot("1.0"), store)
    register_dataset(_snapshot("2.0", [
        EvaluationCase("greeting", "Say hello", "Hello"),
        EvaluationCase("farewell", "Say goodbye", "Goodbye"),
    ]), store)

    diff = diff_registered_datasets("support", "1.0", "2.0", store)
    assert diff["added"] == ["farewell"]
    assert diff["unchanged"] == ["greeting"]
    assert diff["removed"] == []
    assert diff["changed"] == []


def test_registry_rejects_unsafe_identity_and_legacy_datasets(tmp_path):
    with pytest.raises(ValueError, match="safe"):
        register_dataset(_snapshot("../outside"), tmp_path)
    with pytest.raises(ValueError, match="versioned dataset"):
        register_dataset(DatasetSnapshot((EvaluationCase("a", "hello"),)), tmp_path)


def test_registry_detects_tampered_content(tmp_path):
    store = tmp_path / "registry"
    register_dataset(_snapshot("1.0"), store)
    path = store / "support" / "1.0.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["dataset"]["cases"][0]["prompt"] = "tampered"
    path.write_text(json.dumps(record), encoding="utf-8")

    with pytest.raises(ValueError, match="fingerprint mismatch"):
        load_registered_dataset("support", "1.0", store)


def test_registry_reports_missing_versions_and_empty_store(tmp_path):
    store = tmp_path / "empty"
    assert list_registered_datasets(store) == []
    with pytest.raises(FileNotFoundError, match="not found"):
        load_registered_dataset("support", "1.0", store)


def test_registry_rejects_duplicate_json_keys(tmp_path):
    store = tmp_path / "registry"
    register_dataset(_snapshot("1.0"), store)
    path = store / "support" / "1.0.json"
    original = path.read_text(encoding="utf-8")
    path.write_text(original.replace(
        '"registry_schema_version": "1.0",',
        '"registry_schema_version": "1.0", "registry_schema_version": "1.0",',
    ), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate JSON object key"):
        load_registered_dataset("support", "1.0", store)
