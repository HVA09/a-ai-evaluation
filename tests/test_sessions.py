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
