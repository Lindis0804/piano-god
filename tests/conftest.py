import pytest

from piano_coach import result_log


@pytest.fixture(autouse=True)
def analysis_log_path(tmp_path, monkeypatch):
    path = tmp_path / "log.json"
    monkeypatch.setattr(result_log, "LOG_PATH", path)
    return path
