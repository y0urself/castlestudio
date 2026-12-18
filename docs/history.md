# Local YouTube history

A sync saves private channel analytics on this computer. The first run
can take a while. It reads the channel chosen at login and prints the
channel name, latest Analytics date, SQLite size and coverage per job.

```sh
uv run castlestudio channel
uv run castlestudio sync
uv run castlestudio analytics --offline --days 28
uv run castlestudio dashboard --offline
```

Run `sync` to collect new files once, or keep `sync --daily` running for
automatic updates. [Docker Compose](containers.md) starts this worker for
you. An existing dashboard reads a new SQLite snapshot on refresh.
Restart a dashboard opened before the first sync to switch it to local mode.
A **Local** badge identifies the source.

## What gets saved

- Daily Analytics totals for the channel, content formats and individual
  videos, including views, engaged views, watch minutes and subscribers
  gained. Ranking windows are split if they reach YouTube's top 200 limit.
  If a single day hits that limit, sync stops and keeps the previous
  Analytics snapshot. Channel totals come directly from YouTube.
- Video titles and the channel name. The channel creation timestamp
  determines the start of Lifetime in Pacific time.
- Compressed daily Reach, Reach combined, End screens and Traffic sources
  CSV data, including detailed source dimensions. These can contain private
  search terms. Actual disk use depends on the number of CSV rows.
  A report for a day with no activity can contain only a header.
  A missing report leaves that metric unavailable for the whole window.

Run `setup-ctr` and `setup-insights` once if jobs are missing. Sync only reads
existing jobs. [YouTube's file availability](https://developers.google.com/youtube/reporting/v1/reports)
limits the initial import. A new job usually covers the previous 30 days.
Historical files expire 30 days after generation and regular files after 60.
An expired file can still contribute to a local report if previously saved.

The first sync requests available Analytics history back to channel creation.
Subsequent syncs check the latest day and refresh the last seven saved days
plus new days when the Pacific date or the latest report advances. Daily
rounding can produce small differences from a live period total.
Use `uv run castlestudio sync --full` to recheck older Analytics and redownload
all still available files. Older archived files stay in place.

New Reporting files are discovered using
[`createdAfter`](https://developers.google.com/youtube/reporting/v1/reference/rest/v1/jobs.reports/list).
A new revision replaces the whole reporting day after validation. If a
download fails, retry `sync`. Completed files survive, and the cursor for
that job stays before the failed revision. Analytics updates are transactional.

## Query options

After syncing, the default source for `analytics` and `dashboard` is local.
Use `--offline` to prevent a live fallback when there is no history.
Both local modes read the saved login without refreshing it. Local queries
use the latest imported day unless you select an earlier end date.
The `channel` command still checks YouTube directly.

Use `dashboard --live` for relative audience retention. YouTube computes that
comparison for one video and a specific period. The daily files cannot
reconstruct it. New-viewer CTR still requires a matching Studio CSV.
Thumbnail CTR uses the original rates weighted by thumbnail impressions.

## Privacy and deletion

Native runs keep a SQLite database per channel and an active selection in
`~/.config/castlestudio/history/`. Set `CASTLESTUDIO_HISTORY_DIR` to an
absolute directory to override the location. [Compose](containers.md#storage)
uses a separate named volume with its own deletion procedure.

Files are local and unencrypted. Keep the directory private and out of shared
folders and container images. The database stores a fingerprint of the login.
Tokens remain in `token.json`.
Sign in again or switch channels, then run `sync` to verify the channel and
activate its own database.

Only keep history while you authorize its use. Sync verifies the channel
and refreshes video metadata. Inaccessible videos are removed from local
video rows and report files. Offline reads stop after 30 days without
verification. Run sync regularly for every channel you retain, or clear
unused history. See the [YouTube API data policies](https://developers.google.com/youtube/terms/developer-policies).

To delete **all channels' local history**, close running dashboards and run
the following command. Do this when revoking access. It works offline,
keeps the login and leaves YouTube jobs unchanged. Previously archived files
may no longer be downloadable.

```sh
uv run castlestudio sync --clear
```
