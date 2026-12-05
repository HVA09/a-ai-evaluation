import json

import pytest

from a_ai_evaluation import api_keys, sessions
from a_ai_evaluation.api_keys import create_api_key
from a_ai_evaluation.sessions import create_session


def test_api_key_store_rejects_symlink_reads_and_writes(tmp_path):
    real = tmp_path / "real-keys.json"
    create_api_key(real, "real-key")
    link = tmp_path / "keys-link.json"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(RuntimeError, match="symbolic link"):
        api_keys.list_api_keys(link)
    with pytest.raises(RuntimeError, match="symbolic link"):
        api_keys._write(link, {"schema_version": "1.0", "keys": []})
    assert len(api_keys.list_api_keys(real)) == 1


def test_session_store_rejects_symlink_reads_and_writes(tmp_path):
    keys = tmp_path / "keys.json"
    key = create_api_key(keys, "session-parent")
    real = tmp_path / "real-sessions.json"
    create_session(real, keys, key["secret"])
    link = tmp_path / "sessions-link.json"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(RuntimeError, match="symbolic link"):
        sessions.list_sessions(link)
    with pytest.raises(RuntimeError, match="symbolic link"):
        sessions._write(link, {"schema_version": "1.0", "sessions": []})
    assert len(sessions.list_sessions(real)) == 1


@pytest.mark.parametrize("module", [api_keys, sessions])
def test_atomic_store_write_failure_preserves_previous_file(tmp_path, monkeypatch, module):
    target = tmp_path / "store.json"
    original = {"schema_version": "1.0", "keys": []}
    replacement = {"schema_version": "1.0", "keys": [{"key_id": "new"}]}
    if module is sessions:
        original = {"schema_version": "1.0", "sessions": []}
        replacement = {"schema_version": "1.0", "sessions": [{"session_id": "new"}]}
    module._write(target, original)
    before = target.read_bytes()

    def fail_replace(*_args, **_kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr(module.os, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        module._write(target, replacement)
    assert target.read_bytes() == before
    assert json.loads(target.read_text()) == original
    assert list(tmp_path.glob(".store.json.*")) == []


def test_api_key_store_create_is_exclusive_and_does_not_overwrite(tmp_path):
    target = tmp_path / "keys.json"
    first = create_api_key(target, "first")
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        api_keys._write(
            target, {"schema_version": "1.0", "keys": []}, create=True
        )
    assert target.read_bytes() == before
    assert api_keys.authenticate_api_key(target, first["secret"]) is not None
