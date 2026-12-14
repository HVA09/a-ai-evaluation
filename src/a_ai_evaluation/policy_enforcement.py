"""Deterministic enforcement checks for dashboard security configuration."""

from __future__ import annotations

import ipaddress
from typing import Any


class SecurityPolicyError(ValueError):
    """Raised when a runtime configuration violates mandatory security policy."""

    def __init__(self, violations: list[dict[str, str]]) -> None:
        self.violations = violations
        super().__init__("security policy rejected configuration: " + ", ".join(
            item["control"] for item in violations
        ))


def evaluate_security_policy(configuration: dict[str, Any]) -> dict[str, Any]:
    """Evaluate safe runtime metadata. Never pass credential material."""
    if not isinstance(configuration, dict):
        raise TypeError("configuration must be an object")
    required = {
        "bind_host", "auth_mode", "auth_secret_length", "audit_enabled",
        "session_ttl_seconds",
    }
    if set(configuration) != required:
        raise ValueError("configuration must contain exactly the documented policy fields")
    host = configuration["bind_host"]
    if not isinstance(host, str) or not host.strip():
        raise ValueError("bind_host must be a non-empty IP address")
    try:
        address = ipaddress.ip_address(host)
    except ValueError as exc:
        raise ValueError("bind_host must be a literal IP address") from exc
    auth_mode = configuration["auth_mode"]
    if not isinstance(auth_mode, str) or auth_mode not in {"bearer", "api_keys"}:
        raise ValueError("auth_mode must be bearer or api_keys")
    secret_length = configuration["auth_secret_length"]
    if not isinstance(secret_length, int) or isinstance(secret_length, bool) or secret_length < 0:
        raise ValueError("auth_secret_length must be a non-negative integer")
    audit_enabled = configuration["audit_enabled"]
    if not isinstance(audit_enabled, bool):
        raise TypeError("audit_enabled must be a boolean")
    ttl = configuration["session_ttl_seconds"]
    if not isinstance(ttl, int) or isinstance(ttl, bool):
        raise TypeError("session_ttl_seconds must be an integer")
    checks = [
        ("loopback_binding", address.is_loopback, "Dashboard must bind to loopback only."),
        ("authentication_mode", True, "A supported bearer authentication mode is configured."),
        ("credential_strength", secret_length >= 32,
         "Credential length must be at least 32 characters."),
        ("audit_logging", audit_enabled, "Security audit logging must be enabled."),
        ("session_lifetime", 60 <= ttl <= 30 * 24 * 60 * 60,
         "Session TTL must be between 60 seconds and 30 days."),
    ]
    controls = [
        {"control": code, "status": "pass" if passed else "fail", "finding": message}
        for code, passed, message in checks
    ]
    failures = [item for item in controls if item["status"] == "fail"]
    return {
        "schema_version": "1.0",
        "report_type": "security_policy_evaluation",
        "passed": not failures,
        "enforced": True,
        "controls": controls,
        "summary": {"pass": len(controls) - len(failures), "fail": len(failures)},
        "limitations": [
            "Validates supplied metadata only; it does not inspect live process state.",
            "Pass auth_secret_length only; never pass or log the secret itself.",
            "A passing report is not a compliance certification.",
        ],
    }


def enforce_security_policy(configuration: dict[str, Any]) -> dict[str, Any]:
    """Return the report or fail closed when a mandatory control fails."""
    report = evaluate_security_policy(configuration)
    failures = [item for item in report["controls"] if item["status"] == "fail"]
    if failures:
        raise SecurityPolicyError(failures)
    return report
