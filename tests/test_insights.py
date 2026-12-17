"""Simulate Analytics and daily Reporting files without using a Google account."""

import json
from datetime import date
from unittest.mock import Mock

import pytest

from castlestudio import insights, reach, reports

PERIOD = reports.Period(date(2026, 2, 1), date(2026, 2, 2))


def response(**payload):
    reply = Mock(status_code=200)
    reply.json.return_value = payload
    return reply


def daily(job, columns, first, second=""):
    session = Mock()
    files = [
        {
            "startTime": f"2026-02-0{day}T08:00:00Z",
            "createTime": "2026-02-03T08:00:00Z",
            "downloadUrl": f"https://youtubereporting.googleapis.com/v1/media/{day}",
        }
        for day in (1, 2)
    ]
    header = f"date,video_id,{columns}\n"
    session.get.side_effect = [
        response(jobs=[{"reportTypeId": job.report_type, "id": "job"}]),
        response(reports=files),
        *[
            Mock(status_code=200, content=(header + rows).encode())
            for rows in (first, second)
        ],
    ]
    return session


@pytest.mark.parametrize(
    "unit,first,second", [("ratio", 0.125, 0.01), ("percent", 12.5, 1)]
)
def test_sources_weight_devices_and_days_without_exposing_search_terms(
    unit, first, second
):
    session = daily(
        insights.REACH,
        "traffic_source_type,traffic_source_detail,video_thumbnail_impressions,video_thumbnail_impressions_ctr,device_type",
        f"20260201,v,5,private term,100,{first},1\n"
        f"20260201,v,3,what-to-watch,50,{second},1\n"
        "20260201,v,7,other,0,,2\n",
        f"20260202,v,5,another,900,{second},2\n"
        f"20260202,v,3,my-subscriptions,50,{first},2\n"
        "20260202,other,5,,7,0,1\n",
    )
    result = insights.sources(session, PERIOD, unit)
    assert result["v"] == {
        "5": {"impressions": 1000, "ctr": pytest.approx(2.15)},
        "3": {"impressions": 100, "ctr": 6.75},
        "what-to-watch": {"impressions": 50, "ctr": 1},
    }
    assert result["other"]["5"]["ctr"] == 0
    assert "private term" not in json.dumps(result)
    assert session.get.call_count == 4 and not session.post.called


def test_end_screens_use_counts_and_keep_non_video_elements_separate():
    session = daily(
        insights.SCREENS,
        "end_screen_element_type,end_screen_element_clicks,end_screen_element_impressions,end_screen_element_click_rate",
        "20260201,v,501,2,10,0.2\n20260201,v,505,0,100,0\n",
        "20260202,v,501,4,90,0.044\n20260202,a,501,0,0,\n",
    )
    assert insights.screens(session, PERIOD) == {
        "v": {
            "all": {"clicks": 6, "impressions": 200, "ctr": 3.0},
            "501": {"clicks": 6, "impressions": 100, "ctr": 6.0},
            "505": {"clicks": 0, "impressions": 100, "ctr": 0.0},
        }
    }


def test_follow_on_views_go_from_source_detail_to_watched_video():
    session = daily(
        insights.TRAFFIC,
        "traffic_source_type,traffic_source_detail,views",
        "20260201,b,20,a,6\n20260201,a,20,b,3\n20260201,b,7,a,999\n",
        "20260202,b,20,a,4\n20260202,b,20,,10\n20260202,c,20,a,2\n",
    )
    assert insights.destinations(session, PERIOD) == {
        "a": {"b": 10, "c": 2},
        "b": {"a": 3},
    }


@pytest.mark.parametrize(
    "bad",
    [
        "20260201,b,20,a,-1",
        "20260202,b,20,a,8",
        "20260201,b,20,a",
        "20260201,b,20,a,nan",
    ],
)
def test_bad_files_never_produce_a_partial_result(bad):
    session = daily(
        insights.TRAFFIC, "traffic_source_type,traffic_source_detail,views", bad + "\n"
    )
    with pytest.raises(reports.ReportError, match="Invalid daily"):
        insights.destinations(session, PERIOD)


def test_reports_do_not_schedule_jobs_on_read_or_use_incomplete_dates():
    session = Mock()
    session.get.side_effect = [
        response(jobs=[{"reportTypeId": reach.REACH, "id": "basic"}]),
        response(
            jobs=[{"reportTypeId": insights.SCREENS.report_type, "id": "screens"}]
        ),
        response(reports=[]),
    ]
    with pytest.raises(reports.ReportError, match="setup-insights"):
        insights.sources(session, PERIOD, "ratio")
    with pytest.raises(reports.ReportError, match="End screens reports cover 0/2"):
        insights.screens(session, PERIOD)
    session.post.assert_not_called()


def test_setup_reuses_active_job_and_creates_only_missing_reports():
    session = Mock()
    session.get.return_value = response(
        jobs=[{"reportTypeId": "channel_end_screens_a2", "id": "screens"}]
    )
    session.post.return_value = response(id="new")
    result = list(insights.setup(session))
    assert "already scheduled" in result[1]
    assert [c.kwargs["json"]["reportTypeId"] for c in session.post.call_args_list] == [
        "channel_reach_combined_a1",
        "channel_traffic_source_a3",
    ]


def retention(*rows):
    session = Mock()
    session.get.return_value = response(
        columnHeaders=[
            {"name": "relativeRetentionPerformance"},
            {"name": "elapsedVideoTimeRatio"},
        ],
        rows=rows,
    )
    result = reports.retention(session, PERIOD, "test_ID-123")
    assert session.get.call_args.kwargs["params"] == {
        "ids": "channel==MINE",
        "startDate": "2026-02-01",
        "endDate": "2026-02-02",
        "metrics": "relativeRetentionPerformance",
        "dimensions": "elapsedVideoTimeRatio",
        "filters": "video==test_ID-123",
    }
    return result


def test_relative_retention_keeps_the_native_scale_and_sorts_by_position():
    assert retention([0, 1], [0.84, 0.01], [0.5, 0.25]) == [
        (0.01, 0.84),
        (0.25, 0.5),
        (1, 0),
    ]
    assert retention(["0.5", "0.1"]) == [(0.1, 0.5)]
    assert retention() == []


@pytest.mark.parametrize(
    "rows", [[[1.1, 0.3]], [[0, -1]], [[float("nan"), 0.1]], [[0.8, 0.1], [0.9, 0.1]]]
)
def test_bad_retention(rows):
    with pytest.raises(reports.ReportError, match="retention"):
        retention(*rows)


def test_retention_rejects_multiple_videos():
    with pytest.raises(reports.ReportError, match="Invalid video"):
        reports.retention(None, PERIOD, "first,second")


@pytest.mark.parametrize(
    "views,gained,rate", [(0, 1, None), (50, 0, 0), (20, None, None), (200, 3, 15)]
)
def test_growth_uses_views_and_preserves_missing_values(views, gained, rate):
    assert reports.Stats(views, 5, 10, gained=gained).subs_per_thousand == rate
