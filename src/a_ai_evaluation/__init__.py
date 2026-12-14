"""A AI Evaluation public package."""

from .benchmark import run_benchmark
from .dashboard import (
    dashboard_compare,
    dashboard_datasets,
    dashboard_experiments,
    dashboard_overview,
    dashboard_rank,
    dashboard_regression,
)
from .dataset import (
    DatasetSnapshot,
    compare_datasets,
    dataset_fingerprint,
    dataset_from_payload,
    load_dataset,
)
from .dataset_registry import (
    diff_registered_datasets,
    list_registered_datasets,
    load_registered_dataset,
    register_dataset,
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
from .governance import evaluate_security_governance
from .incident_lifecycle import list_incident_cases, open_incident_case, transition_incident_case
from .incidents import build_incident_report
from .models import EvaluationCase, EvaluationResult, ModelResponse
from .pipeline import run_registered_benchmark
from .policy_enforcement import (
    SecurityPolicyError,
    enforce_security_policy,
    evaluate_security_policy,
)
from .regression import detect_regressions
from .reporting import build_comparison_report, write_comparison_report
from .runner import EvaluationRunner
from .security_alerts import evaluate_security_alerts

__all__ = [
    "DatasetSnapshot",
    "EvaluationCase",
    "EvaluationResult",
    "EvaluationRunner",
    "ModelResponse",
    "SecurityPolicyError",
    "build_comparison_report",
    "build_incident_report",
    "compare_datasets",
    "compare_experiments",
    "dashboard_compare",
    "dashboard_datasets",
    "dashboard_experiments",
    "dashboard_overview",
    "dashboard_rank",
    "dashboard_regression",
    "dataset_fingerprint",
    "dataset_from_payload",
    "detect_regressions",
    "diff_registered_datasets",
    "enforce_security_policy",
    "evaluate_security_alerts",
    "evaluate_security_governance",
    "evaluate_security_policy",
    "export_experiments",
    "import_experiments",
    "list_experiments",
    "list_incident_cases",
    "list_registered_datasets",
    "load_dataset",
    "load_experiment",
    "load_registered_dataset",
    "open_incident_case",
    "rank_experiments",
    "register_dataset",
    "run_benchmark",
    "run_registered_benchmark",
    "save_experiment",
    "transition_incident_case",
    "write_comparison_report",
]
__version__ = "0.1.0"
