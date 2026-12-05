"""Tests for read-only credential transaction inspection."""
import json

import pytest

from a_ai_evaluation.audit import append_audit_event
from a_ai_evaluation.credential_recovery import inspect_credential_transaction


def _marker(path, *, transaction_id="a" * 32, store="api-key", event_type="api_key.revoked"):
    marker = path.with_name(f".{path.name}.transaction-pending")
    marker.write_text(json.dumps({
        "version": 1, "transaction_id": transaction_id,
        "store": store, "event_type": event_type,
    }) + "\n", encoding="utf-8")
    return marker


def test_inspect_correlates_verified_matching_event_without_mutation(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text('{"schema_version":"1.0","keys":[]}\n')
    audit = tmp_path / "audit.jsonl"
    tx = "a" * 32
    marker = _marker(store, transaction_id=tx)
    append_audit_event(audit, "api_key.revoked", details={"transaction_id": tx})
    before = (marker.read_bytes(), store.read_bytes(), audit.read_bytes())

    result = inspect_credential_transaction(store, audit, store_name="api-key")

    assert result["status"] == "matching_verified_audit_event"
    assert result["matching_event_count"] == 1
    assert result["action_taken"] == "none"
    assert (marker.read_bytes(), store.read_bytes(), audit.read_bytes()) == before


def test_inspect_reports_no_matching_event(tmp_path):
    store = tmp_path / "sessions.json"
    store.write_text("{}")
    _marker(store, store="session", event_type="session.revoked")
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "unrelated")
    result = inspect_credential_transaction(store, audit, store_name="session")
    assert result["status"] == "no_matching_audit_event"


def test_inspect_reports_multiple_matching_events(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    tx = "b" * 32
    _marker(store, transaction_id=tx)
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.revoked", details={"transaction_id": tx})
    append_audit_event(audit, "api_key.revoked", details={"transaction_id": tx})
    result = inspect_credential_transaction(store, audit, store_name="api-key")
    assert result["status"] == "multiple_matching_events"
    assert result["matching_event_count"] == 2


def test_inspect_fails_closed_on_corrupt_audit_chain(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    _marker(store)
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.revoked", details={"transaction_id": "a" * 32})
    audit.write_text(audit.read_text().replace("api_key.revoked", "tampered"))
    result = inspect_credential_transaction(store, audit, store_name="api-key")
    assert result["status"] == "invalid_audit_chain"
    assert result["audit_status"] == "invalid"


def test_inspect_reports_malformed_marker_without_exposing_contents(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    marker = _marker(store)
    marker.write_text('{"token":"must-not-leak"}')
    result = inspect_credential_transaction(store, tmp_path / "audit.jsonl", store_name="api-key")
    assert result["status"] == "malformed_marker"
    assert "token" not in json.dumps(result)


def test_inspect_rejects_marker_store_mismatch(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    _marker(store, store="session", event_type="session.revoked")
    result = inspect_credential_transaction(store, tmp_path / "audit.jsonl", store_name="api-key")
    assert result["status"] == "marker_store_mismatch"


def test_inspect_reports_missing_store(tmp_path):
    store = tmp_path / "keys.json"
    _marker(store)
    result = inspect_credential_transaction(store, tmp_path / "audit.jsonl", store_name="api-key")
    assert result["status"] == "missing_store"


def test_inspect_rejects_symlinked_store_or_marker(tmp_path):
    real = tmp_path / "real.json"
    real.write_text("{}")
    store = tmp_path / "keys.json"
    try:
        store.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links unavailable")
    result = inspect_credential_transaction(store, tmp_path / "audit.jsonl", store_name="api-key")
    assert result["status"] == "store_symlink"


def test_inspect_reports_event_type_mismatch(tmp_path):
    store = tmp_path / "keys.json"
    store.write_text("{}")
    tx = "c" * 32
    _marker(store, transaction_id=tx)
    audit = tmp_path / "audit.jsonl"
    append_audit_event(audit, "api_key.created", details={"transaction_id": tx})
    result = inspect_credential_transaction(store, audit, store_name="api-key")
    assert result["status"] == "event_type_mismatch"
