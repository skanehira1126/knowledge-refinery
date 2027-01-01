"""Compare the open worktree against the JSON result of refinery_list_instruction_targets."""

import hashlib
import json
import os
from pathlib import Path
import stat
import sys
from typing import Any


NAMES = {"AGENTS.md", "CLAUDE.md", "SKILL.md"}
SKIP = {".git", ".venv", "node_modules", ".refinery", "maintenance", "__pycache__"}


def discover(root: Path, errors: list[str]) -> set[str]:
    """Find conventional instruction paths without following links or entering nested projects."""
    paths = set[str]()

    def unreadable(error: OSError) -> None:
        """Report inaccessible directories relative to the selected root."""
        errors.append(str(Path(error.filename).relative_to(root)))

    for base, dirs, files in os.walk(root, onerror=unreadable):
        here = Path(base)
        if here != root and (".git" in files or ".git" in dirs or ".refinery-vault.yaml" in files):
            dirs.clear()
            continue
        dirs[:] = [name for name in dirs if name not in SKIP]
        paths.update(
            (here / name).relative_to(root).as_posix() for name in NAMES.intersection(files)
        )
    return paths


def observe(root: Path, relative: str, previous: str | None, registered: bool) -> dict[str, str]:
    """Return a hash and observation, refusing unsafe or non-regular file paths."""
    path = Path(relative)
    if not path.parts or path.is_absolute() or ".." in path.parts:
        raise ValueError("Invalid relative path")
    current = root
    try:
        for part in path.parts:
            current /= part
            if current.is_symlink():
                return {"status": "symlink"}
        if not stat.S_ISREG(current.stat().st_mode):
            return {"status": "unreadable"}
        with current.open("rb") as stream:
            content_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    except FileNotFoundError:
        return {"status": "missing"}
    except OSError:
        return {"status": "unreadable"}
    status = "initial" if registered else "new"
    if previous:
        status = "unchanged" if previous == content_hash else "changed"
    return {"status": status, "content_hash": content_hash}


def scan(root: Path, listing: dict[str, Any]) -> dict[str, Any]:
    """Compare active paths and suggest moves only when a new path has the same bytes."""
    if (
        not root.is_absolute()
        or not (root / ".refinery.yaml").is_file()
        or (root / ".refinery-vault.yaml").exists()
    ):
        raise ValueError("Expected the verified product repository root")
    errors: list[str] = []
    new = discover(root, errors)
    rows = []
    missing: dict[str, list[str]] = {}
    for target in listing["targets"]:
        if target["status"] != "active":
            continue
        for path in target["paths"]:
            new.discard(path)
            previous = target.get("hashes", {}).get(path)
            result = observe(root, path, previous, True)
            if previous and result["status"] == "missing":
                missing.setdefault(previous, []).append(path)
            rows.append({"path": path, "target_id": target["target_id"], **result})
    for path in sorted(new):
        result = observe(root, path, None, False)
        matches = missing.get(result.get("content_hash", ""))
        rows.append(
            {"path": path, **result, **({"possible_moves_from": matches} if matches else {})}
        )
    return {"files": rows, "unreadable_directories": errors}


if __name__ == "__main__":
    print(json.dumps(scan(Path(sys.argv[1]), json.load(sys.stdin)), ensure_ascii=False))
