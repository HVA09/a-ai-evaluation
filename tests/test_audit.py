import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from a_ai_evaluation import api_keys
from a_ai_evaluation import sessions as sessions_module
from a_ai_evaluation.api_keys import create_api_key, revoke_api_key, set_api_key_role
from a_ai_evaluation.audit import append_audit_event, read_audit_events, verify_audit_log
from a_ai_evaluation.sessions import create_session, revoke_session


def test_audit_log_appends_ordered_hash_chained_events(tmp_path):
    path = tmp_path / "security-audit.jsonl"
    first = append_audit_event(path, "login.failed", actor="client:127.0.0.1",
                               details={"route": "/api/v1/overview", "status": 401})
    second = append_audit_event(path, "api_key.revoked", actor="local_cli",
                                details={"key_id": "key-1"})
    assert first["sequence"] == 1
    assert second["sequence"] == 2
    assert second["previous_hash"] == first["event_hash"]
    assert verify_audit_log(path) == {
        "valid": True, "event_count": 2, "last_hash": second["event_hash"]
    }
    assert [event["event_type"] for event in read_audit_events(path)] == [
        "login.failed", "api_key.revoked"
    ]
    assert path.stat().st_mode & 0o777 == 0o600


def test_audit_verification_detects_modified_record(tmp_path):
    path = tmp_path / "audit.jsonl"
    append_audit_event(path, "api_key.created", details={"key_id": "abc"})
    record = json.loads(path.read_text())
    record["details"]["key_id"] = "attacker"
    path.write_text(json.dumps(record) + "\n")
    with pytest.raises(RuntimeError, match="integrity"):
        verify_audit_log(path)
    with pytest.raises(RuntimeError, match="integrity"):
        append_audit_event(path, "another.event")


def test_audit_verification_detects_deleted_or_reordered_records(tmp_path):
    path = tmp_path / "audit.jsonl"
    append_audit_event(path, "one")
    append_audit_event(path, "two")
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n" + lines[0] + "\n")
    with pytest.raises(RuntimeError):
        read_audit_events(path)


def test_audit_rejects_incomplete_trailing_record(tmp_path):
    path = tmp_path / "audit.jsonl"
    append_audit_event(path, "one")
    path.write_text(path.read_text().rstrip("\n"))
    with pytest.raises(RuntimeError, match="integrity"):
        verify_audit_log(path)


def test_audit_refuses_symbolic_link_targets(tmp_path):
    real = tmp_path / "real-audit.jsonl"
    append_audit_event(real, "trusted.event")
    link = tmp_path / "audit-link.jsonl"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable on this platform")
    with pytest.raises(RuntimeError, match="symbolic link"):
        verify_audit_log(link)
    with pytest.raises(RuntimeError, match="symbolic link"):
        append_audit_event(link, "must.not.be.written")
    assert len(read_audit_events(real)) == 1


def test_audit_concurrent_thread_appends_preserve_complete_chain(tmp_path):
    path = tmp_path / "concurrent-audit.jsonl"
    event_count = 48
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(
            lambda index: append_audit_event(
                path, "concurrent.test", actor=f"worker:{index}",
                details={"index": index},
            ),
            range(event_count),
        ))
    events = read_audit_events(path)
    assert len(events) == event_count
    assert [event["sequence"] for event in events] == list(range(1, event_count + 1))
    assert verify_audit_log(path)["event_count"] == event_count


def test_key_and_session_lifecycle_events_never_include_secrets(tmp_path):
    audit = tmp_path / "audit.jsonl"
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "audit-test", role="admin", audit_path=audit)
    session = create_session(sessions, keys, key["secret"], audit_path=audit, now=1000)
    set_api_key_role(keys, key["key_id"], "viewer", audit_path=audit)
    revoke_session(sessions, session["session_id"], audit_path=audit)
    revoke_api_key(keys, key["key_id"], audit_path=audit)
    raw = audit.read_text()
    assert key["secret"] not in raw
    assert session["secret"] not in raw
    assert [event["event_type"] for event in read_audit_events(audit)] == [
        "api_key.created", "session.created", "api_key.role_changed",
        "session.revoked", "api_key.revoked",
    ]


def test_audit_cli_verifies_and_lists_events(tmp_path, monkeypatch, capsys):
    from a_ai_evaluation.cli import main
    audit = tmp_path / "cli-audit.jsonl"
    monkeypatch.setenv("A_EVAL_AUDIT_LOG_FILE", str(audit))
    keys = tmp_path / "keys.json"
    assert main([
        "dashboard-keys", "--store", str(keys), "create",
        "--name", "audit-cli", "--role", "viewer",
    ]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["role"] == "viewer"
    assert main(["audit", "verify"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["valid"] is True
    assert verified["event_count"] == 1
    assert main(["audit", "list", "--limit", "5"]) == 0
    events = json.loads(capsys.readouterr().out)
    assert events[0]["event_type"] == "api_key.created"
    assert created["secret"] not in json.dumps(events)


def test_api_key_mutations_roll_back_and_quarantine_when_audit_append_fails(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "rollback-test", role="admin")
    original = keys.read_text()

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(api_keys, "append_audit_event", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        revoke_api_key(keys, key["key_id"], audit_path=tmp_path / "audit.jsonl")
    assert keys.read_text() == original
    assert (tmp_path / ".keys.json.transaction-pending").exists()
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        api_keys.list_api_keys(keys)
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        set_api_key_role(keys, key["key_id"], "viewer", audit_path=tmp_path / "audit.jsonl")


def test_session_mutations_roll_back_and_quarantine_when_audit_append_fails(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "session-rollback", role="admin")
    session = create_session(sessions, keys, key["secret"], now=1000)
    original = sessions.read_text()

    def fail_audit(*_args, **_kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(sessions_module, "append_audit_event", fail_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        revoke_session(sessions, session["session_id"], audit_path=tmp_path / "audit.jsonl")
    assert sessions.read_text() == original
    assert (tmp_path / ".sessions.json.transaction-pending").exists()
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        sessions_module.list_sessions(sessions)
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        create_session(sessions, keys, key["secret"], audit_path=tmp_path / "audit.jsonl", now=2000)


def test_audit_cli_verifies_and_lists_only_verified_events(tmp_path, capsys):
    from a_ai_evaluation.cli import main
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "login.failed", actor="client:127.0.0.1")
    assert main(["audit", "--store", str(audit), "verify"]) == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["valid"] is True
    assert verified["event_count"] == 1
    assert main(["audit", "--store", str(audit), "list", "--limit", "1"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1
    assert listed[0]["event_type"] == "login.failed"


def test_audit_cli_rejects_invalid_limit(tmp_path):
    from a_ai_evaluation.cli import main
    audit = tmp_path / "audit.jsonl"
    with pytest.raises(SystemExit) as error:
        main(["audit", "--store", str(audit), "list", "--limit", "0"])
    assert error.value.code == 2
