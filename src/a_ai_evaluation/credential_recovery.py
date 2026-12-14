"""Read-only operator inspection for interrupted credential transactions."""
from __future__ import annotations

import json
from pathlib import Path

from ._recovery import _marker, _transaction_marker
from .audit import read_audit_events, verify_audit_log


def _strict_marker(path: Path) -> dict:
    def reject_constant(value: str) -> None:
        raise ValueError(f"invalid JSON constant: {value}")

    def unique_object(pairs: list[tuple[str, object]]) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate marker key")
            result[key] = value
        return result

    raw = path.read_text(encoding="utf-8")
    value = json.loads(raw, parse_constant=reject_constant, object_pairs_hook=unique_object)
    if not isinstance(value, dict) or set(value) != {"version", "transaction_id", "store", "event_type"}:
        raise ValueError("invalid marker structure")
    if (value["version"] != 1 or not isinstance(value["transaction_id"], str)
        or len(value["transaction_id"]) != 32
        or any(char not in "0123456789abcdef" for char in value["transaction_id"])
        or value["store"] not in {"api-key", "session"}
        or value["event_type"] not in {
            "api_key.created", "api_key.revoked", "api_key.role_changed",
            "session.created", "session.revoked",
        }):
        raise ValueError("invalid marker fields")
    expected = "api-key" if value["event_type"].startswith("api_key.") else "session"
    if value["store"] != expected:
        raise ValueError("marker store and event type do not agree")
    return value


def inspect_credential_transaction(
    store_path: str | Path,
    audit_path: str | Path,
    *,
    store_name: str,
) -> dict:
    """Inspect marker/store/audit state without changing any file or revealing secrets."""
    if store_name not in {"api-key", "session"}:
        raise ValueError("store_name must be 'api-key' or 'session'")
    target = Path(store_path).expanduser()
    pending = _transaction_marker(target)
    quarantine = _marker(target)
    report = {
        "store": store_name,
        "store_exists": target.exists() and not target.is_symlink(),
        "pending_marker": pending.exists() or pending.is_symlink(),
        "recovery_required_marker": quarantine.exists() or quarantine.is_symlink(),
        "transaction_id": None,
        "event_type": None,
        "audit_status": "not_checked",
        "matching_event_count": 0,
        "status": "clear",
        "action_taken": "none",
    }
    if target.is_symlink():
        report.update(status="store_symlink", store_exists=False)
        return report
    if pending.is_symlink():
        report["status"] = "malformed_marker"
        return report
    if not pending.exists():
        if report["recovery_required_marker"]:
            report["status"] = "recovery_required"
        elif not report["store_exists"]:
            report["status"] = "missing_store"
        return report
    try:
        marker = _strict_marker(pending)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        report["status"] = "malformed_marker"
        return report
    if marker["store"] != store_name:
        report["status"] = "marker_store_mismatch"
        return report
    report["transaction_id"] = marker["transaction_id"]
    report["event_type"] = marker["event_type"]
    if report["recovery_required_marker"]:
        report["status"] = "recovery_required"
    elif not report["store_exists"]:
        report["status"] = "missing_store"
    try:
        verify_audit_log(audit_path)
        events = read_audit_events(audit_path)
    except (RuntimeError, OSError, ValueError):
        report["audit_status"] = "invalid"
        report["status"] = "invalid_audit_chain"
        return report
    report["audit_status"] = "valid"
    matches = [
        event for event in events
        if isinstance(event.get("details"), dict)
        and event["details"].get("transaction_id") == marker["transaction_id"]
    ]
    report["matching_event_count"] = len(matches)
    if len(matches) > 1:
        report["status"] = "multiple_matching_events"
    elif len(matches) == 1:
        event = matches[0]
        if event.get("event_type") != marker["event_type"]:
            report["status"] = "event_type_mismatch"
        else:
            report["status"] = "matching_verified_audit_event"
    elif report["status"] not in {"recovery_required", "missing_store"}:
        report["status"] = "no_matching_audit_event"
    return report
