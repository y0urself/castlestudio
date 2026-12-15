# Channel and video analytics

[Sign in](../README.md#connect-your-youtube-channel) and check the channel
with `uv run castlestudio channel`. Use the same terminal for these commands.

```sh
uv run castlestudio analytics --days 28
uv run castlestudio analytics --type videos
uv run castlestudio analytics --type shorts
uv run castlestudio analytics --days 7 --limit 25
uv run castlestudio analytics --days 28 --channel-only
uv run castlestudio analytics --days 28 --end 2026-11-30
```

The default view starts with the channel total. Videos and Shorts each have
their own total and ranking by views. Use `--type videos` or `--type shorts`
for a single format. Use `--channel-only` to hide individual items.

CastleStudio uses YouTube's [creatorContentType](https://developers.google.com/youtube/analytics/dimensions#creatorContentType)
to keep regular videos, Shorts, live streams and unclassified content separate.
`--limit` applies to each format (default 10). YouTube's [top videos report](https://developers.google.com/youtube/analytics/channel_reports#top-videos)
returns up to 200 rows across all formats, so some lists can be shorter.
Separate queries supply channel and format totals for the full period.

If Analytics rejects a format breakdown with HTTP 400, the CLI shows the
rejected dimensions and metrics. It retries format totals by day and can
look up content types separately from the video ranking. If YouTube still
withholds the breakdown, the default view keeps the available metrics and
lists unmatched items under **Unclassified**.

If YouTube returns stats for an ID but no video title, look under **Title
unavailable**. The link can lead to a [community image post](https://support.google.com/youtube/thread/446107479)
with views in the Shorts feed. A missing title alone does not identify a post.
The row keeps its own metrics, even if the post links to another video.

Dates are inclusive and use Pacific time. The CLI checks the last 28 completed
days for the latest day YouTube reports for all three Analytics metrics. It
counts back from that date, so `--days 28` covers 28 days even when processing
[takes two or three days](https://developers.google.com/youtube/analytics/data_model).
Use `--end YYYY-MM-DD` to reproduce a period or to query older data.

| Column | Meaning |
| --- | --- |
| Views | Views reported by YouTube for this period. |
| Engaged | YouTube's [engagedViews](https://developers.google.com/youtube/analytics/metrics#engagedViews) count, including plays that continue past the first frame or start with a click or tap. |
| Watch h | Estimated minutes watched divided by 60, shown to two decimal places. |
| CTR | Thumbnail click-through rate from the [Reach report](#enable-thumbnail-ctr). |
| New CTR | CTR for new viewers from a [filtered Studio export](#import-ctr-for-new-viewers), if supplied. |

A dash means no value is available. A measured zero appears as `0` or `0.00%`.
The [Analytics API](https://developers.google.com/youtube/analytics/channel_reports)
provides the first three columns. They work without either CTR source.

## Enable thumbnail CTR

1. Enable the [YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com)
   in the same Google Cloud project as your OAuth client. This is a separate
   service from the YouTube Analytics API. The existing
   [Analytics scope](https://developers.google.com/youtube/reporting/v1/reference/rest/v1/jobs/create)
   covers the reporting job.
2. Run this command once for the signed-in channel.

   ```sh
   uv run castlestudio setup-ctr
   ```

   It reuses an active `channel_reach_basic_a1` job or asks YouTube to
   generate a daily report. Running `analytics` alone never creates a job.
3. Run `uv run castlestudio analytics --days 28` again when the files are
   available. YouTube can take up to 48 hours to deliver the first reports.
   It also generates [about 30 days of history](https://developers.google.com/youtube/reporting/v1/reports)
   over the first few days.

If `setup-ctr` returns HTTP 403, first check that the Reporting API is
enabled in the project that issued your desktop client ID. Allow a few
minutes for activation. Follow the CLI hint if Google reports missing
OAuth permissions or a quota limit. Once the daily job is scheduled,
run only `analytics` to read new files.

CastleStudio downloads the latest revision of each daily file in memory.
If the CTR column only shows dashes, read the message below the table.
With incomplete coverage the CLI reports the number of available days
and suggests a command for a continuous period when possible. It never
changes your dates automatically. YouTube retains regular reports for
60 days and historical files for 30 days.

CTR is weighted by thumbnail impressions across the period. For example,
100 impressions at 10% and 900 at 5% yield 5.50%. The channel calculation
includes videos outside the displayed ranking. A row with no impressions
has no CTR. This metric measures thumbnail clicks, not swipes in the Shorts feed.

Reach only supplies video IDs. CastleStudio matches them to Analytics content
types before applying the display limit. If any impressions cannot be assigned
unambiguously, the format totals show a dash for CTR. Channel and individual
rates remain available.

CastleStudio interprets Google's [thumbnail CTR field](https://developers.google.com/youtube/reporting/v1/reports/metrics)
as a percentage by default (`5.5` means 5.5%). If your report encodes 5.5% as
`0.055`, pass `--ctr-unit ratio`. Compare the first result with the same
period in Studio. This setting only applies to the Reporting API.

## Import CTR for new viewers

Neither [Reach report](https://developers.google.com/youtube/reporting/v1/reports/channel_reports)
breaks down impressions by new versus returning viewers. A returning viewer
can be unsubscribed, so subscription status cannot answer this question.

If YouTube Studio offers this combination for your channel, set the same dates
in [Advanced mode](https://support.google.com/youtube/answer/9717005), filter
to **New viewers**, break down by video and include **Impressions click-through
rate (%)**. Export the current view. Pass the extracted table CSV, not the ZIP
or the time series, and keep it outside the repository.

```sh
uv run castlestudio analytics --days 28 --end 2026-11-30 --new-viewers-csv "Table data.csv"
```

The file must already represent the same channel, dates and audience as
the table. The CLI cannot verify those filters. A general audience export
would give misleading values. If Studio does not expose the filtered metric,
leave this option out.

The reader accepts UTF-8 tables with comma or semicolon separators, English
`Content` or German `Inhalt` IDs and the corresponding CTR column. It also
accepts this two-column format with percentages and fictional values.

```csv
video_id,new_viewer_ctr_percent
Total,4.2
exampleID01,5.1
exampleID02,3.8
```

Rows match by video ID. The channel value requires an explicit `Total`,
`Gesamt` or `Insgesamt` row. Missing IDs and format totals show a dash.
The percentages alone cannot give an impression-weighted total for each
format. The CLI reads this file locally and never uploads it.
