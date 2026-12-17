"""YouTube Analytics queries for a channel and its content types."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
VIDEOS = "https://youtube.googleapis.com/youtube/v3/videos"
METRICS = "views,engagedViews,estimatedMinutesWatched,subscribersGained"
PACIFIC = ZoneInfo("America/Los_Angeles")
RANKING_SIZE = 200  # YouTube's top videos report covers all formats together.


class ReportError(Exception):
    """Report failure safe to display without exposing the API response."""


class QueryRejected(ReportError):
    """YouTube Analytics rejected a query with HTTP 400."""


def access_error(response, api: str) -> ReportError:
    """Translate known Google errors without printing raw messages or metadata."""
    try:
        error = response.json()["error"]
        reasons = {
            entry["reason"]
            for field in ("details", "errors")
            for entry in error.get(field, [])
            if isinstance(entry, dict) and isinstance(entry.get("reason"), str)
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        reasons = set()

    prefix = f"HTTP {response.status_code}. YouTube {api} API."
    if "SERVICE_DISABLED" in reasons:
        service = {
            "Reporting": "youtubereporting",
            "Analytics": "youtubeanalytics",
            "Data": "youtube",
        }[api]
        return ReportError(
            f"{prefix} Enable this API in the Google Cloud project of your OAuth client "
            f"at https://console.cloud.google.com/apis/library/{service}.googleapis.com "
            "and retry in a few minutes."
        )
    if reasons & {"ACCESS_TOKEN_SCOPE_INSUFFICIENT", "insufficientPermissions"}:
        return ReportError(
            f"{prefix} Missing OAuth permission. Run 'uv run castlestudio auth login' "
            "and grant both read permissions."
        )
    if response.status_code == 429 or reasons & {
        "QUOTA_EXCEEDED",
        "RATE_LIMIT_EXCEEDED",
        "quotaExceeded",
        "dailyLimitExceeded",
        "rateLimitExceeded",
        "userRateLimitExceeded",
    }:
        return ReportError(
            f"{prefix} Quota or rate limit reached. Check the project quota and retry later."
        )
    if "accessNotConfigured" in reasons:
        return ReportError(
            f"{prefix} Check that the API is enabled in the Google Cloud project of your OAuth client."
        )
    return ReportError(
        f"{prefix} Access denied. Check the OAuth project, permissions and quota."
    )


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
    if response.status_code == 400 and url == ANALYTICS:
        # Only include query fields built by CastleStudio. Raw Google errors
        # may contain account details, URLs and filter values.
        fields = " ".join(
            f"{key}={params[key]}"
            for key in (
                "dimensions",
                "metrics",
                "sort",
                "maxResults",
                "startDate",
                "endDate",
            )
            if key in params
        )
        if "filters" in params:
            fields += " (filtered by video ID)"
        try:
            message = response.json()["error"]["message"]
        except (TypeError, KeyError, ValueError):
            message = ""
        hint = ""
        if isinstance(message, str) and message.startswith(
            "The query is not supported"
        ):
            hint = " Unsupported query combination."
        raise QueryRejected(
            f"YouTube Analytics API rejected {fields} (HTTP 400).{hint}"
        )
    if response.status_code in (403, 429):
        api = {ANALYTICS: "Analytics", VIDEOS: "Data"}.get(url, "Reporting")
        raise access_error(response, api)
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
    gained: int | None = None

    @property
    def subs_per_thousand(self) -> float | None:
        if self.gained is None or not self.views:
            return None
        return 1000 * self.gained / self.views


@dataclass(frozen=True)
class Report:
    channel: Stats
    totals: dict[str, Stats]
    videos: dict[str, list[Stats]]
    video_types: dict[str, str]
    ranking_full: bool
    warnings: list[str]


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


def channel_lifetime(published_at: str | None, end: date) -> Period:
    """Match the channel creation instant to YouTube's reporting day."""
    try:
        created = datetime.fromisoformat(published_at or "")
        if created.tzinfo is None:
            raise ValueError
        start = created.astimezone(PACIFIC).date()
    except (TypeError, ValueError, OverflowError) as exc:
        raise ReportError(
            "Channel creation date unavailable. Choose a shorter period."
        ) from exc
    if start > end:
        raise ReportError("The report ends before the channel was created.")
    return Period(start, end)


def custom_period(start: date, end: date | None) -> Period:
    """Validate inclusive dates before opening a Google session."""
    if end is None:
        raise ValueError("--start requires --end.")
    if start > end:
        raise ValueError("The start date must be on or before the end date.")
    if end >= datetime.now(PACIFIC).date():
        raise ValueError("The end date must be a completed Pacific day.")
    return Period(start, end)


def report_period(session, days: int, end: date | None) -> Period:
    """Keep the requested number of days even when YouTube is still processing."""
    yesterday = datetime.now(PACIFIC).date() - timedelta(days=1)
    if end is not None and end > yesterday:
        raise ReportError("The end date must be a completed Pacific day.")
    # YouTube truncates results at the last day available for all requested metrics.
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
        values = [row["views"], row["engagedViews"], row["estimatedMinutesWatched"]]
        gained = row.get("subscribersGained")
        if gained is not None and (type(gained) is not int or gained < 0):
            raise ValueError
        if not all(type(value) is int and value >= 0 for value in values):
            raise ValueError
        video = row["video"] if by_video else None
        if by_video and (not isinstance(video, str) or not video):
            raise ValueError
        return Stats(*values, video=video, gained=gained)
    except (KeyError, TypeError, ValueError) as exc:
        raise ReportError("Missing or invalid Analytics metrics.") from exc


