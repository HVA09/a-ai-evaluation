"""Local multi-key authentication store for the dashboard API."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import stat
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ._file_lock import file_lock
from ._recovery import (
    begin_store_transaction,
    ensure_recovery_clear,
    ensure_transaction_clear,
    finish_store_transaction,
    mark_recovery_required,
)
from .audit import append_audit_event
from .rbac import READ_SCOPES, ROLES, SCOPES, role_for_scopes, role_scopes, validate_role_scopes

SCHEMA_VERSION = "1.0"
_LOCK = threading.RLock()


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _read(path: str | Path) -> dict:
    target = Path(path).expanduser()
    ensure_recovery_clear(target, "API key")
    ensure_transaction_clear(target, "API key")
    if target.is_symlink():
        raise RuntimeError("API key store must not be a symbolic link")
    try:
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RuntimeError("API key store must be a single-link regular file")
            data = json.load(
                stream,
                parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant")),
                object_pairs_hook=_unique_json_object,
            )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("cannot read API key store or store is malformed") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "keys"}:
        raise RuntimeError("invalid API key store structure")
    if data["schema_version"] != SCHEMA_VERSION or not isinstance(data["keys"], list):
        raise RuntimeError("unsupported API key store schema")
    seen = set()
    for item in data["keys"]:
        if not isinstance(item, dict):
            raise TypeError("API key record must be an object")
        fields = {"key_id", "name", "token_sha256", "scopes", "revoked", "created_at"}
        if set(item) not in (fields, fields | {"role"}):
            raise RuntimeError("invalid API key record")
        key_id, name, digest, scopes, revoked = (item["key_id"], item["name"], item["token_sha256"], item["scopes"], item["revoked"])
        role = item.get("role", "custom")
        if (not isinstance(key_id, str) or not key_id or key_id in seen
            or not isinstance(name, str) or not name.strip()
            or not isinstance(digest, str) or len(digest) != 64
            or any(ch not in "0123456789abcdef" for ch in digest)
            or not isinstance(scopes, list) or not scopes
            or any(not isinstance(scope, str) or scope not in SCOPES for scope in scopes)
            or len(scopes) != len(set(scopes)) or not isinstance(role, str)
            or not isinstance(revoked, bool) or not isinstance(item["created_at"], str)):
            raise RuntimeError("invalid API key record")
        try:
            validate_role_scopes(role, scopes)
        except ValueError as exc:
            raise RuntimeError("API key role and scopes are inconsistent") from exc
        if "role" not in item:
            item["role"] = "custom"
        seen.add(key_id)
    return data




def _fsync_directory(directory: Path) -> None:
    """Persist directory-entry updates where directory fsync is supported."""
    if not hasattr(os, "O_DIRECTORY"):
        return
    try:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write(path: str | Path, data: dict, *, create: bool = False) -> None:
    target = Path(path).expanduser()
    ensure_recovery_clear(target, "API key")
    target.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if create:
            os.link(temp_name, target)
            os.unlink(temp_name)
        else:
            if target.is_symlink():
                raise RuntimeError("API key store must not be a symbolic link")
            os.replace(temp_name, target)
        if hasattr(os, "chmod"):
            os.chmod(target, 0o600)
        _fsync_directory(target.parent)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def create_api_key(path: str | Path, name: str, scopes=None, *, role: str | None = None,
                   audit_path: str | Path | None = None) -> dict:
    """Create a key; its generated secret is shown once and never persisted."""
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("key name must contain 1 to 100 characters")
    if role is not None:
        if role not in ROLES:
            raise ValueError("role must be one of: admin, evaluator, viewer")
        if scopes is not None:
            raise ValueError("choose either a built-in role or explicit scopes")
        selected = role_scopes(role)
    else:
        selected = sorted(READ_SCOPES if scopes is None else scopes)
        if not selected or any(scope not in SCOPES for scope in selected) or len(selected) != len(set(selected)):
            raise ValueError("scopes must be a non-empty unique list of supported scopes")
        role = role_for_scopes(selected)
    secret = "aeval_" + secrets.token_urlsafe(36)
    target = Path(path).expanduser()
    with _LOCK, file_lock(path):
        ensure_transaction_clear(target, "API key")
        existed = target.exists()
        data = _read(target) if existed else {"schema_version": SCHEMA_VERSION, "keys": []}
        original_data = copy.deepcopy(data)
        key_id = uuid.uuid4().hex[:16]
        record = {
            "key_id": key_id, "name": name.strip(), "token_sha256": _digest(secret),
            "role": role, "scopes": sorted(selected), "revoked": False,
            "created_at": datetime.now(UTC).isoformat(),
        }
        data["keys"].append(record)
        if audit_path is None:
            _write(target, data, create=not target.exists())
        else:
            transaction_id = begin_store_transaction(target, "api-key", "api_key.created")
            _write(target, data, create=not target.exists())
            try:
                append_audit_event(audit_path, "api_key.created", actor="local_cli",
                                   details={"key_id": key_id, "name": name.strip(), "role": role,
                                            "scopes": sorted(selected), "transaction_id": transaction_id})
            except Exception:
                try:
                    if existed:
                        _write(target, original_data)
                    else:
                        target.unlink(missing_ok=True)
                except Exception as rollback_error:
                    mark_recovery_required(target, "api-key")
                    raise RuntimeError("API key store rollback failed; store quarantined") from rollback_error
                # Keep pending: append may have reached disk before fsync failed.
                raise
            finish_store_transaction(target)
    return {"key_id": key_id, "name": name.strip(), "secret": secret, "role": role, "scopes": sorted(selected)}


def list_api_keys(path: str | Path) -> list[dict]:
    with _LOCK, file_lock(path):
        data = _read(path)
    return [{key: value for key, value in item.items() if key != "token_sha256"} for item in data["keys"]]


def revoke_api_key(path: str | Path, key_id: str, *, audit_path: str | Path | None = None) -> dict:
    if not isinstance(key_id, str) or not key_id:
        raise ValueError("key_id is required")
    with _LOCK, file_lock(path):
        data = _read(path)
        original_data = copy.deepcopy(data)
        matches = [item for item in data["keys"] if item["key_id"] == key_id]
        if not matches:
            raise KeyError("unknown API key ID")
        matches[0]["revoked"] = True
        safe_record = {key: value for key, value in matches[0].items() if key != "token_sha256"}
        if audit_path is None:
            _write(path, data)
        else:
            transaction_id = begin_store_transaction(path, "api-key", "api_key.revoked")
            _write(path, data)
            try:
                append_audit_event(audit_path, "api_key.revoked", actor="local_cli",
                                   details={"key_id": key_id, "role": safe_record.get("role"), "transaction_id": transaction_id})
            except Exception:
                try:
                    _write(path, original_data)
                except Exception as rollback_error:
                    mark_recovery_required(path, "api-key")
                    raise RuntimeError("API key store rollback failed; store quarantined") from rollback_error
                raise
            finish_store_transaction(path)
        return safe_record


def set_api_key_role(path: str | Path, key_id: str, role: str,
                     *, audit_path: str | Path | None = None) -> dict:
    """Replace a key's built-in role; existing sessions fail closed on scope mismatch."""
    if role not in ROLES:
        raise ValueError("role must be one of: admin, evaluator, viewer")
    if not isinstance(key_id, str) or not key_id:
        raise ValueError("key_id is required")
    with _LOCK, file_lock(path):
        data = _read(path)
        original_data = copy.deepcopy(data)
        matches = [item for item in data["keys"] if item["key_id"] == key_id]
        if not matches:
            raise KeyError("unknown API key ID")
        record = matches[0]
        old_role = record.get("role", "custom")
        record["role"] = role
        record["scopes"] = role_scopes(role)
        safe_record = {key: value for key, value in record.items() if key != "token_sha256"}
        if audit_path is None:
            _write(path, data)
        else:
            transaction_id = begin_store_transaction(path, "api-key", "api_key.role_changed")
            _write(path, data)
            try:
                append_audit_event(audit_path, "api_key.role_changed", actor="local_cli",
                                   details={"key_id": key_id, "old_role": old_role, "new_role": role, "transaction_id": transaction_id})
            except Exception:
                try:
                    _write(path, original_data)
                except Exception as rollback_error:
                    mark_recovery_required(path, "api-key")
                    raise RuntimeError("API key store rollback failed; store quarantined") from rollback_error
                raise
            finish_store_transaction(path)
        return safe_record


