"""Operator-approved, backup-based credential-store recovery."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
import tempfile
from pathlib import Path

from . import api_keys, sessions
from ._file_lock import file_lock
from ._recovery import _fsync_parent, _marker, _transaction_marker, mark_recovery_required
from .audit import append_audit_event, read_audit_events, verify_audit_log
from .credential_recovery import _strict_marker


def _read_backup_bytes(path: Path) -> bytes:
    if path.is_symlink():
        raise RuntimeError("backup must not be a symbolic link")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise RuntimeError("backup must be a single-link regular file")
        if before.st_size > 16 * 1024 * 1024:
            raise RuntimeError("backup exceeds the 16 MiB safety limit")
        chunks = []
        remaining = 16 * 1024 * 1024 + 1
        while remaining:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        after = os.fstat(fd)
        stable_before = (
            before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns,
            before.st_ctime_ns, before.st_nlink,
        )
        stable_after = (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns,
            after.st_ctime_ns, after.st_nlink,
        )
        if stable_before != stable_after or len(data) != after.st_size:
            raise RuntimeError("backup changed while it was being read")
        if len(data) > 16 * 1024 * 1024:
            raise RuntimeError("backup exceeds the 16 MiB safety limit")
        return data
    finally:
        os.close(fd)


def _validate_backup(data: bytes, store_name: str, parent: Path) -> bytes:
    try:
        parsed = json.loads(
            data.decode("utf-8"),
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant")),
            object_pairs_hook=_unique_object,
        )
    except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("backup is not strict valid JSON") from exc
    if not isinstance(parsed, dict):
        raise TypeError("backup must contain a JSON object")
    fd, name = tempfile.mkstemp(prefix=".credential-backup-validation-", suffix=".json", dir=parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        validated = api_keys._read(temp) if store_name == "api-key" else sessions._read(temp)
        return (json.dumps(validated, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
    except (RuntimeError, OSError, ValueError, TypeError) as exc:
        raise RuntimeError("backup does not match the selected credential-store schema") from exc
    finally:
        temp.unlink(missing_ok=True)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _atomic_replace(target: Path, content: bytes) -> None:
    fd, name = tempfile.mkstemp(prefix=f".{target.name}.restore-", dir=target.parent)
    temp = Path(name)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        stream = os.fdopen(fd, "wb")
        fd = -1
        with stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, target)
        _fsync_parent(target)
    finally:
        if fd >= 0:
            os.close(fd)
        temp.unlink(missing_ok=True)



def _restore_marker(path: Path, content: bytes) -> None:
    """Recreate a missing pending marker without replacing an existing path."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        return
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        remaining = memoryview(content)
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise OSError("incomplete recovery marker write")
            remaining = remaining[written:]
        os.fsync(fd)
    finally:
        os.close(fd)


def _release_recovery_markers(
    target: Path, pending: Path, quarantine: Path, store_name: str
) -> None:
    """Release guards while retaining a fail-closed marker on handled errors."""
    pending_content = pending.read_bytes()
    # Keep a second guard until the pending-marker directory update is durable.
    if not quarantine.exists():
        mark_recovery_required(target, store_name)
        _fsync_parent(quarantine)
    try:
        pending.unlink()
        _fsync_parent(pending)
        if quarantine.exists():
            quarantine.unlink()
            _fsync_parent(quarantine)
    except Exception:
        # A failed directory fsync after unlink makes persistence ambiguous.
        # Recreate the pending transaction marker so current-process readers
        # remain blocked and the operator can safely retry the same restore.
        try:
            _restore_marker(pending, pending_content)
            if not quarantine.exists():
                mark_recovery_required(target, store_name)
            _fsync_parent(pending)
        except OSError as marker_error:
            raise RuntimeError(
                "could not re-establish the recovery guard; take the store out of service"
            ) from marker_error
        raise

def _same_existing_file(left: Path, right: Path) -> bool:
    """Detect hard-link aliases as well as equal/resolved path names."""
    try:
        left_info = left.stat()
        right_info = right.stat()
    except FileNotFoundError:
        return False
    return (left_info.st_dev, left_info.st_ino) == (right_info.st_dev, right_info.st_ino)


