"""A AI Evaluation public package."""

from .benchmark import run_benchmark
from .models import EvaluationCase, EvaluationResult, ModelResponse
from .reporting import build_comparison_report, write_comparison_report
from .runner import EvaluationRunner

__all__ = [
    "EvaluationCase",
    "EvaluationResult",
    "EvaluationRunner",
    "ModelResponse",
    "build_comparison_report",
    "run_benchmark",
    "write_comparison_report",
]
__version__ = "0.1.0"