def _content_type(row: dict) -> str:
    kind = row.get("creatorContentType")
    if not isinstance(kind, str) or not kind.strip():
        raise ReportError("Missing or invalid Analytics content type.")
    # Analytics can return camelCase labels as well as the documented enums.
    kind = kind.strip().upper()
    return {"VIDEOONDEMAND": "VIDEO_ON_DEMAND", "LIVESTREAM": "LIVE_STREAM"}.get(
        kind, kind
    )


def daily_statistics(
    session, period: Period, *, video: str | None = None
) -> dict[date, Stats]:
    """Keep gaps in the series distinct from days with measured zero views."""
    days = {}
    filters = {"filters": "video==" + video} if video else {}
    for row in _query(session, period, dimensions="day", **filters):
        try:
            day = date.fromisoformat(row["day"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ReportError("Invalid daily Analytics report.") from exc
        if not period.start <= day <= period.end or day in days:
            raise ReportError("Unexpected day in Analytics report.")
        days[day] = _stats(row)
    return days


def channel_total(session, period: Period) -> Stats:
    rows = _query(session, period)
    if not rows:
        raise ReportError("No channel analytics for this period.")
    if len(rows) != 1:
        raise ReportError("Expected a single channel total.")
    return _stats(rows[0])


def _format_totals(session, period: Period, warnings: list[str]) -> dict[str, Stats]:
    try:
        rows = _query(session, period, dimensions="creatorContentType")
        return {_content_type(row): _stats(row) for row in rows}
    except QueryRejected as exc:
        warnings.append(f"{exc} Retrying by day.")

    try:
        daily = _query(session, period, dimensions="day,creatorContentType")
    except QueryRejected as exc:
        warnings.append(f"{exc} Format totals unavailable.")
        return {}
    totals = {}
    for row in daily:
        kind = _content_type(row)
        current = totals.get(kind, Stats(0, 0, 0, gained=0))
        value = _stats(row)
        totals[kind] = Stats(
            current.views + value.views,
            current.engaged + value.engaged,
            current.minutes + value.minutes,
            gained=current.gained + value.gained
            if current.gained is not None and value.gained is not None
            else None,
        )
    return totals


def _ranking(session, period: Period, warnings: list[str]) -> list[dict]:
    # YouTube rejects creatorContentType on the sorted multi-metric report.
    rows = _query(
        session, period, dimensions="video", sort="-views", maxResults=RANKING_SIZE
    )
    if not rows:
        return []
    # A multi-ID video filter allows grouping by video in a playback report.
    # Request only views to avoid coupling the format lookup to other metrics.
    ids = [_stats(row, by_video=True).video for row in rows]
    try:
        labels = _query(
            session,
            period,
            metrics="views",
            dimensions="video,creatorContentType"
            if len(ids) > 1
            else "creatorContentType",
            filters="video==" + ",".join(ids),
        )
    except QueryRejected as exc:
        warnings.append(f"{exc} Showing the combined ranking as unclassified.")
        labels = []
    types = {}
    for label in labels:
        key = label.get("video") if len(ids) > 1 else ids[0]
        kind = _content_type(label)
        if types.setdefault(key, kind) != kind:
            types[key] = "UNSPECIFIED"
    return [
        {**row, "creatorContentType": types.get(row["video"], "UNSPECIFIED")}
        for row in rows
    ]


def statistics(session, period: Period, limit: int) -> Report:
    # Both levels of totals include videos outside the ranking.
    total = channel_total(session, period)
    warnings = []
    totals = _format_totals(session, period, warnings)

    # creatorContentType is a dimension, not a filter. Apply the display
    # limit within each group and keep all IDs for impression weighting.
    ranked = _ranking(session, period, warnings)
    videos = {}
    video_types = {}
    for row in ranked:
        kind = _content_type(row)
        video = _stats(row, by_video=True)
        if video_types.setdefault(video.video, kind) != kind:
            video_types[video.video] = "UNSPECIFIED"
        group = videos.setdefault(kind, [])
        if len(group) < limit:
            group.append(video)
    return Report(
        total, totals, videos, video_types, len(ranked) == RANKING_SIZE, warnings
    )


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


def retention(session, period: Period, video: str) -> list[tuple[float, float]]:
    """One video, ordered by playback position. Both axes are ratios."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", video):
        raise ReportError("Invalid video ID.")
    rows = _query(
        session,
        period,
        metrics="relativeRetentionPerformance",
        dimensions="elapsedVideoTimeRatio",
        filters=f"video=={video}",
    )
    points = {}
    for row in rows:
        try:
            at = row["elapsedVideoTimeRatio"]
            value = row["relativeRetentionPerformance"]
            if isinstance(at, bool) or isinstance(value, bool):
                raise TypeError
            at, value = float(at), float(value)
            if not (0 <= at <= 1 and 0 <= value <= 1) or at in points:
                raise ValueError
        except (TypeError, KeyError, ValueError, OverflowError) as exc:
            raise ReportError("Invalid audience retention data.") from exc
        points[at] = value
    return sorted(points.items())
