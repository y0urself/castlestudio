# Set up YouTube API access

CastleStudio is the OAuth client. You need a copy of this repository,
[uv](https://docs.astral.sh/uv/getting-started/installation/), a browser and
the Google account that owns the channel. You can skip the Google Cloud CLI,
API keys and personal access tokens.

Run the commands below from the repository root. Keep using the same
environment throughout. Windows and WSL have separate home directories.

- [Already have a desktop client JSON?](#save-the-client-file)
- [Already signed in?](#verify-the-channel)
- [Need thumbnail CTR?](#set-up-thumbnail-ctr)
- [Blocked or seeing the wrong channel?](#troubleshooting)

## Enable the YouTube APIs

1. Open the [Google Cloud console](https://console.cloud.google.com/) and
   select or create a project, for example `CastleStudio`. Note the project ID.
2. Open the Data and Analytics APIs below. For thumbnail click-through rate
   (CTR), also open the Reporting API. Check the project selector at the top
   **every time**. Use the same project for each API and the OAuth client.
3. Click **Enable** (Aktivieren) on each page. If you see **Manage**
   (Verwalten), that API is already enabled for the selected project.

| API | What CastleStudio uses it for |
| --- | --- |
| [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) | Channel identity, lifetime statistics and video titles |
| [YouTube Analytics API](https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com) | Views, engaged views and watch hours by period and content type |
| [YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com) | Optional daily Reach reports for thumbnail CTR |

Before continuing, check that the APIs you selected appear under
[Enabled APIs & services](https://console.cloud.google.com/apis/dashboard).
Signing in can succeed even if an API is disabled.

## Configure Google Auth Platform

These steps use an **External** app in **Testing**. If your project already
uses [Personal mode](https://support.google.com/cloud/answer/15549945), only
the account that created the app can sign in. Skip the test user step.

1. Open [Google Auth Platform](https://console.cloud.google.com/auth/overview)
   in the same project. For a new app, select **Get started**, enter
   `CastleStudio` and a support email, choose **External**, enter a contact
   email, review the terms and finish creating the app.
2. Under **Audience → Test users → Add users**, add the exact email address
   you will use to sign in and **save**. Check that the address appears in
   the list. For a Brand Account, use the Google account that manages it.
3. Under **Data Access → Add or remove scopes**, select both scopes below
   and save. If a scope is missing, check the enabled APIs first.

| Permission to grant | OAuth scope |
| --- | --- |
| View your YouTube account | `https://www.googleapis.com/auth/youtube.readonly` |
| View YouTube Analytics reports | `https://www.googleapis.com/auth/yt-analytics.readonly` |

## Create a desktop client

If you already downloaded a desktop client for this project, go to
[Save the client file](#save-the-client-file).

1. In [Clients](https://console.cloud.google.com/auth/clients), click
   **Create client**. Choose **Desktop app** (Desktopanwendung) and name
   it `CastleStudio`. Leave the AI agent option unchecked for this CLI.
2. Click **Create**, then **Download JSON** before closing the dialog.
   [Google only shows the full secret when you create it](https://support.google.com/cloud/answer/15549257).
   Keep the complete file private and outside the repository.

Google's [desktop OAuth instructions](https://developers.google.com/identity/protocols/oauth2/native-app#creatingcred)
explain how the browser returns control to the local application.

## Save the client file

Rename the download to `client_secret.json`. Choose **one** of the following
examples. Adjust the source path if your browser uses another download folder.

**Linux or macOS**

```sh
mkdir -p "$HOME/.config/castlestudio"
install -m 600 "$HOME/Downloads/client_secret.json" "$HOME/.config/castlestudio/client_secret.json"
```

**Windows PowerShell**

```powershell
New-Item -ItemType Directory -Force -Path "$HOME\.config\castlestudio" | Out-Null
Copy-Item -LiteralPath "$HOME\Downloads\client_secret.json" -Destination "$HOME\.config\castlestudio\client_secret.json"
```

**WSL with a Windows download**

Replace `WINDOWS_USER` with your Windows profile folder name.

```sh
mkdir -p "$HOME/.config/castlestudio"
install -m 600 "/mnt/c/Users/WINDOWS_USER/Downloads/client_secret.json" "$HOME/.config/castlestudio/client_secret.json"
```

You can also keep the file in another private location and pass
`--client-secrets "PATH"` to `auth login`. Remove any redundant download
after checking the copy.

## Sign in

On Linux, macOS or Windows, start the login from the repository root.

```sh
uv run castlestudio auth login
```

On WSL, use this command instead and open the printed URL in your Windows browser.

```sh
uv run castlestudio auth login --no-browser
```

1. Leave the command running. Complete the browser flow within **five minutes**.
2. Choose the Google account that owns the channel. For an app in Testing,
   use the test user from the previous step. If Google lists several
   channels, choose the one you want to inspect.
3. Check the app name and grant **both** YouTube permissions. Click **Continue**.
4. Look for `Signed in. YouTube credentials saved.` in your terminal.

## Verify the channel

```sh
uv run castlestudio auth status
```

Expect `YouTube credentials available.` This checks your saved credentials
and refreshes an expiring access token. It does not query YouTube or tell
you which channel you authorized.

If `uv run castlestudio --help` lists `channel`, verify the connection with
a live YouTube Data API request.

```sh
uv run castlestudio channel
```

Check the **Channel** and **Channel ID** lines. Switch to the intended channel
on YouTube and compare its ID in [Advanced settings](https://www.youtube.com/account_advanced).
A match confirms the channel even when two channels share a name.
This command only tests the Data API.

## Set up thumbnail CTR

The `analytics` and `setup-ctr` commands are part of
[PR #6](https://github.com/y0urself/castlestudio/pull/6). Check that
`uv run castlestudio --help` lists both commands in your checkout.

1. [Verify the channel](#verify-the-channel) before scheduling reports.
   Enable the [YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com)
   in the same project as your desktop client. If you already granted both
   permissions, the existing [Analytics scope](https://developers.google.com/youtube/reporting/v1/reference/rest/v1/jobs/create)
   covers this step.
2. Run the following command once per channel.

   ```sh
   uv run castlestudio setup-ctr
   ```

   `Daily Reach report scheduled.` confirms that YouTube accepted the job.
   If a job already exists, CastleStudio reuses it. You can close the terminal.
   YouTube generates the [first files within 48 hours](https://developers.google.com/youtube/reporting/v1/reports)
   and usually adds about 30 days of history over the first few days.
3. Use the following command to read the reports.

   ```sh
   uv run castlestudio analytics --days 28
   ```

   The table separates regular videos and Shorts. Add `--type videos` or
   `--type shorts` to see one format. Views, engaged views and watch hours
   work while YouTube prepares the Reach files.

**CTR** shows the share of thumbnail impressions that led to a click. A dash
means the value is unavailable. CastleStudio needs a file for every requested
day and at least one impression. Check the message below the table for
coverage and a suggested date range when fewer days are available.

**New CTR** is for new viewers. Google's [Reach reports](https://developers.google.com/youtube/reporting/v1/reports/channel_reports)
do not include this audience breakdown. This column requires a Studio CSV
already filtered to new viewers for the same dates (`--new-viewers-csv FILE`).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Google blocks sign-in or says the app is unverified | For External apps in Testing, check the signed-in email under **Audience → Test users** in the project that owns the desktop client. Save changes and start a fresh login. |
| Cannot read the client file | Check the filename, home directory and any extra `.json` extension. Use the complete **Desktop app** JSON. |
| WSL reports `Operation not supported` when opening a browser | Run `uv run castlestudio auth login --no-browser` and open the link manually. |
| `127.0.0.1` refuses the connection | Check that the CLI is still waiting. If it exited or timed out, restart login and use the **new** URL. The browser must reach the temporary local port. |
| Login succeeds but `channel` reports access denied (403) | Check [YouTube Data API v3](#enable-the-youtube-apis) in the project that issued the client JSON. After enabling it, wait a few minutes and retry `uv run castlestudio channel` with the saved login. |
| `analytics` reports a YouTube Analytics API 403 | Check the [Analytics API](#enable-the-youtube-apis) and both read permissions. |
| `setup-ctr` or `analytics` reports a YouTube Reporting API 403 | Check the [Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com) in the desktop client's project even if Analytics works. After enabling it, wait a few minutes and retry `uv run castlestudio setup-ctr`. If Google reports missing permissions, sign in again and grant both. For quota errors, check the project's API quotas. |
| CTR still shows dashes after setup | Check [report coverage](#set-up-thumbnail-ctr). A scheduled job can still have zero files. Run `analytics` again later. |
| The wrong channel appears | Follow [Switch channels](#switch-channels) below. |
| The saved login expires after a week | For these scopes, [External apps in Testing](https://support.google.com/cloud/answer/15549945) have a seven-day authorization lifetime. Run `auth login` again. |

### Switch channels

A single Google account can own multiple YouTube channels. Changing the active
channel on the YouTube website leaves CastleStudio's saved login unchanged.

1. [Switch channels in YouTube](https://support.google.com/youtube/answer/3046356)
   and confirm the intended channel is available to this account.
2. Repeat [Sign in](#sign-in). A private browser window can help you choose
   the right account. Select the intended channel when offered.
3. Run `uv run castlestudio channel` again and compare the IDs. A successful
   login replaces the previous one. You can leave the old token file in place.

If you never see a channel picker, check YouTube's
[default channel setting](https://support.google.com/youtube/answer/6019090).
Changing it can affect other apps. Access through a
[YouTube Studio invitation](https://support.google.com/youtube/answer/9481328)
alone does not grant API access.

## Keep credentials private

The downloaded `client_secret.json` identifies the desktop client. CastleStudio
writes your login to `~/.config/castlestudio/token.json`, including an
unencrypted refresh token. On Linux, macOS and WSL the CLI creates that file
with mode `0600`. Keep both files and login URLs out of Git, logs and screenshots.

To disconnect, [revoke the app's access](https://myaccount.google.com/connections)
and delete the local `token.json`.
