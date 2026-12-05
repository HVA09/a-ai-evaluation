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

## Local dashboard

The local read-only dashboard backend, HTTP API, and role-based access control
are documented in [Dashboard Backend](docs/dashboard-backend.md),
[Dashboard HTTP API](docs/dashboard-http-api.md), and
[Dashboard RBAC](docs/dashboard-rbac.md), [Security Audit Trail](docs/dashboard-audit.md), and [Security Monitoring](docs/security-monitoring.md), and [Security Incident Response](docs/security-incident-response.md), and [Security Governance](docs/security-governance.md). Start the loopback-only API with
a-eval dashboard after registering datasets and saving experiments.

## Status

Bootstrap implementation. Interfaces are intentionally small and will evolve through reviewed contracts.
