"""Simulate authenticated calls to Analytics, Data and Reporting."""

import json
from datetime import date
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

from castlestudio import auth, cli, reach, reports


@pytest.fixture
def send(monkeypatch):
    monkeypatch.setattr(
        auth, "get_credentials", lambda: Credentials(token="test-token")
    )
    monkeypatch.setenv("COLUMNS", "108")
    monkeypatch.setenv("NO_COLOR", "1")
    transport = Mock()
    monkeypatch.setattr(AuthorizedSession, "send", transport)
    return transport


def response(payload, status=200):
    result = Mock(status_code=status)
    result.json.return_value = payload
    return result


def query(columns, *rows):
    return response(
        {
            "columnHeaders": [{"name": name} for name in columns.split()],
            "rows": rows,
        }
    )


def latest():
    return query(
        "day views engagedViews estimatedMinutesWatched",
        ["2025-03-10", 20, 12, 14],
        ["2025-03-09", 4, 3, 5],
    )


def total():
    return query("estimatedMinutesWatched views engagedViews", [135, 2500, 1490])


def top():
    return query(
        "video views estimatedMinutesWatched engagedViews",
        ["example", 200, 30, 180],
        ["no-title", 15, 0, 0],
    )


def test_table_uses_separate_channel_total_and_matching_period(send, capsys, tmp_path):
    path = tmp_path / "new.csv"
    path.write_text("video_id,new_viewer_ctr_percent\nexample,3.8\nTotal,2.4\n")
    send.side_effect = [
        latest(),
        total(),
        top(),
        response({"items": [{"id": "example", "snippet": {"title": "[red]Castle"}}]}),
        response({}),
    ]
    cli.main(
        ["analytics", "--days", "28", "--limit", "2", "--new-viewers-csv", str(path)]
    )
    calls = [c.args[0] for c in send.call_args_list]
    assert all(
        r.method == "GET" and r.headers["Authorization"] == "Bearer test-token"
        for r in calls
    )
    queries = [parse_qs(urlsplit(r.url).query) for r in calls]
    for q in queries[:3]:
        assert q["ids"] == ["channel==MINE"]
        assert q["metrics"] == ["views,engagedViews,estimatedMinutesWatched"]
    assert queries[0]["dimensions"] == ["day"]
    for q in queries[1:3]:
        assert q["startDate"] == ["2025-02-11"]
        assert q["endDate"] == ["2025-03-10"]
    assert "dimensions" not in queries[1]
    assert queries[2]["dimensions"] == ["video"]
    assert queries[2]["maxResults"] == ["2"]
    assert queries[2]["sort"] == ["-views"]
    assert queries[3]["id"] == ["example,no-title"]
    out, err = capsys.readouterr()
    assert "setup-ctr" in err
    text = " ".join(out.split())
    assert "Channel total 2,500 1,490 2.25 - 2.40%" in text
    assert "[red]Castle 200 180 0.50 - 3.80%" in text
    assert "no-title 15 0 0.00 - -" in text
    assert "test-token" not in out + err


def test_reporting_denied_still_shows_channel_total(send, capsys):
    send.side_effect = [total(), response({"error": "test-token"}, 403)]
    cli.main(["analytics", "--end", "2025-03-09", "--days", "1", "--channel-only"])
    out, err = capsys.readouterr()
    assert "2025-03-09 to 2025-03-09" in out
    assert "2,500" in out
    assert "Reporting API" in err and "test-token" not in err
    assert send.call_count == 2


def test_unavailable_titles_fall_back_to_ids(send, capsys):
    send.side_effect = [latest(), total(), top(), response({}, 403), response({})]
    cli.main(["analytics"])
    out, err = capsys.readouterr()
    assert "example" in out and "no-title" in out
    assert "Using video IDs" in err


