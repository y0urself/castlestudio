"""Display channel totals and top videos for one shared reporting period."""

import argparse
import sys
from datetime import date
from pathlib import Path

from google.auth.transport.requests import AuthorizedSession
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from castlestudio import reach, reports


def add_commands(commands) -> None:
    commands.add_parser(
        "setup-ctr",
        help="Create or reuse a daily YouTube Reporting API Reach job",
    )
    parser = commands.add_parser("analytics", help="Show channel totals and top videos")
    parser.add_argument(
        "--days", type=int, default=28, help="Number of days (default 28)"
    )
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="Last day in Pacific time (default latest available)",
    )
    size = parser.add_mutually_exclusive_group()
    size.add_argument(
        "--limit", type=int, default=10, help="Top videos by views (1-200, default 10)"
    )
    size.add_argument(
        "--channel-only", action="store_true", help="Hide individual videos"
    )
    parser.add_argument(
        "--new-viewers-csv",
        type=Path,
        metavar="FILE",
        help="Studio table already filtered to new viewers for the same dates",
    )
    parser.add_argument(
        "--ctr-unit",
        choices=("percent", "ratio"),
        default="percent",
        help="Unit of the raw Reach CSV values (default percent)",
    )


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}%"


def _table(period, stats, titles, rates, new_rates) -> None:
    console = Console()
    duration = "day" if period.days == 1 else "days"
    narrow = console.width < 68
    table = Table(
        title=f"YouTube  |  {period.start} to {period.end}  |  {period.days} {duration} (PT)",
        title_justify="left",
        title_style="bold",
        box=box.SIMPLE_HEAD,
        pad_edge=False,
        expand=True,
        show_header=not narrow,
    )
    columns = ("Views", "Engaged", "Watch h", "CTR", "New CTR")
    table.add_column("Video", ratio=1, overflow="fold")
    if not narrow:
        for column in columns:
            table.add_column(column, justify="right", no_wrap=True)
    for row in stats:
        key = row.video
        title = "Channel total" if key is None else titles.get(key, key)
        # Video titles are untrusted text, not Rich markup.
        label = Text("".join(c for c in title if c.isprintable()))
        values = (
            f"{row.views:,}",
            f"{row.engaged:,}",
            f"{row.minutes / 60:,.2f}",
            _percent(rates.get(key)),
            _percent(new_rates.get(key)),
        )
        if narrow:
            table.add_row(label, style="bold cyan")
            table.add_row(
                "   ".join(f"{k} {v}" for k, v in zip(columns, values)),
                end_section=True,
            )
        else:
            table.add_row(
                label,
                *values,
                style="bold cyan" if key is None else None,
                end_section=key is None,
            )
    console.print(table)
    if new_rates:
        console.print(
            "New CTR from CSV. Check the new-viewer filter and dates in Studio.",
            style="dim",
        )
    else:
        console.print(
            "New CTR = new viewers. Requires a filtered export via --new-viewers-csv.",
            style="dim",
        )


def run(args: argparse.Namespace, credentials) -> None:
    with AuthorizedSession(credentials, max_refresh_attempts=0) as session:
        if args.command == "setup-ctr":
            print(reach.setup_ctr(session))
            return

        new_rates = (
            reach.new_viewer_ctr(args.new_viewers_csv) if args.new_viewers_csv else {}
        )
        period = reports.report_period(session, args.days, args.end)
        stats = reports.statistics(
            session, period, 0 if args.channel_only else args.limit
        )
        try:
            titles = reports.video_titles(session, [s.video for s in stats if s.video])
        except reports.ReportError as exc:
            titles = {}
            print(f"Using video IDs. {exc}", file=sys.stderr)

        try:
            rates = reach.thumbnail_ctr(session, period, args.ctr_unit)
        except reports.ReportError as exc:
            rates = {}
            print(f"Thumbnail CTR unavailable. {exc}", file=sys.stderr)

    _table(period, stats, titles, rates, new_rates)
