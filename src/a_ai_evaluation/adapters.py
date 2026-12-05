"""Adapter protocol; integrations implement this without sharing credentials."""

from __future__ import annotations

from typing import Protocol

from .models import EvaluationCase, ModelResponse


class ModelAdapter(Protocol):
    """Minimal interface expected from A Core or a test adapter."""

    @property
    def provider(self) -> str: ...

    @property
    def model(self) -> str: ...

    def generate(self, case: EvaluationCase) -> ModelResponse:
        """Generate a response for the supplied case."""
        ...
