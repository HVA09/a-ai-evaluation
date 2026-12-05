import json
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from a_ai_evaluation.api_keys import create_api_key, revoke_api_key
from a_ai_evaluation.http_api import make_dashboard_handler
from a_ai_evaluation.sessions import (
    authenticate_session,
    create_session,
    list_sessions,
    revoke_session,
)


def test_session_roundtrip_expiry_and_revoke(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"], ttl_seconds=120, now=1000)
    assert session["secret"] not in sessions.read_text()
    assert authenticate_session(sessions, keys, session["secret"], now=1050) == ["overview:read"]
    assert authenticate_session(sessions, keys, session["secret"], now=1120) is None
    assert "token_sha256" not in list_sessions(sessions)[0]
    revoke_session(sessions, session["session_id"])
    assert authenticate_session(sessions, keys, session["secret"], now=1050) is None


def test_session_requires_active_parent_key(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"])
    revoke_api_key(keys, key["key_id"])
    assert authenticate_session(sessions, keys, session["secret"]) is None


def test_session_creation_serializes_with_parent_key_revocation(tmp_path, monkeypatch):
    import a_ai_evaluation.sessions as session_module

    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    identity_read = threading.Event()
    allow_session_write = threading.Event()
    revoke_started = threading.Event()
    revoke_finished = threading.Event()
    original_lookup = session_module._identify_api_key_locked
    created = []

    def paused_lookup(path, supplied):
        identity = original_lookup(path, supplied)
        identity_read.set()
        assert allow_session_write.wait(timeout=3)
        return identity

    def create():
        created.append(create_session(sessions, keys, key["secret"]))

    def revoke():
        revoke_started.set()
        revoke_api_key(keys, key["key_id"])
        revoke_finished.set()

    monkeypatch.setattr(session_module, "_identify_api_key_locked", paused_lookup)
    creator = threading.Thread(target=create)
    revoker = threading.Thread(target=revoke)
    creator.start()
    try:
        assert identity_read.wait(timeout=3)
        revoker.start()
        assert revoke_started.wait(timeout=3)
        # The revoker cannot pass the parent-key lock while the session
        # transaction is paused between identity validation and publication.
        assert not revoke_finished.wait(timeout=0.1)
    finally:
        allow_session_write.set()
        creator.join(timeout=3)
        if revoker.ident is not None:
            revoker.join(timeout=3)

    assert not creator.is_alive()
    assert not revoker.is_alive()
    assert len(created) == 1
    assert revoke_finished.is_set()
    # Creation linearizes first; revocation then invalidates the new session.
    assert authenticate_session(sessions, keys, created[0]["secret"]) is None


def test_session_authentication_serializes_with_session_revocation(tmp_path, monkeypatch):
    import a_ai_evaluation.sessions as session_module

    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"])
    snapshot_read = threading.Event()
    release_auth = threading.Event()
    revoke_started = threading.Event()
    revoke_finished = threading.Event()
    original_read = session_module._read
    results = []

    def paused_read(path):
        data = original_read(path)
        if str(path) == str(sessions):
            snapshot_read.set()
            assert release_auth.wait(timeout=3)
        return data

    def authenticate():
        results.append(authenticate_session(sessions, keys, session["secret"]))

    def revoke():
        revoke_started.set()
        revoke_session(sessions, session["session_id"])
        revoke_finished.set()

    monkeypatch.setattr(session_module, "_read", paused_read)
    auth_thread = threading.Thread(target=authenticate)
    revoke_thread = threading.Thread(target=revoke)
    auth_thread.start()
    try:
        assert snapshot_read.wait(timeout=3)
        revoke_thread.start()
        assert revoke_started.wait(timeout=3)
        assert not revoke_finished.wait(timeout=0.1)
    finally:
        release_auth.set()
        auth_thread.join(timeout=3)
        if revoke_thread.ident is not None:
            revoke_thread.join(timeout=3)

    assert not auth_thread.is_alive()
    assert not revoke_thread.is_alive()
    assert results == [["overview:read"]]
    assert revoke_finished.is_set()
    assert authenticate_session(sessions, keys, session["secret"]) is None


def test_session_authentication_serializes_with_parent_key_revocation(tmp_path, monkeypatch):
    import a_ai_evaluation.sessions as session_module

    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"])
    snapshot_read = threading.Event()
    release_auth = threading.Event()
    revoke_started = threading.Event()
    revoke_finished = threading.Event()
    original_read = session_module._read_api_keys_locked
    results = []

    def paused_read(path):
        data = original_read(path)
        snapshot_read.set()
        assert release_auth.wait(timeout=3)
        return data

    def authenticate():
        results.append(authenticate_session(sessions, keys, session["secret"]))

    def revoke():
        revoke_started.set()
        revoke_api_key(keys, key["key_id"])
        revoke_finished.set()

    monkeypatch.setattr(session_module, "_read_api_keys_locked", paused_read)
    auth_thread = threading.Thread(target=authenticate)
    revoke_thread = threading.Thread(target=revoke)
    auth_thread.start()
    try:
        assert snapshot_read.wait(timeout=3)
        revoke_thread.start()
        assert revoke_started.wait(timeout=3)
        assert not revoke_finished.wait(timeout=0.1)
    finally:
        release_auth.set()
        auth_thread.join(timeout=3)
        if revoke_thread.ident is not None:
            revoke_thread.join(timeout=3)

    assert not auth_thread.is_alive()
    assert not revoke_thread.is_alive()
    assert results == [["overview:read"]]
    assert revoke_finished.is_set()
    assert authenticate_session(sessions, keys, session["secret"]) is None


def test_session_rejects_invalid_ttl_and_api_key(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    with pytest.raises(ValueError):
        create_session(sessions, keys, key["secret"], ttl_seconds=30)
    with pytest.raises(ValueError):
        create_session(sessions, keys, "not-a-valid-key")


def test_session_store_rejects_malformed_data(tmp_path):
    sessions = tmp_path / "sessions.json"
    sessions.write_text(json.dumps({"schema_version": "1.0", "sessions": [{"invalid": True}]}))
    with pytest.raises(RuntimeError):
        list_sessions(sessions)


def test_dashboard_http_accepts_session_and_rejects_revoked_session(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"])
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_dashboard_handler(
            tmp_path / "datasets", tmp_path / "experiments",
            api_keys_file=keys, sessions_file=sessions,
        ),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = Request(base + "/api/v1/overview", headers={"Authorization": "Bearer " + session["secret"]})
        with urlopen(request) as response:
            assert response.status == 200
        revoke_session(sessions, session["session_id"])
        request = Request(base + "/api/v1/overview", headers={"Authorization": "Bearer " + session["secret"]})
        with pytest.raises(HTTPError) as denied:
            urlopen(request)
        assert denied.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_session_cli_lifecycle(tmp_path, monkeypatch, capsys):
    from a_ai_evaluation import cli

    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "cli-app", ["overview:read"])
    monkeypatch.setattr(cli, "getpass", lambda _prompt: key["secret"])
    assert cli.main([
        "dashboard-sessions", "--store", str(sessions), "--keys-store", str(keys),
        "create", "--ttl", "3600",
    ]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["secret"].startswith("aesess_")
    assert cli.main(["dashboard-sessions", "--store", str(sessions), "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["session_id"] == created["session_id"]
    assert "secret" not in listed[0]
    assert cli.main(["dashboard-sessions", "--store", str(sessions), "revoke", created["session_id"]]) == 0
    revoked = json.loads(capsys.readouterr().out)
    assert revoked["revoked"] is True


def test_tampered_session_cannot_escalate_parent_scopes(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "limited-app", ["overview:read"])
    session = create_session(sessions, keys, key["secret"])
    stored = json.loads(sessions.read_text())
    stored["sessions"][0]["scopes"].append("datasets:read")
    sessions.write_text(json.dumps(stored))
    assert authenticate_session(sessions, keys, session["secret"]) is None


def test_session_store_rejects_non_finite_timestamps(tmp_path):
    sessions = tmp_path / "sessions.json"
    sessions.write_text(
        '{"schema_version":"1.0","sessions":[{"session_id":"x","key_id":"k",'
        '"token_sha256":"' + ("a" * 64) + '","scopes":["overview:read"],'
        '"created_at":NaN,"expires_at":200,"revoked":false}]}'
    )
    with pytest.raises(RuntimeError):
        list_sessions(sessions)


@pytest.mark.parametrize(
    "raw",
    [
        '{"schema_version":"1.0","schema_version":"1.0","sessions":[]}',
        '{"schema_version":"1.0","sessions":[{"session_id":"one","session_id":"two"}]}',
    ],
)
def test_session_store_rejects_duplicate_json_object_keys(tmp_path, raw):
    sessions = tmp_path / "sessions.json"
    keys = tmp_path / "keys.json"
    sessions.write_text(raw, encoding="utf-8")
    key = create_api_key(keys, "web-app", ["overview:read"])

    with pytest.raises(RuntimeError, match="malformed"):
        list_sessions(sessions)
    with pytest.raises(RuntimeError, match="malformed"):
        authenticate_session(sessions, keys, key["secret"])
