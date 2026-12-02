# A Core integration status

## Evidence reviewed

The A Core architecture document at `docs/architecture/MODEL-GATEWAY.md` describes a policy-controlled gateway with versioned request/response schemas, caller authentication, capability grants, model allowlists, budgets, deadlines, bounded retries, normalized errors, and redacted telemetry.

The A Core implementation roadmap still lists request validation, normalized schemas, a mock provider adapter, and adapter contract tests as Phase 2 work items.

## Integration decision

A AI Evaluation will integrate through the public A Core Gateway API once that API and its versioned schema are implemented and published. It will not call provider SDKs directly when evaluating A Core.

## Current status

- Evaluation-side adapter protocol exists.
- A Core gateway endpoint/schema is not yet established by the reviewed implementation evidence.
- Therefore no live HTTP connector is included in this bootstrap.
- A mock adapter remains the correct way to test evaluation behavior until the gateway contract is executable.

## Required inputs before implementing the live connector

1. Gateway base URL and authentication mechanism for service-to-service calls.
2. Versioned request and response JSON schema.
3. Error envelope and retryability classification.
4. Deadline/cancellation and usage metadata semantics.
5. A non-production test endpoint or mock server contract.

## Security requirements

Evaluation datasets are explicitly supplied and sanitized. Do not automatically import user conversations, secrets, attachments, or production records. Do not log raw prompts/responses by default. Keep authorization, model allowlists, and budget enforcement in A Core.
