"""Stable, provider-neutral data contracts for evaluation."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any


def _require_non_negative_finite(name: str, value: float) -> None:
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    """A single versionable evaluation input."""

    case_id: str
    prompt: str
    expected: str | None = None
    tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.case_id.strip():
            raise ValueError("case_id must not be empty")
        if not self.prompt.strip():
            raise ValueError("prompt must not be empty")


@dataclass(frozen=True, slots=True)
class ModelResponse:
    """Output returned by an adapter; token and cost values are optional."""

    text: str
    model: str
    provider: str
    latency_ms: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.model.strip():
            raise ValueError("model must not be empty")
        if not self.provider.strip():
            raise ValueError("provider must not be empty")
        _require_non_negative_finite("latency_ms", self.latency_ms)
        for name in ("input_tokens", "output_tokens"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
                raise ValueError(f"{name} must be a non-negative integer or None")
        if self.estimated_cost is not None:
            _require_non_negative_finite("estimated_cost", self.estimated_cost)


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    """Evaluation outcome for one case."""

    case_id: str
    provider: str
    model: str
    passed: bool
    score: float
    response_text: str
    latency_ms: float
    checks: dict[str, bool]
    metrics: dict[str, float | int | None] = field(default_factory=dict)
    error: str | None = None

    def __post_init__(self) -> None:
        if not self.case_id.strip():
            raise ValueError("case_id must not be empty")
        if not self.provider.strip():
            raise ValueError("provider must not be empty")
        if not self.model.strip():
            raise ValueError("model must not be empty")
        if not math.isfinite(self.score) or not 0.0 <= self.score <= 1.0:
            raise ValueError("score must be a finite number between 0 and 1")
        _require_non_negative_finite("latency_ms", self.latency_ms)
        if any(not isinstance(value, bool) for value in self.checks.values()):
            raise ValueError("check outcomes must be booleans")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
