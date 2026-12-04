# Multi-model benchmarking

Use run_benchmark(adapters, cases) to execute one shared dataset against multiple
implementations of ModelAdapter. Results are keyed by the stable provider/model identity.
Duplicate identities and duplicate case IDs are rejected to prevent accidental overwrites
or ambiguous comparisons.

Pass the returned mapping to build_comparison_report or write_comparison_report. Reports
require every adapter to have the exact same case IDs in the same order. Each adapter
summary includes pass rate, mean latency, nearest-rank p50/p95 latency, and usage
completeness/totals. A usage total remains null when any case has unknown usage; unknown
values are never treated as zero.

Example:

    results = run_benchmark([adapter_a, adapter_b], cases)
    write_comparison_report(results, "reports/comparison.json")

This API runs adapters sequentially and does not create network access or credentials.
The A Core PoC compatibility module remains offline-only. Benchmark latency includes
whatever timing boundary each adapter reports; compare adapters only when their
measurement boundaries are documented consistently.
