"""Baseline-versus-candidate regression checks for evaluation runs."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from .dataset import DatasetSnapshot
from .models import EvaluationResult


def _threshold(name: str, value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return float(value)


def detect_regressions(
    baseline: Sequence[EvaluationResult],
    candidate: Sequence[EvaluationResult],
    *,
    max_pass_rate_drop: float = 0.0,
    max_mean_score_drop: float = 0.0,
    max_latency_increase_ratio: float = 0.0,
    baseline_dataset: DatasetSnapshot | None = None,
    candidate_dataset: DatasetSnapshot | None = None,
) -> dict[str, Any]:
    """Compare aligned runs and report quality or latency regressions.

    When dataset snapshots are supplied, both are required and must have the
    same content fingerprint. This prevents attributing changes in test inputs
    to a model/runtime regression. Thresholds are tolerated changes, not
    statistical significance tests.
    """
    pass_threshold = _threshold("max_pass_rate_drop", max_pass_rate_drop)
    score_threshold = _threshold("max_mean_score_drop", max_mean_score_drop)
    latency_threshold = _threshold("max_latency_increase_ratio", max_latency_increase_ratio)

    if (baseline_dataset is None) != (candidate_dataset is None):
        raise ValueError("baseline_dataset and candidate_dataset must be provided together")
    dataset_metadata = None
    if baseline_dataset is not None and candidate_dataset is not None:
        if not isinstance(baseline_dataset, DatasetSnapshot) or not isinstance(
            candidate_dataset, DatasetSnapshot
        ):
            raise TypeError("dataset provenance values must be DatasetSnapshot instances")
        if baseline_dataset.fingerprint != candidate_dataset.fingerprint:
            raise ValueError("baseline and candidate datasets must have identical fingerprints")
        dataset_metadata = {
            "baseline": baseline_dataset.metadata(),
            "candidate": candidate_dataset.metadata(),
        }

    old = list(baseline)
    new = list(candidate)
    if not old or not new:
        raise ValueError("baseline and candidate runs must both contain results")
    if any(not isinstance(item, EvaluationResult) for item in (*old, *new)):
        raise TypeError("baseline and candidate must contain EvaluationResult values")

    old_ids = [result.case_id for result in old]
    new_ids = [result.case_id for result in new]
    if len(old_ids) != len(set(old_ids)) or len(new_ids) != len(set(new_ids)):
        raise ValueError("baseline and candidate case IDs must be unique")
    if old_ids != new_ids:
        raise ValueError("baseline and candidate must contain the same case IDs in the same order")
    if baseline_dataset is not None:
        dataset_ids = [case.case_id for case in baseline_dataset.cases]
        if old_ids != dataset_ids:
            raise ValueError("result case IDs must match the supplied dataset in the same order")

    case_regressions: list[dict[str, object]] = []
    for before, after in zip(old, new, strict=True):
        if before.passed and not after.passed:
            case_regressions.append({
                "case_id": before.case_id,
                "type": "pass_to_fail",
                "baseline_score": before.score,
                "candidate_score": after.score,
            })
        elif before.score - after.score > score_threshold:
            case_regressions.append({
                "case_id": before.case_id,
                "type": "score_drop",
                "baseline_score": before.score,
                "candidate_score": after.score,
            })

        allowed_latency = before.latency_ms * (1.0 + latency_threshold)
        if after.latency_ms > allowed_latency:
            case_regressions.append({
                "case_id": before.case_id,
                "type": "latency_increase",
                "baseline_latency_ms": before.latency_ms,
                "candidate_latency_ms": after.latency_ms,
            })

    count = len(old)
    baseline_pass_rate = sum(item.passed for item in old) / count
    candidate_pass_rate = sum(item.passed for item in new) / count
    baseline_mean_score = sum(item.score for item in old) / count
    candidate_mean_score = sum(item.score for item in new) / count
    baseline_mean_latency = sum(item.latency_ms for item in old) / count
    candidate_mean_latency = sum(item.latency_ms for item in new) / count

    pass_rate_drop = baseline_pass_rate - candidate_pass_rate
    mean_score_drop = baseline_mean_score - candidate_mean_score
    latency_increase_ratio = (
        candidate_mean_latency / baseline_mean_latency - 1.0
        if baseline_mean_latency > 0
        else (0.0 if candidate_mean_latency == 0 else None)
    )
    latency_regressed = (
        candidate_mean_latency > 0
        if baseline_mean_latency == 0
        else latency_increase_ratio > latency_threshold
    )
    summary = {
        "case_count": count,
        "baseline_pass_rate": baseline_pass_rate,
        "candidate_pass_rate": candidate_pass_rate,
        "pass_rate_drop": pass_rate_drop,
        "baseline_mean_score": baseline_mean_score,
        "candidate_mean_score": candidate_mean_score,
        "mean_score_drop": mean_score_drop,
        "baseline_mean_latency_ms": baseline_mean_latency,
        "candidate_mean_latency_ms": candidate_mean_latency,
        "latency_increase_ratio": latency_increase_ratio,
    }
    aggregate_regressions = []
    if pass_rate_drop > pass_threshold:
        aggregate_regressions.append("pass_rate_drop")
    if mean_score_drop > score_threshold:
        aggregate_regressions.append("mean_score_drop")
    if latency_regressed:
        aggregate_regressions.append("mean_latency_increase")

    report = {
        "schema_version": "1.0",
        "report_type": "regression_comparison",
        "regressed": bool(aggregate_regressions or case_regressions),
        "aggregate_regressions": aggregate_regressions,
        "case_regressions": case_regressions,
        "summary": summary,
    }
    if dataset_metadata is not None:
        report["dataset"] = dataset_metadata
    return report
