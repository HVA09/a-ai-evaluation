"""JSON report serialization with explicit unknown-usage accounting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import EvaluationResult


def _usage_summary(results: list[EvaluationResult], metric: str) -> dict[str, int | float | None]:
    values = [result.metrics.get(metric) for result in results]
    known = [value for value in values if value is not None]
    complete = bool(values) and len(known) == len(values)
    return {
        f"{metric}_known": len(known),
        f"{metric}_total": sum(known) if complete else None,
    }


def build_report(results: list[EvaluationResult]) -> dict[str, Any]:
    total = len(results)
    passed = sum(result.passed for result in results)
    summary: dict[str, Any] = {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": passed / total if total else 0.0,
        "mean_latency_ms": (
            sum(result.latency_ms for result in results) / total if total else 0.0
        ),
    }
    for metric in ("input_tokens", "output_tokens", "estimated_cost"):
        summary.update(_usage_summary(results, metric))

    return {
        "schema_version": "1.0",
        "summary": summary,
        "results": [result.to_dict() for result in results],
    }


def write_json_report(results: list[EvaluationResult], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(build_report(results), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path
