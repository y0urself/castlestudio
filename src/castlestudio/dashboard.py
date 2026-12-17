"""Read-only, loopback-only browser view of the existing analytics reports."""

import json
import secrets
import webbrowser
from argparse import Namespace
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from threading import Lock

from google.auth.transport.requests import AuthorizedSession

from castlestudio import analytics, auth, channel, reach, reports

PERIODS = (7, 28, 90)


def add_command(commands) -> None:
    parser = commands.add_parser("dashboard", help="Open the local analytics dashboard")
    parser.add_argument("--demo", action="store_true", help="Use offline example data")
    parser.add_argument(
        "--no-browser", action="store_true", help="Only print the local URL"
    )
    parser.add_argument("--skin", choices=("castle", "standard"), default="castle")
    parser.add_argument(
        "--mode",
        choices=("light", "dark"),
        help="Initial color mode (Castle defaults to dark, Standard to light)",
    )
    parser.add_argument("--days", type=int, default=28, choices=PERIODS)
    parser.add_argument("--end", type=date.fromisoformat, metavar="YYYY-MM-DD")
    analytics.add_ctr_unit(parser)
    parser.add_argument(
        "--new-viewers-csv",
        type=Path,
        metavar="FILE",
        help="Use a matching Studio export and lock the date range",
    )


def _metrics(stats: reports.Stats) -> dict:
    return {"views": stats.views, "engaged": stats.engaged, "hours": stats.minutes / 60}


def load_report(days: int, args: Namespace) -> dict:
    """Only send presentation data to the browser. OAuth stays in Python."""
    credentials = auth.get_credentials()
    info = channel.get_channel(credentials)
    new_rates = (
        reach.new_viewer_ctr(args.new_viewers_csv) if args.new_viewers_csv else {}
    )
    with AuthorizedSession(credentials, max_refresh_attempts=0) as session:
        period = reports.report_period(session, days, args.end)
        report = reports.statistics(session, period, reports.RANKING_SIZE)
        warnings = report.warnings
        try:
            daily = reports.daily_statistics(session, period)
        except reports.ReportError as exc:
            daily = {}
            warnings.append(f"Daily trend unavailable. {exc}")
        try:
            before = reports.Period(
                period.start - timedelta(days=days), period.start - timedelta(days=1)
            )
            previous = _metrics(reports.channel_total(session, before))
        except (reports.ReportError, OverflowError):
            previous = None
        titles, ctr, reason = analytics.details(
            session, period, report, report.videos, args.ctr_unit
        )

    if report.ranking_full:
        warnings.append(
            "YouTube returned the top 200 items across all formats. Totals cover the full period."
        )
    if ctr.by_video and not ctr.by_type:
        warnings.append(
            "Some impressions have no matching format. CTR by format is unavailable."
        )
    kinds = list(dict.fromkeys([*report.totals, *report.videos]))
    return {
        "channel": info.title,
        "start": period.start.isoformat(),
        "end": period.end.isoformat(),
        "total": {
            **_metrics(report.channel),
            "ctr": ctr.by_video.get(None),
            "newCtr": new_rates.get(None),
        },
        "previous": previous,
        "daily": {day.isoformat(): _metrics(stats) for day, stats in daily.items()},
        "formats": [
            {
                "key": kind,
                "name": analytics.FORMATS.get(
                    kind, kind.replace("_", " ").capitalize()
                ),
                "total": {**_metrics(report.totals[kind]), "ctr": ctr.by_type.get(kind)}
                if kind in report.totals
                else None,
            }
            for kind in kinds
        ],
        "items": [
            {
                "id": row.video,
                "kind": kind,
                "title": titles.get(row.video)
                or ("Community post" if kind == "POSTS" else f"Untitled · {row.video}"),
                **_metrics(row),
                "ctr": ctr.by_video.get(row.video),
                "newCtr": new_rates.get(row.video),
            }
            for kind, group in report.videos.items()
            for row in group
        ],
        "warnings": warnings,
        "ctrMessage": reason,
    }


def page(args: Namespace) -> bytes:
    """Bundle trusted assets only. Live data is fetched as JSON separately."""
    root = files("castlestudio").joinpath("web")

    def asset(name):
        return root.joinpath(name).read_text(encoding="utf-8")

    html = asset("index.html")
    for marker, value in {
        "SKIN": args.skin,
        "MODE": args.mode or ("dark" if args.skin == "castle" else "light"),
        "CSS": asset("style.css"),
        "SCENE": asset("castle.svg"),
        "SCRIPT": asset("app.js"),
        "DEMO": asset("demo.js") if args.demo else "",
        "CONFIG": json.dumps({"days": args.days, "locked": bool(args.new_viewers_csv)}),
    }.items():
        html = html.replace("<!--" + marker + "-->", value)
    return html.encode()


def make_server(args: Namespace) -> ThreadingHTTPServer:
    # Each launch gets an unguessable path and an OS-assigned loopback port.
    path = "/" + secrets.token_urlsafe(24) + "/"
    html = page(args)
    lock = Lock()
    ranges = (args.days,) if args.new_viewers_csv else PERIODS
    routes = {f"{path}{days}.json": days for days in ranges}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Keep the private path out of request logs.

        def reply(self, body, status=200, mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.reply(b"{}", 403)
            if self.path == path:
                return self.reply(html, mime="text/html")
            if args.demo or self.path not in routes:
                return self.reply(b"{}", 404)
            if self.headers.get("X-CastleStudio") != "dashboard":
                return self.reply(b"{}", 403)
            try:
                # Avoid simultaneous token refreshes or overlapping report pulls.
                with lock:
                    result = load_report(routes[self.path], args)
            except (auth.AuthError, channel.ChannelError, reports.ReportError) as exc:
                return self.reply(json.dumps({"error": str(exc)}).encode(), 502)
            return self.reply(json.dumps(result, allow_nan=False).encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = f"127.0.0.1:{server.server_port}"
    server.url = f"http://{host}{path}"
    return server


def run(args: Namespace) -> None:
    if args.demo and (args.end or args.new_viewers_csv):
        raise reports.ReportError("Demo mode uses its own dates and sample data.")
    if args.new_viewers_csv and not args.end:
        raise reports.ReportError(
            "Set --end to match the date range of your Studio export."
        )
    with make_server(args) as server:
        print(f"Dashboard at {server.url}\nPress Ctrl+C to stop.", flush=True)
        if not args.no_browser:
            try:
                webbrowser.open(server.url)
            except webbrowser.Error:
                pass  # The printed URL is also usable without a default browser.
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
