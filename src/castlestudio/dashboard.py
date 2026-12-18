"""Read-only browser view of the existing analytics reports."""

import json
import re
import secrets
import webbrowser
from argparse import Namespace
from datetime import date, datetime, timedelta
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from threading import Lock

from castlestudio import analytics, auth, channel, history, insights, reach, reports

PERIODS = (7, 28, 90)


def add_command(commands) -> None:
    parser = commands.add_parser("dashboard", help="Open the local analytics dashboard")
    parser.add_argument("--demo", action="store_true", help="Use offline example data")
    parser.add_argument(
        "--no-browser", action="store_true", help="Only print the local URL"
    )
    parser.add_argument(
        "--container-port",
        type=int,
        metavar="PORT",
        help="Listen on all container interfaces for an offline dashboard. Publish only to 127.0.0.1.",
    )
    parser.add_argument("--skin", choices=("castle", "standard"), default="castle")
    parser.add_argument(
        "--mode",
        choices=("light", "dark"),
        help="Initial color mode (Castle defaults to dark, Standard to light)",
    )
    period = analytics.add_period(parser, PERIODS)
    period.add_argument(
        "--lifetime",
        action="store_const",
        const=None,
        dest="days",
        help="Show analytics since channel creation",
    )
    history.add_options(parser)
    analytics.add_ctr_unit(parser)
    parser.add_argument(
        "--new-viewers-csv",
        type=Path,
        metavar="FILE",
        help="Use a matching Studio export and lock the date range",
    )


def _metrics(stats: reports.Stats) -> dict:
    return {"views": stats.views, "engaged": stats.engaged, "hours": stats.minutes / 60}


def _growth(stats: reports.Stats) -> dict:
    return {"gained": stats.gained, "perK": stats.subs_per_thousand}


def load_report(days: int | None, args: Namespace, *, end: date | None = None) -> dict:
    """Only send presentation data to the browser. OAuth stays in Python."""
    new_rates = (
        reach.new_viewer_ctr(args.new_viewers_csv) if args.new_viewers_csv else {}
    )
    with history.session(args) as session:
        local = isinstance(session, history.Local)
        info = session if local else channel.get_channel(session.credentials)
        period = session.period(days or 1, end or args.end)
        if days is None:
            period = reports.channel_lifetime(info.published_at, period.end)
        report = session.statistics(period, reports.RANKING_SIZE)
        warnings = report.warnings
        try:
            daily = session.daily(period)
        except reports.ReportError as exc:
            daily = {}
            warnings.append(f"Daily trend unavailable. {exc}")
        previous = None
        if days is not None:
            try:
                before = reports.Period(
                    period.start - timedelta(days=days),
                    period.start - timedelta(days=1),
                )
                previous = _metrics(session.total(before))
            except (reports.ReportError, OverflowError):
                pass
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
        "localThrough": session.latest.isoformat() if local else None,
        "start": period.start.isoformat(),
        "end": period.end.isoformat(),
        "total": {
            **_metrics(report.channel),
            **_growth(report.channel),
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
                "total": {
                    **_metrics(report.totals[kind]),
                    **_growth(report.totals[kind]),
                    "ctr": ctr.by_type.get(kind),
                }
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
                **_growth(row),
                "ctr": ctr.by_video.get(row.video),
                "newCtr": new_rates.get(row.video),
            }
            for kind, group in report.videos.items()
            for row in group
        ],
        "warnings": warnings,
        "ctrMessage": reason,
    }


def _retention(session, period, video):
    if isinstance(session, history.Local):
        raise reports.ReportError(
            "Relative retention needs an exact YouTube query. Open 'castlestudio dashboard --live'."
        )
    return reports.retention(session, period, video)


def _detail_routes(report: dict, unit: str) -> dict:
    """Bind each follow-up to the exact dates and video IDs in this report."""
    period = reports.Period(
        date.fromisoformat(report["start"]), date.fromisoformat(report["end"])
    )
    routes = {
        "sources": lambda session: insights.sources(session, period, unit),
        "screens": lambda session: insights.screens(session, period),
        "destinations": lambda session: insights.destinations(session, period),
    }
    for i, item in enumerate(report["items"]):
        if item["kind"] != "POSTS":
            routes[f"retention-{i}"] = partial(
                _retention, period=period, video=item["id"]
            )
    return routes


