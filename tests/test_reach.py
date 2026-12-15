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
    rates = reach.thumbnail_ctr(session, DAYS, "percent")
    assert rates == {"a": 5.5, "b": 0.0, None: 3.0}
    assert session.get.call_args_list[-2:] == [
        call(MEDIA + "corrected", timeout=30, allow_redirects=False),
        call(MEDIA + "day2", timeout=30, allow_redirects=False),
    ]


def test_no_partial_rates_when_files_are_missing():
    session = Mock()
    session.get.side_effect = [data(jobs=[JOB]), data(reports=[report(1, "day1")])]
    with pytest.raises(ReportError, match="1/2 days"):
        reach.thumbnail_ctr(session, DAYS, "percent")
    assert session.get.call_count == 2


def test_ratio_and_header_only_day():
    session = Mock()
    session.get.side_effect = [
        data(jobs=[JOB]),
        data(reports=[report(1, "day1"), report(2, "day2")]),
        csv_file(""),
        csv_file("20260102,a,0.0625,16\n"),
    ]
    assert reach.thumbnail_ctr(session, DAYS, "ratio") == {"a": 6.25, None: 6.25}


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
        reach.thumbnail_ctr(session, DAYS, "percent")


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
        reach.thumbnail_ctr(session, DAYS, "percent")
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
