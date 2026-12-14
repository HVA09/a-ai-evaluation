import pytest

from a_ai_evaluation.a_core_poc_contract import (
    POC_CONTRACT_VERSION,
    POC_ERROR_CODES,
    is_poc_error_code,
    validate_poc_request,
    validate_poc_response,
)


def valid_request():
    return {
        "version": POC_CONTRACT_VERSION,
        "requestId": "req-1",
        "caller": {"serviceId": "eval", "productId": "a-ai-evaluation"},
        "capability": "model.generate",
        "grant": {
            "subject": "test-run",
            "capabilities": ["model.generate"],
            "allowedModels": ["mock-model"],
            "expiresAt": 1_800_000_000_000,
        },
        "model": "mock-model",
        "input": {"prompt": "synthetic prompt"},
        "constraints": {"timeoutMs": 1000, "maxRetries": 0},
    }


def test_request_accepts_observed_camel_case_envelope():
    assert validate_poc_request(valid_request())["requestId"] == "req-1"


@pytest.mark.parametrize("field", ["requestId", "caller", "capability", "grant", "model", "input"])
def test_request_rejects_missing_required_fields(field):
    payload = valid_request()
    del payload[field]
    with pytest.raises(ValueError, match="missing fields"):
        validate_poc_request(payload)


def test_request_rejects_unknown_top_level_and_nested_fields():
    payload = valid_request()
    payload["endpoint"] = "https://example.invalid"
    with pytest.raises(ValueError, match="unknown fields"):
        validate_poc_request(payload)

    payload = valid_request()
    payload["caller"]["unexpected"] = "value"
    with pytest.raises(ValueError, match="unknown fields"):
        validate_poc_request(payload)


def test_request_rejects_unrecognized_contract_version():
    payload = valid_request()
    payload["version"] = "next"
    with pytest.raises(ValueError, match="unsupported PoC contract version"):
        validate_poc_request(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("expiresAt", True),
        ("expiresAt", -1),
        ("expiresAt", 1.5),
    ],
)
def test_request_rejects_invalid_expiry(field, value):
    payload = valid_request()
    payload["grant"][field] = value
    with pytest.raises((TypeError, ValueError)):
        validate_poc_request(payload)


def test_request_rejects_invalid_constraints():
    payload = valid_request()
    payload["constraints"]["timeoutMs"] = 0
    with pytest.raises(ValueError, match="timeoutMs"):
        validate_poc_request(payload)

    payload = valid_request()
    payload["constraints"]["maxRetries"] = True
    with pytest.raises(TypeError, match="maxRetries"):
        validate_poc_request(payload)


def test_response_validates_character_usage_without_calling_it_tokens():
    response = {
        "version": POC_CONTRACT_VERSION,
        "requestId": "req-1",
        "model": "mock-model",
        "output": "hello",
        "usage": {"inputCharacters": 16, "outputCharacters": 5},
    }
    assert validate_poc_response(response)["usage"]["inputCharacters"] == 16
    assert "input_tokens" not in response["usage"]


def test_response_rejects_missing_or_unknown_fields_and_invalid_usage():
    with pytest.raises(ValueError, match="missing fields"):
        validate_poc_response({"requestId": "req-1"})

    missing_version = {
        "requestId": "req-1", "model": "mock-model", "output": "hello",
        "usage": {"inputCharacters": 1, "outputCharacters": 2},
    }
    with pytest.raises(ValueError, match="missing fields.*version"):
        validate_poc_response(missing_version)

    unsupported_version = {
        "version": "next", "requestId": "req-1", "model": "mock-model",
        "output": "hello", "usage": {"inputCharacters": 1, "outputCharacters": 2},
    }
    with pytest.raises(ValueError, match="unsupported PoC contract version"):
        validate_poc_response(unsupported_version)

    response = {
        "version": POC_CONTRACT_VERSION,
        "requestId": "req-1",
        "model": "mock-model",
        "output": "hello",
        "usage": {"inputCharacters": 1, "outputCharacters": 2, "totalTokens": 3},
    }
    with pytest.raises(ValueError, match="unknown fields"):
        validate_poc_response(response)


def test_response_rejects_negative_and_boolean_character_counts():
    base = {
        "version": POC_CONTRACT_VERSION,
        "requestId": "req-1",
        "model": "mock-model",
        "output": "hello",
        "usage": {"inputCharacters": 1, "outputCharacters": 2},
    }
    base["usage"]["outputCharacters"] = -1
    with pytest.raises(ValueError, match="outputCharacters"):
        validate_poc_response(base)

    base["usage"]["outputCharacters"] = True
    with pytest.raises(TypeError, match="outputCharacters"):
        validate_poc_response(base)


def test_error_code_allowlist_is_explicit_and_closed():
    assert is_poc_error_code("POLICY_DENIED")
    assert not is_poc_error_code("SOME_NEW_ERROR")
    assert POC_ERROR_CODES == {
        "INVALID_REQUEST",
        "POLICY_DENIED",
        "TIMEOUT",
        "CANCELLED",
        "PROVIDER_UNAVAILABLE",
        "CONCURRENCY_LIMIT",
    }