def page(args: Namespace) -> bytes:
    """Bundle trusted assets only. Live data is fetched as JSON separately."""
    root = files("castlestudio").joinpath("web")

    def asset(name):
        return root.joinpath(name).read_text(encoding="utf-8")

    config = {"days": args.days or "lifetime", "locked": bool(args.new_viewers_csv)}
    if not args.demo:
        yesterday = datetime.now(reports.PACIFIC).date() - timedelta(days=1)
        config["maxDate"] = yesterday.isoformat()
    if args.start:
        config.update(
            days="custom", start=args.start.isoformat(), end=args.end.isoformat()
        )
    html = asset("index.html")
    for marker, value in {
        "SKIN": args.skin,
        "MODE": args.mode or ("dark" if args.skin == "castle" else "light"),
        "CSS": asset("style.css"),
        "SCENE": asset("castle.svg"),
        "SCRIPT": asset("app.js"),
        "INSIGHTS": asset("insights.js"),
        "DEMO": asset("demo.js") if args.demo else "",
        "CONFIG": json.dumps(config),
    }.items():
        html = html.replace("<!--" + marker + "-->", value)
    return html.encode()


def make_server(args: Namespace) -> ThreadingHTTPServer:
    # Keep one data source for the server lifetime, even after a sync or clear.
    args = Namespace(**vars(args))
    port = getattr(args, "container_port", None)
    if port is not None:
        if not 1024 <= port <= 65535:
            raise reports.ReportError("Container port must be between 1024 and 65535.")
        if getattr(args, "live", False):
            raise reports.ReportError(
                "Container mode requires local history or --demo."
            )
        args.offline = True
    if not args.demo:
        args.offline = history.use_local(args)
        args.live = not args.offline
        if args.offline:
            args.history_id = history.active()
    path = "/" + secrets.token_urlsafe(24) + "/"
    html = page(args)
    lock = Lock()
    ranges = (*PERIODS, None)
    if args.new_viewers_csv:
        ranges = () if args.start else (args.days,)
    routes = {f"{path}{days or 'lifetime'}.json": days for days in ranges}
    custom = re.compile(
        r"custom\.json\?start=(\d{4}-\d{2}-\d{2})&end=(\d{4}-\d{2}-\d{2})"
    )

    # Only the latest snapshot per range remains accessible. A refresh can
    # move the date window or reorder the ranking, even for the same range.
    details = {}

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
            if port and self.path == "/healthz":
                return self.reply(b"{}")
            if self.path == path:
                return self.reply(html, mime="text/html")
            if args.demo or not self.path.startswith(path):
                return self.reply(b"{}", 404)
            if self.headers.get("X-CastleStudio") != "dashboard":
                return self.reply(b"{}", 403)
            window = None
            if match := custom.fullmatch(self.path[len(path) :]):
                try:
                    start, end = map(date.fromisoformat, match.groups())
                    window = reports.custom_period(start, end)
                except ValueError as exc:
                    return self.reply(json.dumps({"error": str(exc)}).encode(), 400)
                if args.new_viewers_csv and (start != args.start or end != args.end):
                    return self.reply(b"{}", 404)
            try:
                fetch = None
                with lock:
                    if window or self.path in routes:
                        if window:
                            result = load_report(window.days, args, end=window.end)
                            slot = "custom"
                        else:
                            slot = routes[self.path]
                            result = load_report(slot, args)
                        prefix = secrets.token_urlsafe(12) + "/"
                        result["detailPath"] = prefix
                        details[slot] = {
                            path + prefix + key + ".json": fn
                            for key, fn in _detail_routes(result, args.ctr_unit).items()
                        }
                    else:
                        fetch = next(
                            (r[self.path] for r in details.values() if self.path in r),
                            None,
                        )
                        if fetch is None:
                            return self.reply(b"{}", 404)
                if fetch:
                    # Each optional report can finish independently.
                    with history.session(args) as session:
                        result = fetch(session)
            except (auth.AuthError, channel.ChannelError, reports.ReportError) as exc:
                return self.reply(json.dumps({"error": str(exc)}).encode(), 502)
            return self.reply(json.dumps(result, allow_nan=False).encode())

    # Docker forwards traffic to the container interface. The browser still
    # needs the exact loopback Host header and a fresh random URL.
    address = ("0.0.0.0", port) if port else ("127.0.0.1", 0)
    try:
        server = ThreadingHTTPServer(address, Handler)
    except OSError as exc:
        raise reports.ReportError(
            "Cannot bind the dashboard. Check the port is free."
        ) from exc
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
        if not args.no_browser and not args.container_port:
            try:
                webbrowser.open(server.url)
            except webbrowser.Error:
                pass  # The printed URL is also usable without a default browser.
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
