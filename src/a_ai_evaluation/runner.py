"""Evaluation orchestration with explicit, deterministic checks."""

from __future__ import annotations

from collections.abc import Mapping

from .adapters import ModelAdapter
from .models import EvaluationCase, EvaluationResult
from .scoring import DEFAULT_CHECKS, Check


class EvaluationRunner:
    """Run cases against one adapter and produce serializable results."""

    def __init__(self, checks: Mapping[str, Check] | None = None) -> None:
        self.checks = dict(checks if checks is not None else DEFAULT_CHECKS)

    def run_case(self, adapter: ModelAdapter, case: EvaluationCase) -> EvaluationResult:
        try:
            response = adapter.generate(case)
            outcomes = {name: check(case, response) for name, check in self.checks.items()}
            passed = all(outcomes.values()) if outcomes else True
            score = sum(outcomes.values()) / len(outcomes) if outcomes else 1.0
            return EvaluationResult(
                case_id=case.case_id,
                provider=response.provider,
                model=response.model,
                passed=passed,
                score=score,
                response_text=response.text,
                latency_ms=response.latency_ms,
                checks=outcomes,
                metrics={
                    "input_tokens": response.input_tokens,
                    "output_tokens": response.output_tokens,
                    "estimated_cost": response.estimated_cost,
                },
            )
        except Exception as exc:  # noqa: BLE001 - adapter failures become evaluation results.
            return EvaluationResult(
                case_id=case.case_id,
                provider=adapter.provider,
                model=adapter.model,
                passed=False,
                score=0.0,
                response_text="",
                latency_ms=0.0,
                checks={name: False for name in self.checks},
                error=f"{type(exc).__name__}: {exc}",
            )

    def run(self, adapter: ModelAdapter, cases: list[EvaluationCase]) -> list[EvaluationResult]:
        """Run cases in input order; parallelism is deliberately out of scope for v0.1."""
        return [self.run_case(adapter, case) for case in cases]
