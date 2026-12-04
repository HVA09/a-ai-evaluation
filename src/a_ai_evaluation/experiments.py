"""Local, immutable-on-create storage for evaluation experiment reports."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_EXPERIMENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_RECORD_SCHEMA = "1.0"


def _validate_id(experiment_id: str) -> str:
    if not isinstance(experiment_id, str) or not _EXPERIMENT_ID.fullmatch(experiment_id):
        raise ValueError(
            "experiment_id must be 1-128 characters: letters, digits, dot, underscore, hyphen"
        )
    if experiment_id in {".", ".."}:
        raise ValueError("experiment_id is not a valid identifier")
    return experiment_id


def _json_copy(value: Any, name: str) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{name} must contain finite JSON-serializable values") from exc


def save_experiment(
    report: Mapping[str, Any],
    store_dir: str | Path,
    *,
    experiment_id: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a report as a new JSON record; existing experiment IDs are never overwritten."""
    if not isinstance(report, Mapping):
        raise TypeError("report must be a mapping")
    report_data = _json_copy(report, "report")
    if not isinstance(report_data, dict):
        raise TypeError("report must serialize to a JSON object")
    if "schema_version" not in report_data:
        raise ValueError("report must include schema_version")
    if metadata is not None and not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    metadata_data = _json_copy(metadata or {}, "metadata")
    if not isinstance(metadata_data, dict):
        raise TypeError("metadata must serialize to a JSON object")

    identifier = _validate_id(experiment_id if experiment_id is not None else uuid4().hex)
    record = {
        "record_schema_version": _RECORD_SCHEMA,
        "experiment_id": identifier,
        "created_at": datetime.now(UTC).isoformat(),
        "metadata": metadata_data,
        "dataset": report_data.get("dataset"),
        "report": report_data,
    }
    payload = (json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode(
        "utf-8"
    )

    directory = Path(store_dir)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{identifier}.json"
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=directory, prefix=".experiment-", suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        # Hard-link creation is atomic and fails rather than replacing an existing record.
        os.link(temporary_path, destination)
    except FileExistsError as exc:
        raise FileExistsError(f"experiment already exists: {identifier}") from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return record


def load_experiment(experiment_id: str, store_dir: str | Path) -> dict[str, Any]:
    """Load one experiment record by its exact ID."""
    identifier = _validate_id(experiment_id)
    path = Path(store_dir) / f"{identifier}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError(f"experiment not found: {identifier}") from None
    if not isinstance(record, dict) or record.get("record_schema_version") != _RECORD_SCHEMA:
        raise ValueError(f"invalid or unsupported experiment record: {identifier}")
    if record.get("experiment_id") != identifier or not isinstance(record.get("report"), dict):
        raise ValueError(f"invalid experiment record: {identifier}")
    return record


def list_experiments(store_dir: str | Path) -> list[dict[str, Any]]:
    """List valid experiment records newest first; an absent store is an empty history."""
    directory = Path(store_dir)
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise NotADirectoryError(f"experiment store is not a directory: {directory}")
    records = []
    for path in directory.glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(record, dict)
            or record.get("record_schema_version") != _RECORD_SCHEMA
            or not isinstance(record.get("experiment_id"), str)
            or path.name != f"{record['experiment_id']}.json"
            or not isinstance(record.get("report"), dict)
        ):
            raise ValueError(f"invalid experiment record: {path.name}")
        _validate_id(record["experiment_id"])
        records.append(record)
    return sorted(
        records,
        key=lambda item: (item.get("created_at", ""), item["experiment_id"]),
        reverse=True,
    )
