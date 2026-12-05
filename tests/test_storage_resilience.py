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


def test_api_key_mutations_fail_closed_after_audit_append_error(tmp_path, monkeypatch):
    def fail_audit(*_args, **_kwargs):
        raise OSError("simulated audit failure")

    monkeypatch.setattr(api_keys, "append_audit_event", fail_audit)
    for operation in ("create", "revoke", "role"):
        case = tmp_path / operation
        case.mkdir()
        target = case / "keys.json"
        audit = case / "audit.jsonl"
        if operation == "create":
            with pytest.raises(OSError, match="simulated audit failure"):
                create_api_key(target, "after", audit_path=audit)
            assert not target.exists()
        else:
            created = create_api_key(target, "before")
            original = target.read_bytes()
            with pytest.raises(OSError, match="simulated audit failure"):
                if operation == "revoke":
                    api_keys.revoke_api_key(target, created["key_id"], audit_path=audit)
                else:
                    api_keys.set_api_key_role(target, created["key_id"], "admin", audit_path=audit)
            assert target.read_bytes() == original
        assert (case / ".keys.json.transaction-pending").exists()
        with pytest.raises(RuntimeError, match="interrupted transaction"):
            api_keys.list_api_keys(target)
        assert not audit.exists()


def test_session_mutations_fail_closed_after_audit_append_error(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "session-parent")

    def fail_audit(*_args, **_kwargs):
        raise OSError("simulated audit failure")

    monkeypatch.setattr(sessions, "append_audit_event", fail_audit)
    for operation in ("create", "revoke"):
        case = tmp_path / operation
        case.mkdir()
        target = case / "sessions.json"
        audit = case / "audit.jsonl"
        if operation == "create":
            with pytest.raises(OSError, match="simulated audit failure"):
                create_session(target, keys, key["secret"], now=2000, audit_path=audit)
            assert not target.exists()
        else:
            created = create_session(target, keys, key["secret"], now=1000)
            original = target.read_bytes()
            with pytest.raises(OSError, match="simulated audit failure"):
                sessions.revoke_session(target, created["session_id"], audit_path=audit)
            assert target.read_bytes() == original
        assert (case / ".sessions.json.transaction-pending").exists()
        with pytest.raises(RuntimeError, match="interrupted transaction"):
            sessions.list_sessions(target)
        assert not audit.exists()


def _crash_after_store_replace_before_audit(path):
    import json
    import os
    from pathlib import Path

    from a_ai_evaluation._recovery import begin_store_transaction
    from a_ai_evaluation.api_keys import _write

    data = json.loads(Path(path).read_text())
    begin_store_transaction(path, "api-key", "api_key.revoked")
    data["keys"][0]["revoked"] = True
    _write(path, data)
    os._exit(0)


def test_abrupt_process_exit_leaves_store_quarantined(tmp_path):
    from multiprocessing import Process

    target = tmp_path / "keys.json"
    create_api_key(target, "before")
    process = Process(
        target=_crash_after_store_replace_before_audit, args=(str(target),)
    )
    process.start()
    process.join(timeout=10)
    assert process.exitcode == 0
    marker = tmp_path / ".keys.json.transaction-pending"
    metadata = json.loads(marker.read_text())
    assert metadata["version"] == 1
    assert metadata["store"] == "api-key"
    assert json.loads(target.read_text())["keys"][0]["revoked"] is True
    with pytest.raises(RuntimeError, match="interrupted transaction"):
        api_keys.authenticate_api_key(target, "not-a-real-secret")



def test_successful_audited_credential_lifecycle_clears_pending_markers(tmp_path):
    from a_ai_evaluation.audit import verify_audit_log

    keys = tmp_path / "keys.json"
    sessions_file = tmp_path / "sessions.json"
    audit = tmp_path / "audit.jsonl"
    created_key = create_api_key(keys, "lifecycle", audit_path=audit)
    assert not (tmp_path / ".keys.json.transaction-pending").exists()

    api_keys.set_api_key_role(keys, created_key["key_id"], "evaluator", audit_path=audit)
    assert not (tmp_path / ".keys.json.transaction-pending").exists()

    created_session = create_session(
        sessions_file, keys, created_key["secret"], now=1000, audit_path=audit
    )
    assert not (tmp_path / ".sessions.json.transaction-pending").exists()

    sessions.revoke_session(
        sessions_file, created_session["session_id"], audit_path=audit
    )
    assert not (tmp_path / ".sessions.json.transaction-pending").exists()

    api_keys.revoke_api_key(keys, created_key["key_id"], audit_path=audit)
    assert not (tmp_path / ".keys.json.transaction-pending").exists()
    assert verify_audit_log(audit)["event_count"] == 5


def test_successful_audited_mutation_clears_pending_marker(tmp_path):
    from a_ai_evaluation.audit import verify_audit_log

    target = tmp_path / "keys.json"
    audit = tmp_path / "audit.jsonl"
    created = create_api_key(target, "audited", audit_path=audit)
    assert not (tmp_path / ".keys.json.transaction-pending").exists()
    assert api_keys.authenticate_api_key(target, created["secret"]) is not None
    assert verify_audit_log(audit)["event_count"] == 1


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