def authenticate_api_key(path: str | Path, supplied: str) -> list[str] | None:
    """Return the active key's scopes, or None; revoked keys never authenticate."""
    if not isinstance(supplied, str) or not supplied:
        return None
    candidate = _digest(supplied)
    with _LOCK, file_lock(path):
        data = _read(path)
    matched = None
    for item in data["keys"]:
        equal = hmac.compare_digest(candidate, item["token_sha256"])
        if equal and not item["revoked"]:
            matched = item["scopes"]
    return list(matched) if matched is not None else None


def _identify_api_key_locked(path: str | Path, supplied: str) -> dict | None:
    """Identify an active key while the caller holds the API-key store lock."""
    if not isinstance(supplied, str) or not supplied:
        return None
    candidate = _digest(supplied)
    data = _read(path)
    match = None
    for item in data["keys"]:
        equal = hmac.compare_digest(candidate, item["token_sha256"])
        if equal and not item["revoked"]:
            match = {"key_id": item["key_id"], "role": item.get("role", "custom"), "scopes": list(item["scopes"])}
    return match


def identify_api_key(path: str | Path, supplied: str) -> dict | None:
    """Return safe identity metadata for an active key, never its digest."""
    with _LOCK, file_lock(path):
        return _identify_api_key_locked(path, supplied)
