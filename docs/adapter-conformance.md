# Adapter conformance guide

This guide defines the provider-neutral behavior expected from every implementation of
`ModelAdapter`. It is deliberately independent of any A Core HTTP route or provider SDK.

## Required interface

An adapter exposes:

- `provider`: a non-empty, stable provider or gateway identifier
- `model`: a non-empty model identifier for the selected deployment
- `generate(case)`: accepts one `EvaluationCase` and returns one `ModelResponse`

The returned `ModelResponse` must contain the generated text, model/provider identifiers,
and non-negative finite latency in milliseconds. Token counts must be non-negative integers
when supplied. Estimated cost must be a non-negative finite number when supplied.

## Behavioral requirements

1. Process the supplied case only; do not read chat history, production databases, or hidden
   application state.
2. Return a `ModelResponse` for successful calls. Do not return provider-native SDK objects.
3. Preserve the meaning of usage metadata. Leave unknown token/cost values as `None`; do not
   invent estimates.
4. Measure latency consistently in milliseconds. The adapter owns the measurement boundary
   and should document whether it includes queueing/retries.
5. Raise an exception when generation fails. The runner records the failure as a failed
   evaluation result.
6. Never put credentials, authorization headers, or unredacted personal data in response
   metadata or exception messages; exception text is copied into evaluation reports.
7. Do not execute model output or treat it as instructions for the evaluation process.

## Minimum conformance tests

Every concrete adapter should have tests proving that:

- it exposes non-empty provider/model identifiers;
- a representative synthetic case is passed to the gateway exactly once per call;
- a successful call returns a valid `ModelResponse`;
- missing usage metadata remains `None`;
- gateway errors become failed evaluation results through `EvaluationRunner`;
- no credentials or production conversation data are included in the result.

The fake adapters in `tests/test_runner.py` are local examples of the boundary, not an A Core
implementation and not evidence of a live network integration.

## A Core integration status

A live adapter must wait for A Core to publish an implemented, versioned gateway contract:
authentication, request/response schemas, error envelope, timeout/retry semantics, and a
testable mock or sandbox endpoint. A AI Evaluation must not guess these details or duplicate
provider integrations.
