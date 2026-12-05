"""Fail-closed marker for credential stores whose rollback failed."""
from __future__ import annotations

import os
from pathlib import Path


def _marker(path: str | Path) -> Path:
    target = Path(path).expanduser()
    return target.with_name(f".{target.name}.recovery-required")


def ensure_recovery_clear(path: str | Path, store_name: str) -> None:
    marker = _marker(path)
    if marker.is_symlink() or marker.exists():
        raise RuntimeError(
            f"{store_name} store is quarantined: recovery is required; "
            "restore a verified backup before clearing the recovery marker"
        )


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
        payload = f"{store_name}: rollback failed; operator recovery required\n".encode()
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
