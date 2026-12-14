"""Offline validators for the draft A Core Python Gateway PoC wire shape.

This module deliberately performs no I/O. The PoC contract is not a released API;
these helpers do not provide authentication, transport, or production connectivity.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

POC_CONTRACT_VERSION = "2026-12-01"

POC_ERROR_CODES = frozenset(
    {
        "INVALID_REQUEST",
        "POLICY_DENIED",
        "TIMEOUT",
        "CANCELLED",
        "PROVIDER_UNAVAILABLE",
        "CONCURRENCY_LIMIT",
    }
)


def _object(name: str, value: object, required: set[str], optional: set[str] | None = None) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be an object")
    allowed = required | (optional or set())
    missing = required - value.keys()
    unknown = value.keys() - allowed
    if missing:
        raise ValueError(f"{name} is missing fields: {', '.join(sorted(missing))}")
    if unknown:
        raise ValueError(f"{name} has unknown fields: {', '.join(sorted(unknown))}")
    return value


def _string(name: str, value: object) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} must not be empty")


def _string_list(name: str, value: object) -> None:
    if not isinstance(value, list):
        raise TypeError(f"{name} must be a list of strings")
    for item in value:
        _string(f"{name} item", item)


def _integer(name: str, value: object, *, minimum: int = 0) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")


def validate_poc_request(payload: object) -> Mapping[str, Any]:
    """Validate the observed PoC request envelope and return the original mapping.

    This is intentionally strict about known envelope keys, but does not interpret
    gateway policy or authenticate caller/grant data.
    """
    request = _object(
        "request",
        payload,
        {"version", "requestId", "caller", "capability", "grant", "model", "input"},
        {"constraints"},
    )
    _string("version", request["version"])
    if request["version"] != POC_CONTRACT_VERSION:
        raise ValueError(f"unsupported PoC contract version: {request['version']}")
    _string("requestId", request["requestId"])
    _string("capability", request["capability"])
    _string("model", request["model"])

    caller = _object("caller", request["caller"], {"serviceId", "productId"})
    _string("caller.serviceId", caller["serviceId"])
    _string("caller.productId", caller["productId"])

    grant = _object(
        "grant",
        request["grant"],
        {"subject", "capabilities", "allowedModels", "expiresAt"},
    )
    _string("grant.subject", grant["subject"])
    _string_list("grant.capabilities", grant["capabilities"])
    _string_list("grant.allowedModels", grant["allowedModels"])
    _integer("grant.expiresAt", grant["expiresAt"], minimum=1)

    input_data = _object("input", request["input"], {"prompt"})
    _string("input.prompt", input_data["prompt"])

    if "constraints" in request:
        constraints = _object("constraints", request["constraints"], set(), {"timeoutMs", "maxRetries"})
        if "timeoutMs" in constraints:
            _integer("constraints.timeoutMs", constraints["timeoutMs"], minimum=1)
        if "maxRetries" in constraints:
            _integer("constraints.maxRetries", constraints["maxRetries"])

    return request


def validate_poc_response(payload: object) -> Mapping[str, Any]:
    """Validate the observed mock response; usage remains character counts, not tokens."""
    response = _object("response", payload, {"version", "requestId", "model", "output", "usage"})
    _string("version", response["version"])
    if response["version"] != POC_CONTRACT_VERSION:
        raise ValueError(f"unsupported PoC contract version: {response['version']}")
    _string("requestId", response["requestId"])
    _string("model", response["model"])
    if not isinstance(response["output"], str):
        raise TypeError("output must be a string")

    usage = _object("usage", response["usage"], {"inputCharacters", "outputCharacters"})
    _integer("usage.inputCharacters", usage["inputCharacters"])
    _integer("usage.outputCharacters", usage["outputCharacters"])
    return response


def is_poc_error_code(value: object) -> bool:
    """Return whether value is one of the error codes observed in the draft PoC."""
    return isinstance(value, str) and value in POC_ERROR_CODES
