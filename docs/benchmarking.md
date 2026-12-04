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
