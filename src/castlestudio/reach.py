"""Read impression-weighted thumbnail CTR from daily YouTube Reach reports."""

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from urllib.parse import quote

from google.auth.exceptions import GoogleAuthError

from castlestudio.reports import Period, ReportError, access_error, request

JOBS = "https://youtubereporting.googleapis.com/v1/jobs"
REACH = "channel_reach_basic_a1"
IMPRESSIONS = "video_thumbnail_impressions"
CTR = "video_thumbnail_impressions_ctr"


def _pages(session, url, key):
    params = {}
    seen = set()
    while True:
        data = request(session, url, params=params)
        items = data.get(key, [])
        if not isinstance(items, list) or not all(
            isinstance(item, dict) for item in items
        ):
            raise ReportError("Invalid Reporting API response.")
        yield from items
        token = data.get("nextPageToken")
        if not token:
            return
        if not isinstance(token, str) or token in seen:
            raise ReportError("Invalid Reporting API page token.")
        seen.add(token)
        params = {"pageToken": token}


def _job_id(session) -> str | None:
    for job in _pages(session, JOBS, "jobs"):
        if job.get("reportTypeId") != REACH:
            continue
        try:
            if job.get("expireTime") and datetime.fromisoformat(
                job["expireTime"]
            ) <= datetime.now(UTC):
                continue
        except (ValueError, TypeError) as exc:
            raise ReportError("Invalid reporting job expiration.") from exc
        if not isinstance(job.get("id"), str) or not job["id"]:
            raise ReportError("Missing reporting job ID.")
        return job["id"]
    return None


def setup_ctr(session) -> str:
    """Only this explicit action may schedule a new job on YouTube."""
    if _job_id(session):
        return "A daily Reach report is already scheduled."
    job = request(
        session, JOBS, body={"reportTypeId": REACH, "name": "CastleStudio Reach"}
    )
    if not job.get("id"):
        raise ReportError("YouTube did not confirm the reporting job.")
    return "Daily Reach report scheduled. The first files can take up to 48 hours."


def _downloads(session, job_id: str, period: Period) -> dict[date, str]:
    # The latest backfill supersedes earlier files for the same reporting day.
    newest = {}
    url = f"{JOBS}/{quote(job_id, safe='')}/reports"
    for report in _pages(session, url, "reports"):
        try:
            day = datetime.fromisoformat(report["startTime"]).date()
            if day > period.end:
                continue
            created = datetime.fromisoformat(report["createTime"])
            if day not in newest or created > newest[day][0]:
                newest[day] = (created, report["downloadUrl"])
        except (KeyError, ValueError, TypeError) as exc:
            raise ReportError("Invalid daily report metadata.") from exc
    files = {day: entry[1] for day, entry in newest.items() if day >= period.start}
    if len(files) != period.days:
        hint = "The first files can take up to 48 hours."
        if newest:
            # Suggest the most recent complete window, or a shorter one
            # without gaps. Never silently change the dates of the report.
            best = streak = 0
            for day in sorted(newest):
                streak = streak + 1 if day - timedelta(days=1) in newest else 1
                if streak >= best or streak >= period.days:
                    best = streak
                    end = day
            hint = (
                "For available dates, try 'uv run castlestudio analytics "
                f"--days {min(best, period.days)} --end {end}'."
            )
        raise ReportError(
            f"Reach reports cover {len(files)}/{period.days} days. {hint}"
        )
    return files


def _daily_csv(session, url: str) -> csv.DictReader:
    # Never send OAuth credentials to an arbitrary download host.
    if not isinstance(url, str) or not url.startswith(
        "https://youtubereporting.googleapis.com/"
    ):
        raise ReportError("Unexpected YouTube report URL.")
    try:
        response = session.get(url, timeout=30, allow_redirects=False)
        if response.status_code in (403, 429):
            raise access_error(response, "Reporting")
        if response.status_code != 200:
            raise ReportError(f"Reach download failed (HTTP {response.status_code}).")
        rows = csv.DictReader(
            StringIO(response.content.decode("utf-8-sig"), newline="")
        )
        if not {"date", "video_id", IMPRESSIONS, CTR}.issubset(rows.fieldnames or []):
            raise ReportError("Missing Reach report columns.")
        return rows
    except (OSError, GoogleAuthError, UnicodeError) as exc:
        raise ReportError("Cannot download YouTube Reach data.") from exc


