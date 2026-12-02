"""A AI Evaluation public package."""

from .models import EvaluationCase, EvaluationResult, ModelResponse
from .runner import EvaluationRunner

__all__ = ["EvaluationCase", "EvaluationResult", "EvaluationRunner", "ModelResponse"]
__version__ = "0.1.0"
