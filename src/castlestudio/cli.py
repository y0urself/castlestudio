"""Command-line entry point for CastleStudio."""

import argparse
from importlib.metadata import version
from pathlib import Path

from castlestudio import analytics, auth, channel, dashboard, reports, sync


def _print_channel(info: channel.Channel) -> None:
    print(f"Channel: {info.title}")
    print(f"Channel ID: {info.id}")
    print(f"Views: {info.views:,}")
    if info.subscribers is None:
        print("Subscribers: unavailable")
    else:
        note = " (rounded down by YouTube)" if info.subscribers >= 1000 else ""
        print(f"Subscribers: {info.subscribers:,}{note}")
    print(f"Public videos: {info.public_videos:,}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="castlestudio", description="Explore YouTube channel analytics."
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('castlestudio')}"
    )
    commands = parser.add_subparsers(dest="command")
    analytics.add_commands(commands)
    dashboard.add_command(commands)
    sync.add_command(commands)
    commands.add_parser(
        "channel",
        help="Show the signed-in channel and its statistics",
        description="Fetch the channel name, ID, views, subscribers and public video "
        "count using your saved YouTube login.",
    )
    auth_parser = commands.add_parser("auth", help="Manage YouTube access")
    actions = auth_parser.add_subparsers(dest="action", required=True)
    login = actions.add_parser("login", help="Sign in with Google")
    login.add_argument(
        "--client-secrets",
        type=Path,
        default=auth.CLIENT_FILE,
        help="Google Desktop app JSON (default: %(default)s)",
    )
    login.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the login URL instead of opening it",
    )
    actions.add_parser("status", help="Check credentials and refresh if needed")

    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return
    if args.command in ("analytics", "dashboard") and args.start:
        try:
            args.days = reports.custom_period(args.start, args.end).days
        except ValueError as exc:
            parser.error(str(exc))
    if args.command == "analytics":
        if args.days < 1:
            parser.error("--days must be positive")
        if not 1 <= args.limit <= 200:
            parser.error("--limit must be between 1 and 200")

    try:
        if args.command == "dashboard":
            dashboard.run(args)
        elif args.command in ("analytics", "setup-ctr", "setup-insights"):
            analytics.run(args)
        elif args.command == "sync":
            sync.run(args)
        elif args.command == "channel":
            _print_channel(channel.get_channel(auth.get_credentials()))
        elif args.action == "login":
            auth.login(args.client_secrets, open_browser=not args.no_browser)
            print("Signed in. YouTube credentials saved.")
        elif args.action == "status":
            auth.get_credentials()
            print("YouTube credentials available.")
    except (auth.AuthError, channel.ChannelError, reports.ReportError) as exc:
        parser.exit(1, f"castlestudio: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Cancelled.\n")
