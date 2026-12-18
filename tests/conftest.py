"""Keep tests isolated from any real login and channel history."""

import pytest

from castlestudio import auth


@pytest.fixture(autouse=True)
def isolated_history(monkeypatch, tmp_path):
    monkeypatch.delenv("CASTLESTUDIO_HISTORY_DIR", raising=False)
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "private" / "token.json")
