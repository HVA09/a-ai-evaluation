# Local dashboard query service

The dashboard module exposes read-only Python queries over the existing local
Dataset Registry and experiment store. It is intended as a stable backend
boundary for a future UI; it does not start an HTTP server, create a database,
write cache/state, send telemetry, or contact model providers.

## Overview and lists

```python
from a_ai_evaluation.dashboard import (
    dashboard_overview, dashboard_datasets, dashboard_experiments,
)

overview = dashboard_overview(".a-eval/datasets", ".a-eval/experiments")
datasets = dashboard_datasets(".a-eval/datasets")
experiments = dashboard_experiments(".a-eval/experiments")
```

- `dashboard_overview` returns dataset count, registered version count,
  experiment count, and the latest experiment summary.
- `dashboard_datasets` groups immutable versions under each dataset ID.
- `dashboard_experiments` returns compact rows with model identity, dataset
  provenance, and report summary.

## Compare, rank, and regression

```python
from a_ai_evaluation.dashboard import dashboard_compare, dashboard_rank, dashboard_regression

comparison = dashboard_compare(["run-a", "run-b"], ".a-eval/experiments")
ranking = dashboard_rank(["run-a", "run-b"], ".a-eval/experiments")
regression = dashboard_regression("run-a", "run-b", ".a-eval/experiments")
```

Comparison and ranking delegate to the existing experiment APIs, preserving
their dataset fingerprint, case-order, unknown-cost, and transparent weighting
rules. Regression loads the two saved result sets and delegates to
`detect_regressions`; both records must contain the same dataset fingerprint.
Optional regression tolerances have the same meaning as the underlying API.

All methods are read-only. Corrupt registry or experiment records raise errors
rather than being silently omitted. Storage paths are explicit so callers can
keep multiple local workspaces separate. No web framework or dashboard UI is
introduced in this phase.
