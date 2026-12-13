from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolate_refinery(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("REFINERY_VAULT", raising=False)
    monkeypatch.setenv("REFINERY_CONFIG", str(tmp_path / "config.yaml"))


@pytest.fixture
def refinery_root(tmp_path: Path) -> Path:
    root = tmp_path / ".refinery"
    root.mkdir(parents=True, exist_ok=True)
    return root
