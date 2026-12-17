# Channel and video analytics

[Sign in](../README.md#connect-your-youtube-channel) and check the channel
with `uv run castlestudio channel`. Use the same terminal for these commands.

```sh
uv run castlestudio analytics --days 28
uv run castlestudio analytics --type videos
uv run castlestudio analytics --type shorts
uv run castlestudio analytics --type posts
uv run castlestudio analytics --days 7 --limit 25
uv run castlestudio analytics --days 28 --channel-only
uv run castlestudio analytics --days 28 --end 2026-11-30
```

The default view starts with the channel total. Videos, Shorts and posts each
have a total and ranking by views. Use `--type videos`, `--type shorts` or `--type posts`
for a single format. Use `--channel-only` to hide individual items.

CastleStudio uses YouTube's [creatorContentType](https://developers.google.com/youtube/analytics/dimensions#creatorContentType)
to keep regular videos, Shorts, live streams and unclassified content separate.
`--limit` applies to each format (default 10). YouTube's [top videos report](https://developers.google.com/youtube/analytics/channel_reports#top-videos)
returns up to 200 rows across all formats, so some lists can be shorter.
Separate queries supply channel and format totals for the full period.

CastleStudio requests the ranking and content types separately and matches
them by ID. If Analytics rejects a format breakdown with HTTP 400, the CLI
shows the rejected dimensions and metrics. It retries format totals by day
and lists unmatched items under **Unclassified**.

[Community image posts](https://support.google.com/youtube/thread/446107479)
can earn views in the Shorts feed. When Analytics labels an item as a post,
the **Posts** section shows a link and the post's own metrics. Other items
without video titles appear under **Title unavailable**.

Dates are inclusive and use Pacific time. Live queries check the last 28 completed
days for the latest day YouTube reports for all requested Analytics metrics.
The CLI counts back from that date, so `--days 28` covers 28 days even when processing
[takes two or three days](https://developers.google.com/youtube/analytics/data_model).
Use `--end YYYY-MM-DD` to reproduce a period or to query older data.
For an exact range, replace `--days` with `--start YYYY-MM-DD` and supply
`--end`. For example, `--start 2026-12-01 --end 2026-12-10` covers ten days.
The dashboard's **Custom** button uses the same dates.

| Column | Meaning |
| --- | --- |
| Views | Views reported by YouTube for this period. |
| Engaged | YouTube's [engagedViews](https://developers.google.com/youtube/analytics/metrics#engagedViews) count, including plays that continue past the first frame or start with a click or tap. |
| Watch h | Estimated minutes watched divided by 60, shown to two decimal places. |
| CTR | Thumbnail click-through rate from the [Reach report](#enable-thumbnail-ctr). |
| New CTR | CTR for new viewers from a [filtered Studio export](#import-ctr-for-new-viewers), if supplied. |
| Subs/1K | Subscribers gained × 1,000 ÷ views. A video with 3 new subscriptions and 200 views shows 15.00. |

A dash means no value is available. A measured zero appears as `0` or `0.00%`.
The [Analytics API](https://developers.google.com/youtube/analytics/channel_reports)
provides views, engaged views, watch hours and subscribers. They work without either CTR source.

After `uv run castlestudio sync`, reports default to [local history](history.md).
The latest imported Analytics day anchors the date presets. Use `--live`
for a direct query or `--offline` to require local data.

## Video insights

Try `uv run castlestudio dashboard --demo` for a fictional example. For a live
channel, sign in and open `uv run castlestudio dashboard`. Two features work
with the Analytics API alone.

- Sort **Subs / 1K** in either direction. A video counts [subscriptions gained](https://developers.google.com/youtube/analytics/metrics#subscribersGained)
  on its watch page. Channel totals also include other surfaces. Unsubscribes
  are excluded. Compare the view counts alongside the rates, especially for
  new videos. Zero views leave the rate undefined.
- In live mode, select a title to load [relative audience retention](https://developers.google.com/youtube/analytics/metrics#relativeRetentionPerformance)
  for that video. Move across the curve or focus it and use the arrow keys.
  The horizontal axis tracks progress through the video. A score of 0.50
  is the median among similarly long videos at that point. A higher score
  means stronger retention. Read 0.60 as above the median. The share of
  viewers still watching is a separate metric.

### Compare sources and end screens

Enable the [YouTube Reporting API](https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com)
in your OAuth project. Run the setup command once, even if you previously
ran `setup-ctr` for overall thumbnail CTR.

```sh
uv run castlestudio setup-insights
uv run castlestudio dashboard --days 7
```

The setup command reuses active [reporting jobs](https://developers.google.com/youtube/reporting/v1/reports/channel_reports)
and creates missing ones. The dashboard only reads them. The first files
can take [up to 48 hours](https://developers.google.com/youtube/reporting/v1/reports).
Historical files arrive separately. Run `sync` again in local mode, then refresh the dashboard.

| Report | Dashboard |
| --- | --- |
| `channel_reach_combined_a1` | **Compare CTR** sorts videos by Search, Browse or Suggested CTR. Select a title to see impressions and other sources. Each rate is weighted by impressions across days and devices and uses the same `--ctr-unit` as overall CTR. |
| `channel_end_screens_a2` | **End CTR** divides total clicks by total end screen element impressions. A single playback can show several elements. Open a title to separate videos, playlists, subscribe buttons and other elements. |
| `channel_traffic_source_a3` | **Watched next via end screens** lists destination videos on this channel and their attributed views. Traffic type 20 identifies the selected video through `traffic_source_detail`, while `video_id` identifies the destination. A video outside the ranking can appear by ID. |

[Browse](https://support.google.com/youtube/answer/12220281) includes Home,
Subscriptions and other feeds. CastleStudio shows the [What to watch](https://developers.google.com/youtube/reporting/v1/reports/dimensions#traffic_source_type)
subset when present. The whole Browse rate cannot isolate Home.

To check whether viewers continued from episode 30 to 31, open episode 30
and look for episode 31 under **Watched next via end screens**. The count
measures attributed views. One person can account for multiple views, and
some clicks lead off the channel or to a subscription.

In live mode the dashboard loads only the reports you open and shares each successful
download across videos until refresh or a period change. Missing days leave
the affected report unavailable. Other reports remain usable. Try 7 or 28
days for bulk metrics because YouTube generally retains files for only
30 to 60 days. A 90-day range can still show subscriptions and retention.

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
run `sync` to archive new files or `analytics --live` to read them directly.

Live queries download the latest revision of each daily file in memory.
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
as a ratio by default. For example, `0.0526` means 5.26%. CastleStudio weights
the unrounded percentages by impressions and displays two decimal places.
If the file already uses percentage points (`5.26` for 5.26%), pass
`--ctr-unit percent`. This setting never changes a Studio export.

Run `uv run castlestudio analytics --show-raw-ctr` to check one original
daily CSV value alongside its conversion. This sample comes from a single
row before aggregation, so it can differ from the period total. The command
uses the same Reach downloads and prints no credentials or download URLs.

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
