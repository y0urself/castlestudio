# CastleStudio

CastleStudio is a Python CLI for exploring YouTube channel analytics.
Sign in to see your channel name, ID, total views, subscribers and public
video count.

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
To disconnect, clear both the [Compose volume](docs/containers.md#storage)
if used and any native history (`uv run castlestudio sync --clear`).
Then [revoke access in Google](https://myaccount.google.com/connections)
and delete the local token file.

## Check your channel

After signing in, run the following command to see which channel you authorized
and fetch its current statistics.

```sh
uv run castlestudio channel
```

Example output with fictional data

```text
Channel: Example Builds
Channel ID: UCexample
Views: 1,234,567
Subscribers: 12,300 (rounded down by YouTube)
Public videos: 42
```

The command calls [channels.list](https://developers.google.com/youtube/data/reference/rest/v3/channels/list)
with `mine=true` using your saved login. If you see the wrong channel, run
`uv run castlestudio auth login` again and choose the intended channel.

YouTube [rounds subscriber counts down to three significant figures](https://developers.google.com/youtube/data/reference/rest/v3/channels#statistics.subscriberCount).
If YouTube omits the count, CastleStudio displays `unavailable`. Only public
videos count towards the video total.

## Compare video performance

```sh
uv run castlestudio analytics --days 28
```

See your channel total, then compare regular videos and Shorts in separate
sections with their own totals and top ten by views. Use `--type videos` or
`--type shorts` to focus on one format. The [analytics guide](docs/analytics.md)
covers engaged views, watch hours, thumbnail CTR and optional CSV data for
new viewers.

## Keep a local history

Run the optional setup commands once to enable the daily reports. They
reuse existing jobs. Then run `sync` regularly to update your local history.

```sh
uv run castlestudio setup-ctr
uv run castlestudio setup-insights
uv run castlestudio sync
uv run castlestudio dashboard
```

The first sync imports available daily Analytics data since channel creation
and the available files from the four Reporting jobs. It prints the database
size and coverage. Later syncs pick up new and corrected files. You can run
a sync while the dashboard is open, then refresh it.

After a successful sync, **analytics** and **dashboard** read SQLite by
default. Switching periods stays local. Use `--offline` to require a local
database or `--live` to query YouTube directly, including relative retention.
Before the first sync the default is live. See [local history](docs/history.md)
for storage, refresh, coverage and deletion.

## Run with Docker Compose

Sign in on the host. Compose runs its own first sync into a named Docker
volume. If you already imported data locally, you can
[copy the existing databases](docs/containers.md#reuse-native-history)
before starting the stack.

```sh
docker compose up -d --build
docker compose logs --tail 5 dashboard
```

Open the private link from the logs. Compose reuses the host login and
publishes the dashboard on `127.0.0.1:8765`. The `history` volume survives
`docker compose down`. Adding `-v` removes it.
See [Docker Compose](docs/containers.md) for Windows, Linux, alternate
ports and a demo without credentials.

## Open the dashboard

Try both skins offline with fictional data. This requires no Google account.

```sh
uv run castlestudio dashboard --demo
```

After signing in, run `uv run castlestudio dashboard` for your channel.
The dashboard opens in your browser and listens only on `127.0.0.1`.
Google credentials stay in Python. Use `--no-browser` to open the printed
URL yourself. Keep the terminal open and press Ctrl+C to stop the server.

Choose **Castle** or **Standard** and independently select **Light** or
**Dark** in the header. Castle starts dark and Standard starts light.
For example, start Castle in daylight or Standard in dark mode with

```sh
uv run castlestudio dashboard --skin castle --mode light
uv run castlestudio dashboard --skin standard --mode dark
```

Changing the appearance preserves filters and does not fetch another report.
When browser storage is available, both choices survive a reload at the same
address. Each server launch uses a new local URL.

Choose **7 days**, **28 days**, **90 days**, **Lifetime** or **Custom**. The same dates
apply to the cards, chart, Top content and video details. Fixed windows
and custom ranges compare against the preceding period of equal length.

Choose **Custom**, enter **From** and **To**, then select **Apply**. Both
dates are included and use Pacific time. Pick the same date twice for
a single day. You can also start with an exact range from the terminal.

```sh
uv run castlestudio dashboard --start 2026-12-01 --end 2026-12-10
uv run castlestudio analytics --start 2026-12-01 --end 2026-12-10
```

`uv run castlestudio dashboard --lifetime` starts at channel creation
(Pacific time) and ends on the latest available reporting day or `--end`.
A video's row covers its available history within that range. Lifetime has
no prior comparison. Missing days leave gaps in the chart. Thumbnail CTR
requires Reach reports for every day, even for Lifetime.

Filter the table by format to see its totals, then sort by any column
or search by title. Live rankings cover the top 200 items across formats.

Sort **Subs / 1K** to find videos that gained the most subscribers per
1,000 views. In live mode, select a title to inspect relative retention.
The arrow beside a title opens YouTube.

For **Compare CTR** and the end screen breakdown, enable the Reporting API
and run the following command once per channel. It reuses existing jobs.

```sh
uv run castlestudio setup-insights
```

See [video insights](docs/analytics.md#video-insights) for the three daily
reports, how to compare traffic sources and how to follow a series from
one video to the next. The offline demo includes all four metrics.

Changing the period or refreshing reloads the selected source. Switching
skins, sorting and filtering work locally. The dashboard reads existing Reach reports for
thumbnail CTR. See the [analytics guide](docs/analytics.md) for setup and
`--ctr-unit`. A dash means a value is unavailable.

For **New CTR**, export a Studio table filtered to new viewers and specify
its exact date range. This locks the range selector for the session.

```sh
uv run castlestudio dashboard --days 28 --end 2026-04-28 --new-viewers-csv new-viewers.csv
```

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
