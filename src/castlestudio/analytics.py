"""Display channel totals and top videos for one shared reporting period."""

import argparse
import sys
from datetime import date
from pathlib import Path

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from castlestudio import history, insights, reach, reports

FORMATS = {
    "VIDEO_ON_DEMAND": "Videos",
    "SHORTS": "Shorts",
    "POSTS": "Posts",
    "LIVE_STREAM": "Live streams",
    "STORY": "Stories",
    "UNSPECIFIED": "Unclassified",
}
FILTERS = {"videos": "VIDEO_ON_DEMAND", "shorts": "SHORTS", "posts": "POSTS"}


def add_commands(commands) -> None:
    commands.add_parser(
        "setup-ctr",
        help="Create or reuse a daily YouTube Reporting API Reach job",
    )
    commands.add_parser(
        "setup-insights",
        help="Create or reuse daily Reach combined, End screens and Traffic sources reports",
    )
    parser = commands.add_parser("analytics", help="Compare videos and Shorts")
    add_period(parser)
    parser.add_argument(
        "--type", choices=FILTERS, help="Show only the selected content type"
    )
    size = parser.add_mutually_exclusive_group()
    size.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Rows per content type by views (1-200, default 10)",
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
    add_ctr_unit(parser)
    history.add_options(parser)
    parser.add_argument(
        "--show-raw-ctr",
        action="store_true",
        help="Show one daily Reach CSV value before averaging and its percentage",
    )


def add_period(parser: argparse.ArgumentParser, choices=None):
    period = parser.add_mutually_exclusive_group()
    period.add_argument(
        "--days",
        type=int,
        default=28,
        choices=choices,
        help="Number of days (default 28)",
    )
    period.add_argument(
        "--start",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="First day in Pacific time (requires --end)",
    )
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="Last day in Pacific time (default latest available)",
    )
    return period


def add_ctr_unit(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--ctr-unit",
        choices=("ratio", "percent"),
        default="ratio",
        help="Raw Reach CTR unit for 5%%: 0.05 (ratio, default) or 5 (percent)",
    )


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}%"


def _table(period, report, kinds, titles, rates, new_rates, *, show_channel) -> None:
    console = Console()
    duration = "day" if period.days == 1 else "days"
    narrow = console.width < 80
    table = Table(
        title=f"YouTube  |  {period.start} to {period.end}  |  {period.days} {duration} (PT)",
        title_justify="left",
        title_style="bold",
        box=box.HORIZONTALS,
        pad_edge=False,
        expand=True,
        show_header=not narrow,
    )
    columns = ("Views", "Engaged", "Watch h", "CTR", "New CTR", "Subs/1K")
    table.add_column("Content", ratio=1, overflow="fold")
    if not narrow:
        for column in columns:
            table.add_column(column, justify="right", no_wrap=True)

    def add_row(row, title, ctr, new_ctr=None):
        # Video titles are untrusted text, not Rich markup.
        label = Text("".join(c for c in title if c.isprintable()))
        values = (
            f"{row.views:,}",
            f"{row.engaged:,}",
            f"{row.minutes / 60:,.2f}",
            _percent(ctr),
            _percent(new_ctr),
            "-" if row.subs_per_thousand is None else f"{row.subs_per_thousand:,.2f}",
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
                style="bold cyan" if row.video is None else None,
            )

    if show_channel:
        add_row(
            report.channel,
            "Channel total",
            rates.by_video.get(None),
            new_rates.get(None),
        )
    missing = []
    for kind in kinds:
        table.add_section()
        name = FORMATS.get(kind, kind.replace("_", " ").capitalize())
        if kind in report.totals:
            add_row(report.totals[kind], f"{name} total", rates.by_type.get(kind))
        else:
            table.add_row(Text(name), style="bold cyan")
        for row in report.videos.get(kind, []):
            key = row.video
            title = titles.get(key)
            if not title and kind == "POSTS":
                title = f"https://www.youtube.com/watch?v={key}"
            if not title:
                missing.append((name, row))
                continue
            add_row(row, title, rates.by_video.get(key), new_rates.get(key))
    if missing:
        table.add_section()
        table.add_row("Title unavailable", style="bold yellow")
        for name, row in missing:
            key = row.video
            add_row(
                row,
                f"{name}  https://www.youtube.com/watch?v={key}",
                rates.by_video.get(key),
                new_rates.get(key),
            )
    console.print(table)
    if report.ranking_full and any(report.videos.values()):
        console.print(
            "Rankings use YouTube's top 200 across all formats. Totals cover the full period.",
            style="dim",
        )
    if rates.by_video and not rates.by_type:
        console.print(
            "No CTR by format. Some thumbnail impressions could not be assigned to a content type.",
            style="dim",
        )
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


def details(session, period, report, kinds, ctr_unit):
    """Enrich both views with optional titles and impression-weighted CTR."""
    # Community posts have Analytics IDs, but videos.list has no title for them.
    ids = [
        row.video
        for kind in kinds
        if kind != "POSTS"
        for row in report.videos.get(kind, [])
    ]
    try:
        titles = session.titles(ids)
    except reports.ReportError as exc:
        titles = {key: f"https://www.youtube.com/watch?v={key}" for key in ids}
        report.warnings.append(f"Using video links. {exc}")

    ctr_error = None
    try:
        rates = reach.thumbnail_ctr(session, period, ctr_unit, report.video_types)
    except reports.ReportError as exc:
        rates = reach.ThumbnailRates()
        ctr_error = str(exc)
    else:
        if not rates.by_video:
            ctr_error = "The Reach reports contain no thumbnail impressions."

    return titles, rates, ctr_error


def run(args: argparse.Namespace) -> None:
    with history.session(args) as session:
        if args.command == "setup-ctr":
            print(reach.setup_ctr(session))
            return

        if args.command == "setup-insights":
            for message in insights.setup(session):
                print(message)
            return

        new_rates = (
            reach.new_viewer_ctr(args.new_viewers_csv) if args.new_viewers_csv else {}
        )
        if isinstance(session, history.Local):
            print(
                f"Local history through {session.latest} · {session.title}",
                file=sys.stderr,
            )
        period = session.period(args.days, args.end)
        report = session.statistics(period, 0 if args.channel_only else args.limit)
        available = report.totals.keys() | report.videos.keys()
        if args.type:
            kinds = [FILTERS[args.type]]
            if kinds[0] not in available:
                if report.warnings:
                    raise reports.ReportError(
                        " ".join(report.warnings) + " Try again without --type."
                    )
                print(f"No analytics for {args.type} in this period.")
                return
        else:
            kinds = [k for k in FORMATS if k in available] + sorted(
                available - FORMATS.keys()
            )
        titles, rates, ctr_error = details(
            session, period, report, kinds, args.ctr_unit
        )

    _table(period, report, kinds, titles, rates, new_rates, show_channel=not args.type)
    if args.show_raw_ctr and rates.sample:
        sample = rates.sample
        print(
            f"Daily Reach sample ({sample.day}): {sample.raw!r} -> {sample.percent:.2f}%",
            file=sys.stderr,
        )
    for warning in report.warnings:
        print(warning, file=sys.stderr)
    if ctr_error:
        print(f"Thumbnail CTR unavailable. {ctr_error}", file=sys.stderr)
