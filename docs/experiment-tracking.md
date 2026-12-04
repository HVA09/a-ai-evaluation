# Local experiment tracking

Experiment tracking stores caller-supplied evaluation reports as individual JSON files.
It is a local filesystem feature: it does not create a database, send telemetry, contact
model providers, or fabricate earlier runs.

## Save a run

```python
from a_ai_evaluation import (
    build_report,
    list_experiments,
    load_experiment,
    save_experiment,
)

report = build_report(results, dataset=snapshot)
record = save_experiment(
    report,
    ".a-eval/experiments",
    experiment_id="support-model-v2-2026-12-04",
    metadata={"model_label": "model-v2", "git_revision": "abc123"},
)

saved = load_experiment(record["experiment_id"], ".a-eval/experiments")
history = list_experiments(".a-eval/experiments")
```

The experiment ID is restricted to 1-128 letters, digits, dots, underscores, and
hyphens. If omitted, a UUID-based ID is generated. Existing IDs are never overwritten;
a duplicate ID raises `FileExistsError`. Each record stores the creation timestamp,
caller metadata, dataset provenance copied from the report, and the complete report.

## Record format and safety

Each `<experiment-id>.json` file contains `record_schema_version: "1.0"`,
`experiment_id`, UTC `created_at`, caller-supplied `metadata`, optional `dataset`,
and `report`. Reports and metadata must be finite JSON values; NaN, infinity, and
non-serializable objects are rejected. A new record is written to a temporary file and
published using an atomic, no-overwrite filesystem link.

`list_experiments` returns records newest first. An absent store directory is treated
as an empty history; malformed records are reported as errors rather than silently
skipped. Callers are responsible for backing up the directory and controlling access
to potentially sensitive prompts, outputs, and metadata.

This is a file-based history, not a concurrent distributed database. For shared
multi-host writes, retention policies, access control, or transactional querying, use
a separately designed storage service. No existing historical runs are backfilled.

## Compare historical runs

Use `compare_experiments` to inspect saved single-model runs:

```python
from a_ai_evaluation import compare_experiments

comparison = compare_experiments(
    ["support-model-v1", "support-model-v2"],
    ".a-eval/experiments",
)
```

The comparison requires at least two saved records with the same dataset content
fingerprint and exactly one provider/model identity per run. It reports pass rate,
mean score, mean latency, nearest-rank p50/p95 latency, and token/cost totals when
known. Unknown usage remains `null`. Results retain the caller's requested order;
the API deliberately does not invent a composite winner or rank incomparable runs.
