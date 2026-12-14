# Integration contract: A Core and A Chat

## Ownership

| Concern | Owner |
|---|---|
| Provider credentials and model API calls | A Core (or explicitly supplied adapter in isolated tests) |
| Agent orchestration and tool execution | A Core |
| User-facing chat, sessions, and conversation storage | A Chat |
| Evaluation datasets, scoring, benchmark runs, reports | A AI Evaluation |

## v0.1 adapter boundary

An adapter implements:

- `provider`: stable provider identifier
- `model`: model identifier
- `generate(case)`: accepts an `EvaluationCase` and returns a `ModelResponse`

A Core can expose a thin adapter that delegates to its existing model gateway. A AI Evaluation must not duplicate provider SDK integrations or read A Core internals.

## A Chat boundary

A Chat may export explicitly selected, sanitized test cases or call a future evaluation API. Production conversations must never be ingested automatically. Remove personal data, secrets, attachments, and tool credentials before evaluation.

## Result contract

Each result contains case ID, provider/model labels, pass status, normalized score, check outcomes, latency, optional token/cost metadata, and optional error information. Reports use schema version `1.0`.

## Security and privacy

- No provider API keys in datasets, source control, or reports.
- No production database access.
- No automatic collection of user conversations.
- Treat model output as untrusted data; do not execute it.
- Keep benchmark fixtures synthetic or explicitly approved and sanitized.

## Deferred

HTTP service, persistent run storage, dashboards, statistical significance, LLM-as-judge, parallel execution, and direct production integrations are intentionally excluded from v0.1.
