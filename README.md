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

1. Create or select a project in the [Google Cloud console](https://console.cloud.google.com/).
   Enable [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com)
   and [YouTube Analytics API](https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com).
2. In [Google Auth Platform](https://console.cloud.google.com/auth/overview),
   configure the consent screen. For an external app in Testing, add the Google
   account that owns your channel as a test user under **Audience**.
3. Under **Data Access**, add the read-only scopes
   `https://www.googleapis.com/auth/youtube.readonly` and
   `https://www.googleapis.com/auth/yt-analytics.readonly`.
4. Under **Clients**, follow Google's instructions to
   [create an OAuth 2.0 client](https://developers.google.com/identity/protocols/oauth2/native-app#creatingcred)
   and select **Desktop app** as the application type.
   Download its JSON file and save it outside the repository as
   `~/.config/castlestudio/client_secret.json`. To use another location,
   pass `--client-secrets PATH` to `auth login`.

Sign in to let CastleStudio obtain the access and refresh tokens from Google.
You don't need to create a personal access token (PAT).

```sh
uv run castlestudio auth login
uv run castlestudio auth status
```

Choose the account and channel in your browser and grant both permissions.
On WSL, use `uv run castlestudio auth login --no-browser` to print a link
you can open in your Windows browser. The browser must be able to reach the
temporary callback on `127.0.0.1`. The login times out after five minutes.

CastleStudio keeps one login in `~/.config/castlestudio/token.json`.
This file contains an unencrypted refresh token. Keep both JSON files private.
On Linux and WSL the CLI creates the token file with mode `0600`.
Signing in again replaces it only after successful authorization.

`auth status` checks the saved credentials and refreshes an expiring access
token when necessary. It does not open a browser or query your channel.
It exits with code 1 if you need to sign in or a refresh fails.
For external apps in Testing, Google [expires refresh tokens after seven days](https://developers.google.com/identity/protocols/oauth2#expiration).
To disconnect, [revoke access in Google](https://myaccount.google.com/connections)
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

Choose 7, 28 or 90 days. The cards compare the channel
with the preceding period of equal length. Missing days leave gaps in the
chart. Filter the table by format to see its totals, then sort by any column
or search by title. The table covers the top 200 items across formats.

Sort **Subs / 1K** to find videos that gained the most subscribers per
1,000 views. Select a video title to inspect its relative retention curve.
The arrow beside a title opens YouTube.

For **Compare CTR** and the end screen breakdown, enable the Reporting API
and run the following command once per channel. It reuses existing jobs.

```sh
uv run castlestudio setup-insights
```

See [video insights](docs/analytics.md#video-insights) for the three daily
reports, how to compare traffic sources and how to follow a series from
one video to the next. The offline demo includes all four metrics.

Changing the period or refreshing fetches new data. Switching skins, sorting
and filtering work locally. The dashboard reads existing Reach reports for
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
