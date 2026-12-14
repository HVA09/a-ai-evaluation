import json
from datetime import UTC, datetime, timedelta

import pytest

from a_ai_evaluation.audit import append_audit_event
from a_ai_evaluation.security_alerts import evaluate_security_alerts


def _event(path, event_type, *, actor="system", details=None, seconds_ago=0, now=None):
    current = now or datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    return append_audit_event(
        path,
        event_type,
        actor=actor,
        details=details or {},
        timestamp=current - timedelta(seconds=seconds_ago),
    )


def test_security_alerts_detect_repeated_auth_denials_and_rate_limits(tmp_path):
    audit = tmp_path / "audit.jsonl"
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    for _ in range(3):
        _event(audit, "http.request", actor="client:192.0.2.10",
               details={"status": 401}, seconds_ago=20, now=now)
    for _ in range(2):
        _event(audit, "http.request", actor="client:192.0.2.11",
               details={"status": 403}, seconds_ago=15, now=now)
    for _ in range(4):
        _event(audit, "http.request", actor="client:192.0.2.12",
               details={"status": 429}, seconds_ago=10, now=now)

    result = evaluate_security_alerts(
        audit, now=now, failed_auth_threshold=3,
        forbidden_threshold=2, rate_limit_threshold=4,
    )
    assert result["events_analyzed"] == 9
    assert result["alert_count"] == 3
    assert result["severity_counts"] == {
        "critical": 0, "high": 1, "medium": 2, "low": 0,
    }
    assert {item["code"] for item in result["alerts"]} == {
        "repeated_authentication_failures",
        "repeated_authorization_denials",
        "repeated_rate_limit_events",
    }


def test_security_alerts_flag_admin_role_grant_and_credential_revocations(tmp_path):
    audit = tmp_path / "audit.jsonl"
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    _event(audit, "api_key.role_changed", actor="local_cli",
           details={"key_id": "key-1", "old_role": "viewer", "new_role": "admin"},
           now=now)
    _event(audit, "api_key.revoked", actor="local_cli",
           details={"key_id": "key-2"}, now=now)
    _event(audit, "session.revoked", actor="local_cli",
           details={"session_id": "session-1"}, now=now)

    result = evaluate_security_alerts(audit, now=now)
    assert [item["code"] for item in result["alerts"]] == [
        "privileged_role_granted", "api_key_revoked", "session_revoked",
    ]
    assert result["alerts"][0]["severity"] == "critical"
    assert result["alerts"][0]["key_id"] == "key-1"


def test_security_alerts_ignore_events_outside_window_and_future_events(tmp_path):
    audit = tmp_path / "audit.jsonl"
    now = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
    for age in (600, 601, -5):
        _event(audit, "http.request", actor="client:192.0.2.20",
               details={"status": 401}, seconds_ago=age, now=now)
    result = evaluate_security_alerts(
        audit, now=now, window_seconds=300, failed_auth_threshold=1,
    )
    assert result["events_analyzed"] == 0
    assert result["alerts"] == []


def test_security_alerts_require_verified_audit_chain(tmp_path):
    audit = tmp_path / "audit.jsonl"
    _event(audit, "http.request", details={"status": 401})
    record = json.loads(audit.read_text(encoding="utf-8"))
    record["details"]["status"] = 200
    audit.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="integrity"):
        evaluate_security_alerts(audit)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"window_seconds": 0},
        {"failed_auth_threshold": 0},
        {"forbidden_threshold": -1},
        {"rate_limit_threshold": True},
    ],
)
def test_security_alerts_reject_invalid_thresholds(tmp_path, kwargs):
    with pytest.raises(ValueError):
        evaluate_security_alerts(tmp_path / "missing.jsonl", **kwargs)


def test_security_alerts_reject_naive_now(tmp_path):
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_security_alerts(
            tmp_path / "missing.jsonl", now=datetime(2026, 12, 4, 12, 0),
        )


def test_alerts_cli_outputs_read_only_analysis(tmp_path, capsys):
    from a_ai_evaluation.cli import main

    audit = tmp_path / "audit.jsonl"
    now = datetime.now(UTC)
    for _ in range(2):
        _event(audit, "http.request", actor="client:192.0.2.30",
               details={"status": 401}, now=now)

    assert main([
        "alerts", "--store", str(audit),
        "--failed-auth-threshold", "2",
    ]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["alert_count"] == 1
    assert output["alerts"][0]["code"] == "repeated_authentication_failures"
    assert len(audit.read_text(encoding="utf-8").splitlines()) == 2
