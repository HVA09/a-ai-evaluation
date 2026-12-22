"""Failure-oriented tests for operator-approved credential-store restore."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from a_ai_evaluation._recovery import _marker, _transaction_marker
from a_ai_evaluation.audit import append_audit_event, read_audit_events
from a_ai_evaluation.credential_store_recovery import (
    restore_credential_store as _restore_credential_store,
)


def restore_credential_store(store_path, backup_path, audit_path, **kwargs):
    """Supply the fixture's independently captured digest for ordinary success-path tests."""
    kwargs.setdefault(
        "expected_backup_sha256",
        hashlib.sha256(Path(backup_path).read_bytes()).hexdigest(),
    )
    return _restore_credential_store(store_path, backup_path, audit_path, **kwargs)


def _pending(store, *, kind="api-key", tx="a" * 32, event="api_key.revoked"):
    marker = _transaction_marker(store)
    marker.write_text(json.dumps({
        "version": 1, "transaction_id": tx, "store": kind, "event_type": event,
    }) + "\n", encoding="utf-8")
    return marker


def _api_backup(path):
    path.write_text(json.dumps({"schema_version": "1.0", "keys": []}) + "\n")
    return path



@pytest.mark.parametrize("bad_digest", [None, "0" * 64, "not-a-digest"])
def test_restore_rejects_missing_or_wrong_trusted_digest_without_mutation(tmp_path, bad_digest):
    store = tmp_path / "keys.json"
    original = b'{"schema_version":"1.0","keys":[]}\\n'
    store.write_bytes(original)
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "preexisting.audit.evidence")
    before_audit = audit.read_bytes()
    before_backup = backup.read_bytes()

    with pytest.raises((RuntimeError, ValueError), match="trusted|SHA-256"):
        _restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32,
            expected_backup_sha256=bad_digest,
            actor="operator", confirm=True,
        )

    assert store.read_bytes() == original
    assert marker.exists()
    assert audit.read_bytes() == before_audit
    assert backup.read_bytes() == before_backup



def test_restore_rejects_tampered_schema_valid_backup_against_original_digest(tmp_path):
    store = tmp_path / "keys.json"
    original_store = b'{"schema_version":"1.0","keys":[]}\\n'
    store.write_bytes(original_store)
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    original_backup = backup.read_bytes()
    trusted_digest = hashlib.sha256(original_backup).hexdigest()
    # Whitespace-only replacement remains valid JSON/schema but is not the
    # exact byte sequence whose digest was independently recorded.
    backup.write_bytes(original_backup + b" ")

    with pytest.raises(RuntimeError, match="does not match"):
        _restore_credential_store(
            store, backup, tmp_path / "audit.jsonl", store_name="api-key",
            expected_transaction_id="a" * 32,
            expected_backup_sha256=trusted_digest,
            actor="operator", confirm=True,
        )

    assert store.read_bytes() == original_store
    assert marker.exists()
    assert not (tmp_path / "audit.jsonl").exists()