@dataclass(frozen=True)
class CtrSample:
    day: date
    raw: str
    percent: float


@dataclass(frozen=True)
class ThumbnailRates:
    # None is the channel total, just as in the Studio CSV.
    by_video: dict[str | None, float] = field(default_factory=dict)
    by_type: dict[str, float] = field(default_factory=dict)
    sample: CtrSample | None = None


def thumbnail_ctr(
    session, period: Period, unit: str, video_types: dict[str, str]
) -> ThumbnailRates:
    """Weight percentages by impressions, including IDs outside the display limit."""
    job = _job_id(session)
    if not job:
        raise ReportError(
            "Run 'uv run castlestudio setup-ctr' to schedule Reach reports."
        )
    files = _downloads(session, job, period)
    impressions = defaultdict(int)
    weighted = defaultdict(float)
    sample = None
    try:
        for day, url in files.items():
            for row in _daily_csv(session, url):
                if date.fromisoformat(row["date"]) != day:
                    raise ValueError
                count = int(row[IMPRESSIONS])
                if count == 0:
                    continue
                rate = float(row[CTR]) * (100 if unit == "ratio" else 1)
                if count < 0 or not 0 <= rate <= 100:
                    raise ValueError
                # Prefer a sample that shows fractional percentage points.
                # Rounding here only selects the example, never the weighted CTR.
                if sample is None or (rate and round(sample.percent, 2).is_integer()):
                    sample = CtrSample(day, row[CTR], rate)
                # Empty video IDs still count towards the channel total.
                for key in (None, row["video_id"]) if row["video_id"] else (None,):
                    impressions[key] += count
                    weighted[key] += rate * count
    except (csv.Error, ValueError, TypeError, KeyError) as exc:
        raise ReportError(
            "Invalid daily Reach data. Check the report and CTR unit."
        ) from exc
    rates = {key: weighted[key] / count for key, count in impressions.items()}
    # Reach has no content type. A missing ID or an incomplete join would
    # silently turn a format's CTR into the CTR of just the matched videos.
    counts = defaultdict(int)
    sums = defaultdict(float)
    for video, count in impressions.items():
        if video is None:
            continue
        kind = video_types.get(video)
        if not kind or kind == "UNSPECIFIED":
            return ThumbnailRates(rates, sample=sample)
        counts[kind] += count
        sums[kind] += weighted[video]
    if sum(counts.values()) != impressions.get(None, 0):
        return ThumbnailRates(rates, sample=sample)
    return ThumbnailRates(rates, {k: sums[k] / n for k, n in counts.items()}, sample)


def new_viewer_ctr(path: Path) -> dict[str | None, float]:
    """Read an explicitly viewer-filtered Studio table, matching IDs, never titles."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            header = stream.readline()
            stream.seek(0)
            rows = csv.DictReader(stream, delimiter=";" if ";" in header else ",")
            fields = rows.fieldnames or []
            video = next(
                label
                for label in ("Content", "Inhalt", "Video ID", "video_id")
                if label in fields
            )
            ctr = next(
                label
                for label in (
                    "Impressions click-through rate (%)",
                    "Klickrate der Impressionen (%)",
                    "new_viewer_ctr_percent",
                )
                if label in fields
            )
            result = {}
            for row in rows:
                key = row[video].strip()
                if key.casefold() in ("total", "gesamt", "insgesamt"):
                    key = None
                raw = row[ctr].strip().removesuffix("%")
                if not raw or raw in ("-", "—"):
                    continue
                value = float(raw.replace(",", "."))
                if key == "" or key in result or not 0 <= value <= 100:
                    raise ValueError
                result[key] = value
            if result:
                return result
    except OSError as exc:
        raise ReportError("Cannot read the new-viewer CSV file.") from exc
    except (csv.Error, ValueError, AttributeError, StopIteration) as exc:
        raise ReportError(
            "Invalid new-viewer CSV. Check the headers and one row per video."
        ) from exc
    raise ReportError("No new-viewer CTR values in the CSV.")
