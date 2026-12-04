"""Read-only security incident response playbooks."""

from __future__ import annotations

from typing import Any

_PLAYBOOKS = {
    "privileged_role_granted": ("Unexpected administrator privilege grant", (
        "Verify the change against an approved access request and identify the operator.",
        "Review key ownership, scopes, creation history, and recent audit activity.",
        "If unauthorized, preserve evidence and revoke the key through the approved process.",
        "Rotate dependent credentials and review access during the exposure window.",
    )),
    "api_key_role_changed": ("Unexpected API key role change", (
        "Verify the change against the approved access record.",
        "Review the key owner and recent activity.",
        "If unauthorized, revoke or restore the key through the approved procedure.",
    )),
    "repeated_authentication_failures": ("Repeated authentication failures", (
        "Confirm whether the actor is an expected client, health check, or deployment.",
        "Correlate nearby authentication and key-lifecycle events.",
        "Assess credential exposure and rotate affected credentials if compromise is plausible.",
        "Apply network restrictions only through an approved operational process.",
    )),
    "repeated_authorization_denials": ("Repeated authorization denials", (
        "Verify the principal role and scopes against intended access policy.",
        "Investigate unexpected privilege probing.",
        "Do not broaden permissions merely to silence the alert.",
    )),
    "repeated_rate_limit_events": ("Repeated rate-limit responses", (
        "Distinguish legitimate load from retry loops or abusive automation.",
        "Inspect service capacity and client retry/backoff behavior.",
        "Keep current limits until an authorized review is complete.",
    )),
    "api_key_revoked": ("API key revoked", (
        "Confirm the revocation was requested by an authorized operator.",
        "Check dependent integrations and secure replacement credential provisioning.",
        "If unexpected, review nearby audit events for account compromise.",
    )),
    "session_revoked": ("Dashboard session revoked", (
        "Confirm whether session termination was expected.",
        "If unexpected, review the parent key and related authentication activity.",
        "Establish a new session only after account status is verified.",
    )),
}

_AUDIT_FAILURE = (
    "Audit trail integrity or availability failure",
    (
        "Stop relying on alerts or output from the affected audit file.",
        "Preserve a forensic copy and filesystem metadata before attempting repair.",
        "Restrict write access and investigate edits, truncation, storage, or permission failures.",
        "Restore only from a separately protected known-good backup and verify the full chain.",
        "Resume monitoring only after integrity verification succeeds; document any gap.",
    ),
)

_SAFE_FIELDS = (
    "code", "severity", "actor", "count", "threshold", "window_seconds",
    "key_id", "session_id", "new_role", "sequence", "occurred_at",
    "first_seen", "last_seen",
)


def build_incident_report(
    alert_result: dict[str, Any] | None = None,
    *,
    audit_integrity_ok: bool = True,
) -> dict[str, Any]:
    """Map alerts to operator guidance; never mutate credentials or audit state."""
    if not isinstance(audit_integrity_ok, bool):
        raise TypeError("audit_integrity_ok must be a boolean")
    if audit_integrity_ok:
        if not isinstance(alert_result, dict):
            raise TypeError("alert_result must be an object when audit integrity is valid")
        alerts = alert_result.get("alerts")
        if not isinstance(alerts, list):
            raise ValueError("alert_result.alerts must be a list")
    else:
        alerts = []

    incidents = []
    if not audit_integrity_ok:
        title, actions = _AUDIT_FAILURE
        incidents.append({
            "code": "audit_integrity_failure",
            "severity": "critical",
            "title": title,
            "evidence": {"audit_integrity_verified": False},
            "recommended_actions": list(actions),
        })

    for alert in alerts:
        if not isinstance(alert, dict):
            raise ValueError("each alert must be an object")
        code = alert.get("code")
        if code not in _PLAYBOOKS:
            raise ValueError(f"no incident playbook is defined for alert code: {code!r}")
        title, actions = _PLAYBOOKS[code]
        evidence = {key: alert[key] for key in _SAFE_FIELDS if key in alert}
        incidents.append({
            "code": code,
            "severity": alert.get("severity", "low"),
            "title": title,
            "evidence": evidence,
            "recommended_actions": list(actions),
        })

    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    incidents.sort(key=lambda item: (order.get(item["severity"], 4), item["code"]))
    counts = {level: sum(item["severity"] == level for item in incidents)
              for level in ("critical", "high", "medium", "low")}
    return {
        "schema_version": "1.0",
        "read_only": True,
        "audit_integrity_verified": audit_integrity_ok,
        "incident_count": len(incidents),
        "severity_counts": counts,
        "incidents": incidents,
    }
