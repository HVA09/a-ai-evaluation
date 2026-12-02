# A AI Evaluation

A standalone evaluation and benchmarking service for AI systems.

## Purpose

A AI Evaluation measures model and agent behavior used by **A Core** and **A Chat** without owning their runtime, provider credentials, user conversations, or production databases.

## Initial scope

- Versioned evaluation cases and datasets
- Provider-neutral model adapter contract
- Deterministic checks and extensible scoring
- Latency and token/cost metadata capture
- JSON evaluation reports
- Regression-friendly command-line execution

## Architecture boundary

A Core remains responsible for model access, provider adapters, orchestration, and agent execution. A Chat remains responsible for the end-user chat experience. This project consumes explicitly supplied evaluation inputs and produces evaluation results.

No production integration is enabled by default.

## Development

Requires Python 3.11+.

```bash
python -m pip install -e ".[dev]"
pytest
```

## Status

Bootstrap implementation. Interfaces are intentionally small and will evolve through reviewed contracts.
