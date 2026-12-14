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

## Rank historical runs

`rank_experiments` produces an explainable weighted ranking for saved runs:

```python
from a_ai_evaluation import rank_experiments

ranking = rank_experiments(
    ["support-model-v1", "support-model-v2"],
    ".a-eval/experiments",
)
```

The default weights are quality 50%, speed 30%, and cost 20%. Quality uses pass
rate (higher is better); speed uses mean latency (lower is better); cost uses
the recorded estimated-cost total (lower is better). Each active metric is
min-max normalized across the compared runs, then combined using normalized
weights. Identical values receive equal component scores.

Cost participates only when every compared run has a known estimated-cost total.
Otherwise it is excluded and the remaining requested weights are renormalized.
The result includes the active criteria, effective weights, component scores,
measured metrics, and an explanation when cost is excluded. This is a relative
ranking of the selected runs, not a statistical significance test or a guarantee
of performance on other datasets. Runs must share the same dataset fingerprint
and ordered case IDs. Callers can supply non-negative custom weights.

## Command-line access

The `a-eval` command can inspect the local experiment store without writing
Python code. The default store is `.a-eval/experiments`; override it with
`--store`:

```bash
# Keep the existing dataset validation command
a-eval datasets/smoke.json
a-eval validate datasets/smoke.json

# Save an evaluation report as a new experiment
a-eval experiments --store ./my-runs save report.json --id run-a
a-eval experiments --store ./my-runs save report.json \\
  --id run-b --metadata '{"git_revision":"abc123","tag":"candidate"}'

# List and inspect saved runs
a-eval experiments list
a-eval experiments --store ./my-runs list
a-eval experiments --store ./my-runs show run-id

# Compare and rank two or more saved runs
a-eval experiments --store ./my-runs compare run-a run-b
a-eval experiments --store ./my-runs rank run-a run-b

# Export selected runs and import them into another store
a-eval experiments --store ./my-runs export run-a run-b --output backups/runs.json
a-eval experiments --store ./restored import backups/runs.json

# Set custom criterion weights
a-eval experiments --store ./my-runs rank run-a run-b \
  --quality-weight 0.6 --speed-weight 0.3 --cost-weight 0.1
```

The save command reads a report JSON file and writes a new immutable-on-create
experiment record. Its optional `--metadata` value must be a JSON object; when
`--id` is omitted, a UUID-based ID is generated. Existing IDs are never overwritten.
List output is concise; show, compare, and rank emit JSON for scripting and
redirection. These commands do not invoke models or contact providers.


## Export and import portable backups

Export selected records into a versioned JSON bundle. Export files are created
without replacing an existing file:

```python
from a_ai_evaluation import export_experiments, import_experiments

export_experiments(
    ["support-model-v1", "support-model-v2"],
    ".a-eval/experiments",
    "backups/support-runs.json",
)
imported_ids = import_experiments(
    "backups/support-runs.json",
    ".a-eval/restored-experiments",
)
```

Bundles use `bundle_schema_version: "1.0"` and preserve original record IDs,
timestamps, metadata, dataset provenance, and reports. Import validates the
entire bundle before writing, rejects duplicate IDs and malformed/non-standard
JSON, and never overwrites existing experiment files. If publishing any record
fails, records created by that import attempt are rolled back. Keep backups in
a separate trusted location; bundles may contain prompts and model outputs.


The `experiments export` and `experiments import` commands use the same
versioned bundle format as the Python API. Export requires a new output path;
import rejects ID conflicts and reports a concise error without leaving a
partially imported set of records.


## Run a registered dataset end to end

Use `run_registered_benchmark` to load an immutable registry version, execute
all supplied adapters against the same ordered cases, and save one ordinary
single-model experiment per adapter. Each saved report carries the dataset
fingerprint and version, so the existing historical comparison and ranking
APIs can consume the results directly.

```python
from a_ai_evaluation import run_registered_benchmark

result = run_registered_benchmark(
    adapters=[baseline_adapter, candidate_adapter],
    dataset_id="support-quality",
    dataset_version="v2",
    registry_dir=".a-eval/datasets",
    experiment_store=".a-eval/experiments",
    metadata={"git_revision": "abc123"},
    experiment_ids={
        "provider/model-baseline": "support-baseline-v2",
        "provider/model-candidate": "support-candidate-v2",
    },
)
```

Adapter identities use the exact `provider/model` key exposed by
`run_benchmark`. IDs are optional; when omitted, the experiment store generates
UUID-based IDs. The function completes all adapter executions and report
construction before saving any record. Its return value includes the registered
dataset metadata, a side-by-side comparison report, and the IDs plus summary
metrics of each saved experiment. The comparison report can be used directly by
a future dashboard without reading every experiment record again. If persistence
fails partway through, records created by that invocation are removed. Adapter
generation failures are retained as failed evaluation results, matching the
runner's established failure-isolation behavior. This is a local sequential
pipeline: it performs no provider discovery, network calls, or automatic
credentials setup.
