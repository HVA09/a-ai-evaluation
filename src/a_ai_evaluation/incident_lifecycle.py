"""Audit-backed incident case lifecycle with strict, replayable transitions."""

from __future__ import annotations

import re
from typing import Any

from .audit import audit_transaction, read_audit_events

_INCIDENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,63}$")
_SEVERITIES = {"critical", "high", "medium", "low"}
_STATUSES = {"open", "triaged", "contained", "resolved", "closed"}
_TRANSITIONS = {
    "open": {"triaged"},
    "triaged": {"contained", "resolved"},
    "contained": {"resolved"},
    "resolved": {"closed", "triaged"},
    "closed": set(),
}
_EVENT_TYPES = {"incident.opened", "incident.transitioned"}


def _validate_id(incident_id: str) -> str:
    if not isinstance(incident_id, str) or not _INCIDENT_ID.fullmatch(incident_id):
        raise ValueError("incident_id must be 3-64 safe characters (letters, digits, dot, underscore, hyphen)")
    return incident_id


def _validate_actor(actor: str) -> str:
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 100:
        raise ValueError("actor must contain 1 to 100 characters")
    return actor.strip()


def _replay_incident_cases(events: list[dict]) -> list[dict[str, Any]]:
    """Rebuild incident state from an already verified audit-event snapshot."""
    state: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["event_type"] not in _EVENT_TYPES:
            continue
        details = event["details"]
        incident_id = details.get("incident_id")
        if not isinstance(incident_id, str):
            raise TypeError("invalid incident lifecycle event in audit trail")
        if event["event_type"] == "incident.opened":
            if incident_id in state:
                raise RuntimeError("duplicate incident opening event in audit trail")
            state[incident_id] = {
                "incident_id": incident_id,
                "status": "open",
                "severity": details["severity"],
                "alert_code": details["alert_code"],
                "owner": details.get("owner"),
                "created_at": event["timestamp"],
                "updated_at": event["timestamp"],
                "revision": 1,
            }
        else:
            if incident_id not in state:
                raise RuntimeError("incident transition references an unknown case")
            case = state[incident_id]
            status = details.get("status")
            if status not in _TRANSITIONS[case["status"]]:
                raise RuntimeError("invalid incident transition in audit trail")
            case["status"] = status
            case["owner"] = details.get("owner", case["owner"])
            case["updated_at"] = event["timestamp"]
            case["revision"] += 1
    return sorted(state.values(), key=lambda case: (case["created_at"], case["incident_id"]))


def list_incident_cases(audit_path: str) -> list[dict[str, Any]]:
    """Rebuild current case state from the verified append-only audit trail."""
    return _replay_incident_cases(read_audit_events(audit_path))


def open_incident_case(
    audit_path: str,
    incident_id: str,
    *,
    severity: str,
    alert_code: str,
    actor: str,
    owner: str | None = None,
) -> dict[str, Any]:
    """Create a case by appending a minimal event to the verified audit trail."""
    incident_id = _validate_id(incident_id)
    actor = _validate_actor(actor)
    if severity not in _SEVERITIES:
        raise ValueError("severity must be critical, high, medium, or low")
    if not isinstance(alert_code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{1,79}", alert_code):
        raise ValueError("alert_code must be a safe alert identifier")
    if owner is not None and (not isinstance(owner, str) or not owner.strip() or len(owner) > 100):
        raise ValueError("owner must contain 1 to 100 characters when provided")
    with audit_transaction(audit_path) as transaction:
        cases = _replay_incident_cases(transaction.read_events())
        if any(case["incident_id"] == incident_id for case in cases):
            raise ValueError("incident_id already exists")
        transaction.append_event(
            "incident.opened", actor=actor,
            details={
                "incident_id": incident_id,
                "severity": severity,
                "alert_code": alert_code,
                **({"owner": owner.strip()} if owner is not None else {}),
            },
        )
        return next(
            case for case in _replay_incident_cases(transaction.read_events())
            if case["incident_id"] == incident_id
        )


def transition_incident_case(
    audit_path: str,
    incident_id: str,
    *,
    status: str,
    actor: str,
    expected_revision: int,
    owner: str | None = None,
) -> dict[str, Any]:
    """Apply one allowed state transition with optimistic revision checking."""
    incident_id = _validate_id(incident_id)
    actor = _validate_actor(actor)
    if status not in _STATUSES:
        raise ValueError("status must be open, triaged, contained, resolved, or closed")
    if not isinstance(expected_revision, int) or isinstance(expected_revision, bool) or expected_revision < 1:
        raise ValueError("expected_revision must be a positive integer")
    if owner is not None and (not isinstance(owner, str) or not owner.strip() or len(owner) > 100):
        raise ValueError("owner must contain 1 to 100 characters when provided")
    with audit_transaction(audit_path) as transaction:
        cases = {
            case["incident_id"]: case
            for case in _replay_incident_cases(transaction.read_events())
        }
        if incident_id not in cases:
            raise KeyError(f"unknown incident_id: {incident_id}")
        case = cases[incident_id]
        if case["revision"] != expected_revision:
            raise ValueError(
                f"stale incident revision: expected {case['revision']}, got {expected_revision}"
            )
        if status not in _TRANSITIONS[case["status"]]:
            raise ValueError(f"transition from {case['status']} to {status} is not allowed")
        details = {"incident_id": incident_id, "status": status}
        if owner is not None:
            details["owner"] = owner.strip()
        transaction.append_event("incident.transitioned", actor=actor, details=details)
        return next(
            item for item in _replay_incident_cases(transaction.read_events())
            if item["incident_id"] == incident_id
        )
