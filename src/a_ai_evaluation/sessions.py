"""Local expiring dashboard sessions backed by hashed bearer secrets."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import math
import os
import secrets
import stat
import tempfile
import threading
import time
from pathlib import Path

from ._file_lock import file_lock
from ._recovery import (
    begin_store_transaction,
    ensure_recovery_clear,
    ensure_transaction_clear,
    finish_store_transaction,
    mark_recovery_required,
)
from .api_keys import _LOCK as _API_KEYS_LOCK
from .api_keys import _identify_api_key_locked
from .api_keys import _read as _read_api_keys_locked
from .audit import append_audit_event

_LOCK = threading.RLock()
SCHEMA_VERSION = "1.0"
DEFAULT_TTL_SECONDS = 8 * 60 * 60
MAX_TTL_SECONDS = 30 * 24 * 60 * 60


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
    ensure_recovery_clear(target, "session")
    ensure_transaction_clear(target, "session")
    if target.is_symlink():
        raise RuntimeError("session store must not be a symbolic link")
    try:
        fd = os.open(target, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "r", encoding="utf-8") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise RuntimeError("session store must be a single-link regular file")
            data = json.load(
                stream,
                parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant")),
                object_pairs_hook=_unique_json_object,
            )
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("cannot read session store or store is malformed") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "sessions"}:
        raise RuntimeError("invalid session store structure")
    if data["schema_version"] != SCHEMA_VERSION or not isinstance(data["sessions"], list):
        raise RuntimeError("unsupported session store schema")
    seen = set()
    for item in data["sessions"]:
        if not isinstance(item, dict) or set(item) != {
            "session_id", "key_id", "token_sha256", "scopes",
            "created_at", "expires_at", "revoked",
        }:
            raise RuntimeError("invalid session record")
        if (not isinstance(item["session_id"], str) or not item["session_id"]
            or item["session_id"] in seen
            or not isinstance(item["key_id"], str) or not item["key_id"]
            or not isinstance(item["token_sha256"], str)
            or len(item["token_sha256"]) != 64
            or any(c not in "0123456789abcdef" for c in item["token_sha256"])
            or not isinstance(item["scopes"], list) or not item["scopes"]
            or any(not isinstance(scope, str) for scope in item["scopes"])
            or len(item["scopes"]) != len(set(item["scopes"]))
            or not isinstance(item["created_at"], (int, float))
            or isinstance(item["created_at"], bool)
            or not math.isfinite(item["created_at"])
            or not isinstance(item["expires_at"], (int, float))
            or isinstance(item["expires_at"], bool)
            or not math.isfinite(item["expires_at"])
            or item["expires_at"] <= item["created_at"]
            or not isinstance(item["revoked"], bool)):
            raise RuntimeError("invalid session record")
        seen.add(item["session_id"])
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


def _write(path: str | Path, data: dict) -> None:
    target = Path(path).expanduser()
    ensure_recovery_clear(target, "session")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if target.is_symlink():
            raise RuntimeError("session store must not be a symbolic link")
        os.replace(temp, target)
        if hasattr(os, "chmod"):
            os.chmod(target, 0o600)
        _fsync_directory(target.parent)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def create_session(path: str | Path, api_keys_file: str | Path, api_key: str,
                   *, ttl_seconds: int = DEFAULT_TTL_SECONDS, now: float | None = None,
                   audit_path: str | Path | None = None) -> dict:
    if not isinstance(ttl_seconds, int) or isinstance(ttl_seconds, bool) or not 60 <= ttl_seconds <= MAX_TTL_SECONDS:
        raise ValueError("session TTL must be between 60 seconds and 30 days")
    timestamp = time.time() if now is None else now
    secret = "aesess_" + secrets.token_urlsafe(36)
    target = Path(path).expanduser()
    # Lock order is always API-key store, then session store. Holding the parent
    # lock through session publication prevents a revoke/role change from
    # slipping between identity validation and creation of a now-invalid session.
    with _API_KEYS_LOCK, file_lock(api_keys_file):
        identity = _identify_api_key_locked(api_keys_file, api_key)
        if identity is None:
            raise ValueError("invalid or revoked API key")
        with _LOCK, file_lock(path):
            ensure_transaction_clear(target, "session")
            existed = target.exists()
            if existed:
                data = _read(target)
            else:
                data = {"schema_version": SCHEMA_VERSION, "sessions": []}
            original_data = copy.deepcopy(data)
            session_id = secrets.token_hex(8)
            record = {
                "session_id": session_id, "key_id": identity["key_id"],
                "token_sha256": _digest(secret), "scopes": identity["scopes"],
                "created_at": timestamp, "expires_at": timestamp + ttl_seconds,
                "revoked": False,
            }
            data["sessions"].append(record)
            if audit_path is None:
                _write(target, data)
            else:
                transaction_id = begin_store_transaction(target, "session", "session.created")
                _write(target, data)
                try:
                    append_audit_event(audit_path, "session.created", actor="local_cli",
                                       details={"session_id": session_id, "key_id": identity["key_id"],
                                                "expires_at": timestamp + ttl_seconds, "transaction_id": transaction_id})
                except Exception:
                    try:
                        if existed:
                            _write(target, original_data)
                        else:
                            target.unlink(missing_ok=True)
                    except Exception as rollback_error:
                        mark_recovery_required(target, "session")
                        raise RuntimeError("session store rollback failed; store quarantined") from rollback_error
                    # Keep pending: append may have reached disk before fsync failed.
                    raise
                finish_store_transaction(target)
    return {
        "session_id": session_id, "secret": secret, "key_id": identity["key_id"],
        "scopes": identity["scopes"], "created_at": timestamp,
        "expires_at": timestamp + ttl_seconds,
    }

def authenticate_session(path: str | Path, api_keys_file: str | Path, supplied: str,
                         *, now: float | None = None) -> list[str] | None:
    if not isinstance(supplied, str) or not supplied:
        return None
    candidate = _digest(supplied)
    timestamp = time.time() if now is None else now
    # Use one consistent cross-store snapshot. Lock order matches session
    # creation: parent API-key store first, then session store.
    with _API_KEYS_LOCK, file_lock(api_keys_file):
        parent_data = _read_api_keys_locked(api_keys_file)
        with _LOCK, file_lock(path):
            data = _read(path)
        parent_keys = {item["key_id"]: item for item in parent_data["keys"]}
    matched = None
    for item in data["sessions"]:
        equal = hmac.compare_digest(candidate, item["token_sha256"])
        parent = parent_keys.get(item["key_id"])
        if (equal and not item["revoked"] and item["expires_at"] > timestamp
            and parent is not None and not parent["revoked"]
            and set(item["scopes"]) == set(parent["scopes"])):
            matched = item["scopes"]
    return list(matched) if matched is not None else None


def list_sessions(path: str | Path) -> list[dict]:
    with _LOCK, file_lock(path):
        data = _read(path)
    return [{key: value for key, value in item.items() if key != "token_sha256"}
            for item in data["sessions"]]


def revoke_session(path: str | Path, session_id: str, *,
                   audit_path: str | Path | None = None) -> dict:
    with _LOCK, file_lock(path):
        data = _read(path)
        original_data = copy.deepcopy(data)
        matches = [item for item in data["sessions"] if item["session_id"] == session_id]
        if not matches:
            raise KeyError("unknown session ID")
        matches[0]["revoked"] = True
        safe_record = {key: value for key, value in matches[0].items() if key != "token_sha256"}
        if audit_path is None:
            _write(path, data)
        else:
            transaction_id = begin_store_transaction(path, "session", "session.revoked")
            _write(path, data)
            try:
                append_audit_event(audit_path, "session.revoked", actor="local_cli",
                                   details={"session_id": session_id, "key_id": safe_record["key_id"], "transaction_id": transaction_id})
            except Exception:
                try:
                    _write(path, original_data)
                except Exception as rollback_error:
                    mark_recovery_required(path, "session")
                    raise RuntimeError("session store rollback failed; store quarantined") from rollback_error
                raise
            finish_store_transaction(path)
        return safe_record
