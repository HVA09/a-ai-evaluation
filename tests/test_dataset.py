import pytest

from a_ai_evaluation.dataset import (
    DatasetSnapshot,
    compare_datasets,
    dataset_fingerprint,
    dataset_from_payload,
    load_dataset,
)
from a_ai_evaluation.models import EvaluationCase, EvaluationResult
from a_ai_evaluation.reporting import build_report


def _case(case_id, prompt, expected=None, tags=(), metadata=None):
    return EvaluationCase(case_id, prompt, expected, tuple(tags), metadata or {})


def test_fingerprint_is_stable_and_sensitive_to_content_but_not_mapping_order():
    first = _case("a", "hello", metadata={"x": 1, "y": 2})
    reordered = _case("a", "hello", metadata={"y": 2, "x": 1})
    changed = _case("a", "hello!", metadata={"x": 1, "y": 2})
    assert dataset_fingerprint([first]) == dataset_fingerprint([reordered])
    assert dataset_fingerprint([first]) != dataset_fingerprint([changed])


def test_legacy_array_and_versioned_envelope_are_supported():
    legacy = dataset_from_payload([{"case_id": "a", "prompt": "hello"}])
    versioned = dataset_from_payload({
        "schema_version": "1.0", "dataset_id": "support", "version": "2.1",
        "cases": [{"case_id": "a", "prompt": "hello"}],
    })
    assert legacy.dataset_id is None
    assert versioned.metadata()["dataset_id"] == "support"
    assert versioned.metadata()["version"] == "2.1"
    assert legacy.fingerprint == versioned.fingerprint


def test_dataset_rejects_duplicate_ids_and_partial_version_identity():
    with pytest.raises(ValueError, match="unique"):
        DatasetSnapshot((_case("same", "a"), _case("same", "b")))
    with pytest.raises(ValueError, match="provided together"):
        DatasetSnapshot((_case("a", "a"),), dataset_id="support")


def test_dataset_diff_reports_added_removed_changed_and_unchanged():
    before = DatasetSnapshot((_case("keep", "same"), _case("edit", "old"), _case("remove", "gone")), "suite", "1")
    after = DatasetSnapshot((_case("keep", "same"), _case("edit", "new"), _case("add", "new")), "suite", "2")
    diff = compare_datasets(before, after)
    assert diff["added"] == ["add"]
    assert diff["removed"] == ["remove"]
    assert diff["changed"] == ["edit"]
    assert diff["unchanged"] == ["keep"]
    assert diff["before"]["fingerprint"] != diff["after"]["fingerprint"]


def test_versioned_dataset_can_be_loaded_from_disk(tmp_path):
    path = tmp_path / "dataset.json"
    path.write_text(
        '{"schema_version":"1.0","dataset_id":"qa","version":"1",'
        '"cases":[{"case_id":"a","prompt":"hello"}]}',
        encoding="utf-8",
    )
    assert load_dataset(path).metadata()["case_count"] == 1


def test_report_can_embed_dataset_provenance_without_changing_schema_version():
    dataset = DatasetSnapshot((_case("a", "hello"),), "qa", "1")
    result = EvaluationResult("a", "fake", "v1", True, 1.0, "ok", 1.0, {})
    report = build_report([result], dataset=dataset)
    assert report["schema_version"] == "1.0"
    assert report["dataset"] == dataset.metadata()


def test_report_rejects_dataset_provenance_when_case_order_does_not_match():
    dataset = DatasetSnapshot((_case("a", "hello"), _case("b", "world")), "qa", "1")
    results = [EvaluationResult("b", "fake", "v1", True, 1.0, "ok", 1.0, {})]
    with pytest.raises(ValueError, match="same order"):
        build_report(results, dataset=dataset)

def test_dataset_fingerprint_rejects_non_finite_metadata():
    with pytest.raises(TypeError, match="JSON-serializable"):
        dataset_fingerprint([_case("a", "hello", metadata={"score": float("nan")})])
