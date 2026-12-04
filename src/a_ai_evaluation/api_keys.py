"""Local multi-key authentication store for the dashboard API.

Only SHA-256 digests of high-entropy random bearer secrets are persisted.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

SCOPES = frozenset({
    "overview:read", "datasets:read", "experiments:read",
    "compare:read", "rank:read", "regression:read",
})
SCHEMA_VERSION = "1.0"
_LOCK = threading.RLock()


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _read(path: str | Path) -> dict:
    target = Path(path).expanduser()
    try:
        raw = target.read_text(encoding="utf-8")
        data = json.loads(raw, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("invalid JSON constant")))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError("cannot read API key store or store is malformed") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "keys"}:
        raise RuntimeError("invalid API key store structure")
    if data["schema_version"] != SCHEMA_VERSION or not isinstance(data["keys"], list):
        raise RuntimeError("unsupported API key store schema")
    seen = set()
    for item in data["keys"]:
        if not isinstance(item, dict) or set(item) != {"key_id", "name", "token_sha256", "scopes", "revoked", "created_at"}:
            raise RuntimeError("invalid API key record")
        key_id, name, digest, scopes, revoked = (item["key_id"], item["name"], item["token_sha256"], item["scopes"], item["revoked"])
        if (not isinstance(key_id, str) or not key_id or key_id in seen or
            not isinstance(name, str) or not name.strip() or
            not isinstance(digest, str) or len(digest) != 64 or
            any(ch not in "0123456789abcdef" for ch in digest) or
            not isinstance(scopes, list) or not scopes or
            any(scope not in SCOPES for scope in scopes) or len(scopes) != len(set(scopes)) or
            not isinstance(revoked, bool) or not isinstance(item["created_at"], str)):
            raise RuntimeError("invalid API key record")
        seen.add(key_id)
    return data


def _write(path: str | Path, data: dict, *, create: bool = False) -> None:
    target = Path(path).expanduser()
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
            # Hard-link publication prevents two creators from replacing each other.
            os.link(temp_name, target)
            os.unlink(temp_name)
        else:
            os.replace(temp_name, target)
        if hasattr(os, "chmod"):
            os.chmod(target, 0o600)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def create_api_key(path: str | Path, name: str, scopes=None) -> dict:
    """Create a key; the returned secret is shown once and is never persisted."""
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("key name must contain 1 to 100 characters")
    selected = list(SCOPES if scopes is None else scopes)
    if not selected or any(scope not in SCOPES for scope in selected) or len(selected) != len(set(selected)):
        raise ValueError("scopes must be a non-empty unique list of supported scopes")
    secret = "aeval_" + secrets.token_urlsafe(36)
    target = Path(path).expanduser()
    with _LOCK:
        if target.exists():
            data = _read(target)
        else:
            data = {"schema_version": SCHEMA_VERSION, "keys": []}
        key_id = uuid.uuid4().hex[:16]
        record = {
            "key_id": key_id, "name": name.strip(), "token_sha256": _digest(secret),
            "scopes": sorted(selected), "revoked": False,
            "created_at": datetime.now(UTC).isoformat(),
        }
        data["keys"].append(record)
        _write(target, data, create=not target.exists())
    return {"key_id": key_id, "name": name.strip(), "secret": secret, "scopes": sorted(selected)}


def list_api_keys(path: str | Path) -> list[dict]:
    with _LOCK:
        data = _read(path)
    return [{key: value for key, value in item.items() if key != "token_sha256"} for item in data["keys"]]


def revoke_api_key(path: str | Path, key_id: str) -> dict:
    if not isinstance(key_id, str) or not key_id:
        raise ValueError("key_id is required")
    with _LOCK:
        data = _read(path)
        matches = [item for item in data["keys"] if item["key_id"] == key_id]
        if not matches:
            raise KeyError("unknown API key ID")
        matches[0]["revoked"] = True
        _write(path, data)
        return {key: value for key, value in matches[0].items() if key != "token_sha256"}


def authenticate_api_key(path: str | Path, supplied: str) -> list[str] | None:
    """Return the active key's scopes, or None; revoked keys never authenticate."""
    if not isinstance(supplied, str) or not supplied:
        return None
    candidate = _digest(supplied)
    with _LOCK:
        data = _read(path)
    matched = None
    # Compare every digest to avoid leaking which key ID matched by early exit.
    for item in data["keys"]:
        equal = hmac.compare_digest(candidate, item["token_sha256"])
        if equal and not item["revoked"]:
            matched = item["scopes"]
    return list(matched) if matched is not None else None


def identify_api_key(path: str | Path, supplied: str) -> dict | None:
    """Return active key metadata for a valid secret, without returning its digest."""
    if not isinstance(supplied, str) or not supplied:
        return None
    candidate = _digest(supplied)
    with _LOCK:
        data = _read(path)
    match = None
    for item in data["keys"]:
        equal = hmac.compare_digest(candidate, item["token_sha256"])
        if equal and not item["revoked"]:
            match = {"key_id": item["key_id"], "scopes": list(item["scopes"])}
    return match
