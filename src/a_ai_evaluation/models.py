"""Stable, provider-neutral data contracts for evaluation."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from numbers import Real
from typing import Any


def _require_string(name: str, value: object, *, non_empty: bool = False) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if non_empty and not value.strip():
        raise ValueError(f"{name} must not be empty")


def _require_non_negative_finite(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise TypeError(f"{name} must be a number")
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite, non-negative number")


def _require_non_negative_integer(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _require_metadata(name: str, value: object) -> None:
    if not isinstance(value, dict):
        raise TypeError(f"{name} must be a dictionary")


@dataclass(frozen=True, slots=True)
class EvaluationCase:
    """A single versionable evaluation input."""

    case_id: str
    prompt: str
    expected: str | None = None
    tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_string("case_id", self.case_id, non_empty=True)
        _require_string("prompt", self.prompt, non_empty=True)
        if self.expected is not None:
            _require_string("expected", self.expected)
        if not isinstance(self.tags, tuple) or any(not isinstance(tag, str) for tag in self.tags):
            raise TypeError("tags must be a tuple of strings")
        _require_metadata("metadata", self.metadata)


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
        _require_string("text", self.text)
        _require_string("model", self.model, non_empty=True)
        _require_string("provider", self.provider, non_empty=True)
        _require_non_negative_finite("latency_ms", self.latency_ms)
        for name in ("input_tokens", "output_tokens"):
            value = getattr(self, name)
            if value is not None:
                _require_non_negative_integer(name, value)
        if self.estimated_cost is not None:
            _require_non_negative_finite("estimated_cost", self.estimated_cost)
        _require_metadata("metadata", self.metadata)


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
        _require_string("case_id", self.case_id, non_empty=True)
        _require_string("provider", self.provider, non_empty=True)
        _require_string("model", self.model, non_empty=True)
        if not isinstance(self.passed, bool):
            raise TypeError("passed must be a boolean")
        _require_non_negative_finite("score", self.score)
        if self.score > 1.0:
            raise ValueError("score must be a finite number between 0 and 1")
        _require_string("response_text", self.response_text)
        _require_non_negative_finite("latency_ms", self.latency_ms)
        if not isinstance(self.checks, dict):
            raise TypeError("checks must be a dictionary")
        for name, value in self.checks.items():
            _require_string("check name", name)
            if not isinstance(value, bool):
                raise ValueError("check outcomes must be booleans")
        if not isinstance(self.metrics, dict):
            raise TypeError("metrics must be a dictionary")
        for name, value in self.metrics.items():
            _require_string("metric name", name)
            if value is None:
                continue
            if name in {"input_tokens", "output_tokens"}:
                _require_non_negative_integer(name, value)
            else:
                _require_non_negative_finite(name, value)
        if self.error is not None:
            _require_string("error", self.error)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
