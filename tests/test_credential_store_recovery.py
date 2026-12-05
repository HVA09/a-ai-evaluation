"""Failure-oriented tests for operator-approved credential-store restore."""
import json
from pathlib import Path

import pytest

from a_ai_evaluation._recovery import _marker, _transaction_marker
from a_ai_evaluation.audit import append_audit_event, read_audit_events
from a_ai_evaluation.credential_store_recovery import restore_credential_store


def _pending(store, *, kind="api-key", tx="a" * 32, event="api_key.revoked"):
    marker = _transaction_marker(store)
    marker.write_text(json.dumps({
        "version": 1, "transaction_id": tx, "store": kind, "event_type": event,
    }) + "\n", encoding="utf-8")
    return marker


def _api_backup(path):
    path.write_text(json.dumps({"schema_version": "1.0", "keys": []}) + "\n")
    return path


def test_restore_requires_explicit_confirmation(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    with pytest.raises(ValueError, match="acknowledgment"):
        restore_credential_store(store, backup, tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator")
    assert marker.exists()


def test_restore_validated_backup_audits_before_releasing_marker(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text('{"broken":true}')
    marker = _pending(store)
    quarantine = _marker(store)
    quarantine.write_text("rollback failed\n")
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"

    result = restore_credential_store(store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="incident-operator", confirm=True)

    assert result["status"] == "restored"
    assert json.loads(store.read_text()) == {"schema_version": "1.0", "keys": []}
    assert not marker.exists() and not quarantine.exists()
    events = read_audit_events(audit)
    assert len(events) == 1
    assert events[0]["event_type"] == "credential_store.recovered"
    assert events[0]["actor"] == "incident-operator"
    assert events[0]["details"]["transaction_id"] == "a" * 32
    assert "token" not in json.dumps(events[0]["details"])


def test_restore_rejects_corrupt_audit_and_keeps_markers(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "ordinary")
    audit.write_text(audit.read_text().replace("ordinary", "tampered"))
    with pytest.raises(RuntimeError, match="integrity"):
        restore_credential_store(store, _api_backup(tmp_path / "backup.json"), audit,
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists()


def test_restore_rejects_invalid_backup_without_mutating_store(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text('{"old":"contents"}')
    before = store.read_bytes()
    marker = _pending(store)
    backup = tmp_path / "backup.json"
    backup.write_text('{"schema_version":"wrong","keys":[]}')
    with pytest.raises(RuntimeError, match="schema"):
        restore_credential_store(store, backup, tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert store.read_bytes() == before
    assert marker.exists()


def test_restore_rejects_symlink_backup(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    real = _api_backup(tmp_path / "real.json")
    backup = tmp_path / "backup.json"
    try:
        backup.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links unavailable")
    with pytest.raises(RuntimeError, match="symbolic link"):
        restore_credential_store(store, backup, tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists()


def test_restore_refuses_wrong_expected_transaction_id(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    with pytest.raises(RuntimeError, match="does not match"):
        restore_credential_store(store, _api_backup(tmp_path / "backup.json"), tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="b" * 32, actor="operator", confirm=True)
    assert marker.exists()


def test_restore_audit_append_failure_keeps_marker_and_quarantine(tmp_path, monkeypatch):
    import a_ai_evaluation.credential_store_recovery as recovery

    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    quarantine = _marker(store)
    quarantine.write_text("quarantine")
    backup = _api_backup(tmp_path / "backup.json")

    def fail(*args, **kwargs):
        raise OSError("audit unavailable")

    monkeypatch.setattr(recovery, "append_audit_event", fail)
    with pytest.raises(OSError, match="audit unavailable"):
        recovery.restore_credential_store(store, backup, tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists() and quarantine.exists()


def test_restore_is_idempotent_after_audit_append_before_marker_unlink(tmp_path, monkeypatch):
    import a_ai_evaluation.credential_store_recovery as recovery

    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    original_unlink = Path.unlink

    def fail_pending_unlink(path, *args, **kwargs):
        if path == marker:
            raise OSError("simulated crash before marker release")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_pending_unlink)
    with pytest.raises(OSError, match="simulated crash"):
        recovery.restore_credential_store(store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists()
    monkeypatch.setattr(Path, "unlink", original_unlink)

    result = recovery.restore_credential_store(store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert result["status"] == "restored"
    assert len(read_audit_events(audit)) == 1



def test_restore_validates_and_restores_session_store(tmp_path):
    store = tmp_path / "sessions.json"
    store.write_text("{}")
    marker = _pending(store, kind="session", event="session.revoked")
    backup = tmp_path / "sessions-backup.json"
    backup.write_text(json.dumps({"schema_version": "1.0", "sessions": []}) + "\\n")
    audit = tmp_path / "audit.jsonl"

    result = restore_credential_store(store, backup, audit, store_name="session",
        expected_transaction_id="a" * 32, actor="session-operator", confirm=True)

    assert result["status"] == "restored"
    assert json.loads(store.read_text()) == {"schema_version": "1.0", "sessions": []}
    assert not marker.exists()
    event = read_audit_events(audit)[0]
    assert event["details"]["store"] == "session"
