"""Command-line entry point for CastleStudio."""

import argparse
from importlib.metadata import version


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="castlestudio", description="Explore YouTube channel analytics."
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('castlestudio')}"
    )
    parser.parse_args()
    parser.print_help()
