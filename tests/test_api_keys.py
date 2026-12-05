import json
import threading
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from a_ai_evaluation.api_keys import (
    authenticate_api_key,
    create_api_key,
    list_api_keys,
    revoke_api_key,
)
from a_ai_evaluation.http_api import make_dashboard_handler


def _revoke_key_after_barrier(path, key_id, start):
    start.wait(timeout=5)
    revoke_api_key(path, key_id)


def test_concurrent_process_revocations_do_not_lose_updates(tmp_path):
    from multiprocessing import Event, Process

    path = tmp_path / "keys.json"
    first = create_api_key(path, "first", ["overview:read"])
    second = create_api_key(path, "second", ["datasets:read"])
    start = Event()
    processes = [
        Process(target=_revoke_key_after_barrier, args=(str(path), first["key_id"], start)),
        Process(target=_revoke_key_after_barrier, args=(str(path), second["key_id"], start)),
    ]
    for process in processes:
        process.start()
    start.set()
    for process in processes:
        process.join(timeout=5)
    try:
        assert all(not process.is_alive() for process in processes)
        assert all(process.exitcode == 0 for process in processes)
        records = {item["key_id"]: item for item in list_api_keys(path)}
        assert records[first["key_id"]]["revoked"] is True
        assert records[second["key_id"]]["revoked"] is True
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)


def test_api_key_store_hashes_secrets_and_lists_metadata(tmp_path):
    path = tmp_path / "keys.json"
    created = create_api_key(path, "reporting-app", ["overview:read"])
    raw = path.read_text()
    assert created["secret"] not in raw
    assert created["key_id"] in raw
    assert authenticate_api_key(path, created["secret"]) == ["overview:read"]
    listed = list_api_keys(path)
    assert len(listed) == 1
    assert "token_sha256" not in listed[0]
    assert "secret" not in listed[0]
    if hasattr(path.stat(), "st_mode"):
        assert path.stat().st_mode & 0o777 == 0o600

def test_api_key_scopes_and_independent_revocation(tmp_path):
    path = tmp_path / "keys.json"
    first = create_api_key(path, "read-overview", ["overview:read"])
    second = create_api_key(path, "read-datasets", ["datasets:read"])
    assert authenticate_api_key(path, first["secret"]) == ["overview:read"]
    assert authenticate_api_key(path, second["secret"]) == ["datasets:read"]
    revoke_api_key(path, first["key_id"])
    assert authenticate_api_key(path, first["secret"]) is None
    assert authenticate_api_key(path, second["secret"]) == ["datasets:read"]
    assert list_api_keys(path)[0]["revoked"] is True

def test_api_key_store_rejects_invalid_scopes_and_malformed_records(tmp_path):
    path = tmp_path / "keys.json"
    with pytest.raises(ValueError):
        create_api_key(path, "bad", ["admin"])
    path.write_text(json.dumps({"schema_version":"1.0","keys":[{"bad":True}]}))
    with pytest.raises(RuntimeError):
        list_api_keys(path)

def test_api_key_http_enforces_route_scopes(tmp_path):
    path = tmp_path / "keys.json"
    key = create_api_key(path, "overview-only", ["overview:read"])
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_dashboard_handler(
        tmp_path / "datasets", tmp_path / "experiments", api_keys_file=path
    ))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        request = Request(base + "/api/v1/overview", headers={"Authorization": "Bearer " + key["secret"]})
        with urlopen(request) as response:
            assert response.status == 200
        request = Request(base + "/api/v1/datasets", headers={"Authorization": "Bearer " + key["secret"]})
        with pytest.raises(HTTPError) as denied:
            urlopen(request)
        assert denied.value.code == 403
        revoke_api_key(path, key["key_id"])
        request = Request(base + "/api/v1/overview", headers={"Authorization": "Bearer " + key["secret"]})
        with pytest.raises(HTTPError) as revoked:
            urlopen(request)
        assert revoked.value.code == 401
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

def test_dashboard_key_cli_create_list_and_revoke(tmp_path, capsys):
    from a_ai_evaluation.cli import main

    store = tmp_path / "keys.json"
    assert main(["dashboard-keys", "--store", str(store), "create",
                 "--name", "cli-app", "--scopes", "overview:read"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["secret"].startswith("aeval_")
    assert main(["dashboard-keys", "--store", str(store), "list"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed[0]["key_id"] == created["key_id"]
    assert "secret" not in listed[0]
    assert main(["dashboard-keys", "--store", str(store), "revoke", created["key_id"]]) == 0
    revoked = json.loads(capsys.readouterr().out)
    assert revoked["revoked"] is True


def test_dashboard_rejects_key_store_without_active_keys(tmp_path, monkeypatch):
    from a_ai_evaluation.http_api import API_KEYS_FILE_ENV, serve_dashboard

    path = tmp_path / "keys.json"
    key = create_api_key(path, "temporary", ["overview:read"])
    revoke_api_key(path, key["key_id"])
    monkeypatch.setenv(API_KEYS_FILE_ENV, str(path))
    with pytest.raises(RuntimeError, match="no active keys"):
        serve_dashboard(tmp_path / "datasets", tmp_path / "experiments")


@pytest.mark.parametrize(
    "raw",
    [
        '{"schema_version":"1.0","schema_version":"1.0","keys":[]}',
        '{"schema_version":"1.0","keys":[{"key_id":"one","key_id":"two"}]}',
    ],
)
def test_api_key_store_rejects_duplicate_json_object_keys(tmp_path, raw):
    path = tmp_path / "keys.json"
    path.write_text(raw, encoding="utf-8")

    with pytest.raises(RuntimeError, match="malformed"):
        list_api_keys(path)
    with pytest.raises(RuntimeError, match="malformed"):
        authenticate_api_key(path, "not-a-real-secret")
