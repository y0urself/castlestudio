"""Exercise the channel command without sending any requests to Google."""

from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

from castlestudio import auth, cli


@pytest.fixture
def send(monkeypatch):
    credentials = Credentials(token="test-access")
    monkeypatch.setattr(auth, "get_credentials", lambda: credentials)
    # Intercept the request after Google Auth has applied the bearer token.
    send = Mock()
    send.return_value.status_code = 200
    monkeypatch.setattr(AuthorizedSession, "send", send)
    return send


@pytest.fixture
def item():
    return {
        "id": "UCexample",
        "snippet": {"title": "Castle Stube"},
        "statistics": {
            "viewCount": "1234567",
            "subscriberCount": "12300",
            "videoCount": "42",
        },
    }


def test_channel_uses_signed_in_account(send, item, capsys):
    send.return_value.json.return_value = {"items": [item]}
    cli.main(["channel"])
    send.assert_called_once()
    request = send.call_args.args[0]
    url = urlsplit(request.url)
    assert request.method == "GET"
    assert url.scheme == "https"
    assert url.netloc == "youtube.googleapis.com"
    assert url.path == "/youtube/v3/channels"
    params = parse_qs(url.query)
    assert params["mine"] == ["true"]
    assert params["part"] == ["id,snippet,statistics"]
    assert params["fields"] == ["items(id,snippet(title,publishedAt),statistics)"]
    assert "test-access" not in request.url
    assert request.headers["Authorization"] == "Bearer test-access"
    assert send.call_args.kwargs["timeout"] > 0
    out, err = capsys.readouterr()
    assert not err
    assert out.splitlines() == [
        "Channel: Castle Stube",
        "Channel ID: UCexample",
        "Views: 1,234,567",
        "Subscribers: 12,300 (rounded down by YouTube)",
        "Public videos: 42",
    ]


@pytest.mark.parametrize("value, expected", [(None, "unavailable"), ("0", "0")])
def test_missing_subscribers_are_distinct_from_zero(
    send, item, capsys, value, expected
):
    stats = item["statistics"]
    if value is None:
        del stats["subscriberCount"]
        stats["hiddenSubscriberCount"] = True
    else:
        stats["subscriberCount"] = value
    send.return_value.json.return_value = {"items": [item]}
    cli.main(["channel"])
    assert f"Subscribers: {expected}" in capsys.readouterr().out.splitlines()


def check_failure(capsys, message):
    with pytest.raises(SystemExit) as exc:
        cli.main(["channel"])
    assert exc.value.code == 1
    out, err = capsys.readouterr()
    assert not out
    assert message in err
    assert "test-access" not in err


def test_missing_login_stops_before_request(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "missing.json")
    request = Mock(side_effect=AssertionError)
    monkeypatch.setattr(AuthorizedSession, "send", request)
    check_failure(capsys, "auth login")
    request.assert_not_called()


@pytest.mark.parametrize(
    "status, reason, message",
    [
        (401, "authError", "auth login"),
        (401, "youtubeSignupRequired", "No channel found"),
        (403, "insufficientPermissions", "auth login"),
        (403, "accessNotConfigured", "YouTube Data API v3"),
        (403, "quotaExceeded", "limit reached"),
        (429, "rateLimitExceeded", "limit reached"),
        (503, "backendError", "HTTP 503"),
    ],
)
def test_api_errors(send, capsys, status, reason, message):
    send.return_value.status_code = status
    send.return_value.json.return_value = {
        "error": {"message": "test-access", "errors": [{"reason": reason}]}
    }
    check_failure(capsys, message)
    send.assert_called_once()


def test_network_failure(send, capsys):
    send.side_effect = TimeoutError("test-access")
    check_failure(capsys, "Cannot reach YouTube")


def test_invalid_json(send, capsys):
    send.return_value.json.side_effect = ValueError("test-access")
    check_failure(capsys, "Unexpected response")


def test_invalid_counts(send, item, capsys):
    item["statistics"]["viewCount"] = "test-access"
    send.return_value.json.return_value = {"items": [item]}
    check_failure(capsys, "Unexpected response")


def test_control_characters_in_title(send, item, capsys):
    item["snippet"]["title"] = "Example\x1b[2J"
    send.return_value.json.return_value = {"items": [item]}
    check_failure(capsys, "Unexpected response")


def test_no_channel(send, capsys):
    send.return_value.json.return_value = {"items": []}
    check_failure(capsys, "No channel found")


def test_does_not_pick_an_arbitrary_channel(send, item, capsys):
    send.return_value.json.return_value = {"items": [item, item]}
    check_failure(capsys, "Multiple channels")
