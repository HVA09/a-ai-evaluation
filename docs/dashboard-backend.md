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
  experiment count, and the latest experiment summary. For a new/empty
  workspace, the latest experiment is `None` and counts are zero.
- `dashboard_datasets` groups immutable versions under each dataset ID and
  includes version, fingerprint, and case count.
- `dashboard_experiments` returns compact rows with model identity, dataset
  provenance, creation timestamp, and report summary.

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
`detect_regressions`; both records must contain matching dataset provenance
and the same dataset fingerprint. Result case IDs must be unique and aligned
in order. Optional regression tolerances have the same meaning as the
underlying API.

## Boundaries

All methods are synchronous, read-only local Python APIs that return
JSON-serializable dictionaries/lists. They are not REST endpoints and no web
framework or dashboard UI is introduced in this phase. Corrupt registry or
experiment records raise errors rather than being silently omitted. Storage
paths are explicit so callers can keep multiple local workspaces separate.

A future HTTP/UI integration must define authentication, authorization,
pagination, filtering, and multi-user storage semantics explicitly. It should
not expose raw prompts or responses by default. The experiment store may
contain sensitive evaluation content; callers remain responsible for
filesystem access controls, backup, and retention. Missing token/cost
measurements remain unknown, and the dashboard layer does not backfill history
or select a winner outside the documented ranking method.
