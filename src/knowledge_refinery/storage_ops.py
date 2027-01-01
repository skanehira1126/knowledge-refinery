"""Provide atomic file replacement and cooperative interprocess locking."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import tempfile

from filelock import SoftFileLock


def atomic_write_text(path: Path, content: str, *, encoding: str = "utf-8") -> None:
    """Durably replace a text file without exposing a partially written result."""
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    temporary = Path(temporary_name)
    try:
        if path.exists():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        with os.fdopen(descriptor, "w", encoding=encoding, newline="") as stream:
            descriptor = -1
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        commit_replacement(temporary, path)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def commit_replacement(temporary: Path, path: Path) -> None:
    """Replace a file and sync its directory, returning None.

    Args:
        temporary: Fully written and synced file next to the destination.
        path: Destination made visible in one rename.
    """
    os.replace(temporary, path)
    _fsync_directory(path.parent)


def _fsync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:  # pragma: no cover - platform and filesystem dependent
        return
    try:
        os.fsync(descriptor)
    except OSError:  # pragma: no cover - platform and filesystem dependent
        pass
    finally:
        os.close(descriptor)


def interprocess_lock(target: Path, *, timeout: float = 10.0) -> SoftFileLock:
    """Keep a temporary lock until its owner releases it or exits."""
    return SoftFileLock(target.with_name(f".{target.name}.lock"), timeout=timeout, mode=0o600)
