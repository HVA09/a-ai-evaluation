"""End-to-end execution of immutable registered datasets into saved experiments."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .adapters import ModelAdapter
from .benchmark import run_benchmark
from .dataset_registry import load_registered_dataset
from .experiments import save_experiment
from .reporting import build_comparison_report, build_report
from .runner import EvaluationRunner


def run_registered_benchmark(
    adapters: Sequence[ModelAdapter],
    dataset_id: str,
    dataset_version: str,
    registry_dir: str | Path,
    experiment_store: str | Path,
    *,
    metadata: Mapping[str, Any] | None = None,
    experiment_ids: Mapping[str, str] | None = None,
    runner: EvaluationRunner | None = None,
) -> dict[str, Any]:
    """Run a registered dataset against adapters and save one experiment per adapter.

    All model execution and report construction completes before persistence starts.
    If a save fails, records successfully created by this invocation are removed.
    Adapter failures remain ordinary failed case results, consistent with
    :func:`run_benchmark`; they do not abort the remaining adapters.
    """
    if metadata is not None and not isinstance(metadata, Mapping):
        raise TypeError("metadata must be a mapping")
    caller_metadata = dict(metadata or {})
    if experiment_ids is not None and not isinstance(experiment_ids, Mapping):
        raise TypeError("experiment_ids must be a mapping")

    snapshot = load_registered_dataset(dataset_id, dataset_version, registry_dir)
    results_by_adapter = run_benchmark(adapters, snapshot.cases, runner=runner)
    if experiment_ids is not None:
        if any(not isinstance(key, str) for key in experiment_ids):
            raise TypeError("experiment_ids keys must be adapter identity strings")
        unknown = set(experiment_ids) - set(results_by_adapter)
        if unknown:
            raise ValueError(f"experiment_ids contains unknown adapter identities: {sorted(unknown)}")
        identifiers = list(experiment_ids.values())
        if any(not isinstance(value, str) or not value for value in identifiers):
            raise ValueError("experiment IDs must be non-empty strings")
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("experiment IDs must be unique")

    comparison = build_comparison_report(results_by_adapter, dataset=snapshot)
    prepared = []
    for identity, results in results_by_adapter.items():
        report = build_report(results, dataset=snapshot)
        adapter_metadata = {
            "benchmark": {"adapter": identity},
            "user": caller_metadata,
        }
        prepared.append((identity, report, adapter_metadata))

    created: list[str] = []
    records = []
    try:
        for identity, report, adapter_metadata in prepared:
            identifier = experiment_ids.get(identity) if experiment_ids is not None else None
            record = save_experiment(
                report,
                experiment_store,
                experiment_id=identifier,
                metadata=adapter_metadata,
            )
            records.append(record)
            created.append(record["experiment_id"])
    except Exception:
        store = Path(experiment_store)
        for identifier in created:
            (store / f"{identifier}.json").unlink(missing_ok=True)
        raise

    return {
        "dataset": snapshot.metadata(),
        "comparison": comparison,
        "experiments": [
            {
                "experiment_id": record["experiment_id"],
                "provider": record["report"]["results"][0]["provider"],
                "model": record["report"]["results"][0]["model"],
                "summary": record["report"]["summary"],
            }
            for record in records
        ],
    }
