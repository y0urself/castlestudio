"""Read a channel snapshot from the YouTube Data API."""

from dataclasses import dataclass
from unicodedata import category

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

NO_CHANNEL = "No channel found. Run 'castlestudio auth login' and select a channel."


class ChannelError(Exception):
    """A channel lookup failure safe to display in the CLI."""


@dataclass(frozen=True)
class Channel:
    id: str
    title: str
    views: int
    subscribers: int | None
    public_videos: int
    published_at: str | None = None


def _api_error(status: int, data: dict) -> ChannelError:
    # Only use known reasons. Never echo Google's error body or request headers.
    try:
        reason = data["error"]["errors"][0]["reason"]
    except (KeyError, IndexError, TypeError):
        reason = None

    if reason in ("youtubeSignupRequired", "authenticatedUserNotChannel"):
        return ChannelError(NO_CHANNEL)
    if status == 401 or reason == "insufficientPermissions":
        return ChannelError("YouTube denied access. Run 'castlestudio auth login'.")
    if status == 429 or reason in ("quotaExceeded", "dailyLimitExceeded"):
        return ChannelError("YouTube API limit reached. Try again later.")
    if status == 403:
        return ChannelError(
            "Access denied. Check that YouTube Data API v3 is enabled in your "
            "Google Cloud project and that you granted read access."
        )
    return ChannelError(f"YouTube request failed (HTTP {status}). Try again later.")


def _count(value: object) -> int:
    if not isinstance(value, str) or not value.isdecimal():
        raise ValueError
    return int(value)


def _text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    # Keep terminal control characters out of the output.
    if any(category(char) in ("Cc", "Cs") for char in value):
        raise ValueError
    return value


def _parse_channel(data: dict) -> Channel:
    items = data["items"]
    if not isinstance(items, list):
        raise TypeError
    if not items:
        raise ChannelError(NO_CHANNEL)
    if len(items) > 1:
        raise ChannelError(
            "Multiple channels found. Run 'castlestudio auth login' and select one."
        )

    item = items[0]
    stats = item["statistics"]
    if not isinstance(stats, dict):
        raise TypeError
    subscribers = stats.get("subscriberCount")
    return Channel(
        id=_text(item["id"]),
        title=_text(item["snippet"]["title"]),
        published_at=item["snippet"].get("publishedAt"),
        views=_count(stats["viewCount"]),
        subscribers=_count(subscribers) if subscribers is not None else None,
        public_videos=_count(stats["videoCount"]),
    )


def get_channel(credentials: Credentials) -> Channel:
    """Look up the channel selected during sign-in without opening a browser."""
    try:
        # auth.get_credentials() already refreshes and saves expiring tokens.
        with AuthorizedSession(credentials, max_refresh_attempts=0) as session:
            response = session.get(
                "https://youtube.googleapis.com/youtube/v3/channels",
                params={
                    "mine": "true",
                    "part": "id,snippet,statistics",
                    "fields": "items(id,snippet(title,publishedAt),statistics)",
                },
                timeout=15,
            )
    except (OSError, GoogleAuthError) as exc:
        raise ChannelError("Cannot reach YouTube. Check your connection.") from exc

    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if response.status_code != 200:
        raise _api_error(response.status_code, data)
    try:
        return _parse_channel(data)
    except (KeyError, TypeError, ValueError) as exc:
        raise ChannelError("Unexpected response from YouTube.") from exc
