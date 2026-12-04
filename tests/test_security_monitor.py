import json
from datetime import UTC, datetime

import pytest

from a_ai_evaluation.audit import append_audit_event
from a_ai_evaluation.security_monitor import evaluate_security_alerts


def _stamp(seconds):
    return datetime.fromtimestamp(seconds, UTC)


def test_alerts_group_repeated_authentication_failures_by_actor(tmp_path):
    audit = tmp_path / "audit.jsonl"
    for _ in range(5):
        append_audit_event(
            audit, "http.request", actor="client:192.0.2.10",
            details={"method": "GET", "route": "/api/v1/overview", "status": 401},
        )
    result = evaluate_security_alerts(
        str(audit), failed_auth_threshold=5, now=datetime.now(UTC).timestamp() + 1,
    )
    alert, = result["alerts"]
    assert alert["alert_type"] == "repeated_authentication_failures"
    assert alert["severity"] == "high"
    assert alert["count"] == 5
    assert alert["actor"] == "client:192.0.2.10"


def test_alerts_do_not_trigger_below_threshold_or_across_actors(tmp_path):
    audit = tmp_path / "audit.jsonl"
    for actor in ("client:192.0.2.1", "client:192.0.2.2", "client:192.0.2.3"):
        append_audit_event(audit, "http.request", actor=actor, details={"status": 401})
    result = evaluate_security_alerts(
        str(audit), failed_auth_threshold=3, now=datetime.now(UTC).timestamp() + 1,
    )
    assert result["alert_count"] == 0


def test_alerts_detect_scope_denials_and_privileged_role_changes(tmp_path):
    audit = tmp_path / "audit.jsonl"
    for _ in range(4):
        append_audit_event(audit, "http.request", actor="client:192.0.2.20",
                           details={"status": 403})
    append_audit_event(audit, "api_key.role_changed", actor="local_cli",
                       details={"key_id": "key-1", "old_role": "viewer", "new_role": "admin"})
    result = evaluate_security_alerts(
        str(audit), forbidden_threshold=4, now=datetime.now(UTC).timestamp() + 1,
    )
    assert {item["alert_type"] for item in result["alerts"]} == {
        "repeated_scope_denials", "privileged_role_change",
    }
    admin_alert = next(item for item in result["alerts"]
                       if item["alert_type"] == "privileged_role_change")
    assert admin_alert["severity"] == "high"
    assert admin_alert["details"]["new_role"] == "admin"


def test_alerts_include_credential_revocations_without_secret_material(tmp_path):
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.revoked", actor="local_cli",
                       details={"key_id": "key-safe"})
    append_audit_event(audit, "session.revoked", actor="local_cli",
                       details={"session_id": "session-safe", "key_id": "key-safe"})
    result = evaluate_security_alerts(str(audit), now=datetime.now(UTC).timestamp() + 1)
    assert {item["alert_type"] for item in result["alerts"]} == {
        "api_key_revoked", "session_revoked",
    }
    assert "secret" not in json.dumps(result).lower()


def test_alerts_ignore_events_outside_window_and_future_events(tmp_path):
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "http.request", actor="client:192.0.2.30",
                       details={"status": 401}, timestamp=_stamp(100))
    append_audit_event(audit, "http.request", actor="client:192.0.2.30",
                       details={"status": 401}, timestamp=_stamp(1000))
    result = evaluate_security_alerts(
        str(audit), window_seconds=100, failed_auth_threshold=1, now=500,
    )
    assert result["alert_count"] == 0
    assert result["evaluated_event_count"] == 0


@pytest.mark.parametrize("kwargs", [
    {"window_seconds": 0}, {"window_seconds": float("nan")},
    {"failed_auth_threshold": 0}, {"forbidden_threshold": True},
    {"now": float("inf")},
])
def test_alerts_reject_invalid_configuration(tmp_path, kwargs):
    with pytest.raises((TypeError, ValueError)):
        evaluate_security_alerts(str(tmp_path / "missing.jsonl"), **kwargs)


def test_alerts_refuse_to_read_tampered_audit_log(tmp_path):
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.revoked", details={"key_id": "key-1"})
    record = json.loads(audit.read_text())
    record["details"]["key_id"] = "tampered"
    audit.write_text(json.dumps(record) + "\n")
    with pytest.raises(RuntimeError, match="integrity"):
        evaluate_security_alerts(str(audit))


def test_alerts_cli_emits_json_and_uses_configured_threshold(tmp_path, capsys):
    from a_ai_evaluation.cli import main

    audit = tmp_path / "cli-audit.jsonl"
    for _ in range(2):
        append_audit_event(audit, "http.request", actor="client:198.51.100.8",
                           details={"status": 401})
    assert main([
        "alerts", "--store", str(audit), "--failed-auth-threshold", "2",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["alert_count"] == 1
    assert result["alerts"][0]["alert_type"] == "repeated_authentication_failures"


def test_alerts_cli_fails_closed_for_corrupt_audit(tmp_path):
    from a_ai_evaluation.cli import main

    audit = tmp_path / "corrupt-audit.jsonl"
    append_audit_event(audit, "http.request", details={"status": 401})
    audit.write_text(audit.read_text().replace('"status":401', '"status":403'))
    with pytest.raises(SystemExit) as error:
        main(["alerts", "--store", str(audit)])
    assert error.value.code == 2
