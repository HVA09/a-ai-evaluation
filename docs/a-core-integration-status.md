# A Core integration status

## Evidence reviewed (read-only)

Reviewed A Core's architecture and integration documents on the default branch, plus the
`feat/python-gateway-parity-poc` branch at commit
`36cb45b9640f323d9566dcaa83cd8e5ecb9109b6`.

The feature branch contains a Python, standard-library-only, mock-only Gateway proof of
concept under `poc/python/src/a_core_gateway`. Its branch README explicitly states that it
makes no network calls, has no HTTP listener, uses no provider credentials, and is not
production-ready. The A Core Python PoC pull request is still a draft and is not merged.

The PoC CI run `47154637688` completed successfully. This validates the mock implementation
and its tests only; it does not establish a deployed or authenticated service.

## Observed PoC wire shape (not a released API)

The Python PoC's `wire.py` serializes a TypeScript-aligned camelCase request:

- Required top-level fields: `version`, `requestId`, `caller`, `capability`, `grant`,
  `model`, and `input`.
- `caller`: `serviceId`, `productId`.
- `grant`: `subject`, `capabilities`, `allowedModels`, `expiresAt` (Unix epoch milliseconds).
- `input`: `prompt`.
- Optional `constraints`: `timeoutMs`, `maxRetries`.

The mock response shape is `requestId`, `model`, `output`, and nested `usage` containing
`inputCharacters` and `outputCharacters`.

The Python PoC currently defines these normalized error codes:
`INVALID_REQUEST`, `POLICY_DENIED`, `TIMEOUT`, `CANCELLED`,
`PROVIDER_UNAVAILABLE`, and `CONCURRENCY_LIMIT`.

These are implementation details of a draft PoC, not a stable public API. The exact transport,
authentication mechanism, published schema, and error envelope remain unapproved/unreleased.

## Important integration gaps

- There is no HTTP/network endpoint to call.
- The PoC trusts caller and grant objects; it does not authenticate network callers or verify
  cryptographic grant signatures.
- Its response reports character counts, not token counts. A AI Evaluation must not relabel
  character counts as tokens.
- The response has no trustworthy cost field. Evaluation cost must remain unknown (`None`).
- The response does not include a normalized provider identifier; this must be supplied by a
  future explicit gateway contract or trusted adapter configuration, never guessed.
- Latency must be measured at a clearly documented adapter boundary.
- The PoC is on an unmerged draft branch and may change.

## Integration decision

A AI Evaluation will integrate through A Core's published, authenticated, versioned Gateway
API after that API is implemented and released. It will not import/copy A Core internals,
duplicate provider SDK integrations, or treat the mock-only Python PoC as a production service.

For now, evaluation behavior is tested with local fake adapters. A future compatibility adapter
must be added only against a pinned, approved contract version and a supported test endpoint or
in-process test harness explicitly provided by A Core.

## Required inputs before implementing a live connector

1. A published API/SDK and pinned contract version.
2. Gateway base URL and service-to-service authentication, including verified scoped grants.
3. Request/response schemas and a stable error envelope.
4. Retryability, deadline, cancellation, and idempotency semantics.
5. Explicit semantics for provider/model identity, token usage, and trustworthy cost metadata.
6. A non-production authenticated endpoint or maintained mock server/contract test package.

## Security requirements

Evaluation datasets are explicitly supplied and sanitized. Do not automatically import user
conversations, secrets, attachments, or production records. Do not log raw prompts/responses by
default. Keep caller authentication, authorization, model allowlists, data policy, and budget
enforcement in A Core.


## Offline PoC contract compatibility added in A AI Evaluation

The `a_ai_evaluation.a_core_poc_contract` module now validates the observed camelCase
request/response envelope in memory only. It pins the observed PoC version string
`2026-12-01`, rejects missing/unknown envelope fields, validates the known primitive fields,
and exposes the six observed error identifiers as an allowlist.

This is deliberately not a transport adapter. It performs no network I/O, has no endpoint or
credential configuration, and does not authenticate caller/grant data. Response usage remains
`inputCharacters`/`outputCharacters`; it is not mapped to token metrics. Provider identity
and cost remain unknown. See [A Core PoC contract compatibility](a-core-poc-contract.md)
and `tests/test_a_core_poc_contract.py`.
