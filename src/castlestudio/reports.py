"""YouTube Analytics queries for a channel and its top videos."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
VIDEOS = "https://youtube.googleapis.com/youtube/v3/videos"
METRICS = "views,engagedViews,estimatedMinutesWatched"
PACIFIC = ZoneInfo("America/Los_Angeles")


class ReportError(Exception):
    """Report failure safe to display without exposing the API response."""


def request(session: AuthorizedSession, url: str, *, params=None, body=None) -> dict:
    """Only explicit setup requests supply a POST body."""
    try:
        if body is None:
            response = session.get(url, params=params, timeout=20)
        else:
            response = session.post(url, json=body, timeout=20)
    except (OSError, GoogleAuthError) as exc:
        raise ReportError("Cannot reach YouTube. Check your connection.") from exc

    if response.status_code == 401:
        raise ReportError("Sign in again with 'castlestudio auth login'.")
    if response.status_code == 403:
        api = {ANALYTICS: "Analytics", VIDEOS: "Data"}.get(url, "Reporting")
        raise ReportError(
            f"HTTP 403. Check the YouTube {api} API in your OAuth project, "
            "permissions and quota."
        )
    if response.status_code not in (200, 201):
        raise ReportError(f"YouTube request failed (HTTP {response.status_code}).")
    try:
        data = response.json()
    except ValueError as exc:
        raise ReportError("Invalid response from YouTube.") from exc
    if not isinstance(data, dict):
        raise ReportError("Invalid response from YouTube.")
    return data


@dataclass(frozen=True)
class Period:
    start: date
    end: date

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass(frozen=True)
class Stats:
    views: int
    engaged: int
    minutes: int
    video: str | None = None


def _query(session, period: Period, **options) -> list[dict]:
    params = {
        "ids": "channel==MINE",
        "startDate": period.start.isoformat(),
        "endDate": period.end.isoformat(),
        "metrics": METRICS,
        **options,
    }
    data = request(session, ANALYTICS, params=params)
    try:
        names = [col["name"] for col in data["columnHeaders"]]
        return [dict(zip(names, row, strict=True)) for row in data.get("rows", [])]
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError("Invalid Analytics report columns.") from exc


def report_period(session, days: int, end: date | None) -> Period:
    """Keep the requested number of days even when YouTube is still processing."""
    yesterday = datetime.now(PACIFIC).date() - timedelta(days=1)
    if end is not None and end > yesterday:
        raise ReportError("The end date must be a completed Pacific day.")
    # YouTube truncates results at the last day available for all three metrics.
    probe = Period(yesterday - timedelta(days=27), yesterday)
    if end and end < probe.start:
        return _window(end, days)
    rows = _query(session, probe, dimensions="day")
    if not rows:
        raise ReportError(
            "YouTube returned no recent daily analytics. Try an older --end date."
        )
    try:
        latest = max(date.fromisoformat(row["day"]) for row in rows)
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError("Invalid daily Analytics report.") from exc
    if end and end > latest:
        raise ReportError(
            f"Analytics only available through {latest}. Choose an earlier end date."
        )
    return _window(end or latest, days)


def _window(end: date, days: int) -> Period:
    try:
        return Period(end - timedelta(days=days - 1), end)
    except OverflowError as exc:
        raise ReportError("Invalid date range.") from exc


def _stats(row: dict, *, by_video: bool = False) -> Stats:
    try:
        values = [row[name] for name in METRICS.split(",")]
        if not all(type(value) is int and value >= 0 for value in values):
            raise ValueError
        video = row["video"] if by_video else None
        if by_video and (not isinstance(video, str) or not video):
            raise ValueError
        return Stats(*values, video=video)
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError("Missing or invalid Analytics metrics.") from exc


def statistics(session, period: Period, limit: int) -> list[Stats]:
    # The channel total includes videos outside the ranking.
    channel = _query(session, period)
    if not channel:
        raise ReportError("No channel analytics for this period.")
    if len(channel) != 1:
        raise ReportError("Expected a single channel total.")
    result = [_stats(channel[0])]
    if limit:
        videos = _query(
            session, period, dimensions="video", sort="-views", maxResults=limit
        )
        result.extend(_stats(row, by_video=True) for row in videos)
    return result


def video_titles(session, ids: list[str]) -> dict[str, str]:
    titles = {}
    for start in range(0, len(ids), 50):
        data = request(
            session,
            VIDEOS,
            params={
                "part": "snippet",
                "id": ",".join(ids[start : start + 50]),
                "fields": "items(id,snippet/title)",
            },
        )
        try:
            for item in data.get("items", []):
                title = item["snippet"]["title"]
                if isinstance(title, str) and title.strip():
                    titles[item["id"]] = title
        except (KeyError, TypeError) as exc:
            raise ReportError("Invalid video metadata.") from exc
    return titles
