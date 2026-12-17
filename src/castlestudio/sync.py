"""Synchronize daily analytics and the existing Reporting API jobs."""

import sys
import time
from datetime import date, datetime, timedelta

from google.auth.transport.requests import AuthorizedSession

from castlestudio import auth, bulk, channel, history, reports


def add_command(commands):
    parser = commands.add_parser(
        "sync", help="Save YouTube history locally for offline reports"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--daily",
        action="store_true",
        help="Sync now and every 24 hours, retrying failures after an hour",
    )
    mode.add_argument(
        "--full",
        action="store_true",
        help="Recheck historical Analytics and all available files",
    )
    mode.add_argument(
        "--clear",
        action="store_true",
        help="Delete all local CastleStudio history, keeping your login",
    )


def _day(row, period):
    try:
        day = date.fromisoformat(row["day"])
        if period.start <= day <= period.end:
            return day
    except (ValueError, TypeError, KeyError):
        pass
    raise reports.ReportError("Unexpected date in daily analytics.")


def _videos(session, period, ids):
    if not ids:
        return
    if len(ids) > 1:
        try:
            rows = reports._query(
                session,
                period,
                dimensions="day,video",
                filters="video==" + ",".join(ids),
            )
        except reports.QueryRejected:
            # Some channels only accept the single-video time series.
            pass
        else:
            for row in rows:
                stats = reports._stats(row, by_video=True)
                if stats.video not in ids:
                    raise reports.ReportError("Unexpected video in daily analytics.")
                yield _day(row, period), stats.video, stats
            return
    for video in ids:
        for day, stats in reports.daily_statistics(
            session, period, video=video
        ).items():
            yield day, video, stats


def _metrics(day, scope, item, kind, stats):
    return (
        day.isoformat(),
        scope,
        item,
        kind,
        stats.views,
        stats.engaged,
        stats.minutes,
        stats.gained,
    )


def _analytics(session, period):
    # Discover IDs in bounded windows. Never treat a capped ranking as complete.
    warnings = []
    ranked = reports._ranking(session, period, warnings)
    if len(ranked) >= reports.RANKING_SIZE:
        if period.days == 1:
            raise reports.ReportError(
                f"Daily ranking reached YouTube's 200-item limit on {period.start}."
            )
        mid = period.start + timedelta(days=period.days // 2)
        yield from _analytics(
            session, reports.Period(period.start, mid - timedelta(days=1))
        )
        yield from _analytics(session, reports.Period(mid, period.end))
        return
    for warning in warnings:
        print(warning, file=sys.stderr)
    kinds = {row["video"]: row["creatorContentType"] for row in ranked}
    for day, stats in reports.daily_statistics(session, period).items():
        yield _metrics(day, "channel", "", "", stats)
    try:
        formats = reports._query(session, period, dimensions="day,creatorContentType")
    except reports.QueryRejected as exc:
        # Keep the independent channel and video series usable.
        print(f"{exc} Daily format totals unavailable.", file=sys.stderr)
        formats = []
    for row in formats:
        kind = reports._content_type(row)
        yield _metrics(_day(row, period), "format", kind, kind, reports._stats(row))
    for day, video, stats in _videos(session, period, list(kinds)):
        yield _metrics(day, "video", video, kinds[video], stats)


def _update(db, session, info, credentials, full):
    meta = dict(db.execute("SELECT key,value FROM metadata"))
    today = datetime.now(reports.PACIFIC).date().isoformat()
    end = reports.report_period(session, 1, None).end
    start = reports.channel_lifetime(info.published_at, end).start
    if meta and not full:
        last = date.fromisoformat(meta["latest"])
        if end < last:
            raise reports.ReportError(
                "YouTube returned older data than the last sync. Try again later."
            )
        if (
            end == last
            and meta["updated"] == today
            and meta["grant"] == history.identity(credentials.refresh_token)
        ):
            if not db.execute("SELECT 1 FROM pending LIMIT 1").fetchone():
                return last
            start = end + timedelta(days=1)
        else:
            # Revisit recent estimates without requesting the entire history again.
            start = max(start, last - timedelta(days=6))

    with db:
        while start <= end:
            stop = min(start + timedelta(days=364), end)
            period = reports.Period(start, stop)
            rows = list(_analytics(session, period))
            if stop == end and not any(
                r[0] == end.isoformat() and r[1] == "channel" for r in rows
            ):
                raise reports.ReportError(
                    "Incomplete daily analytics. Previous history kept."
                )
            db.execute(
                "DELETE FROM metrics WHERE day BETWEEN ? AND ?",
                (start.isoformat(), stop.isoformat()),
            )
            db.executemany("INSERT INTO metrics VALUES (?,?,?,?,?,?,?,?)", rows)
            start = stop + timedelta(days=1)
        ids = [
            row[0]
            for row in db.execute(
                """SELECT item FROM metrics WHERE scope='video'
                UNION SELECT video FROM titles UNION SELECT video FROM pending
                EXCEPT SELECT item FROM metrics WHERE scope='video' AND kind='POSTS'
                ORDER BY item"""
            )
        ]
        titles = reports.video_titles(session, ids)
        removed = set(ids) - titles.keys()
        if removed:
            db.executemany(
                "DELETE FROM metrics WHERE scope='video' AND item=?",
                [(v,) for v in removed],
            )
            bulk.remove_videos(db, removed)
        db.execute("DELETE FROM pending")
        db.execute("DELETE FROM titles")
        db.executemany("INSERT INTO titles VALUES (?,?)", titles.items())
        data = {
            "latest": end.isoformat(),
            "published": info.published_at,
            "name": info.title,
            "grant": history.identity(credentials.refresh_token),
            "updated": today,
            "verified": str(int(time.time())),
        }
        db.executemany("INSERT OR REPLACE INTO metadata VALUES (?,?)", data.items())
    return end


def run(args):
    if not args.daily:
        return _once(args)
    while True:
        try:
            _once(args)
        except (auth.AuthError, channel.ChannelError, reports.ReportError) as exc:
            print(f"Sync failed. {exc} Retrying in one hour.", file=sys.stderr)
            time.sleep(3600)
        else:
            time.sleep(24 * 3600)


def _once(args):
    try:
        if args.clear:
            history.clear()
            print("Local history cleared. Google login unchanged.")
            return
        credentials = auth.get_credentials()
        info = channel.get_channel(credentials)
        path = history.directory() / (history.identity(info.id) + ".sqlite3")
        with (
            history.database(path, write=True) as db,
            AuthorizedSession(credentials, max_refresh_attempts=0) as session,
        ):
            # Save short-lived files even if historical Analytics needs a retry.
            incomplete = None
            try:
                bulk.download(db, session, info.id, args.full)
            except reports.ReportError as exc:
                incomplete = exc
            end = _update(db, session, info, credentials, args.full)
            history.activate(path)
            size = path.stat().st_size / 1024**2
            print(f"{info.title} · Local analytics through {end} (PT) · {size:.2f} MiB")
            for kind, count, first, last in db.execute(
                "SELECT report,COUNT(*),MIN(day),MAX(day) FROM files GROUP BY report ORDER BY report"
            ):
                print(f"{kind}: {count} files ({first} to {last})")
            if incomplete:
                raise reports.ReportError(
                    f"Analytics saved. Daily reports incomplete. {incomplete}"
                ) from incomplete
    except OSError as exc:
        raise reports.ReportError("Could not update local history.") from exc
