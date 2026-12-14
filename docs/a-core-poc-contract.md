# A Core Gateway PoC contract compatibility

## Scope and status

This module records a narrow, offline compatibility check for the observed Python Gateway
proof-of-concept wire envelope. The pinned PoC version string is `2026-12-01`. This is
**not a released or approved A Core API version** and may change with the unmerged PoC.

The implementation in `a_core_poc_contract.py` only validates in-memory Python mappings.
It has no HTTP client, socket usage, credentials, endpoint configuration, retry loop, or
provider integration. It must not be described or used as a live A Core connector.

## Request envelope

The observed request uses camelCase fields:

- Top level: `version`, `requestId`, `caller`, `capability`, `grant`, `model`,
  `input`, and optional `constraints`.
- `caller`: `serviceId`, `productId`.
- `grant`: `subject`, `capabilities`, `allowedModels`, `expiresAt`.
- `input`: `prompt`.
- Optional `constraints`: `timeoutMs`, `maxRetries`.

The validator rejects missing and unknown envelope fields and checks primitive types. It does
not establish that caller or grant values are authentic, authorized, unexpired, or trusted.
Only A Core can enforce those security decisions.

## Response envelope

The observed Python PoC response envelope contains `version`, `requestId`, `model`, `output`, and `usage`.
The `version` field is required and must equal the pinned PoC contract version `2026-12-01`.
The usage object contains `inputCharacters` and `outputCharacters`.

**Provenance note:** the monitor recorded the source-of-truth confirmation against A Core commit
`a409adbaaa837223a906e0f525642c15cb932e9c` and the shared `gateway-wire-v1.json` fixture.
This Evaluation-side compatibility note records that reported provenance only; it does not
claim that this repository independently reviewed or changed A Core. These are character
counts, not token counts. This module intentionally does not map them into
`ModelResponse.input_tokens` or `output_tokens`.

No trustworthy provider identity or cost is present in this response shape. Neither should
be inferred from the model name or character counts.

## Observed error identifiers

The allowlist is limited to `INVALID_REQUEST`, `POLICY_DENIED`, `TIMEOUT`,
`CANCELLED`, `PROVIDER_UNAVAILABLE`, and `CONCURRENCY_LIMIT`. This is an identifier
allowlist only; no error envelope, retryability, or transport semantics are assumed.

## Exit criteria for a live adapter

A live adapter remains blocked until A Core supplies a released, versioned, authenticated
API/SDK contract, a supported endpoint or maintained contract-test harness, and explicit
provider identity, usage, cost, timeout, retry, cancellation, and error semantics.
