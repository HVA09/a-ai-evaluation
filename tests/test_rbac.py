import json

import pytest

from a_ai_evaluation.api_keys import (
    authenticate_api_key,
    create_api_key,
    list_api_keys,
    set_api_key_role,
)
from a_ai_evaluation.rbac import ADMIN_SCOPES, READ_SCOPES, role_scopes
from a_ai_evaluation.sessions import authenticate_session, create_session


def test_builtin_roles_grant_exact_scope_sets(tmp_path):
    store = tmp_path / "keys.json"
    viewer = create_api_key(store, "viewer-app", role="viewer")
    evaluator = create_api_key(store, "evaluator-app", role="evaluator")
    admin = create_api_key(store, "admin-app", role="admin")

    assert set(viewer["scopes"]) == set(role_scopes("viewer"))
    assert set(evaluator["scopes"]) == READ_SCOPES
    assert set(admin["scopes"]) == READ_SCOPES | ADMIN_SCOPES
    assert viewer["role"] == "viewer"
    assert evaluator["role"] == "evaluator"
    assert admin["role"] == "admin"
    assert authenticate_api_key(store, admin["secret"]) == admin["scopes"]


def test_custom_scope_keys_remain_supported_and_are_labeled(tmp_path):
    store = tmp_path / "keys.json"
    key = create_api_key(store, "custom-app", ["overview:read", "rank:read"])
    assert key["role"] == "custom"
    assert set(key["scopes"]) == {"overview:read", "rank:read"}
    assert list_api_keys(store)[0]["role"] == "custom"


def test_legacy_key_records_load_as_custom_without_scope_changes(tmp_path):
    store = tmp_path / "keys.json"
    created = create_api_key(store, "legacy", ["overview:read"])
    data = json.loads(store.read_text())
    del data["keys"][0]["role"]
    store.write_text(json.dumps(data))

    listed = list_api_keys(store)
    assert listed[0]["role"] == "custom"
    assert listed[0]["scopes"] == ["overview:read"]
    assert authenticate_api_key(store, created["secret"]) == ["overview:read"]


def test_role_scope_tampering_is_rejected(tmp_path):
    store = tmp_path / "keys.json"
    create_api_key(store, "viewer-app", role="viewer")
    data = json.loads(store.read_text())
    data["keys"][0]["scopes"].append("rank:read")
    store.write_text(json.dumps(data))
    with pytest.raises(RuntimeError, match="role and scopes"):
        list_api_keys(store)


def test_role_change_invalidates_existing_sessions_and_updates_key(tmp_path):
    keys = tmp_path / "keys.json"
    sessions = tmp_path / "sessions.json"
    key = create_api_key(keys, "web-app", role="admin")
    session = create_session(sessions, keys, key["secret"], now=1000)

    changed = set_api_key_role(keys, key["key_id"], "viewer")
    assert changed["role"] == "viewer"
    assert changed["scopes"] == role_scopes("viewer")
    assert authenticate_api_key(keys, key["secret"]) == role_scopes("viewer")
    # Sessions retain the prior scope snapshot and fail closed after role changes.
    assert authenticate_session(sessions, keys, session["secret"], now=1001) is None


def test_role_management_rejects_unknown_role_and_key(tmp_path):
    store = tmp_path / "keys.json"
    key = create_api_key(store, "app", role="viewer")
    with pytest.raises(ValueError):
        set_api_key_role(store, key["key_id"], "owner")
    with pytest.raises(KeyError):
        set_api_key_role(store, "missing", "admin")


def test_dashboard_key_cli_supports_role_create_and_change(tmp_path, capsys):
    from a_ai_evaluation.cli import main

    store = tmp_path / "keys.json"
    assert main(["dashboard-keys", "--store", str(store), "create",
                 "--name", "cli-app", "--role", "viewer"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["role"] == "viewer"

    assert main(["dashboard-keys", "--store", str(store), "set-role",
                 created["key_id"], "evaluator"]) == 0
    changed = json.loads(capsys.readouterr().out)
    assert changed["role"] == "evaluator"
    assert set(changed["scopes"]) == READ_SCOPES
