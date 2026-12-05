# Security Policy Enforcement

The policy_enforcement module provides deterministic, fail-closed checks for dashboard runtime configuration metadata.

## Mandatory controls
- Bind the dashboard to a literal loopback IP address (127.0.0.1 or ::1).
- Use bearer or api_keys authentication.
- Require credential strength metadata of at least 32 characters.
- Keep security audit logging enabled.
- Keep session TTL between 60 seconds and 30 days.

## Python API
    from a_ai_evaluation.policy_enforcement import enforce_security_policy
    report = enforce_security_policy({
        "bind_host": "127.0.0.1",
        "auth_mode": "api_keys",
        "auth_secret_length": 48,
        "audit_enabled": True,
        "session_ttl_seconds": 28800,
    })

evaluate_security_policy returns structured pass/fail controls. enforce_security_policy raises
SecurityPolicyError if any mandatory control fails, allowing callers to reject startup or deployment
configuration. Neither function changes credentials, sessions, permissions, audit data, or process
configuration.

The evaluator checks caller-supplied metadata, not the live process. Never pass secret values;
provide only credential length. This is a guardrail, not a compliance certification.
