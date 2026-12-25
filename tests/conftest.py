import pytest

from image_orchestrator import run


@pytest.fixture(autouse=True)
def state_dir(tmp_path, monkeypatch):
    """Keep test records out of the real temp directory."""
    monkeypatch.setattr(run, "STATE_DIR", tmp_path / "state")
    return tmp_path / "state"