def test_titles_are_batched():
    session = Mock()
    session.get.return_value = response({})
    reports.video_titles(session, [str(i) for i in range(101)])
    assert [
        len(call.kwargs["params"]["id"].split(","))
        for call in session.get.call_args_list
    ] == [50, 50, 1]


@pytest.mark.parametrize(
    "args",
    [
        ["--days", "0"],
        ["--days", "-2"],
        ["--limit", "201"],
        ["--channel-only", "--limit", "2"],
        ["--end", "not-a-date"],
    ],
)
def test_bad_options_do_not_call_google(args, send):
    with pytest.raises(SystemExit) as exc:
        cli.main(["analytics", *args])
    assert exc.value.code == 2
    send.assert_not_called()


@pytest.mark.parametrize(
    "responses, message",
    [
        ([response({"columnHeaders": []})], "no recent daily"),
        ([latest(), response({"columnHeaders": []})], "No channel analytics"),
        ([latest(), query("views", [0])], "invalid Analytics metrics"),
        ([response({"error": "test-token"}, 403)], "YouTube Analytics API"),
        ([response({}, 401)], "auth login"),
        ([TimeoutError("test-token")], "Cannot reach YouTube"),
    ],
)
def test_failed_queries_do_not_print_fake_zeros_or_secrets(
    send, capsys, responses, message
):
    send.side_effect = responses
    with pytest.raises(SystemExit) as exc:
        cli.main(["analytics"])
    assert exc.value.code == 1
    out, err = capsys.readouterr()
    assert not out
    assert message in err and "test-token" not in err


def test_no_silent_end_date_truncation(send, monkeypatch):
    from datetime import datetime

    clock = Mock()
    clock.now.return_value = datetime(2025, 3, 13, tzinfo=reports.PACIFIC)
    monkeypatch.setattr(reports, "datetime", clock)
    send.return_value = latest()
    with pytest.raises(reports.ReportError, match="only available through"):
        reports.report_period(
            AuthorizedSession(Credentials(token="test")), 28, date(2025, 3, 11)
        )


def test_setup_uses_explicit_post_only_once(send, capsys):

    send.side_effect = [response({}), response({"id": "one"})]
    cli.main(["setup-ctr"])
    posted = send.call_args.args[0]
    assert posted.method == "POST"
    assert posted.url == reach.JOBS
    assert json.loads(posted.body)["reportTypeId"] == "channel_reach_basic_a1"
    assert "48 hours" in capsys.readouterr().out


def test_setup_reuses_existing_job_across_pages(send, capsys):
    send.side_effect = [
        response(
            {
                "nextPageToken": "more",
                "jobs": [
                    {
                        "reportTypeId": reach.REACH,
                        "expireTime": "2024-01-01T00:00:00Z",
                        "id": "old",
                    }
                ],
            }
        ),
        response({"jobs": [{"reportTypeId": reach.REACH, "id": "one"}]}),
    ]
    cli.main(["setup-ctr"])
    assert "already scheduled" in capsys.readouterr().out
    assert all(c.args[0].method == "GET" for c in send.call_args_list)
    assert "pageToken=more" in send.call_args.args[0].url


def test_narrow_output_and_reach_when_available(send, capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "45")
    url = "https://youtubereporting.googleapis.com/v1/media/example"
    send.side_effect = [
        total(),
        response({"jobs": [{"reportTypeId": reach.REACH, "id": "test"}]}),
        response(
            {
                "reports": [
                    {
                        "startTime": "2025-03-09T08:00:00Z",
                        "createTime": "2025-03-12T08:00:00Z",
                        "downloadUrl": url,
                    }
                ]
            }
        ),
        Mock(
            status_code=200,
            content=(
                b"date,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
                b"20250309,video,200,6.5\n"
            ),
        ),
    ]
    cli.main(["analytics", "--end", "2025-03-09", "--days", "1", "--channel-only"])
    out, err = capsys.readouterr()
    assert not err
    assert "Channel total" in out and "6.50%" in out and "2,500" in out