@pytest.mark.parametrize("store_kind", ["api-key", "session"])
@pytest.mark.parametrize("failed_finish_sync", [2, 3, 4])
def test_audited_mutation_marker_release_fsync_failure_stays_quarantined(
    tmp_path, monkeypatch, store_kind, failed_finish_sync
):
    from a_ai_evaluation import _recovery
    from a_ai_evaluation.api_keys import authenticate_api_key
    from a_ai_evaluation.sessions import authenticate_session

    keys = tmp_path / "keys.json"
    parent = create_api_key(keys, "finish-marker-parent")
    audit = tmp_path / "audit.jsonl"
    if store_kind == "api-key":
        target = keys
        operation = lambda: create_api_key(target, "audited-new", audit_path=audit)
        authenticate = lambda: authenticate_api_key(target, parent["secret"])
    else:
        target = tmp_path / "sessions.json"
        operation = lambda: create_session(
            target, keys, parent["secret"], now=1000, audit_path=audit
        )
        created = create_session(target, keys, parent["secret"], now=500)
        authenticate = lambda: authenticate_session(
            target, keys, created["secret"], now=501
        )

    real_fsync_parent = _recovery._fsync_parent
    calls = 0

    def fail_selected_finish_sync(path):
        nonlocal calls
        calls += 1
        if calls == failed_finish_sync:
            raise OSError("simulated transaction-marker directory fsync failure")
        return real_fsync_parent(path)

    monkeypatch.setattr(_recovery, "_fsync_parent", fail_selected_finish_sync)
    with pytest.raises(OSError, match="transaction-marker directory fsync failure"):
        operation()

    pending = target.with_name(f".{target.name}.transaction-pending")
    quarantine = target.with_name(f".{target.name}.recovery-required")
    assert pending.exists() or quarantine.exists()
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate()

    monkeypatch.setattr(_recovery, "_fsync_parent", real_fsync_parent)
    # The durable marker remains for operator inspection; no automatic retry or clearing.
    assert pending.exists() or quarantine.exists()


@pytest.mark.parametrize("link_kind", ["hard", "symbolic"])
def test_file_lock_rejects_linked_lock_paths_without_changing_target(
    tmp_path, link_kind
):
    import os

    from a_ai_evaluation._file_lock import file_lock

    target = tmp_path / "store.json"
    linked = tmp_path / ".store.json.lock"
    target.write_text("preserve permissions", encoding="utf-8")
    original_mode = target.stat().st_mode & 0o777
    if link_kind == "hard":
        try:
            os.link(target, linked)
        except OSError:
            pytest.skip("hard links are unavailable")
    else:
        try:
            linked.symlink_to(target)
        except (OSError, NotImplementedError):
            pytest.skip("symbolic links are unavailable")

    with pytest.raises(RuntimeError, match="symbolic link|hard-link aliases"), file_lock(target):
        pytest.fail("unsafe lock path was accepted")

    assert target.read_text(encoding="utf-8") == "preserve permissions"
    assert target.stat().st_mode & 0o777 == original_mode


def test_file_lock_rejects_non_regular_lock_path(tmp_path):
    import os

    from a_ai_evaluation._file_lock import file_lock

    target = tmp_path / "store.json"
    lock_path = tmp_path / ".store.json.lock"
    if not hasattr(os, "mkfifo"):
        pytest.skip("named pipes are unavailable")
    os.mkfifo(lock_path)
    with pytest.raises(RuntimeError, match="regular file"), file_lock(target):
        pytest.fail("non-regular lock path was accepted")


@pytest.mark.parametrize("store_kind", ["api-key", "session"])
def test_credential_store_readers_reject_hard_link_aliases(tmp_path, store_kind):
    import os

    if store_kind == "api-key":
        target = tmp_path / "keys.json"
        create_api_key(target, "hard-link-check")
        reader = api_keys.list_api_keys
        expected = "API key store"
    else:
        keys = tmp_path / "parent-keys.json"
        parent = create_api_key(keys, "hard-link-session-parent")
        target = tmp_path / "sessions.json"
        create_session(target, keys, parent["secret"])
        reader = sessions.list_sessions
        expected = "session store"
    alias = tmp_path / f"{store_kind}-alias.json"
    try:
        os.link(target, alias)
    except OSError:
        pytest.skip("hard links are unavailable")

    with pytest.raises(RuntimeError, match=expected):
        reader(target)


def test_audit_reader_rejects_hard_link_alias(tmp_path):
    import os

    from a_ai_evaluation.audit import append_audit_event, read_audit_events

    target = tmp_path / "audit.jsonl"
    append_audit_event(target, "audit.seed")
    alias = tmp_path / "audit-alias.jsonl"
    try:
        os.link(target, alias)
    except OSError:
        pytest.skip("hard links are unavailable")

    with pytest.raises(RuntimeError, match="single-link regular file"):
        read_audit_events(target)
