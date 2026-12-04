"""Read-only security alert analysis over the verified local audit trail."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .audit import read_audit_events


def _positive_integer(value: int, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise TypeError(f"{name} must be an integer") if not isinstance(value, int) or isinstance(value, bool) else ValueError(f"{name} must be a positive integer")
    return value


def _event_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TypeError("security audit event timestamp must be a string")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise RuntimeError("security audit event has an invalid timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RuntimeError("security audit event timestamp must include a timezone")
    return parsed.astimezone(UTC)


def evaluate_security_alerts(
    audit_path: str | Path,
    *,
    now: datetime | None = None,
    window_seconds: int = 300,
    failed_auth_threshold: int = 5,
    forbidden_threshold: int = 5,
    rate_limit_threshold: int = 10,
) -> dict[str, Any]:
    """Analyze verified recent audit events and return deterministic alert records.

    This function is read-only. It does not persist alert state, send notifications,
    revoke credentials, or modify the audit trail.
    """
    window_seconds = _positive_integer(window_seconds, "window_seconds")
    failed_auth_threshold = _positive_integer(failed_auth_threshold, "failed_auth_threshold")
    forbidden_threshold = _positive_integer(forbidden_threshold, "forbidden_threshold")
    rate_limit_threshold = _positive_integer(rate_limit_threshold, "rate_limit_threshold")
    current = now or datetime.now(UTC)
    if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")
    current = current.astimezone(UTC)
    cutoff = current - timedelta(seconds=window_seconds)

    all_events = read_audit_events(audit_path)
    recent: list[tuple[dict[str, Any], datetime]] = []
    for event in all_events:
        occurred = _event_time(event.get("timestamp"))
        if cutoff <= occurred <= current:
            recent.append((event, occurred))

    alerts: list[dict[str, Any]] = []
    thresholds = {
        401: ("repeated_authentication_failures", "high", failed_auth_threshold,
              "Repeated failed dashboard authentication attempts"),
        403: ("repeated_authorization_denials", "medium", forbidden_threshold,
              "Repeated dashboard authorization denials"),
        429: ("repeated_rate_limit_events", "medium", rate_limit_threshold,
              "Repeated dashboard rate-limit responses"),
    }
    counts: dict[tuple[int, str], list[datetime]] = {}
    for event, occurred in recent:
        if event.get("event_type") != "http.request":
            continue
        details = event.get("details")
        if not isinstance(details, dict):
            raise TypeError("security audit event HTTP details must be an object")
        status = details.get("status")
        actor = event.get("actor")
        if status in thresholds and isinstance(actor, str) and actor:
            counts.setdefault((status, actor), []).append(occurred)

    for (status, actor), occurrences in counts.items():
        code, severity, threshold, message = thresholds[status]
        if len(occurrences) >= threshold:
            alerts.append({
                "code": code,
                "severity": severity,
                "actor": actor,
                "count": len(occurrences),
                "threshold": threshold,
                "window_seconds": window_seconds,
                "first_seen": min(occurrences).isoformat(),
                "last_seen": max(occurrences).isoformat(),
                "message": message,
            })

    for event, occurred in recent:
        event_type = event.get("event_type")
        details = event.get("details")
        if not isinstance(details, dict):
            raise TypeError("security audit event details must be an object")
        if event_type == "api_key.role_changed":
            new_role = details.get("new_role")
            elevated = new_role == "admin"
            alerts.append({
                "code": "privileged_role_granted" if elevated else "api_key_role_changed",
                "severity": "critical" if elevated else "medium",
                "actor": event.get("actor", "unknown"),
                "key_id": details.get("key_id"),
                "new_role": new_role,
                "sequence": event.get("sequence"),
                "occurred_at": occurred.isoformat(),
                "message": "Administrator role granted to an API key" if elevated
                           else "API key role changed",
            })
        elif event_type == "api_key.revoked":
            alerts.append({
                "code": "api_key_revoked",
                "severity": "medium",
                "actor": event.get("actor", "unknown"),
                "key_id": details.get("key_id"),
                "sequence": event.get("sequence"),
                "occurred_at": occurred.isoformat(),
                "message": "Dashboard API key revoked",
            })
        elif event_type == "session.revoked":
            alerts.append({
                "code": "session_revoked",
                "severity": "low",
                "actor": event.get("actor", "unknown"),
                "session_id": details.get("session_id"),
                "sequence": event.get("sequence"),
                "occurred_at": occurred.isoformat(),
                "message": "Dashboard session revoked",
            })

    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    alerts.sort(key=lambda item: (
        severity_order.get(item["severity"], 4),
        item.get("last_seen", item.get("occurred_at", "")),
        item["code"],
        item.get("actor", ""),
    ))
    summary = Counter(item["severity"] for item in alerts)
    return {
        "window_seconds": window_seconds,
        "events_analyzed": len(recent),
        "alert_count": len(alerts),
        "severity_counts": {
            level: summary.get(level, 0) for level in ("critical", "high", "medium", "low")
        },
        "alerts": alerts,
    }
