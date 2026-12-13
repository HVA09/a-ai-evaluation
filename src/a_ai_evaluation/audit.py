"""Tamper-evident local JSONL security audit trail.

The hash chain detects edits, reordering, and interior deletion. It is not a
signature or a remote immutable archive; protect and back up the file.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._file_lock import file_lock

GENESIS_HASH = "0" * 64
_LOCK = threading.RLock()


def _canonical(record: dict[str, Any]) -> bytes:
    return json.dumps(
        record, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _record_hash(record: dict[str, Any]) -> str:
    payload = {key: value for key, value in record.items() if key != "event_hash"}
    return hashlib.sha256(_canonical(payload)).hexdigest()


def _open_read(target: Path):
    """Open an audit file without following a final-component symlink."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise RuntimeError("security audit log must be a single-link regular file")
        return os.fdopen(fd, "r", encoding="utf-8")
    except Exception:
        os.close(fd)
        raise


def _verify_audit_log_unlocked(path: str | Path) -> dict:
    """Verify the complete chain and return event count and final chain hash."""
    target = Path(path).expanduser()
    if target.is_symlink():
        raise RuntimeError("security audit log must not be a symbolic link")
    if not target.exists():
        return {"valid": True, "event_count": 0, "last_hash": GENESIS_HASH}
    previous = GENESIS_HASH
    count = 0
    try:
        with _open_read(target) as stream:
            for line_number, line in enumerate(stream, start=1):
                if not line.endswith("\n"):
                    raise ValueError(f"incomplete audit record at line {line_number}")
                record = json.loads(
                    line,
                    parse_constant=lambda value: (_ for _ in ()).throw(
                        ValueError(f"invalid JSON constant: {value}")
                    ),
                    object_pairs_hook=_unique_object,
                )
                if not isinstance(record, dict) or set(record) != {
                    "sequence", "timestamp", "event_type", "actor", "details",
                    "previous_hash", "event_hash",
                }:
                    raise ValueError(f"invalid audit record at line {line_number}")
                if (
                    not isinstance(record["sequence"], int)
                    or isinstance(record["sequence"], bool)
                    or record["sequence"] != count + 1
                    or record["previous_hash"] != previous
                    or not isinstance(record["timestamp"], str)
                    or not isinstance(record["event_type"], str)
                    or not record["event_type"]
                    or not isinstance(record["actor"], str)
                    or not isinstance(record["details"], dict)
                    or not isinstance(record["event_hash"], str)
                    or record["event_hash"] != _record_hash(record)
                ):
                    raise ValueError(f"audit chain verification failed at line {line_number}")
                previous = record["event_hash"]
                count += 1
    except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RuntimeError(
            "security audit log is unreadable or integrity verification failed"
        ) from exc
    return {"valid": True, "event_count": count, "last_hash": previous}



def verify_audit_log(path: str | Path) -> dict:
    """Verify a consistent snapshot while excluding cooperating appenders."""
    target = Path(path).expanduser()
    with _LOCK, file_lock(target):
        return _verify_audit_log_unlocked(target)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate audit JSON key")
        result[key] = value
    return result


class _AuditTransaction:
    """Operations on one audit file while its process and file locks are held."""

    def __init__(self, target: Path):
        self.target = target

    def read_events(self) -> list[dict]:
        """Return verified events without reacquiring the file lock."""
        _verify_audit_log_unlocked(self.target)
        if not self.target.exists():
            return []
        try:
            with _open_read(self.target) as stream:
                return [json.loads(line, object_pairs_hook=_unique_object) for line in stream]
        except OSError as exc:
            raise RuntimeError("security audit log is unreadable or integrity verification failed") from exc

    def append_event(
        self,
        event_type: str,
        *,
        actor: str = "system",
        details: dict[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> dict:
        """Append and fsync an event without releasing this transaction's lock."""
        if not isinstance(event_type, str) or not event_type or len(event_type) > 100:
            raise ValueError("event_type must contain 1 to 100 characters")
        if not isinstance(actor, str) or not actor or len(actor) > 200:
            raise ValueError("actor must contain 1 to 200 characters")
        if details is None:
            details = {}
        if not isinstance(details, dict):
            raise TypeError("audit details must be an object")
        state = _verify_audit_log_unlocked(self.target)
        record = {
            "sequence": state["event_count"] + 1,
            "timestamp": (timestamp or datetime.now(UTC)).astimezone(UTC).isoformat(),
            "event_type": event_type,
            "actor": actor,
            "details": details,
            "previous_hash": state["last_hash"],
        }
        record["event_hash"] = _record_hash(record)
        encoded = _canonical(record) + b"\\n"
        self.target.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.target, flags, 0o600)
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            remaining = memoryview(encoded)
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0:
                    raise OSError("incomplete audit record write")
                remaining = remaining[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        return record


@contextmanager
def audit_transaction(path: str | Path):
    """Serialize a read/validate/append lifecycle operation across threads and processes."""
    target = Path(path).expanduser()
    with _LOCK, file_lock(target):
        yield _AuditTransaction(target)


def append_audit_event(
    path: str | Path,
    event_type: str,
    *,
    actor: str = "system",
    details: dict[str, Any] | None = None,
    timestamp: datetime | None = None,
) -> dict:
    """Append and fsync a chained event; refuse corrupt logs and symlink targets."""
    with audit_transaction(path) as transaction:
        return transaction.append_event(
            event_type, actor=actor, details=details, timestamp=timestamp
        )


def read_audit_events(path: str | Path) -> list[dict]:
    """Return verified events; never return unverified audit content."""
    with audit_transaction(path) as transaction:
        return transaction.read_events()
