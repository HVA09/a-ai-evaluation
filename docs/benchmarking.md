# Multi-model benchmarking

Use `run_benchmark(adapters, cases)` to execute one shared dataset against multiple
implementations of `ModelAdapter`. Results are keyed by the stable provider/model identity.
Duplicate identities and duplicate case IDs are rejected to prevent accidental overwrites
or ambiguous comparisons.

Pass the returned mapping to `build_comparison_report` or `write_comparison_report`. Reports
require every adapter to have the exact same case IDs in the same order. Each adapter
summary includes total, passed, failed, pass rate, mean score, mean latency, nearest-rank
p50/p95 latency, and usage completeness/totals. A usage total remains null when any case has
unknown usage; unknown values are never treated as zero.

## Python API

```python
from a_ai_evaluation import (
    EvaluationCase,
    run_benchmark,
    write_comparison_report,
)

cases = [
    EvaluationCase("greeting-1", "Say hello", expected="Hello"),
    EvaluationCase("math-1", "What is 2 + 2?", expected="4"),
]

# Supply implementations of ModelAdapter. The evaluation package does not
# create credentials or provider connections.
results = run_benchmark([adapter_a, adapter_b], cases)
write_comparison_report(results, "reports/comparison.json")
```

The comparison also includes case-level outcomes for each adapter: pass status, score,
latency, and error. An adapter failure is retained as a failed result and does not stop
other adapters or cases from running.

This API runs adapters sequentially and does not create network access or credentials.
The A Core PoC compatibility module remains offline-only. Benchmark latency includes
whatever timing boundary each adapter reports; compare adapters only when their
measurement boundaries are documented consistently.

## Interpretation

Keep the dataset version with each report. Results are descriptive, not proof of statistical
significance. They do not control for provider-side sampling, model revisions, queueing, or
infrastructure variance. Character counts from the draft A Core PoC are not token counts,
and unknown costs are never estimated.

## Dataset provenance and regression checks

Datasets can be loaded as legacy JSON arrays or as a versioned envelope:

```json
{
  "schema_version": "1.0",
  "dataset_id": "support-quality",
  "version": "2026-12-04",
  "cases": [
    {"case_id": "greeting-1", "prompt": "Say hello", "expected": "Hello"}
  ]
}
```

A `DatasetSnapshot` exposes a SHA-256 fingerprint over ordered case content.
`compare_datasets(before, after)` reports added, removed, changed, and unchanged
case IDs. Reports may embed dataset ID, version, fingerprint, and case count as
additive metadata while retaining report schema version `1.0`. Legacy dataset
arrays remain supported and simply have no declared dataset ID or version.

Compare two aligned result sequences with `detect_regressions`:

```python
from a_ai_evaluation import detect_regressions

regression = detect_regressions(
    baseline_results,
    candidate_results,
    max_pass_rate_drop=0.02,
    max_mean_score_drop=0.03,
    max_latency_increase_ratio=0.10,
)
```

The detector requires the same non-empty case IDs in the same order. It reports
aggregate pass-rate/mean-score/mean-latency changes and per-case pass-to-fail,
score-drop, and latency-increase events. Thresholds are tolerated changes and
comparisons are deterministic; they are not statistical significance tests.
A zero-latency baseline with positive candidate latency is flagged, while its
relative increase is represented as null because the ratio is undefined.
No historical runs are fabricated or persisted automatically: callers supply
the baseline and candidate results explicitly.


For strict provenance-aware comparisons, pass both `baseline_dataset` and
`candidate_dataset` snapshots to `detect_regressions`. The detector requires
both snapshots, verifies that their ordered content fingerprints match, and
checks that result case IDs match the dataset order. This allows version labels
to differ when the content is identical, while preventing a changed test set
from being mistaken for a model regression. The regression report includes
both dataset metadata records. If snapshots are omitted, only the result case
IDs and ordering can be checked; dataset identity cannot be inferred.