def restore_credential_store(
    store_path: str | Path,
    backup_path: str | Path,
    audit_path: str | Path,
    *,
    store_name: str,
    expected_transaction_id: str,
    expected_backup_sha256: str,
    actor: str,
    confirm: bool = False,
) -> dict:
    """Restore a validated backup, audit the action, then release quarantine."""
    if store_name not in {"api-key", "session"}:
        raise ValueError("store_name must be 'api-key' or 'session'")
    if confirm is not True:
        raise ValueError("explicit --confirm-restore acknowledgment is required")
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 200:
        raise ValueError("actor must contain 1 to 200 characters")
    if not isinstance(expected_transaction_id, str) or len(expected_transaction_id) != 32:
        raise ValueError("expected transaction ID must be a 32-character lowercase hex value")
    if any(char not in "0123456789abcdef" for char in expected_transaction_id):
        raise ValueError("expected transaction ID must be a 32-character lowercase hex value")
    if (
        not isinstance(expected_backup_sha256, str)
        or len(expected_backup_sha256) != 64
        or any(char not in "0123456789abcdef" for char in expected_backup_sha256)
    ):
        raise ValueError("a trusted 64-character lowercase SHA-256 digest is required")

    target = Path(store_path).expanduser()
    backup = Path(backup_path).expanduser()
    audit = Path(audit_path).expanduser()
    resolved_target = target.resolve()
    resolved_backup = backup.resolve()
    resolved_audit = audit.resolve()
    if (
        resolved_target == resolved_backup
        or _same_existing_file(target, backup)
    ):
        raise ValueError("backup and live store must be different files")
    if (
        resolved_audit in {resolved_target, resolved_backup}
        or _same_existing_file(audit, target)
        or _same_existing_file(audit, backup)
    ):
        raise ValueError("audit log, backup, and live store must be different files")
    if target.is_symlink():
        raise RuntimeError("credential store must not be a symbolic link")
    pending = _transaction_marker(target)
    quarantine = _marker(target)
    if pending.is_symlink() or quarantine.is_symlink():
        raise RuntimeError("recovery markers must not be symbolic links")
    if not pending.exists():
        raise RuntimeError("a valid pending transaction marker is required; no marker will be cleared")
    marker = _strict_marker(pending)
    if marker["store"] != store_name:
        raise RuntimeError("pending marker does not match the selected store type")
    if marker["transaction_id"] != expected_transaction_id:
        raise RuntimeError("expected transaction ID does not match the pending marker")

    lock = api_keys._LOCK if store_name == "api-key" else sessions._LOCK
    with lock, file_lock(target):
        if target.is_symlink() or pending.is_symlink() or quarantine.is_symlink():
            raise RuntimeError("store or recovery marker became a symbolic link")
        if not pending.exists():
            raise RuntimeError("pending transaction marker is no longer present; restore may already be complete")
        marker = _strict_marker(pending)
        if marker["transaction_id"] != expected_transaction_id or marker["store"] != store_name:
            raise RuntimeError("pending transaction changed during recovery")
        verify_audit_log(audit)
        events = read_audit_events(audit)
        original_matches = [
            event for event in events
            if event.get("event_type") != "credential_store.recovered"
            and isinstance(event.get("details"), dict)
            and event["details"].get("transaction_id") == expected_transaction_id
        ]
        if len(original_matches) > 1:
            raise RuntimeError("multiple audit events match the pending transaction; manual investigation required")
        if original_matches and original_matches[0].get("event_type") != marker["event_type"]:
            raise RuntimeError("audit event type conflicts with pending transaction")
        backup_bytes = _read_backup_bytes(backup)
        supplied_digest = hashlib.sha256(backup_bytes).hexdigest()
        if not hmac.compare_digest(supplied_digest, expected_backup_sha256):
            raise RuntimeError("trusted backup SHA-256 does not match the supplied digest")
        # Authenticate the exact bytes before parsing or schema-validating the backup.
        normalized = _validate_backup(backup_bytes, store_name, target.parent)
        backup_digest = hashlib.sha256(normalized).hexdigest()
        recovery_events = [
            event for event in events
            if event.get("event_type") == "credential_store.recovered"
            and isinstance(event.get("details"), dict)
            and event["details"].get("transaction_id") == expected_transaction_id
            and event["details"].get("store") == store_name
        ]
        if len(recovery_events) > 1:
            raise RuntimeError("multiple recovery events already exist for this transaction")
        if recovery_events and recovery_events[0]["details"].get("backup_sha256") != backup_digest:
            raise RuntimeError("a recovery event already records a different backup; manual review required")
        if (
            recovery_events
            and recovery_events[0]["details"].get("trusted_backup_sha256") != expected_backup_sha256
        ):
            raise RuntimeError("a recovery event does not match the trusted backup digest; manual review required")

        _atomic_replace(target, normalized)
        if not recovery_events:
            append_audit_event(
                audit,
                "credential_store.recovered",
                actor=actor.strip(),
                details={
                    "store": store_name,
                    "transaction_id": expected_transaction_id,
                    "backup_sha256": backup_digest,
                    "trusted_backup_sha256": expected_backup_sha256,
                    "recovery_action": "restored_validated_backup",
                },
            )
        _release_recovery_markers(target, pending, quarantine, store_name)
        return {
            "status": "restored",
            "store": store_name,
            "transaction_id": expected_transaction_id,
            "backup_sha256": backup_digest,
            "audit_event": "credential_store.recovered",
            "markers_cleared": True,
        }
