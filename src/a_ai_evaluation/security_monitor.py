"""Read-only rule-based security alerts derived from verified audit events."""

from __future__ import annotations

import math
import time
from collections import defaultdict
from datetime import datetime


def _positive_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return number


def _event_time(value: object) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.timestamp()


def evaluate_security_alerts(
    audit_path: str,
    *,
    window_seconds: float = 600,
    failed_auth_threshold: int = 5,
    forbidden_threshold: int = 5,
    now: float | None = None,
) -> dict:
    """Evaluate verified audit events and return deterministic, stateless alerts.

    Only events within the trailing window are considered. Repeated HTTP 401
    and 403 responses are grouped by actor; role changes and credential
    revocations are surfaced individually. No data is written or transmitted.
    """
    from .audit import read_audit_events

    window = _positive_number(window_seconds, "window_seconds")
    for name, threshold in (
        ("failed_auth_threshold", failed_auth_threshold),
        ("forbidden_threshold", forbidden_threshold),
    ):
        if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold < 1:
            raise ValueError(f"{name} must be a positive integer")
    current = time.time() if now is None else _positive_number(now, "now")
    cutoff = current - window
    events = read_audit_events(audit_path)
    recent = []
    for event in events:
        occurred = _event_time(event.get("timestamp"))
        if occurred is not None and cutoff <= occurred <= current:
            recent.append((occurred, event))

    failed: dict[str, list[tuple[float, dict]]] = defaultdict(list)
    forbidden: dict[str, list[tuple[float, dict]]] = defaultdict(list)
    alerts: list[dict] = []

    for occurred, event in recent:
        event_type = event["event_type"]
        actor = event["actor"]
        details = event["details"]
        if event_type == "http.request":
            status = details.get("status")
            if status == 401:
                failed[actor].append((occurred, event))
            elif status == 403:
                forbidden[actor].append((occurred, event))
        elif event_type == "api_key.role_changed":
            new_role = details.get("new_role")
            alerts.append({
                "alert_type": "privileged_role_change" if new_role == "admin" else "role_changed",
                "severity": "high" if new_role == "admin" else "medium",
                "title": "API key granted administrator role" if new_role == "admin" else "API key role changed",
                "actor": actor,
                "count": 1,
                "first_seen": event["timestamp"],
                "last_seen": event["timestamp"],
                "details": {
                    "key_id": details.get("key_id"),
                    "old_role": details.get("old_role"),
                    "new_role": new_role,
                },
            })
        elif event_type == "api_key.revoked":
            alerts.append({
                "alert_type": "api_key_revoked",
                "severity": "info",
                "title": "API key revoked",
                "actor": actor,
                "count": 1,
                "first_seen": event["timestamp"],
                "last_seen": event["timestamp"],
                "details": {"key_id": details.get("key_id")},
            })
        elif event_type == "session.revoked":
            alerts.append({
                "alert_type": "session_revoked",
                "severity": "info",
                "title": "Dashboard session revoked",
                "actor": actor,
                "count": 1,
                "first_seen": event["timestamp"],
                "last_seen": event["timestamp"],
                "details": {
                    "session_id": details.get("session_id"),
                    "key_id": details.get("key_id"),
                },
            })

    def add_threshold_alert(groups, threshold, *, alert_type, severity, title):
        for actor, occurrences in groups.items():
            if len(occurrences) < threshold:
                continue
            occurrences.sort(key=lambda item: item[0])
            alerts.append({
                "alert_type": alert_type,
                "severity": severity,
                "title": title,
                "actor": actor,
                "count": len(occurrences),
                "first_seen": occurrences[0][1]["timestamp"],
                "last_seen": occurrences[-1][1]["timestamp"],
                "details": {"threshold": threshold, "window_seconds": window},
            })

    add_threshold_alert(
        failed, failed_auth_threshold,
        alert_type="repeated_authentication_failures", severity="high",
        title="Repeated dashboard authentication failures",
    )
    add_threshold_alert(
        forbidden, forbidden_threshold,
        alert_type="repeated_scope_denials", severity="medium",
        title="Repeated dashboard permission denials",
    )
    severity_order = {"high": 0, "medium": 1, "info": 2}
    alerts.sort(key=lambda item: (
        severity_order[item["severity"]], item["last_seen"],
        item["alert_type"], item["actor"],
    ))
    return {
        "window_seconds": window,
        "evaluated_event_count": len(recent),
        "alert_count": len(alerts),
        "alerts": alerts,
    }
