"""Small deterministic scoring functions; no LLM judge is enabled by default."""

from __future__ import annotations

import re
from collections.abc import Callable

from .models import EvaluationCase, ModelResponse

Check = Callable[[EvaluationCase, ModelResponse], bool]


def normalize_text(value: str) -> str:
    """Normalize case and whitespace for exact-match checks."""
    return re.sub(r"\s+", " ", value).strip().casefold()


def exact_match(case: EvaluationCase, response: ModelResponse) -> bool:
    """Return true when an expected answer exists and matches exactly after normalization."""
    return case.expected is not None and normalize_text(case.expected) == normalize_text(response.text)


def non_empty(case: EvaluationCase, response: ModelResponse) -> bool:
    """Check that a model returned non-whitespace content."""
    del case
    return bool(response.text.strip())


DEFAULT_CHECKS: dict[str, Check] = {
    "non_empty": non_empty,
    "exact_match": exact_match,
}
