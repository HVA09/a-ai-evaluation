import json
from datetime import UTC, datetime

import pytest

from a_ai_evaluation.audit import append_audit_event
from a_ai_evaluation.incidents import build_incident_report


def test_incident_report_maps_alerts_to_playbooks_and_keeps_safe_evidence():
    result = build_incident_report({"alerts": [
        {"code": "privileged_role_granted", "severity": "critical",
         "key_id": "key-7", "sequence": 4, "secret": "must-not-leak",
         "request_body": "private"},
        {"code": "repeated_authentication_failures", "severity": "high",
         "actor": "client:192.0.2.4", "count": 6, "threshold": 5},
    ]})
    assert result["incident_count"] == 2
    assert result["severity_counts"]["critical"] == 1
    assert result["incidents"][0]["code"] == "privileged_role_granted"
    serialized = json.dumps(result)
    assert "must-not-leak" not in serialized
    assert "private" not in serialized
    assert result["read_only"] is True


@pytest.mark.parametrize("code", [
    "api_key_role_changed", "repeated_authentication_failures",
    "repeated_authorization_denials", "repeated_rate_limit_events",
    "api_key_revoked", "session_revoked",
])
def test_every_alert_code_has_an_actionable_playbook(code):
    result = build_incident_report({"alerts": [{"code": code, "severity": "medium"}]})
    assert result["incidents"][0]["recommended_actions"]


def test_audit_integrity_failure_suppresses_untrusted_alerts():
    result = build_incident_report(
        {"alerts": [{"code": "privileged_role_granted", "severity": "critical",
                     "key_id": "untrusted"}]},
        audit_integrity_ok=False,
    )
    assert result["incident_count"] == 1
    assert result["incidents"][0]["code"] == "audit_integrity_failure"
    assert "untrusted" not in json.dumps(result)
    assert result["severity_counts"]["critical"] == 1


def test_incident_report_handles_empty_alerts():
    result = build_incident_report({"alerts": []})
    assert result["incident_count"] == 0
    assert result["incidents"] == []


def test_incident_report_rejects_unknown_or_malformed_alerts():
    with pytest.raises(ValueError, match="no incident playbook"):
        build_incident_report({"alerts": [{"code": "unknown"}]})
    with pytest.raises(ValueError, match="each alert"):
        build_incident_report({"alerts": ["bad"]})
    with pytest.raises(ValueError, match="must be a list"):
        build_incident_report({"alerts": None})


def test_incidents_cli_is_read_only_and_reports_audit_failure(tmp_path, capsys):
    from a_ai_evaluation.cli import main

    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.role_changed", actor="operator",
                       details={"key_id": "key-1", "new_role": "admin"},
                       timestamp=datetime.now(UTC))
    before = audit.read_bytes()
    assert main(["incidents", "--store", str(audit)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["incidents"][0]["code"] == "privileged_role_granted"
    assert audit.read_bytes() == before

    audit.write_text("tampered\n", encoding="utf-8")
    assert main(["incidents", "--store", str(audit)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["incidents"][0]["code"] == "audit_integrity_failure"
    assert report["audit_integrity_verified"] is False


def test_incident_report_rejects_non_boolean_integrity_flag():
    with pytest.raises(TypeError, match="boolean"):
        build_incident_report(None, audit_integrity_ok=1)
