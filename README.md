# CastleStudio

CastleStudio is a Python CLI for exploring YouTube channel analytics.
This first version provides the CLI entry point, help and version information.
It runs locally without a Google account.

## Getting started

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run
these commands from the repository root.

```sh
uv run castlestudio --version
uv run castlestudio --help
```

On the first run, uv reads `.python-version`, downloads Python 3.13 if needed,
creates `.venv` and installs the project. You can run commands without
activating the environment.

## Development

Run the same checks as CI.

```sh
uv sync --locked
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync pytest
```

Use `uv add` for runtime dependencies and `uv add --dev` for development tools.
Commit `pyproject.toml` and `uv.lock` together. The sync step fails if the
lockfile needs an update. Each check then reuses that environment.
