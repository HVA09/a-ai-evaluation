"""A AI Evaluation public package."""

from .benchmark import run_benchmark
from .dataset import (
    DatasetSnapshot,
    compare_datasets,
    dataset_fingerprint,
    dataset_from_payload,
    load_dataset,
)
from .models import EvaluationCase, EvaluationResult, ModelResponse
from .regression import detect_regressions
from .reporting import build_comparison_report, write_comparison_report
from .runner import EvaluationRunner

__all__ = [
    "DatasetSnapshot",
    "EvaluationCase",
    "EvaluationResult",
    "EvaluationRunner",
    "ModelResponse",
    "build_comparison_report",
    "compare_datasets",
    "dataset_fingerprint",
    "dataset_from_payload",
    "detect_regressions",
    "load_dataset",
    "run_benchmark",
    "write_comparison_report",
]
__version__ = "0.1.0"
