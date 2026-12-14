"""Exercise the CLI with temporary credentials and no Google account."""

import json
import os
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from oauthlib.oauth2 import AccessDeniedError

from castlestudio import auth, cli


@pytest.fixture
def token_file(tmp_path, monkeypatch):
    path = tmp_path / "castlestudio" / "token.json"
    monkeypatch.setattr(auth, "TOKEN_FILE", path)
    return path


@pytest.fixture
def client_file(tmp_path):
    path = tmp_path / "client_secret.json"
    client = {
        "client_id": "test-client",
        "client_secret": "test-secret",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
    path.write_text(json.dumps({"installed": client}))
    return path


def credentials(*, expired=False, granted_scopes=None, refresh_token="test-refresh"):
    now = datetime.now(UTC).replace(tzinfo=None)
    return Credentials(
        token="test-access",
        refresh_token=refresh_token,
        client_id="test-client",
        client_secret="test-secret",
        expiry=now + timedelta(hours=-1 if expired else 1),
        scopes=auth.SCOPES,
        granted_scopes=granted_scopes,
    )


def test_login_then_status_reuses_token(client_file, token_file, monkeypatch, capsys):
    server = Mock(return_value=credentials())
    monkeypatch.setattr(auth.InstalledAppFlow, "run_local_server", server)
    cli.main(["auth", "login", "--client-secrets", str(client_file), "--no-browser"])
    assert server.call_args.kwargs["host"] == "127.0.0.1"
    assert server.call_args.kwargs["port"] == 0
    assert server.call_args.kwargs["open_browser"] is False
    assert server.call_args.kwargs["access_type"] == "offline"
    assert json.loads(token_file.read_text())["refresh_token"] == "test-refresh"
    if os.name == "posix":
        assert token_file.stat().st_mode & 0o077 == 0

    monkeypatch.setattr(Credentials, "refresh", Mock(side_effect=AssertionError))
    cli.main(["auth", "status"])
    server.assert_called_once()
    out, err = capsys.readouterr()
    assert "credentials available" in out
    assert not err
    assert all(
        value not in out for value in ("test-access", "test-refresh", "test-secret")
    )


def test_status_refreshes_and_persists_expired_token(token_file, monkeypatch):
    token_file.parent.mkdir()
    token_file.write_text(credentials(expired=True).to_json())

    def refresh(self, request):
        self.token = "new-access"
        self.expiry = credentials().expiry

    monkeypatch.setattr(Credentials, "refresh", refresh)
    assert auth.get_credentials().token == "new-access"
    assert json.loads(token_file.read_text())["token"] == "new-access"


def test_failed_refresh_keeps_file_and_redacts_error(token_file, monkeypatch, capsys):
    saved = credentials(expired=True).to_json()
    token_file.parent.mkdir()
    token_file.write_text(saved)
    monkeypatch.setattr(
        Credentials, "refresh", Mock(side_effect=RefreshError("test-refresh"))
    )
    with pytest.raises(SystemExit) as error:
        cli.main(["auth", "status"])
    assert error.value.code == 1
    out, err = capsys.readouterr()
    assert "auth login" in err
    assert "test-refresh" not in out + err
    assert token_file.read_text() == saved


@pytest.mark.parametrize("saved", [None, "invalid JSON", "{}", "[]"])
def test_missing_or_invalid_token_suggests_login(token_file, saved):
    if saved is not None:
        token_file.parent.mkdir()
        token_file.write_text(saved)
    with pytest.raises(auth.AuthError, match="auth login"):
        auth.get_credentials()


@pytest.mark.parametrize(
    "response",
    [
        credentials(refresh_token=None),
        credentials(granted_scopes=auth.SCOPES[:1]),
        AccessDeniedError(),
    ],
)
def test_unsuccessful_login_preserves_previous_token(
    client_file, token_file, monkeypatch, response
):
    token_file.parent.mkdir()
    saved = credentials().to_json()
    token_file.write_text(saved)
    monkeypatch.setattr(
        auth.InstalledAppFlow, "run_local_server", Mock(side_effect=[response])
    )
    with pytest.raises(auth.AuthError):
        auth.login(client_file)
    assert token_file.read_text() == saved


def test_web_client_rejected_before_opening_browser(client_file, monkeypatch):
    client_file.write_text(client_file.read_text().replace('"installed"', '"web"'))
    monkeypatch.setattr(
        auth.InstalledAppFlow, "run_local_server", Mock(side_effect=AssertionError)
    )
    with pytest.raises(auth.AuthError, match="Desktop app"):
        auth.login(client_file)


def test_missing_client_file_explains_setup(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        cli.main(["auth", "login", "--client-secrets", str(tmp_path / "missing.json")])
    assert error.value.code == 1
    assert "--client-secrets" in capsys.readouterr().err
