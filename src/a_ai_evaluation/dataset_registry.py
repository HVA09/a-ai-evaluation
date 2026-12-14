"""Immutable local registry for versioned evaluation datasets."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .dataset import DatasetSnapshot, compare_datasets, dataset_from_payload

_REGISTRY_SCHEMA = "1.0"
_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is not allowed: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _validate_label(value: str, name: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value) or value in {".", ".."}:
        raise ValueError(f"{name} must be 1-64 safe letters, digits, dots, underscores, or hyphens")
    return value


def _snapshot_payload(snapshot: DatasetSnapshot) -> dict[str, Any]:
    if not isinstance(snapshot, DatasetSnapshot):
        raise TypeError("snapshot must be a DatasetSnapshot")
    if snapshot.dataset_id is None or snapshot.version is None:
        raise ValueError("registry requires a versioned dataset with dataset_id and version")
    return {
        "schema_version": "1.0",
        "dataset_id": snapshot.dataset_id,
        "version": snapshot.version,
        "cases": [
            {
                "case_id": case.case_id,
                "prompt": case.prompt,
                "expected": case.expected,
                "tags": list(case.tags),
                "metadata": case.metadata,
            }
            for case in snapshot.cases
        ],
    }


def _record_path(store_dir: str | Path, dataset_id: str, version: str) -> Path:
    return Path(store_dir) / _validate_label(dataset_id, "dataset_id") / f"{_validate_label(version, 'version')}.json"


def register_dataset(
    snapshot: DatasetSnapshot,
    store_dir: str | Path,
) -> dict[str, Any]:
    """Register a new immutable dataset version; never replace an existing version."""
    payload = _snapshot_payload(snapshot)
    record = {
        "registry_schema_version": _REGISTRY_SCHEMA,
        "registered_at": datetime.now(UTC).isoformat(),
        "fingerprint": snapshot.fingerprint,
        "dataset": payload,
    }
    encoded = (json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    destination = _record_path(store_dir, snapshot.dataset_id, snapshot.version)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=".dataset-register-", suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(encoded)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.link(temporary_path, destination)
    except FileExistsError as exc:
        raise FileExistsError(
            f"dataset version already registered: {snapshot.dataset_id}@{snapshot.version}"
        ) from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return {
        "dataset_id": snapshot.dataset_id,
        "version": snapshot.version,
        "fingerprint": snapshot.fingerprint,
        "case_count": len(snapshot.cases),
        "registered_at": record["registered_at"],
    }


def load_registered_dataset(
    dataset_id: str,
    version: str,
    store_dir: str | Path,
) -> DatasetSnapshot:
    """Load a registered version and verify its stored content fingerprint."""
    path = _record_path(store_dir, dataset_id, version)
    try:
        record = json.loads(
            path.read_text(encoding="utf-8"),
            parse_constant=_reject_json_constant,
            object_pairs_hook=_unique_json_object,
        )
    except FileNotFoundError:
        raise FileNotFoundError(f"registered dataset not found: {dataset_id}@{version}") from None
    if not isinstance(record, dict) or record.get("registry_schema_version") != _REGISTRY_SCHEMA:
        raise ValueError(f"invalid registry record: {dataset_id}@{version}")
    if not isinstance(record.get("registered_at"), str) or not record["registered_at"]:
        raise ValueError("registry record has invalid registered_at")
    snapshot = dataset_from_payload(record.get("dataset"))
    if snapshot.dataset_id != dataset_id or snapshot.version != version:
        raise ValueError("registry record identity does not match its storage path")
    if record.get("fingerprint") != snapshot.fingerprint:
        raise ValueError(f"dataset fingerprint mismatch: {dataset_id}@{version}")
    return snapshot


def list_registered_datasets(store_dir: str | Path) -> list[dict[str, Any]]:
    """List registered dataset versions in deterministic dataset/version order."""
    root = Path(store_dir)
    if not root.exists():
        return []
    if not root.is_dir():
        raise NotADirectoryError(f"dataset registry is not a directory: {root}")
    entries = []
    for dataset_dir in sorted(root.iterdir()):
        if not dataset_dir.is_dir():
            raise ValueError(f"unexpected file in dataset registry: {dataset_dir.name}")
        dataset_id = _validate_label(dataset_dir.name, "dataset_id")
        for path in sorted(dataset_dir.glob("*.json")):
            version = _validate_label(path.stem, "version")
            snapshot = load_registered_dataset(dataset_id, version, root)
            entries.append({
                "dataset_id": dataset_id,
                "version": version,
                "fingerprint": snapshot.fingerprint,
                "case_count": len(snapshot.cases),
            })
    return entries


def diff_registered_datasets(
    dataset_id: str,
    before_version: str,
    after_version: str,
    store_dir: str | Path,
) -> dict[str, Any]:
    """Compare two immutable versions from the same registered dataset."""
    before = load_registered_dataset(dataset_id, before_version, store_dir)
    after = load_registered_dataset(dataset_id, after_version, store_dir)
    return compare_datasets(before, after)
