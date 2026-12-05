import json

import pytest

from a_ai_evaluation import api_keys, sessions
from a_ai_evaluation.api_keys import create_api_key
from a_ai_evaluation.sessions import create_session


def test_api_key_store_rejects_symlink_reads_and_writes(tmp_path):
    real = tmp_path / "real-keys.json"
    create_api_key(real, "real-key")
    link = tmp_path / "keys-link.json"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(RuntimeError, match="symbolic link"):
        api_keys.list_api_keys(link)
    with pytest.raises(RuntimeError, match="symbolic link"):
        api_keys._write(link, {"schema_version": "1.0", "keys": []})
    assert len(api_keys.list_api_keys(real)) == 1


def test_session_store_rejects_symlink_reads_and_writes(tmp_path):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "session-parent")
    real = tmp_path / "real-sessions.json"
    create_session(real, keys, key["secret"])
    link = tmp_path / "sessions-link.json"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(RuntimeError, match="symbolic link"):
        sessions.list_sessions(link)
    with pytest.raises(RuntimeError, match="symbolic link"):
        sessions._write(link, {"schema_version": "1.0", "sessions": []})
    assert len(sessions.list_sessions(real)) == 1


@pytest.mark.parametrize("module", [api_keys, sessions])
def test_atomic_store_write_failure_preserves_previous_file(tmp_path, monkeypatch, module):
    target = tmp_path / "store.json"
    original = {"schema_version": "1.0", "keys": []}
    replacement = {"schema_version": "1.0", "keys": [{"key_id": "new"}]}
    if module is sessions:
        original = {"schema_version": "1.0", "sessions": []}
        replacement = {"schema_version": "1.0", "sessions": [{"session_id": "new"}]}
    module._write(target, original)
    before = target.read_bytes()

    def fail_replace(*_args, **_kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        module._write(target, replacement)
    assert target.read_bytes() == before
    assert json.loads(target.read_text()) == original
    assert list(tmp_path.glob(".store.json.*")) == []


def test_api_key_store_create_is_exclusive_and_does_not_overwrite(tmp_path):
    target = tmp_path / "keys.json"
    first = create_api_key(target, "first")
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        api_keys._write(
            target, {"schema_version": "1.0", "keys": []}, create=True
        )
    assert target.read_bytes() == before
    assert api_keys.authenticate_api_key(target, first["secret"]) is not None


def _multiprocess_create_key(args):
    path, index = args
    from a_ai_evaluation.api_keys import create_api_key
    return create_api_key(path, f"process-{index}")["key_id"]


def _multiprocess_append_audit(args):
    path, index = args
    from a_ai_evaluation.audit import append_audit_event
    append_audit_event(path, "process.test", details={"index": index})


def test_api_key_store_serializes_independent_process_updates(tmp_path):
    from concurrent.futures import ProcessPoolExecutor
    target = str(tmp_path / "process-keys.json")
    count = 8
    with ProcessPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(_multiprocess_create_key, [(target, i) for i in range(count)]))
    assert len(set(ids)) == count
    assert len(api_keys.list_api_keys(target)) == count


def test_audit_serializes_independent_process_appends(tmp_path):
    from concurrent.futures import ProcessPoolExecutor

    from a_ai_evaluation.audit import read_audit_events, verify_audit_log
    target = str(tmp_path / "process-audit.jsonl")
    count = 12
    with ProcessPoolExecutor(max_workers=4) as pool:
        list(pool.map(_multiprocess_append_audit, [(target, i) for i in range(count)]))
    events = read_audit_events(target)
    assert len(events) == count
    assert [event["sequence"] for event in events] == list(range(1, count + 1))
    assert verify_audit_log(target)["event_count"] == count


def test_api_key_mutations_roll_back_when_audit_append_fails(tmp_path, monkeypatch):
    target = tmp_path / "keys.json"
    audit = tmp_path / "audit.jsonl"
    created = create_api_key(target, "before")
    original = target.read_bytes()

    def fail_audit(*_args, **_kwargs):
        raise OSError("simulated audit failure")

    monkeypatch.setattr(api_keys, "append_audit_event", fail_audit)
    with pytest.raises(OSError, match="simulated audit failure"):
        create_api_key(target, "after", audit_path=audit)
    assert target.read_bytes() == original

    with pytest.raises(OSError, match="simulated audit failure"):
        api_keys.revoke_api_key(target, created["key_id"], audit_path=audit)
    assert api_keys.authenticate_api_key(target, created["secret"]) is not None

    with pytest.raises(OSError, match="simulated audit failure"):
        api_keys.set_api_key_role(
            target, created["key_id"], "admin", audit_path=audit
        )
    assert api_keys.list_api_keys(target)[0]["role"] == created["role"]
    assert not audit.exists()


