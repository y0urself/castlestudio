"""Aggregate optional daily reports for all videos in a single pass per report."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from castlestudio import reach, reports


@dataclass(frozen=True)
class DailyReport:
    report_type: str
    name: str
    columns: set[str]

    def rows(self, session, period):
        for _, row in reach.daily_rows(
            session, period, self.report_type, self.name, self.columns
        ):
            yield row


SOURCE = "traffic_source_type"
DETAIL = "traffic_source_detail"
ELEMENT = "end_screen_element_type"
CLICKS = "end_screen_element_clicks"
IMPRESSIONS = "end_screen_element_impressions"
REACH = DailyReport(
    "channel_reach_combined_a1",
    "Reach combined",
    {SOURCE, DETAIL, reach.IMPRESSIONS, reach.CTR},
)
SCREENS = DailyReport(
    "channel_end_screens_a2", "End screens", {ELEMENT, CLICKS, IMPRESSIONS}
)
TRAFFIC = DailyReport(
    "channel_traffic_source_a3", "Traffic sources", {SOURCE, DETAIL, "views"}
)


def setup(session) -> Iterator[str]:
    """Reuse existing jobs. A retry after partial setup only creates missing jobs."""
    for job in (REACH, SCREENS, TRAFFIC):
        yield reach.schedule(session, job.report_type, job.name)


def _count(value: str) -> int:
    if not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise reports.ReportError("Invalid daily report count.")
    return int(value)


def sources(session, period, unit: str) -> dict:
    """Keep the What to watch subset separate from the broader Browse total."""
    weights = defaultdict(float)
    counts = defaultdict(int)
    for row in REACH.rows(session, period):
        count, percent = reach.thumbnail_sample(row, unit)
        if not count or not row["video_id"]:
            continue
        source = str(_count(row[SOURCE] or "0"))
        groups = [source]
        if source == "3" and row[DETAIL] == "what-to-watch":
            groups.append("what-to-watch")
        for group in groups:
            key = row["video_id"], group
            counts[key] += count
            weights[key] += count * percent
    result = {}
    for (video, group), count in counts.items():
        result.setdefault(video, {})[group] = {
            "impressions": count,
            "ctr": weights[video, group] / count,
        }
    return result


def screens(session, period) -> dict:
    """The denominator is shown elements, including multiple elements per play."""
    clicks = defaultdict(int)
    impressions = defaultdict(int)
    for row in SCREENS.rows(session, period):
        if not row["video_id"]:
            continue
        shown = _count(row[IMPRESSIONS])
        clicked = _count(row[CLICKS])
        for group in ("all", str(_count(row[ELEMENT] or "0"))):
            key = row["video_id"], group
            impressions[key] += shown
            clicks[key] += clicked
    result = {}
    for (video, group), shown in impressions.items():
        if shown:
            clicked = clicks[video, group]
            result.setdefault(video, {})[group] = {
                "clicks": clicked,
                "impressions": shown,
                "ctr": 100 * clicked / shown,
            }
    return result


def destinations(session, period) -> dict:
    """Type 20 identifies the referring video, video_id the watched video."""
    result = {}
    for row in TRAFFIC.rows(session, period):
        if row[SOURCE] != "20":
            continue
        origin, target = row[DETAIL], row["video_id"]
        views = _count(row["views"])
        if origin and target and views:
            following = result.setdefault(origin, {})
            following[target] = following.get(target, 0) + views
    return result
