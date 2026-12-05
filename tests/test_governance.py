import json
from datetime import UTC, datetime

import pytest

from a_ai_evaluation.api_keys import create_api_key, revoke_api_key
from a_ai_evaluation.audit import append_audit_event
from a_ai_evaluation.governance import evaluate_security_governance
from a_ai_evaluation.sessions import create_session


def test_governance_report_summarizes_keys_sessions_and_audit_without_secrets(tmp_path):
    audit, keys, sessions = (tmp_path / "audit.jsonl", tmp_path / "keys.json",
                             tmp_path / "sessions.json")
    key = create_api_key(keys, "governance-admin", role="admin", audit_path=audit)
    session = create_session(sessions, keys, key["secret"], now=1_000, ttl_seconds=60,
                             audit_path=audit)
    revoke_api_key(keys, key["key_id"], audit_path=audit)
    report = evaluate_security_governance(
        audit, api_keys_path=keys, sessions_path=sessions,
        now=datetime.fromtimestamp(1_100, UTC), review_after_days=90,
    )
    assert report["read_only"] is True and report["certification"] is False
    key_evidence = next(item for item in report["controls"]
                        if item["control"] == "api_key_inventory")["evidence"]
    assert key_evidence["revoked_keys"] == 1
    session_evidence = next(item for item in report["controls"]
                            if item["control"] == "session_inventory")["evidence"]
    assert session_evidence["expired_unrevoked_sessions"] == 1
    serialized = json.dumps(report)
    assert key["secret"] not in serialized and session["secret"] not in serialized
    assert "token_sha256" not in serialized


def test_governance_flags_active_admin_and_overdue_key_for_review(tmp_path):
    from a_ai_evaluation.api_keys import _read, _write
    audit, keys = tmp_path / "audit.jsonl", tmp_path / "keys.json"
    key = create_api_key(keys, "old-admin", role="admin")
    data = _read(keys)
    data["keys"][0]["created_at"] = "2020-01-01T00:00:00+00:00"
    _write(keys, data)
    report = evaluate_security_governance(
        audit, api_keys_path=keys, now=datetime(2026, 1, 1, tzinfo=UTC),
    )
    item = next(item for item in report["controls"] if item["control"] == "api_key_inventory")
    assert item["status"] == "review"
    assert item["evidence"]["active_admin_keys"] == 1
    assert item["evidence"]["active_keys_due_for_review"] == 1
    assert key["secret"] not in json.dumps(report)


def test_governance_suppresses_inventory_when_audit_is_tampered(tmp_path):
    audit, keys = tmp_path / "audit.jsonl", tmp_path / "keys.json"
    create_api_key(keys, "do-not-report", role="admin")
    append_audit_event(audit, "test.event")
    record = json.loads(audit.read_text())
    record["actor"] = "tampered"
    audit.write_text(json.dumps(record) + "\n")
    report = evaluate_security_governance(audit, api_keys_path=keys)
    assert report["summary"]["fail"] == 1
    assert len(report["controls"]) == 1
    assert "active_admin_keys" not in json.dumps(report)


def test_governance_marks_missing_stores_not_configured(tmp_path):
    report = evaluate_security_governance(
        tmp_path / "missing-audit.jsonl", api_keys_path=tmp_path / "missing-keys.json",
        sessions_path=tmp_path / "missing-sessions.json",
    )
    assert report["summary"]["pass"] == 1
    assert report["summary"]["not_configured"] == 2


@pytest.mark.parametrize("days", [0, -1, True, 1.5, "90"])
def test_governance_rejects_invalid_review_period(tmp_path, days):
    with pytest.raises(ValueError, match="review_after_days"):
        evaluate_security_governance(tmp_path / "audit.jsonl", review_after_days=days)


def test_governance_rejects_naive_now(tmp_path):
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_security_governance(tmp_path / "audit.jsonl", now=datetime(2026, 1, 1))


def test_governance_cli_emits_read_only_report(tmp_path, capsys):
    from a_ai_evaluation.cli import main
    audit, keys = tmp_path / "audit.jsonl", tmp_path / "keys.json"
    create_api_key(keys, "cli-key", role="viewer")
    assert main(["governance", "--audit-store", str(audit), "--keys-store", str(keys),
                 "--sessions-store", str(tmp_path / "missing.json")]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["read_only"] is True
    assert output["report_type"] == "security_governance_readiness"


def test_governance_cli_rejects_invalid_review_period():
    from a_ai_evaluation.cli import main
    with pytest.raises(SystemExit) as error:
        main(["governance", "--review-after-days", "0"])
    assert error.value.code == 2