def test_session_mutations_roll_back_when_audit_append_fails(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "session-parent")
    target = tmp_path / "sessions.json"
    audit = tmp_path / "audit.jsonl"
    created = create_session(target, keys, key["secret"], now=1000)
    original = target.read_bytes()

    def fail_audit(*_args, **_kwargs):
        raise OSError("simulated audit failure")

    monkeypatch.setattr(sessions, "append_audit_event", fail_audit)
    with pytest.raises(OSError, match="simulated audit failure"):
        create_session(target, keys, key["secret"], now=2000, audit_path=audit)
    assert target.read_bytes() == original

    with pytest.raises(OSError, match="simulated audit failure"):
        sessions.revoke_session(
            target, created["session_id"], audit_path=audit
        )
    assert sessions.authenticate_session(
        target, keys, created["secret"], now=1001
    ) is not None
    assert not audit.exists()


@pytest.mark.parametrize("module,field", [(api_keys, "keys"), (sessions, "sessions")])
def test_atomic_store_fsync_failure_preserves_previous_file(
    tmp_path, monkeypatch, module, field
):
    target = tmp_path / "fsync-store.json"
    original = {"schema_version": "1.0", field: []}
    replacement = {
        "schema_version": "1.0",
        field: [{"key_id" if field == "keys" else "session_id": "new"}],
    }
    module._write(target, original)
    before = target.read_bytes()

    def fail_fsync(_fd):
        raise OSError("simulated fsync failure")

    monkeypatch.setattr(module.os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="simulated fsync failure"):
        module._write(target, replacement)
    assert target.read_bytes() == before
    assert json.loads(target.read_text()) == original
    assert list(tmp_path.glob(".fsync-store.json.*")) == []


def test_api_key_store_is_quarantined_when_audit_rollback_fails(tmp_path, monkeypatch):
    target = tmp_path / "keys.json"
    created = create_api_key(target, "rollback-test")
    real_write = api_keys._write
    calls = 0

    def fail_rollback(path, data, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated rollback write failure")
        return real_write(path, data, **kwargs)

    monkeypatch.setattr(api_keys, "_write", fail_rollback)
    monkeypatch.setattr(
        api_keys, "append_audit_event",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("audit unavailable")),
    )
    with pytest.raises(RuntimeError, match="rollback failed"):
        api_keys.revoke_api_key(target, created["key_id"], audit_path=tmp_path / "audit.jsonl")
    assert (tmp_path / ".keys.json.recovery-required").exists()
    with pytest.raises(RuntimeError, match="quarantined"):
        api_keys.list_api_keys(target)
    with pytest.raises(RuntimeError, match="quarantined"):
        api_keys.authenticate_api_key(target, created["secret"])


def test_session_store_is_quarantined_when_audit_rollback_fails(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "session-parent")
    target = tmp_path / "sessions.json"
    created = create_session(target, keys, key["secret"], now=1000)
    real_write = sessions._write
    calls = 0

    def fail_rollback(path, data):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated rollback write failure")
        return real_write(path, data)

    monkeypatch.setattr(sessions, "_write", fail_rollback)
    monkeypatch.setattr(
        sessions, "append_audit_event",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("audit unavailable")),
    )
    with pytest.raises(RuntimeError, match="rollback failed"):
        sessions.revoke_session(
            target, created["session_id"], audit_path=tmp_path / "audit.jsonl"
        )
    assert (tmp_path / ".sessions.json.recovery-required").exists()
    with pytest.raises(RuntimeError, match="quarantined"):
        sessions.list_sessions(target)
    with pytest.raises(RuntimeError, match="quarantined"):
        sessions.authenticate_session(
            target, keys, created["secret"], now=1001
        )
