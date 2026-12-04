"""Read-only dashboard queries over the local dataset and experiment stores."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from .dataset_registry import list_registered_datasets
from .experiments import compare_experiments, list_experiments, load_experiment, rank_experiments
from .models import EvaluationResult
from .regression import detect_regressions


def _result_objects(record: dict[str, Any]) -> list[EvaluationResult]:
    raw_results = record["report"].get("results")
    if not isinstance(raw_results, list) or not raw_results:
        raise ValueError("experiment must contain a non-empty results list")
    results = []
    for item in raw_results:
        if not isinstance(item, dict):
            raise TypeError("experiment results must be objects")
        results.append(EvaluationResult(
            case_id=item["case_id"],
            provider=item["provider"],
            model=item["model"],
            passed=item["passed"],
            score=item["score"],
            response_text=item.get("response_text", ""),
            latency_ms=item["latency_ms"],
            checks=item.get("checks", {}),
            metrics=item.get("metrics", {}),
            error=item.get("error"),
        ))
    return results


def dashboard_overview(registry_dir: str | Path, experiment_store: str | Path) -> dict[str, Any]:
    """Return aggregate counts and the newest saved experiment; performs no writes."""
    datasets = list_registered_datasets(registry_dir)
    experiments = list_experiments(experiment_store)
    latest = None
    if experiments:
        record = experiments[0]
        report = record["report"]
        results = report.get("results", [])
        first = results[0] if results and isinstance(results[0], dict) else {}
        latest = {
            "experiment_id": record["experiment_id"],
            "created_at": record.get("created_at"),
            "provider": first.get("provider"),
            "model": first.get("model"),
            "summary": report.get("summary", {}),
        }
    return {
        "schema_version": "1.0",
        "dataset_count": len({item["dataset_id"] for item in datasets}),
        "dataset_version_count": len(datasets),
        "experiment_count": len(experiments),
        "latest_experiment": latest,
    }


def dashboard_datasets(registry_dir: str | Path) -> list[dict[str, Any]]:
    """List datasets grouped by ID, with immutable version metadata."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in list_registered_datasets(registry_dir):
        grouped[item["dataset_id"]].append({
            "version": item["version"],
            "fingerprint": item["fingerprint"],
            "case_count": item["case_count"],
        })
    return [
        {"dataset_id": dataset_id, "versions": sorted(versions, key=lambda x: x["version"])}
        for dataset_id, versions in sorted(grouped.items())
    ]


def dashboard_experiments(experiment_store: str | Path) -> list[dict[str, Any]]:
    """Return compact experiment rows suitable for a dashboard table."""
    rows = []
    for record in list_experiments(experiment_store):
        report = record["report"]
        results = report.get("results", [])
        identities = {
            (item.get("provider"), item.get("model"))
            for item in results if isinstance(item, dict)
        }
        provider, model = next(iter(identities)) if len(identities) == 1 else (None, None)
        rows.append({
            "experiment_id": record["experiment_id"],
            "created_at": record.get("created_at"),
            "provider": provider,
            "model": model,
            "dataset": record.get("dataset"),
            "summary": report.get("summary", {}),
        })
    return rows


def dashboard_compare(experiment_ids: list[str], experiment_store: str | Path) -> dict[str, Any]:
    """Compare selected saved experiments using the established comparison contract."""
    return compare_experiments(experiment_ids, experiment_store)


def dashboard_rank(
    experiment_ids: list[str],
    experiment_store: str | Path,
    *,
    weights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Rank selected saved experiments using transparent existing ranking rules."""
    return rank_experiments(experiment_ids, experiment_store, weights=weights)


def dashboard_regression(
    baseline_id: str,
    candidate_id: str,
    experiment_store: str | Path,
    *,
    max_pass_rate_drop: float = 0.0,
    max_mean_score_drop: float = 0.0,
    max_latency_increase_ratio: float = 0.0,
) -> dict[str, Any]:
    """Check two saved experiments for regression; requires matching dataset fingerprints."""
    baseline = load_experiment(baseline_id, experiment_store)
    candidate = load_experiment(candidate_id, experiment_store)
    baseline_dataset = baseline.get("dataset")
    candidate_dataset = candidate.get("dataset")
    if not isinstance(baseline_dataset, dict) or not isinstance(candidate_dataset, dict):
        raise ValueError("both experiments must include dataset provenance")  # noqa: TRY004
    if baseline_dataset.get("fingerprint") != candidate_dataset.get("fingerprint"):
        raise ValueError("experiments must use identical dataset content")
    report = detect_regressions(
        _result_objects(baseline),
        _result_objects(candidate),
        max_pass_rate_drop=max_pass_rate_drop,
        max_mean_score_drop=max_mean_score_drop,
        max_latency_increase_ratio=max_latency_increase_ratio,
    )
    report["dataset"] = {
        "baseline": baseline_dataset,
        "candidate": candidate_dataset,
    }
    report["experiments"] = {"baseline": baseline_id, "candidate": candidate_id}
    return report
