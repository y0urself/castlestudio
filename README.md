# CastleStudio

CastleStudio is a Python CLI for exploring YouTube channel analytics.
You can sign in to Google and check your credentials. Channel reports are
planned for a later version.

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

## Connect your YouTube channel

Follow the [YouTube API setup guide](docs/youtube-api.md) to enable the APIs,
create a desktop OAuth client and sign in on Linux, macOS, Windows or WSL.

If you've already set up your client, run these commands from the repository root.

```sh
uv run castlestudio auth login
uv run castlestudio auth status
```

On WSL, use `uv run castlestudio auth login --no-browser` and open the printed
link in your Windows browser. See [troubleshooting](docs/youtube-api.md#troubleshooting)
if Google blocks access or you see the wrong channel.

CastleStudio stores one login in `~/.config/castlestudio/token.json`.
To disconnect, [revoke access in Google](https://myaccount.google.com/connections)
and delete the local token file.

## Development

Run the same checks as CI. Tests use temporary credentials and require no
Google account.

```sh
uv sync --locked
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync pytest
```

Use `uv add` for runtime dependencies and `uv add --dev` for development tools.
Commit `pyproject.toml` and `uv.lock` together. The sync step fails if the
lockfile needs an update. Each check then reuses that environment.
