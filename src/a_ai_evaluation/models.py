"""Stable, provider-neutral data contracts for evaluation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
