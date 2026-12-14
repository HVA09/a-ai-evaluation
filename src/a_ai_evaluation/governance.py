"""Read-only security governance evidence from local credential stores and audit logs."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .api_keys import list_api_keys
from .audit import verify_audit_log
from .sessions import list_sessions


def _positive_days(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ValueError("review_after_days must be a positive integer")
    return value


def _current_time(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    return current.astimezone(UTC)


def _key_age_days(created_at: Any, now: datetime) -> int:
    if not isinstance(created_at, str):
        raise TypeError("API key creation timestamp must be a string")
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError as exc:
        raise RuntimeError("API key creation timestamp is invalid") from exc
    if created.tzinfo is None or created.utcoffset() is None:
        raise RuntimeError("API key creation timestamp must include a timezone")
    age = (now - created.astimezone(UTC)).total_seconds()
    if age < 0:
        raise RuntimeError("API key creation timestamp is in the future")
    return int(age // 86400)


def evaluate_security_governance(
    audit_path: str | Path,
    *,
    api_keys_path: str | Path | None = None,
    sessions_path: str | Path | None = None,
    now: datetime | None = None,
    review_after_days: int = 90,
) -> dict[str, Any]:
    """Build a read-only control-evidence report; never mutate local security state."""
    review_after_days = _positive_days(review_after_days)
    current = _current_time(now)
    controls: list[dict[str, Any]] = []
    try:
        audit = verify_audit_log(audit_path)
    except (OSError, RuntimeError, ValueError):
        controls.append({
            "control": "audit_trail_integrity", "status": "fail",
            "evidence": {"verified": False},
            "finding": "The audit trail is unavailable or failed integrity verification.",
        })
        return {
            "schema_version": "1.0", "report_type": "security_governance_readiness",
            "read_only": True, "certification": False, "generated_at": current.isoformat(),
            "controls": controls, "summary": {"pass": 0, "review": 0, "fail": 1, "not_configured": 0},
            "limitations": ["Credential inventories were suppressed because audit integrity was not verified."],
        }

    controls.append({
        "control": "audit_trail_integrity", "status": "pass",
        "evidence": {"verified": True, "event_count": audit["event_count"]},
        "finding": "The complete local audit hash chain verified successfully.",
    })

    if api_keys_path is None or not Path(api_keys_path).expanduser().exists():
        controls.append({
            "control": "api_key_inventory", "status": "not_configured", "evidence": {},
            "finding": "The API key store was not supplied or does not exist.",
        })
    else:
        keys = list_api_keys(api_keys_path)
        active = [item for item in keys if not item["revoked"]]
        admin = sum(item.get("role") == "admin" for item in active)
        stale = sum(_key_age_days(item["created_at"], current) >= review_after_days for item in active)
        status = "review" if admin or stale else "pass"
        controls.append({
            "control": "api_key_inventory", "status": status,
            "evidence": {
                "total_keys": len(keys), "active_keys": len(active),
                "revoked_keys": len(keys) - len(active), "active_admin_keys": admin,
                "active_keys_due_for_review": stale, "review_after_days": review_after_days,
            },
            "finding": "Review privileged and/or aging active API keys." if status == "review"
                       else "No active privileged or overdue API keys were detected.",
        })

    if sessions_path is None or not Path(sessions_path).expanduser().exists():
        controls.append({
            "control": "session_inventory", "status": "not_configured", "evidence": {},
            "finding": "The session store was not supplied or does not exist.",
        })
    else:
        sessions = list_sessions(sessions_path)
        timestamp = current.timestamp()
        active = [item for item in sessions if not item["revoked"] and item["expires_at"] > timestamp]
        expired = sum(not item["revoked"] and item["expires_at"] <= timestamp for item in sessions)
        revoked = sum(item["revoked"] for item in sessions)
        controls.append({
            "control": "session_inventory", "status": "review" if expired else "pass",
            "evidence": {
                "total_sessions": len(sessions), "active_sessions": len(active),
                "expired_unrevoked_sessions": expired, "revoked_sessions": revoked,
            },
            "finding": "Expired sessions remain in the local store; review cleanup and retention policy."
                       if expired else "No expired, unrevoked sessions were detected.",
        })

    counts = {status: sum(item["status"] == status for item in controls)
              for status in ("pass", "review", "fail", "not_configured")}
    return {
        "schema_version": "1.0", "report_type": "security_governance_readiness",
        "read_only": True, "certification": False, "generated_at": current.isoformat(),
        "controls": controls, "summary": counts,
        "limitations": [
            "This is control evidence and operational readiness guidance, not a compliance certification.",
            "Actor labels in audit events are attribution metadata, not authenticated identities.",
            "Local hash chaining does not provide remote immutability, trusted time, or protected backups.",
            "The report does not enforce retention, revoke credentials, or change access permissions.",
        ],
    }
