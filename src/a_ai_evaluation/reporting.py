"""JSON report serialization with explicit unknown-usage accounting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .dataset import DatasetSnapshot
from .models import EvaluationResult


def _usage_summary(results: list[EvaluationResult], metric: str) -> dict[str, int | float | None]:
    values = [result.metrics.get(metric) for result in results]
    known = [value for value in values if value is not None]
    complete = bool(values) and len(known) == len(values)
    return {f"{metric}_known": len(known), f"{metric}_total": sum(known) if complete else None}


def _latency_percentile(results: list[EvaluationResult], percentile: int) -> float:
    """Return nearest-rank percentile; empty input has no measured latency."""
    if not results:
        return 0.0
    values = sorted(result.latency_ms for result in results)
    rank = max(1, (percentile * len(values) + 99) // 100)
    return values[rank - 1]


def _attach_dataset(report: dict[str, Any], dataset: DatasetSnapshot | None) -> None:
    if dataset is None:
        return
    if not isinstance(dataset, DatasetSnapshot):
        raise TypeError("dataset must be a DatasetSnapshot")
    report_case_ids = report.get("case_ids")
    if report_case_ids is None:
        report_case_ids = [item["case_id"] for item in report.get("results", [])]
    dataset_case_ids = [case.case_id for case in dataset.cases]
    if report_case_ids != dataset_case_ids:
        raise ValueError("report results must match dataset case IDs in the same order")
    report["dataset"] = dataset.metadata()


def build_report(results: list[EvaluationResult], *, dataset: DatasetSnapshot | None = None) -> dict[str, Any]:
    total = len(results)
    passed = sum(result.passed for result in results)
    summary: dict[str, Any] = {
        "total": total, "passed": passed, "failed": total - passed,
        "pass_rate": passed / total if total else 0.0,
        "mean_score": sum(result.score for result in results) / total if total else 0.0,
        "mean_latency_ms": sum(result.latency_ms for result in results) / total if total else 0.0,
    }
    for metric in ("input_tokens", "output_tokens", "estimated_cost"):
        summary.update(_usage_summary(results, metric))
    report = {"schema_version": "1.0", "summary": summary, "results": [r.to_dict() for r in results]}
    _attach_dataset(report, dataset)
    return report


def build_comparison_report(results_by_adapter: dict[str, list[EvaluationResult]], *, dataset: DatasetSnapshot | None = None) -> dict[str, Any]:
    """Build a side-by-side report, requiring identical case ordering per adapter."""
    if not results_by_adapter:
        raise ValueError("at least one adapter result set is required")
    expected_case_ids: list[str] | None = None
    reports: dict[str, dict[str, Any]] = {}
    comparisons: list[dict[str, Any]] = []
    results_by_case: dict[str, dict[str, dict[str, Any]]] = {}
    for adapter, results in results_by_adapter.items():
        if not isinstance(adapter, str) or not adapter.strip():
            raise ValueError("adapter labels must be non-empty strings")
        case_ids = [result.case_id for result in results]
        if len(case_ids) != len(set(case_ids)):
            raise ValueError(f"duplicate case IDs for adapter {adapter}")
        if expected_case_ids is None:
            expected_case_ids = case_ids
        elif case_ids != expected_case_ids:
            raise ValueError("all adapters must be evaluated on the same cases in the same order")
        report = build_report(results)
        summary = dict(report["summary"])
        summary["latency_p50_ms"] = _latency_percentile(results, 50)
        summary["latency_p95_ms"] = _latency_percentile(results, 95)
        report["summary"] = summary
        reports[adapter] = report
        comparisons.append({"adapter": adapter, "summary": summary})
        for result in results:
            results_by_case.setdefault(result.case_id, {})[adapter] = {
                "passed": result.passed, "score": result.score,
                "latency_ms": result.latency_ms, "error": result.error,
            }
    case_comparisons = [
        {"case_id": case_id, "adapters": results_by_case[case_id]}
        for case_id in (expected_case_ids or [])
    ]
    report = {
        "schema_version": "1.0", "report_type": "benchmark_comparison",
        "case_ids": expected_case_ids or [], "comparisons": comparisons,
        "case_comparisons": case_comparisons, "reports": reports,
    }
    _attach_dataset(report, dataset)
    if dataset is not None:
        for adapter_report in reports.values():
            adapter_report["dataset"] = dataset.metadata()
    return report


def write_json_report(results: list[EvaluationResult], destination: str | Path, *, dataset: DatasetSnapshot | None = None) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_report(results, dataset=dataset), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def write_comparison_report(results_by_adapter: dict[str, list[EvaluationResult]], destination: str | Path, *, dataset: DatasetSnapshot | None = None) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = build_comparison_report(results_by_adapter, dataset=dataset)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