def test_restore_accepts_independently_supplied_digest_for_exact_backup_bytes(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}", encoding="utf-8")
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    trusted_digest = hashlib.sha256(backup.read_bytes()).hexdigest()

    result = _restore_credential_store(
        store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32,
        expected_backup_sha256=trusted_digest,
        actor="operator", confirm=True,
    )

    assert result["status"] == "restored"
    assert json.loads(store.read_text(encoding="utf-8")) == {
        "schema_version": "1.0", "keys": [],
    }
    event = read_audit_events(audit)[0]
    assert event["details"]["trusted_backup_sha256"] == trusted_digest
    assert not marker.exists()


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
        restore_credential_store(store, backup, tmp_path / "audit.jsonl",
            store_name="api-key", expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists() and quarantine.exists()


def test_restore_is_idempotent_after_audit_append_before_marker_unlink(tmp_path, monkeypatch):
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
        restore_credential_store(store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert marker.exists()
    monkeypatch.setattr(Path, "unlink", original_unlink)

    result = restore_credential_store(store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="operator", confirm=True)
    assert result["status"] == "restored"
    assert len(read_audit_events(audit)) == 1



def test_restore_validates_and_restores_session_store(tmp_path):
    store = tmp_path / "sessions.json"
    store.write_text("{}")
    marker = _pending(store, kind="session", event="session.revoked")
    backup = tmp_path / "sessions-backup.json"
    backup.write_text(json.dumps({"schema_version": "1.0", "sessions": []}))
    audit = tmp_path / "audit.jsonl"

    result = restore_credential_store(store, backup, audit, store_name="session",
        expected_transaction_id="a" * 32, actor="session-operator", confirm=True)

    assert result["status"] == "restored"
    assert json.loads(store.read_text()) == {"schema_version": "1.0", "sessions": []}
    assert not marker.exists()
    event = read_audit_events(audit)[0]
    assert event["details"]["store"] == "session"



@pytest.mark.parametrize("failed_sync", [3, 4])
def test_marker_release_fsync_failure_restores_fail_closed_guard(
    tmp_path, monkeypatch, failed_sync
):
    import a_ai_evaluation.credential_store_recovery as recovery
    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    real_fsync_parent = recovery._fsync_parent
    calls = 0

    def fail_selected_sync(path):
        nonlocal calls
        calls += 1
        if calls == failed_sync:
            raise OSError("simulated marker directory fsync failure")
        return real_fsync_parent(path)

    monkeypatch.setattr(recovery, "_fsync_parent", fail_selected_sync)
    with pytest.raises(OSError, match="marker directory fsync failure"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert marker.exists() or _marker(store).exists()
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_api_key(store, "not-a-real-secret")

    monkeypatch.setattr(recovery, "_fsync_parent", real_fsync_parent)
    result = restore_credential_store(
        store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="operator", confirm=True,
    )
    assert result["status"] == "restored"
    assert not marker.exists()
    assert not _marker(store).exists()
    assert len(read_audit_events(audit)) == 1



def _crash_after_recovery_audit_before_marker_release(args):
    import os
    from pathlib import Path

    from a_ai_evaluation._recovery import _transaction_marker
    from a_ai_evaluation.credential_store_recovery import restore_credential_store

    store, backup, audit = args
    pending = _transaction_marker(store)
    original_unlink = Path.unlink

    def exit_before_pending_unlink(path, *unlink_args, **unlink_kwargs):
        if path == pending:
            os._exit(73)
        return original_unlink(path, *unlink_args, **unlink_kwargs)

    Path.unlink = exit_before_pending_unlink
    restore_credential_store(
        store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32,
        expected_backup_sha256=hashlib.sha256(Path(backup).read_bytes()).hexdigest(),
        actor="crash-test", confirm=True,
    )


def test_process_crash_after_recovery_audit_keeps_store_quarantined(tmp_path):
    from multiprocessing import Process

    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"

    process = Process(
        target=_crash_after_recovery_audit_before_marker_release,
        args=((str(store), str(backup), str(audit)),),
    )
    process.start()
    process.join(timeout=10)

    assert process.exitcode == 73
    assert marker.exists()
    assert len(read_audit_events(audit)) == 1
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_api_key(store, "not-a-real-secret")

    result = restore_credential_store(
        store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="retry-operator", confirm=True,
    )
    assert result["status"] == "restored"
    assert len(read_audit_events(audit)) == 1
    assert not marker.exists()
    assert not _marker(store).exists()



def test_session_authentication_stays_blocked_after_marker_release_fsync_failure(
    tmp_path, monkeypatch
):
    import a_ai_evaluation.credential_store_recovery as recovery
    from a_ai_evaluation.sessions import authenticate_session, create_session

    keys = tmp_path / "keys.json"
    parent = __import__(
        "a_ai_evaluation.api_keys", fromlist=["create_api_key"]
    ).create_api_key(keys, "session-parent")
    store = tmp_path / "sessions.json"
    session = create_session(store, keys, parent["secret"], now=1000)
    backup = tmp_path / "sessions-backup.json"
    backup.write_bytes(store.read_bytes())
    marker = _pending(store, kind="session", event="session.revoked")
    audit = tmp_path / "audit.jsonl"
    real_fsync_parent = recovery._fsync_parent
    calls = 0

    def fail_pending_release_sync(path):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("simulated session marker directory fsync failure")
        return real_fsync_parent(path)

    monkeypatch.setattr(recovery, "_fsync_parent", fail_pending_release_sync)
    with pytest.raises(OSError, match="session marker directory fsync failure"):
        restore_credential_store(
            store, backup, audit, store_name="session",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert marker.exists() or _marker(store).exists()
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_session(store, keys, session["secret"], now=1001)

    monkeypatch.setattr(recovery, "_fsync_parent", real_fsync_parent)
    result = restore_credential_store(
        store, backup, audit, store_name="session",
        expected_transaction_id="a" * 32, actor="operator", confirm=True,
    )
    assert result["status"] == "restored"
    assert authenticate_session(store, keys, session["secret"], now=1001)
    assert len(read_audit_events(audit)) == 1



@pytest.mark.parametrize("audit_is_backup", [False, True])
def test_restore_rejects_audit_path_aliasing_backup_or_live_store(
    tmp_path, audit_is_backup
):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = backup if audit_is_backup else store

    before_store = store.read_bytes()
    before_backup = backup.read_bytes()
    with pytest.raises(ValueError, match="different files"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert store.read_bytes() == before_store
    assert backup.read_bytes() == before_backup
    assert marker.exists()


@pytest.mark.parametrize("alias_target", ["store", "backup"])
def test_restore_rejects_hard_link_aliases_for_audit_path(tmp_path, alias_target):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    os_link_source = store if alias_target == "store" else backup
    os.link(os_link_source, audit)
    before_store = store.read_bytes()
    before_backup = backup.read_bytes()

    with pytest.raises(ValueError, match="different files"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert store.read_bytes() == before_store
    assert backup.read_bytes() == before_backup
    assert marker.exists()


def test_restore_rejects_hard_link_alias_between_backup_and_store(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = tmp_path / "backup.json"
    os.link(store, backup)
    before = store.read_bytes()

    with pytest.raises(ValueError, match="different files"):
        restore_credential_store(
            store, backup, tmp_path / "audit.jsonl", store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert store.read_bytes() == before
    assert marker.exists()


@pytest.mark.parametrize(
    "marker_text",
    [
        '{"version":2,"transaction_id":"' + "a" * 32 + '","store":"api-key","event_type":"api_key.revoked"}\\n',
        '{"version":1,"transaction_id":"' + "a" * 32 + '","store":"session","event_type":"api_key.revoked"}\\n',
        '{"version":1,"transaction_id":"' + "a" * 32 + '","transaction_id":"' + "b" * 32 + '","store":"api-key","event_type":"api_key.revoked"}\\n',
    ],
)
def test_restore_rejects_tampered_or_ambiguous_pending_markers(
    tmp_path, marker_text
):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\n')
    marker = _transaction_marker(store)
    marker.write_text(marker_text, encoding="utf-8")
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    before_store = store.read_bytes()
    before_backup = backup.read_bytes()

    with pytest.raises((ValueError, TypeError)):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert store.read_bytes() == before_store
    assert backup.read_bytes() == before_backup
    assert marker.read_text(encoding="utf-8") == marker_text
    assert not audit.exists()



def _multiprocess_restore_attempt(args):
    store, backup, audit, start, results = args
    from a_ai_evaluation.credential_store_recovery import restore_credential_store

    start.wait(timeout=15)
    try:
        result = restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32,
            expected_backup_sha256=hashlib.sha256(Path(backup).read_bytes()).hexdigest(),
            actor="parallel-operator", confirm=True,
        )
        results.put(("restored", result["backup_sha256"]))
    except RuntimeError as exc:
        results.put((type(exc).__name__, str(exc)))


def test_concurrent_restore_attempts_serialize_and_emit_one_recovery_event(tmp_path):
    import multiprocessing

    context = multiprocessing.get_context()
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    first = _api_backup(tmp_path / "backup-one.json")
    second = tmp_path / "backup-two.json"
    second.write_text(json.dumps({
        "schema_version": "1.0",
        "keys": [{
            "key_id": "retired-key", "name": "retired", "token_sha256": "0" * 64,
            "scopes": ["overview:read", "datasets:read", "experiments:read"],
            "revoked": True, "created_at": "2026-01-01T00:00:00+00:00", "role": "viewer",
        }],
    }) + "\n")
    audit = tmp_path / "audit.jsonl"
    start = context.Event()
    results = context.Queue()
    processes = [
        context.Process(target=_multiprocess_restore_attempt,
            args=((str(store), str(first), str(audit), start, results),)),
        context.Process(target=_multiprocess_restore_attempt,
            args=((str(store), str(second), str(audit), start, results),)),
    ]
    for process in processes:
        process.start()
    start.set()
    outcomes = [results.get(timeout=20) for _ in processes]
    for process in processes:
        process.join(timeout=20)
        assert process.exitcode == 0
    assert sum(outcome[0] == "restored" for outcome in outcomes) == 1
    assert sum(outcome[0] == "RuntimeError" for outcome in outcomes) == 1
    failure_message = next(
        outcome[1] for outcome in outcomes if outcome[0] == "RuntimeError"
    )
    assert any(
        expected in failure_message
        for expected in (
            "a valid pending transaction marker is required",
            "pending transaction marker is no longer present",
        )
    )
    events = read_audit_events(audit)
    assert [event["event_type"] for event in events] == ["credential_store.recovered"]
    assert events[0]["details"]["transaction_id"] == "a" * 32
    assert not marker.exists()
    assert json.loads(store.read_text())["schema_version"] == "1.0"


def test_authentication_reader_never_observes_partial_store_during_restore(
    tmp_path, monkeypatch
):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    import a_ai_evaluation.credential_store_recovery as recovery
    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    replace_entered = threading.Event()
    allow_replace = threading.Event()
    original_replace = recovery._atomic_replace

    def paused_replace(target, content):
        replace_entered.set()
        if not allow_replace.wait(timeout=10):
            raise TimeoutError("test did not release the replacement gate")
        return original_replace(target, content)

    monkeypatch.setattr(recovery, "_atomic_replace", paused_replace)
    with ThreadPoolExecutor(max_workers=2) as pool:
        restore_future = pool.submit(
            restore_credential_store,
            store, backup, audit,
            store_name="api-key", expected_transaction_id="a" * 32,
            actor="concurrency-test", confirm=True,
        )
        assert replace_entered.wait(timeout=10)
        reader_future = pool.submit(authenticate_api_key, store, "not-a-real-secret")
        time.sleep(0.1)
        assert not reader_future.done(), "reader must serialize behind the restore lock"
        allow_replace.set()
        assert restore_future.result(timeout=10)["status"] == "restored"
        assert reader_future.result(timeout=10) is None

    assert json.loads(store.read_text()) == {"schema_version": "1.0", "keys": []}
    assert not marker.exists()
    assert len(read_audit_events(audit)) == 1


def test_restore_serializes_external_audit_append_before_recovery_event(
    tmp_path, monkeypatch
):
    import a_ai_evaluation.credential_store_recovery as recovery

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "audit.seed")
    real_append = recovery.append_audit_event

    def concurrent_append(path, event_type, **kwargs):
        append_audit_event(path, "operator.concurrent_note", actor="other-process")
        return real_append(path, event_type, **kwargs)

    monkeypatch.setattr(recovery, "append_audit_event", concurrent_append)
    result = restore_credential_store(
        store, backup, audit, store_name="api-key",
        expected_transaction_id="a" * 32, actor="restore-operator", confirm=True,
    )

    events = read_audit_events(audit)
    assert result["status"] == "restored"
    assert [event["sequence"] for event in events] == [1, 2, 3]
    assert [event["event_type"] for event in events] == [
        "audit.seed", "operator.concurrent_note", "credential_store.recovered",
    ]
    assert events[-1]["details"]["transaction_id"] == "a" * 32
    assert not marker.exists()


def test_restore_fails_closed_if_audit_changes_after_initial_verification(
    tmp_path, monkeypatch
):
    import a_ai_evaluation.credential_store_recovery as recovery
    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "audit.seed")
    real_append = recovery.append_audit_event

    def tamper_then_append(path, event_type, **kwargs):
        path.write_text(path.read_text().replace("audit.seed", "audit.tampered"))
        return real_append(path, event_type, **kwargs)

    monkeypatch.setattr(recovery, "append_audit_event", tamper_then_append)
    with pytest.raises(RuntimeError, match="integrity"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="restore-operator", confirm=True,
        )

    assert marker.exists()
    assert json.loads(store.read_text()) == {"schema_version": "1.0", "keys": []}
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_api_key(store, "not-a-real-secret")
    with pytest.raises(RuntimeError, match="integrity"):
        read_audit_events(audit)


def test_restore_partial_audit_write_keeps_store_quarantined(tmp_path, monkeypatch):
    import a_ai_evaluation.audit as audit_module
    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n')
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    real_write = audit_module.os.write
    calls = 0

    def partial_then_fail(fd, data):
        nonlocal calls
        calls += 1
        if calls == 1:
            return real_write(fd, bytes(data[:8]))
        raise OSError("simulated audit partial-write failure")

    monkeypatch.setattr(audit_module.os, "write", partial_then_fail)
    with pytest.raises(OSError, match="partial-write failure"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="restore-operator", confirm=True,
        )

    assert marker.exists()
    assert audit.read_bytes() != b""
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_api_key(store, "not-a-real-secret")
    with pytest.raises(RuntimeError, match="integrity"):
        read_audit_events(audit)


@pytest.mark.parametrize("failure_point", ["replace", "directory_fsync", "permissions"])
def test_restore_filesystem_failures_keep_previous_store_or_quarantine(
    tmp_path, monkeypatch, failure_point
):
    import a_ai_evaluation.credential_store_recovery as recovery
    from a_ai_evaluation.api_keys import authenticate_api_key

    store = tmp_path / "keys.json"
    original = b'{"schema_version":"1.0","keys":[]}\\n'
    store.write_bytes(original)
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"

    real_fchmod = recovery.os.fchmod
    if failure_point == "replace":
        monkeypatch.setattr(
            recovery.os, "replace",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("replace denied")),
        )
        expected = "replace denied"
    elif failure_point == "directory_fsync":
        monkeypatch.setattr(
            recovery, "_fsync_parent",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("directory fsync denied")),
        )
        expected = "directory fsync denied"
    else:
        monkeypatch.setattr(
            recovery.os, "fchmod",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError("chmod denied")),
        )
        expected = "chmod denied"

    with pytest.raises((OSError, PermissionError), match=expected):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="restore-operator", confirm=True,
        )

    assert marker.exists()
    if failure_point == "permissions":
        monkeypatch.setattr(recovery.os, "fchmod", real_fchmod)
    if failure_point in {"replace", "permissions"}:
        assert store.read_bytes() == original
    else:
        assert json.loads(store.read_text()) == {"schema_version": "1.0", "keys": []}
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        authenticate_api_key(store, "not-a-real-secret")
    assert not audit.exists()


def test_restore_rejects_duplicate_recovery_events_for_transaction(tmp_path):
    store = tmp_path / "keys.json"
    original = b'{"schema_version":"1.0","keys":[]}\\n'
    store.write_bytes(original)
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    details = {
        "store": "api-key",
        "transaction_id": "a" * 32,
        "backup_sha256": "0" * 64,
    }
    append_audit_event(audit, "credential_store.recovered", details=details)
    append_audit_event(audit, "credential_store.recovered", details=details)

    with pytest.raises(RuntimeError, match="multiple recovery events"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert store.read_bytes() == original
    assert marker.exists()
    assert len(read_audit_events(audit)) == 2


def test_restore_rejects_backup_fingerprint_mismatch_on_retry(tmp_path):
    store = tmp_path / "keys.json"
    original = b'{"schema_version":"1.0","keys":[]}\\n'
    store.write_bytes(original)
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    audit = tmp_path / "audit.jsonl"
    append_audit_event(
        audit,
        "credential_store.recovered",
        actor="earlier-operator",
        details={
            "store": "api-key",
            "transaction_id": "a" * 32,
            "backup_sha256": "f" * 64,
            "recovery_action": "restored_validated_backup",
        },
    )

    with pytest.raises(RuntimeError, match="different backup"):
        restore_credential_store(
            store, backup, audit, store_name="api-key",
            expected_transaction_id="a" * 32, actor="retry-operator", confirm=True,
        )

    assert store.read_bytes() == original
    assert marker.exists()
    assert len(read_audit_events(audit)) == 1


def _crash_during_restore(args):
    """Terminate without Python cleanup at a selected durable-write boundary."""
    import os

    import a_ai_evaluation.credential_store_recovery as recovery

    store, backup, audit, kind, stage = args
    if stage == "before_replace":
        real_replace = recovery.os.replace
        def crash_before_replace(source, destination):
            if Path(destination) == Path(store):
                os._exit(81)
            return real_replace(source, destination)
        recovery.os.replace = crash_before_replace
    elif stage == "after_replace_before_directory_fsync":
        real_fsync_parent = recovery._fsync_parent
        def crash_after_replace(path):
            if Path(path) == Path(store):
                os._exit(82)
            return real_fsync_parent(path)
        recovery._fsync_parent = crash_after_replace
    elif stage == "before_audit_append":
        recovery.append_audit_event = lambda *_args, **_kwargs: os._exit(83)
    else:
        raise AssertionError(f"unknown crash stage: {stage}")
    restore_credential_store(
        store, backup, audit, store_name=kind,
        expected_transaction_id="a" * 32,
        expected_backup_sha256=hashlib.sha256(Path(backup).read_bytes()).hexdigest(),
        actor="crash-test", confirm=True,
    )


@pytest.mark.parametrize(
    ("kind", "stage", "exit_code"),
    [
        ("api-key", "before_replace", 81),
        ("api-key", "after_replace_before_directory_fsync", 82),
        ("api-key", "before_audit_append", 83),
        ("session", "before_replace", 81),
        ("session", "after_replace_before_directory_fsync", 82),
        ("session", "before_audit_append", 83),
    ],
)
def test_hard_process_exit_at_restore_boundaries_fails_closed_and_retries(
    tmp_path, kind, stage, exit_code
):
    from multiprocessing import Process

    from a_ai_evaluation.api_keys import authenticate_api_key, create_api_key
    from a_ai_evaluation.sessions import authenticate_session, create_session

    audit = tmp_path / "audit.jsonl"
    if kind == "api-key":
        store = tmp_path / "keys.json"
        store.write_text('{"schema_version":"1.0","keys":[]}\\n')
        backup = _api_backup(tmp_path / "backup.json")
        def blocked():
            return authenticate_api_key(store, "not-a-real-secret")
        pending = _pending(store, kind=kind)
    else:
        keys = tmp_path / "parent-keys.json"
        parent = create_api_key(keys, "crash-test-parent")
        store = tmp_path / "sessions.json"
        session = create_session(store, keys, parent["secret"], now=1000)
        backup = tmp_path / "sessions-backup.json"
        backup_data = json.loads(store.read_text(encoding="utf-8"))
        backup_data["sessions"][0]["expires_at"] += 1
        backup.write_text(json.dumps(backup_data) + "\n", encoding="utf-8")
        def blocked():
            return authenticate_session(store, keys, session["secret"], now=1001)
        pending = _pending(store, kind=kind, event="session.revoked")
    original = store.read_bytes()
    process = Process(
        target=_crash_during_restore,
        args=((str(store), str(backup), str(audit), kind, stage),),
    )
    process.start()
    process.join(timeout=15)
    if process.is_alive():
        process.terminate()
        process.join(timeout=5)
        pytest.fail("crash worker did not terminate at the requested boundary")
    assert process.exitcode == exit_code
    assert pending.exists()
    with pytest.raises(RuntimeError, match="interrupted transaction|quarantined"):
        blocked()
    if stage == "before_replace":
        assert store.read_bytes() == original
        assert list(tmp_path.glob(f".{store.name}.restore-*"))
    else:
        assert store.read_bytes() != original
    # A successful retry proves the OS released the advisory lock on process death.
    result = restore_credential_store(
        store, backup, audit, store_name=kind,
        expected_transaction_id="a" * 32, actor="retry-operator", confirm=True,
    )
    assert result["status"] == "restored"
    assert not pending.exists()
    assert not _marker(store).exists()
    assert len(read_audit_events(audit)) == 1
    if kind == "api-key":
        assert blocked() is None
    else:
        assert blocked() is not None


def test_restore_rejects_hard_linked_backup_file(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\\n', encoding="utf-8")
    marker = _pending(store)
    backup = _api_backup(tmp_path / "backup.json")
    alias = tmp_path / "backup-alias.json"
    try:
        os.link(backup, alias)
    except OSError:
        pytest.skip("hard links are unavailable")

    with pytest.raises(RuntimeError, match="single-link regular file"):
        restore_credential_store(
            store, backup, tmp_path / "audit.jsonl", store_name="api-key",
            expected_transaction_id="a" * 32, actor="operator", confirm=True,
        )

    assert marker.exists()
    assert store.read_text(encoding="utf-8") == '{"schema_version":"1.0","keys":[]}\\n'
    assert backup.read_bytes() == alias.read_bytes()


def test_backup_reader_rejects_file_changed_during_descriptor_read(tmp_path, monkeypatch):
    import a_ai_evaluation.credential_store_recovery as recovery

    backup = tmp_path / "backup.json"
    original = b"A" * 200_000
    backup.write_bytes(original)
    real_read = os.read
    changed = False

    def mutate_after_first_read(fd, size):
        nonlocal changed
        chunk = real_read(fd, size)
        if chunk and not changed:
            changed = True
            backup.write_bytes(b"B" * len(original))
        return chunk

    monkeypatch.setattr(recovery.os, "read", mutate_after_first_read)
    with pytest.raises(RuntimeError, match="changed while it was being read"):
        recovery._read_backup_bytes(backup)
    assert changed
