"""Schedule and read daily Reporting files and calculate thumbnail CTR."""

import csv
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from pathlib import Path
from urllib.parse import quote

from google.auth.exceptions import GoogleAuthError

from castlestudio import history
from castlestudio.reports import Period, ReportError, access_error, request

JOBS = "https://youtubereporting.googleapis.com/v1/jobs"
REACH = "channel_reach_basic_a1"
IMPRESSIONS = "video_thumbnail_impressions"
CTR = "video_thumbnail_impressions_ctr"


def _pages(session, url, key, **params):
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
        params = {**params, "pageToken": token}


def _job_id(session, report_type: str) -> str | None:
    return find_job(_pages(session, JOBS, "jobs"), report_type)


def find_job(jobs, report_type: str) -> str | None:
    for job in jobs:
        if job.get("reportTypeId") != report_type:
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


def schedule(session, report_type: str, name: str) -> str:
    """Only this explicit action may schedule a new job on YouTube."""
    if _job_id(session, report_type):
        return f"A daily {name} report is already scheduled."
    job = request(
        session,
        JOBS,
        body={"reportTypeId": report_type, "name": f"CastleStudio {name}"},
    )
    if not job.get("id"):
        raise ReportError("YouTube did not confirm the reporting job.")
    return f"Daily {name} report scheduled. The first files can take up to 48 hours."


def setup_ctr(session) -> str:
    return schedule(session, REACH, "Reach")


def _downloads(session, job_id: str, period: Period, name: str) -> dict[date, str]:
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
    return _coverage({day: entry[1] for day, entry in newest.items()}, period, name)


def _coverage(newest, period, name):
    files = {day: entry for day, entry in newest.items() if day >= period.start}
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
            flags = f"--days {min(best, period.days)} --end {end}"
            hint = (
                f"For available dates, try 'uv run castlestudio analytics {flags}'."
                if name == "Reach"
                else f"Available coverage ends on {end} ({best} consecutive days)."
            )
        raise ReportError(
            f"{name} reports cover {len(files)}/{period.days} days. {hint}"
        )
    return files


def download(session, url: str, name: str) -> bytes:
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
            raise ReportError(f"{name} download failed (HTTP {response.status_code}).")
        return response.content
    except (OSError, GoogleAuthError) as exc:
        raise ReportError(f"Cannot download YouTube {name} data.") from exc


def parse_csv(content: bytes, day: date, columns: set[str], name: str):
    try:
        rows = csv.DictReader(
            StringIO(content.decode("utf-8-sig"), newline=""), strict=True
        )
        if not {"date", "video_id", *columns}.issubset(rows.fieldnames or []):
            raise ReportError(f"Missing {name} report columns.")
        for row in rows:
            if (
                date.fromisoformat(row["date"]) != day
                or None in row
                or None in row.values()
            ):
                raise ValueError
            yield row
    except (csv.Error, ValueError, TypeError, KeyError) as exc:
        raise ReportError(f"Invalid daily {name} data.") from exc


def _files(session, period, report_type, name):
    if isinstance(session, history.Local):
        days = {
            date.fromisoformat(day): None
            for (day,) in session.db.execute(
                "SELECT day FROM files WHERE report=? AND day<=?",
                (report_type, period.end.isoformat()),
            )
        }
        _coverage(days, period, name)
        for day, payload in session.db.execute(
            "SELECT day,payload FROM files WHERE report=? AND day BETWEEN ? AND ? ORDER BY day",
            (report_type, period.start.isoformat(), period.end.isoformat()),
        ):
            try:
                yield date.fromisoformat(day), zlib.decompress(payload)
            except zlib.error as exc:
                raise ReportError(
                    "Damaged local report. Run 'castlestudio sync --full'."
                ) from exc
        return
    job = _job_id(session, report_type)
    if not job:
        command = "setup-ctr" if report_type == REACH else "setup-insights"
        raise ReportError(
            f"Run 'uv run castlestudio {command}' to schedule {name} reports."
        )
    for day, url in _downloads(session, job, period, name).items():
        yield day, download(session, url, name)


def daily_rows(session, period: Period, report_type: str, name: str, columns: set[str]):
    """Require a full window and check each CSV against its reporting day."""
    for day, content in _files(session, period, report_type, name):
        for row in parse_csv(content, day, columns, name):
            yield day, row


def thumbnail_sample(row: dict, unit: str) -> tuple[int, float]:
    try:
        count = int(row[IMPRESSIONS])
        if not count:
            return 0, 0
        rate = float(row[CTR]) * (100 if unit == "ratio" else 1)
        if count < 0 or not 0 <= rate <= 100:
            raise ValueError
        return count, rate
    except (ValueError, KeyError, TypeError) as exc:
        raise ReportError(
            "Invalid daily Reach data. Check the report and CTR unit."
        ) from exc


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
    impressions = defaultdict(int)
    weighted = defaultdict(float)
    sample = None
    for day, row in daily_rows(session, period, REACH, "Reach", {IMPRESSIONS, CTR}):
        count, rate = thumbnail_sample(row, unit)
        if not count:
            continue
        # Prefer a sample that shows fractional percentage points.
        # Rounding here only selects the example, never the weighted CTR.
        if sample is None or (rate and round(sample.percent, 2).is_integer()):
            sample = CtrSample(day, row[CTR], rate)
        # Empty video IDs still count towards the channel total.
        for key in (None, row["video_id"]) if row["video_id"] else (None,):
            impressions[key] += count
            weighted[key] += rate * count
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
