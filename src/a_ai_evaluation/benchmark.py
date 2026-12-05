"""Run the same deterministic evaluation cases across multiple model adapters."""

from __future__ import annotations

from collections.abc import Sequence

from .adapters import ModelAdapter
from .models import EvaluationCase, EvaluationResult
from .runner import EvaluationRunner


def run_benchmark(
    adapters: Sequence[ModelAdapter],
    cases: Sequence[EvaluationCase],
    *,
    runner: EvaluationRunner | None = None,
) -> dict[str, list[EvaluationResult]]:
    """Run each case against each adapter, preserving input order.

    Results are keyed by provider/model. Duplicate identities and case IDs are rejected.
    """
    if not adapters:
        raise ValueError("at least one adapter is required")
    if not cases:
        raise ValueError("at least one evaluation case is required")

    case_list = list(cases)
    case_ids = [case.case_id for case in case_list]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("case IDs must be unique within a benchmark")

    identities: list[str] = []
    for adapter in adapters:
        provider, model = adapter.provider, adapter.model
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("adapter provider must be a non-empty string")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("adapter model must be a non-empty string")
        identities.append(f"{provider}/{model}")
    if len(identities) != len(set(identities)):
        raise ValueError("adapter provider/model identities must be unique")

    evaluation_runner = runner or EvaluationRunner()
    return {
        identity: evaluation_runner.run(adapter, case_list)
        for identity, adapter in zip(identities, adapters, strict=True)
    }
