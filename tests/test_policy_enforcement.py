import pytest

from a_ai_evaluation.policy_enforcement import (
    SecurityPolicyError,
    enforce_security_policy,
    evaluate_security_policy,
)


def safe_config():
    return {
        "bind_host": "127.0.0.1",
        "auth_mode": "api_keys",
        "auth_secret_length": 48,
        "audit_enabled": True,
        "session_ttl_seconds": 3600,
    }


def test_policy_passes_safe_configuration():
    report = evaluate_security_policy(safe_config())
    assert report["passed"] is True
    assert report["summary"] == {"pass": 5, "fail": 0}


@pytest.mark.parametrize(("field", "value", "code"), [
    ("bind_host", "0.0.0.0", "loopback_binding"),
    ("bind_host", "::", "loopback_binding"),
    ("auth_secret_length", 31, "credential_strength"),
    ("audit_enabled", False, "audit_logging"),
    ("session_ttl_seconds", 59, "session_lifetime"),
    ("session_ttl_seconds", 2592001, "session_lifetime"),
])
def test_policy_reports_mandatory_violations(field, value, code):
    config = safe_config()
    config[field] = value
    report = evaluate_security_policy(config)
    assert report["passed"] is False
    assert code in {
        item["control"] for item in report["controls"] if item["status"] == "fail"
    }


def test_enforcement_fails_closed():
    config = safe_config()
    config["bind_host"] = "0.0.0.0"
    with pytest.raises(SecurityPolicyError) as error:
        enforce_security_policy(config)
    assert error.value.violations[0]["control"] == "loopback_binding"


def test_enforcement_accepts_compliant_configuration():
    assert enforce_security_policy(safe_config())["passed"] is True


@pytest.mark.parametrize("config", [None, [], {}, {"bind_host": "localhost"}])
def test_policy_rejects_invalid_shape(config):
    with pytest.raises((TypeError, ValueError)):
        evaluate_security_policy(config)


@pytest.mark.parametrize(("field", "value"), [
    ("auth_secret_length", True),
    ("auth_secret_length", -1),
    ("audit_enabled", 1),
    ("session_ttl_seconds", True),
    ("session_ttl_seconds", 1.5),
    ("auth_mode", "none"),
    ("bind_host", "localhost"),
])
def test_policy_rejects_malformed_values(field, value):
    config = safe_config()
    config[field] = value
    with pytest.raises((TypeError, ValueError)):
        evaluate_security_policy(config)
