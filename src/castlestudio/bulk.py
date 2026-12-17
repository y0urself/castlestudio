"""Incremental, revision-aware downloads from the daily Reporting jobs."""

import csv
import sys
import zlib
from datetime import UTC, datetime, timedelta
from io import StringIO
from urllib.parse import quote

from castlestudio import insights, reach, reports

BASIC_REACH = insights.DailyReport(reach.REACH, "Reach", {reach.IMPRESSIONS, reach.CTR})
TYPES = (BASIC_REACH, insights.REACH, insights.SCREENS, insights.TRAFFIC)


def _timestamp(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError
    return stamp.astimezone(UTC)


def _changes(db, session, spec, job, full):
    saved = {
        day: (created, revision)
        for day, created, revision in db.execute(
            "SELECT day,created,revision FROM files WHERE report=?", (spec.report_type,)
        )
    }
    last = db.execute(
        "SELECT max(created) FROM files WHERE report=? AND job=?",
        (spec.report_type, job),
    ).fetchone()[0]
    params = {}
    if last and not full:
        # Overlap the cursor so a retry also sees files created at the same instant.
        params["createdAfter"] = (_timestamp(last) - timedelta(seconds=1)).isoformat()
    url = f"{reach.JOBS}/{quote(job, safe='')}/reports"
    newest = {}
    for item in reach._pages(session, url, "reports", **params):
        try:
            day = _timestamp(item["startTime"]).date()
            created = _timestamp(item["createTime"]).isoformat(timespec="microseconds")
            revision = item["id"]
            if not isinstance(revision, str) or not revision:
                raise ValueError
            if day not in newest or created > newest[day][0]:
                newest[day] = (created, revision, item["downloadUrl"])
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            raise reports.ReportError(f"Invalid {spec.name} file metadata.") from exc

    # Commit in creation order, not reporting-day order. Never advance past an error.
    for day, (created, revision, url) in sorted(
        newest.items(), key=lambda pair: pair[1][0]
    ):
        prior = saved.get(day.isoformat())
        if prior and (prior[0] > created or (not full and prior[1] == revision)):
            continue
        yield day, created, revision, url


def _validate(spec, content, day, channel_id):
    videos = set()
    for row in reach.parse_csv(content, day, spec.columns, spec.name):
        if row.get("channel_id") and row["channel_id"] != channel_id:
            raise reports.ReportError("Reporting file belongs to another channel.")
        if row["video_id"]:
            videos.add(row["video_id"])
        if reach.CTR in spec.columns:
            # Keep the original value. The display unit can change between queries.
            reach.thumbnail_sample(row, "percent")
        for field in (
            insights.SOURCE,
            insights.ELEMENT,
            insights.CLICKS,
            insights.IMPRESSIONS,
            "views",
        ):
            if field in spec.columns:
                value = row[field]
                if not value and field in (insights.SOURCE, insights.ELEMENT):
                    continue
                insights._count(value)
    return videos


def download(db, session, channel_id, full):
    jobs = list(reach._pages(session, reach.JOBS, "jobs"))
    count = 0
    failed = []
    missing = set()
    for spec in TYPES:
        job = reach.find_job(jobs, spec.report_type)
        if job is None:
            missing.add("setup-ctr" if spec == BASIC_REACH else "setup-insights")
            continue
        try:
            for day, created, revision, url in _changes(db, session, spec, job, full):
                content = reach.download(session, url, spec.name)
                videos = _validate(spec, content, day, channel_id)
                with db:
                    db.executemany(
                        "INSERT OR IGNORE INTO pending VALUES (?)",
                        ((v,) for v in videos),
                    )
                    db.execute(
                        """INSERT INTO files VALUES (?,?,?,?,?,?)
                        ON CONFLICT(report,day) DO UPDATE SET
                        job=excluded.job,created=excluded.created,
                        revision=excluded.revision,payload=excluded.payload
                        WHERE excluded.created >= files.created""",
                        (
                            spec.report_type,
                            day.isoformat(),
                            job,
                            created,
                            revision,
                            zlib.compress(content),
                        ),
                    )
                count += 1
        except reports.ReportError as exc:
            failed.append(f"{spec.name}: {exc}")
    for command in sorted(missing):
        print(
            f"Missing optional daily reports. Run 'castlestudio {command}'.",
            file=sys.stderr,
        )
    print(f"Imported {count} new or revised daily reports.")
    if failed:
        raise reports.ReportError(" ".join(failed))


def remove_videos(db, removed):
    """Drop rows for unavailable videos from archived daily reports."""
    for report, day, value in db.execute("SELECT report,day,payload FROM files"):
        try:
            text = zlib.decompress(value).decode("utf-8-sig")
        except (zlib.error, UnicodeError) as exc:
            raise reports.ReportError("Damaged daily report in local history.") from exc
        if not any(video in text for video in removed):
            continue
        rows = csv.DictReader(StringIO(text, newline=""))
        output = StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=rows.fieldnames)
        writer.writeheader()
        for row in rows:
            if row["video_id"] in removed or row.get(insights.DETAIL) in removed:
                continue
            writer.writerow(row)
        db.execute(
            "UPDATE files SET payload=? WHERE report=? AND day=?",
            (zlib.compress(output.getvalue().encode()), report, day),
        )
