"""Command-line entry point for CastleStudio."""

import argparse
from importlib.metadata import version
from pathlib import Path

from castlestudio import auth


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="castlestudio", description="Explore YouTube channel analytics."
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('castlestudio')}"
    )
    commands = parser.add_subparsers(dest="command")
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

    try:
        if args.action == "login":
            auth.login(args.client_secrets, open_browser=not args.no_browser)
            print("Signed in. YouTube credentials saved.")
        elif args.action == "status":
            auth.get_credentials()
            print("YouTube credentials available.")
    except auth.AuthError as exc:
        parser.exit(1, f"castlestudio: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, "Cancelled.\n")
