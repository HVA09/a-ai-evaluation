"""Versioned evaluation datasets, stable fingerprints, and structural diffs."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import EvaluationCase


def _case_payload(case: EvaluationCase) -> dict[str, Any]:
    return {
        "case_id": case.case_id,
        "prompt": case.prompt,
        "expected": case.expected,
        "tags": list(case.tags),
        "metadata": case.metadata,
    }


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TypeError("dataset content must contain JSON-serializable values") from exc


def dataset_fingerprint(cases: list[EvaluationCase] | tuple[EvaluationCase, ...]) -> str:
    """Return a SHA-256 fingerprint of ordered case content (excluding dataset labels)."""
    case_ids = [case.case_id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("dataset case IDs must be unique")
    payload = [_case_payload(case) for case in cases]
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class DatasetSnapshot:
    """An immutable view of dataset identity, version, cases, and content fingerprint."""

    cases: tuple[EvaluationCase, ...]
    dataset_id: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.cases, tuple) or any(
            not isinstance(case, EvaluationCase) for case in self.cases
        ):
            raise TypeError("cases must be a tuple of EvaluationCase values")
        dataset_fingerprint(self.cases)
        for name in ("dataset_id", "version"):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string when provided")
        if (self.dataset_id is None) != (self.version is None):
            raise ValueError("dataset_id and version must be provided together")

    @property
    def fingerprint(self) -> str:
        return dataset_fingerprint(self.cases)

    def metadata(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id,
            "version": self.version,
            "fingerprint": self.fingerprint,
            "case_count": len(self.cases),
        }


def _case_from_mapping(item: Any, index: int) -> EvaluationCase:
    if not isinstance(item, dict):
        raise TypeError(f"Case at index {index} must be an object")
    return EvaluationCase(
        case_id=item["case_id"],
        prompt=item["prompt"],
        expected=item.get("expected"),
        tags=tuple(item.get("tags", [])),
        metadata=item.get("metadata", {}),
    )


def dataset_from_payload(payload: Any) -> DatasetSnapshot:
    """Parse either the legacy JSON-array format or the versioned envelope."""
    if isinstance(payload, list):
        raw_cases = payload
        dataset_id = version = None
    elif isinstance(payload, dict):
        if payload.get("schema_version") != "1.0":
            raise ValueError("versioned dataset schema_version must be '1.0'")
        dataset_id = payload.get("dataset_id")
        version = payload.get("version")
        raw_cases = payload.get("cases")
        if not isinstance(raw_cases, list):
            raise TypeError("Versioned dataset 'cases' must be a JSON array")
    else:
        raise TypeError("Dataset root must be a JSON array or versioned object")

    cases = tuple(_case_from_mapping(item, index) for index, item in enumerate(raw_cases))
    return DatasetSnapshot(cases=cases, dataset_id=dataset_id, version=version)


def load_dataset(path: str | Path) -> DatasetSnapshot:
    """Load a legacy or versioned dataset from a UTF-8 JSON file."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return dataset_from_payload(payload)


def compare_datasets(before: DatasetSnapshot, after: DatasetSnapshot) -> dict[str, Any]:
    """Describe added, removed, and content-changed cases between two snapshots."""
    if not isinstance(before, DatasetSnapshot) or not isinstance(after, DatasetSnapshot):
        raise TypeError("before and after must be DatasetSnapshot values")
    if (
        before.dataset_id is not None
        and after.dataset_id is not None
        and before.dataset_id != after.dataset_id
    ):
        raise ValueError("cannot compare snapshots from different dataset_id values")

    old = {case.case_id: _canonical_json(_case_payload(case)) for case in before.cases}
    new = {case.case_id: _canonical_json(_case_payload(case)) for case in after.cases}
    return {
        "dataset_id": after.dataset_id or before.dataset_id,
        "before": before.metadata(),
        "after": after.metadata(),
        "added": [case_id for case_id in new if case_id not in old],
        "removed": [case_id for case_id in old if case_id not in new],
        "changed": [
            case_id for case_id in new if case_id in old and new[case_id] != old[case_id]
        ],
        "unchanged": [
            case_id for case_id in new if case_id in old and new[case_id] == old[case_id]
        ],
    }
