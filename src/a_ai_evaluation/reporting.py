"""JSON report serialization."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import EvaluationResult


def build_report(results: list[EvaluationResult]) -> dict[str, Any]:
    total = len(results)
    passed = sum(result.passed for result in results)
    return {
        "schema_version": "1.0",
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "pass_rate": passed / total if total else 0.0,
            "mean_latency_ms": (
                sum(result.latency_ms for result in results) / total if total else 0.0
            ),
        },
        "results": [result.to_dict() for result in results],
    }


def write_json_report(results: list[EvaluationResult], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_report(results), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
