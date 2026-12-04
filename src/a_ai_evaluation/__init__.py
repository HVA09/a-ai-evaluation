"""A AI Evaluation public package."""

from .benchmark import run_benchmark
from .dataset import (
    DatasetSnapshot,
    compare_datasets,
    dataset_fingerprint,
    dataset_from_payload,
    load_dataset,
)
from .experiments import (
    compare_experiments,
    export_experiments,
    import_experiments,
    list_experiments,
    load_experiment,
    rank_experiments,
    save_experiment,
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
    "compare_experiments",
    "dataset_fingerprint",
    "dataset_from_payload",
    "detect_regressions",
    "export_experiments",
    "import_experiments",
    "list_experiments",
    "load_dataset",
    "load_experiment",
    "rank_experiments",
    "run_benchmark",
    "save_experiment",
    "write_comparison_report",
]
__version__ = "0.1.0"
