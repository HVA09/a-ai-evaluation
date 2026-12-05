"""Cross-process advisory locks for local state files."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def file_lock(target: str | Path):
    """Lock a sibling lock file for a local state transaction."""
    path = Path(target).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(f".{path.name}.lock")
    if lock_path.is_symlink():
        raise RuntimeError("state lock file must not be a symbolic link")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        if hasattr(os, "fchmod"): os.fchmod(fd, 0o600)
        if os.name == "nt":
            import msvcrt
            if os.fstat(fd).st_size == 0: os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            try: yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            try: yield
            finally: fcntl.flock(fd, fcntl.LOCK_UN)
    finally: os.close(fd)
