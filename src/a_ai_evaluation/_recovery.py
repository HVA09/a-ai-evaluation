"""Fail-closed recovery markers for credential-store transactions."""
from __future__ import annotations

import json
import os
from pathlib import Path
import uuid


def _marker(path: str | Path) -> Path:
    target = Path(path).expanduser()
    return target.with_name(f".{target.name}.recovery-required")


def _transaction_marker(path: str | Path) -> Path:
    target = Path(path).expanduser()
    return target.with_name(f".{target.name}.transaction-pending")


def _fsync_parent(path: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_recovery_clear(path: str | Path, store_name: str) -> None:
    marker = _marker(path)
    if marker.is_symlink() or marker.exists():
        raise RuntimeError(
            f"{store_name} store is quarantined: recovery is required; "
            "restore a verified backup before clearing the recovery marker"
        )


def ensure_transaction_clear(path: str | Path, store_name: str) -> None:
    marker = _transaction_marker(path)
    if marker.is_symlink() or marker.exists():
        raise RuntimeError(
            f"{store_name} store has an interrupted transaction; "
            "operator recovery is required before use"
        )


def begin_store_transaction(
    path: str | Path, store_name: str, event_type: str
) -> str:
    """Durably publish a pending marker before mutating a credential store."""
    ensure_recovery_clear(path, store_name)
    ensure_transaction_clear(path, store_name)
    marker = _transaction_marker(path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    transaction_id = uuid.uuid4().hex
    payload = json.dumps(
        {"version": 1, "transaction_id": transaction_id,
         "store": store_name, "event_type": event_type},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8") + b"\\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(marker, flags, 0o600)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        remaining = memoryview(payload)
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise OSError("incomplete transaction marker write")
            remaining = remaining[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    _fsync_parent(marker)
    return transaction_id


def finish_store_transaction(path: str | Path) -> None:
    """Remove a pending marker only after the audit append has succeeded."""
    marker = _transaction_marker(path)
    if marker.is_symlink():
        raise RuntimeError("transaction marker must not be a symbolic link")
    marker.unlink()
    _fsync_parent(marker)


def mark_recovery_required(path: str | Path, store_name: str) -> None:
    marker = _marker(path)
    marker.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(marker, flags, 0o600)
    except FileExistsError:
        return
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        payload = f"{store_name}: rollback failed; operator recovery required\\n".encode()
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
