"""Reach coverage, backfills, weighting and filtered Studio CSV imports."""

from datetime import date
from unittest.mock import Mock, call

import pytest

from castlestudio import reach
from castlestudio.reports import Period, ReportError

DAYS = Period(date(2026, 1, 1), date(2026, 1, 2))
MEDIA = "https://youtubereporting.googleapis.com/v1/media/"
JOB = {"reportTypeId": reach.REACH, "id": "test-job"}


def report(day, name, created="2026-01-03T08:00:00Z"):
    return {
        "startTime": f"2026-01-0{day}T08:00:00Z",
        "createTime": created,
        "downloadUrl": MEDIA + name,
    }


def data(**payload):
    response = Mock(status_code=200)
    response.json.return_value = payload
    return response


def csv_file(rows):
    columns = f"date,video_id,{reach.CTR},{reach.IMPRESSIONS}\n"
    return Mock(status_code=200, content=(columns + rows).encode("utf-8-sig"))


def test_uses_latest_daily_file_and_weights_by_impressions():
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(1, "old"), report(2, "day2")], nextPageToken="more"),
        data(
            reports=[
                report(1, "corrected", "2026-01-04T08:00:00Z"),
                report(3, "outside"),
            ]
        ),
        csv_file("20260101,a,10,100\n20260101,b,0,500\n"),
        csv_file("2026-01-02,a,5,900\n2026-01-02,,1,500\n2026-01-02,c,,0\n"),
    ]
    rates = reach.thumbnail_ctr(
        session, DAYS, "percent", {"a": "SHORTS", "b": "SHORTS"}
    )
    assert rates.by_video == {"a": 5.5, "b": 0.0, None: 3.0}
    assert not rates.by_type  # The empty video ID has impressions.
    assert session.get.call_args_list[-2:] == [
        call(MEDIA + "corrected", timeout=30, allow_redirects=False),
        call(MEDIA + "day2", timeout=30, allow_redirects=False),
    ]


@pytest.mark.parametrize("kind", ["SHORTS", "UNSPECIFIED", None])
def test_format_rates_require_a_complete_join(kind):
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(1, "day1"), report(2, "day2")]),
        csv_file("20260101,a,10,100\n20260101,b,5,900\n"),
        csv_file("20260102,c,2,1000\n"),
    ]
    mapping = {"a": "VIDEO_ON_DEMAND", "b": "VIDEO_ON_DEMAND"}
    if kind:
        mapping["c"] = kind
    rates = reach.thumbnail_ctr(session, DAYS, "percent", mapping)
    assert rates.by_video == {"a": 10, "b": 5, "c": 2, None: 3.75}
    if kind == "SHORTS":
        assert rates.by_type == {"VIDEO_ON_DEMAND": 5.5, "SHORTS": 2.0}
    else:
        assert not rates.by_type


def test_no_partial_rates_when_files_are_missing():
    session = Mock()
    session.get.side_effect = [data(jobs=[JOB]), data(reports=[report(1, "day1")])]
    with pytest.raises(ReportError, match="1/2 days.*--days 1 --end 2026-01-01"):
        reach.thumbnail_ctr(session, DAYS, "percent", {})
    assert session.get.call_count == 2


def test_pending_job_shows_processing_time():
    session = Mock()
    session.get.side_effect = [data(jobs=[JOB]), data(reports=[])]
    with pytest.raises(ReportError, match="0/2 days.*48 hours"):
        reach.thumbnail_ctr(session, DAYS, "percent", {})


def test_suggests_latest_complete_window_without_changing_requested_dates():
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(d, str(d)) for d in (6, 4, 1, 3, 2)]),
    ]
    period = Period(date(2026, 1, 4), date(2026, 1, 6))
    with pytest.raises(ReportError, match="2/3 days.*--days 3 --end 2026-01-04"):
        reach.thumbnail_ctr(session, period, "percent", {})
    assert session.get.call_count == 2


def test_ratio_and_header_only_day():
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(1, "day1"), report(2, "day2")]),
        csv_file(""),
        csv_file("20260102,a,0.0625,16\n"),
    ]
    assert reach.thumbnail_ctr(session, DAYS, "ratio", {}).by_video == {
        "a": 6.25,
        None: 6.25,
    }


@pytest.mark.parametrize(
    "bad_row",
    ["20260102,a,4,50", "20260101,a,101,50", "20260101,a,NaN,10", "20260101,a,0,-1"],
)
def test_malformed_reach_report(bad_row):
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(1, "day1"), report(2, "day2")]),
        csv_file(bad_row),
    ]
    with pytest.raises(ReportError, match="Invalid daily"):
        reach.thumbnail_ctr(session, DAYS, "percent", {})


def test_does_not_send_credentials_to_unexpected_hosts():
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(
            reports=[
                {**report(1, "day1"), "downloadUrl": "https://other.invalid/file"},
                report(2, "day2"),
            ]
        ),
    ]
    with pytest.raises(ReportError, match="Unexpected"):
        reach.thumbnail_ctr(session, DAYS, "percent", {})
    assert session.get.call_count == 2


@pytest.mark.parametrize(
    "table",
    [
        "Content,Video title,Impressions click-through rate (%)\nTotal,,4.5\na,Example,2\nb,Two,0\nc,Other,\n",
        "Inhalt;Klickrate der Impressionen (%)\nGesamt;4,5%\na;2\nb;0\nc;-\n",
    ],
)
def test_new_viewer_studio_export(tmp_path, table):
    path = tmp_path / "Table data.csv"
    path.write_text(table, encoding="utf-8-sig")
    assert reach.new_viewer_ctr(path) == {None: 4.5, "a": 2, "b": 0}


@pytest.mark.parametrize("values", ["a,5\na,5", "a,nan", "a,104", "a,", "a,-1"])
def test_invalid_or_empty_csv(tmp_path, values):
    path = tmp_path / "csv"
    path.write_text("video_id,new_viewer_ctr_percent\n" + values)
    with pytest.raises(ReportError):
        reach.new_viewer_ctr(path)
