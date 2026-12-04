"""Local, immutable-on-create storage for evaluation experiment reports."""

from __future__ import annotations

import json
import math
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


def compare_experiments(
    experiment_ids: list[str],
    store_dir: str | Path,
) -> dict[str, Any]:
    """Compare saved single-model runs on the same dataset content.

    Results remain in caller-supplied order; this function does not create a
    composite ranking or infer missing token/cost measurements.
    """
    if not isinstance(experiment_ids, list) or len(experiment_ids) < 2:
        raise ValueError("at least two experiment IDs are required")
    identifiers = [_validate_id(item) for item in experiment_ids]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("experiment IDs must be unique")

    records = [load_experiment(item, store_dir) for item in identifiers]
    dataset_records = [record.get("dataset") for record in records]
    if any(not isinstance(dataset, dict) for dataset in dataset_records):
        raise ValueError("all experiments must include dataset provenance")
    fingerprints = [dataset.get("fingerprint") for dataset in dataset_records]
    if any(not isinstance(value, str) or not value for value in fingerprints):
        raise ValueError("all experiments must include a dataset fingerprint")
    if len(set(fingerprints)) != 1:
        raise ValueError("experiments must use identical dataset content")

    comparisons = []
    expected_case_ids: list[str] | None = None
    for record in records:
        report = record["report"]
        summary = report.get("summary")
        results = report.get("results")
        if not isinstance(summary, dict) or not isinstance(results, list) or not results:
            raise ValueError("each experiment must contain a non-empty single-model report")
        case_ids = [item.get("case_id") for item in results if isinstance(item, dict)]
        if len(case_ids) != len(results) or any(
            not isinstance(case_id, str) or not case_id for case_id in case_ids
        ):
            raise ValueError("experiment results must contain valid case IDs")
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("experiment results must contain unique case IDs")
        if expected_case_ids is None:
            expected_case_ids = case_ids
        elif case_ids != expected_case_ids:
            raise ValueError("experiments must contain the same cases in the same order")
        identities = {
            (item.get("provider"), item.get("model"))
            for item in results
            if isinstance(item, dict)
        }
        if len(identities) != 1 or len(identities) == 0 or any(
            not isinstance(provider, str) or not isinstance(model, str)
            for provider, model in identities
        ):
            raise ValueError("each experiment must contain results for exactly one model")
        latencies = []
        for item in results:
            if (
                not isinstance(item, dict)
                or isinstance(item.get("latency_ms"), bool)
                or not isinstance(item.get("latency_ms"), (int, float))
            ):
                raise TypeError("experiment results must include numeric latency_ms values")
            if not math.isfinite(item["latency_ms"]) or item["latency_ms"] < 0:
                raise ValueError("latency_ms values must be finite and non-negative")
            latencies.append(item["latency_ms"])
        ordered = sorted(latencies)
        p50_rank = max(1, (50 * len(ordered) + 99) // 100)
        p95_rank = max(1, (95 * len(ordered) + 99) // 100)
        provider, model = next(iter(identities))
        comparisons.append({
            "experiment_id": record["experiment_id"],
            "created_at": record["created_at"],
            "provider": provider,
            "model": model,
            "summary": {
                "total": summary.get("total"),
                "passed": summary.get("passed"),
                "pass_rate": summary.get("pass_rate"),
                "mean_score": summary.get("mean_score"),
                "mean_latency_ms": summary.get("mean_latency_ms"),
                "latency_p50_ms": ordered[p50_rank - 1],
                "latency_p95_ms": ordered[p95_rank - 1],
                "input_tokens_total": summary.get("input_tokens_total"),
                "output_tokens_total": summary.get("output_tokens_total"),
                "estimated_cost_total": summary.get("estimated_cost_total"),
            },
        })
    return {
        "schema_version": "1.0",
        "report_type": "historical_experiment_comparison",
        "dataset": dataset_records[0],
        "comparisons": comparisons,
    }



def rank_experiments(
    experiment_ids: list[str],
    store_dir: str | Path,
    *,
    weights: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Rank saved runs with transparent min-max normalization.

    Quality is maximized using pass rate; latency and known estimated cost
    are minimized. Cost is excluded unless every run has a known total.
    Remaining weights are renormalized when a criterion is unavailable.
    """
    comparison = compare_experiments(experiment_ids, store_dir)
    requested_weights = dict(
        {"quality": 0.5, "speed": 0.3, "cost": 0.2} if weights is None else weights
    )
    allowed = {"quality", "speed", "cost"}
    if not requested_weights or set(requested_weights) - allowed:
        raise ValueError("weights must contain quality, speed, and/or cost only")
    for name, value in requested_weights.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{name} weight must be numeric")
        if not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} weight must be finite and non-negative")
    if sum(requested_weights.values()) <= 0:
        raise ValueError("at least one weight must be greater than zero")
    if (
        not any(requested_weights.get(name, 0) > 0 for name in ("quality", "speed"))
        and not all(
            item["summary"].get("estimated_cost_total") is not None
            for item in comparison["comparisons"]
        )
    ):
        raise ValueError("cost-only ranking requires known cost for every experiment")

    summaries = [item["summary"] for item in comparison["comparisons"]]
    metric_values: dict[str, list[float]] = {
        "quality": [],
        "speed": [],
        "cost": [],
    }
    for summary in summaries:
        for criterion, field in (
            ("quality", "pass_rate"),
            ("speed", "mean_latency_ms"),
            ("cost", "estimated_cost_total"),
        ):
            value = summary.get(field)
            if criterion == "cost" and value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"all experiments must include a numeric {field}")
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{field} must be finite and non-negative")
            if criterion == "quality" and value > 1:
                raise ValueError("pass_rate must be between 0 and 1")
            metric_values[criterion].append(float(value))

    active = ["quality", "speed"]
    cost_complete = all(item["summary"].get("estimated_cost_total") is not None
                        for item in comparison["comparisons"])
    if cost_complete and requested_weights.get("cost", 0) > 0:
        active.append("cost")
    active_weights = {name: requested_weights.get(name, 0.0) for name in active}
    weight_total = sum(active_weights.values())
    if weight_total <= 0:
        raise ValueError("active ranking criteria must have positive combined weight")
    active_weights = {name: value / weight_total for name, value in active_weights.items()}

    normalized: dict[str, list[float]] = {}
    for criterion in active:
        values = metric_values[criterion]
        low, high = min(values), max(values)
        if high == low:
            normalized[criterion] = [1.0] * len(values)
        elif criterion == "quality":
            normalized[criterion] = [(value - low) / (high - low) for value in values]
        else:
            normalized[criterion] = [(high - value) / (high - low) for value in values]

    ranked = []
    for index, item in enumerate(comparison["comparisons"]):
        component_scores = {
            name: normalized[name][index] for name in active
        }
        score = sum(active_weights[name] * component_scores[name] for name in active)
        ranked.append({
            "experiment_id": item["experiment_id"],
            "provider": item["provider"],
            "model": item["model"],
            "score": score,
            "components": component_scores,
            "metrics": item["summary"],
        })
    ranked.sort(key=lambda item: -item["score"])
    for position, item in enumerate(ranked, start=1):
        item["rank"] = position

    return {
        "schema_version": "1.0",
        "report_type": "historical_experiment_ranking",
        "dataset": comparison["dataset"],
        "criteria": active,
        "weights": active_weights,
        "cost_excluded_reason": (
            None if "cost" in active
            else "Estimated cost is unknown for at least one experiment or has zero requested weight"
        ),
        "ranking": ranked,
        "method": "min-max normalization; quality maximized; latency and cost minimized",
    }



def _reject_json_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant is not allowed: {value}")


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key: {key}")
        result[key] = value
    return result


def _read_strict_json(path: str | Path) -> Any:
    return json.loads(
        Path(path).read_text(encoding="utf-8"),
        parse_constant=_reject_json_constant,
        object_pairs_hook=_unique_json_object,
    )


def _validate_import_record(record: Any) -> dict[str, Any]:
    if not isinstance(record, dict) or record.get("record_schema_version") != _RECORD_SCHEMA:
        raise ValueError("bundle contains an invalid or unsupported experiment record")
    identifier = _validate_id(record.get("experiment_id"))
    if not isinstance(record.get("created_at"), str) or not record["created_at"]:
        raise ValueError(f"experiment {identifier} has an invalid created_at")
    if not isinstance(record.get("metadata"), dict):
        raise ValueError(f"experiment {identifier} metadata must be an object")
    report = record.get("report")
    if not isinstance(report, dict) or not isinstance(report.get("schema_version"), str):
        raise ValueError(f"experiment {identifier} report must be an object with schema_version")
    if record.get("dataset") != report.get("dataset"):
        raise ValueError(f"experiment {identifier} dataset provenance does not match its report")
    # Ensure every field is valid finite JSON and detach it from caller-owned objects.
    return _json_copy(record, f"experiment {identifier}")


def export_experiments(
    experiment_ids: list[str],
    store_dir: str | Path,
    output_path: str | Path,
) -> dict[str, Any]:
    """Export selected saved experiments to a portable JSON bundle without overwriting files."""
    if not isinstance(experiment_ids, list) or not experiment_ids:
        raise ValueError("at least one experiment ID is required")
    identifiers = [_validate_id(item) for item in experiment_ids]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("experiment IDs must be unique")
    records = [_validate_import_record(load_experiment(item, store_dir)) for item in identifiers]
    bundle = {
        "bundle_schema_version": "1.0",
        "exported_at": datetime.now(UTC).isoformat(),
        "experiments": records,
    }
    payload = (json.dumps(bundle, indent=2, ensure_ascii=False, allow_nan=False) + "\\n").encode("utf-8")
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=destination.parent, prefix=".a-eval-export-", suffix=".tmp", delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(payload)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.link(temporary_path, destination)
    except FileExistsError as exc:
        raise FileExistsError(f"export file already exists: {destination}") from exc
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    return {
        "bundle_schema_version": bundle["bundle_schema_version"],
        "output_path": str(destination),
        "experiment_ids": identifiers,
        "count": len(records),
    }


def import_experiments(
    bundle_path: str | Path,
    store_dir: str | Path,
) -> list[str]:
    """Import a validated bundle without overwriting records; roll back on publication failure."""
    bundle = _read_strict_json(bundle_path)
    if not isinstance(bundle, dict) or bundle.get("bundle_schema_version") != "1.0":
        raise ValueError("invalid or unsupported experiment bundle")
    records = bundle.get("experiments")
    if not isinstance(records, list) or not records:
        raise ValueError("experiment bundle must contain at least one record")
    validated = [_validate_import_record(record) for record in records]
    identifiers = [record["experiment_id"] for record in validated]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("bundle experiment IDs must be unique")

    directory = Path(store_dir)
    directory.mkdir(parents=True, exist_ok=True)
    created_paths: list[Path] = []
    temporary_paths: list[Path] = []
    try:
        for record in validated:
            destination = directory / f"{record['experiment_id']}.json"
            payload = (json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\\n").encode("utf-8")
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=directory, prefix=".experiment-import-", suffix=".tmp", delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary_paths.append(temporary_path)
                temporary.write(payload)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.link(temporary_path, destination)
            created_paths.append(destination)
        return identifiers
    except FileExistsError as exc:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise FileExistsError(
            f"experiment already exists during import: {exc.filename or exc}"
        ) from exc
    except Exception:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    finally:
        for path in temporary_paths:
            path.unlink(missing_ok=True)
