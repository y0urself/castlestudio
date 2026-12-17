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


def formats():
    return query(
        "creatorContentType views estimatedMinutesWatched engagedViews",
        ["SHORTS", 1500, 35, 510],
        ["VIDEO_ON_DEMAND", 1000, 100, 980],
    )


def ranking_responses(*rows):
    """Simulate two independent reports, each with its own column order."""
    return (
        query(
            "video views estimatedMinutesWatched engagedViews",
            *[
                [key, views, minutes, engaged]
                for key, _, views, engaged, minutes in rows
            ],
        ),
        query(
            "video creatorContentType views",
            *[[key, kind, views] for key, kind, views, _, _ in reversed(rows)],
        ),
    )


def top():
    return ranking_responses(
        ("example", "videoOnDemand", 200, 180, 30),
        ("no-title", "shorts", 15, 0, 0),
    )


def test_table_uses_separate_channel_total_and_matching_period(send, capsys, tmp_path):
    path = tmp_path / "new.csv"
    path.write_text("video_id,new_viewer_ctr_percent\nexample,3.8\nTotal,2.4\n")
    send.side_effect = [
        latest(),
        total(),
        formats(),
        *top(),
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
    for q in queries[:4]:
        assert q["ids"] == ["channel==MINE"]
        assert q["metrics"] == [
            "views,engagedViews,estimatedMinutesWatched,subscribersGained"
        ]
    assert queries[0]["dimensions"] == ["day"]
    for q in queries[1:5]:
        assert q["startDate"] == ["2025-02-11"]
        assert q["endDate"] == ["2025-03-10"]
    assert "dimensions" not in queries[1]
    assert queries[2]["dimensions"] == ["creatorContentType"]
    assert queries[3]["dimensions"] == ["video"]
    assert queries[3]["maxResults"] == ["200"]
    assert queries[3]["sort"] == ["-views"]
    assert queries[4]["dimensions"] == ["video,creatorContentType"]
    assert queries[4]["metrics"] == ["views"]
    assert queries[4]["filters"] == ["video==example,no-title"]
    assert queries[5]["id"] == ["example,no-title"]
    out, err = capsys.readouterr()
    assert "setup-ctr" in err
    text = " ".join(out.split())
    assert "Channel total 2,500 1,490 2.25 - 2.40%" in text
    assert "[red]Castle 200 180 0.50 - 3.80%" in text
    assert "Videos total 1,000 980 1.67 - -" in text
    assert "Shorts total 1,500 510 0.58 - -" in text
    assert (
        "Title unavailable Shorts https://www.youtube.com/watch?v=no-title 15 0 0.00 - -"
        in text
    )
    assert "test-token" not in out + err


def test_limit_and_ctr_are_independent_per_format(send, capsys, monkeypatch):
    ranked = ranking_responses(
        ["s1", "SHORTS", 500, 300, 20],
        ["s2", "SHORTS", 400, 180, 10],
        ["v1", "VIDEO_ON_DEMAND", 200, 190, 65],
        ["v2", "VIDEO_ON_DEMAND", 150, 100, 30],
    )
    titles = response(
        {
            "items": [
                {"id": "s1", "snippet": {"title": "First short"}},
                {"id": "v1", "snippet": {"title": "First video"}},
            ]
        }
    )
    send.side_effect = [latest(), total(), formats(), *ranked, titles]
    rates = Mock(
        return_value=reach.ThumbnailRates(
            {None: 5, "s1": 7, "v1": 2}, {"SHORTS": 6, "VIDEO_ON_DEMAND": 4}
        )
    )
    monkeypatch.setattr(reach, "thumbnail_ctr", rates)
    cli.main(["analytics", "--limit", "1"])
    assert parse_qs(urlsplit(send.call_args.args[0].url).query)["id"] == ["v1,s1"]
    assert rates.call_args.args[-1] == {
        "s1": "SHORTS",
        "s2": "SHORTS",
        "v1": "VIDEO_ON_DEMAND",
        "v2": "VIDEO_ON_DEMAND",
    }
    out = " ".join(capsys.readouterr().out.split())
    assert "Channel total 2,500 1,490 2.25 5.00%" in out
    assert "Videos total 1,000 980 1.67 4.00% - - First video 200 190 1.08 2.00%" in out
    assert "Shorts total 1,500 510 0.58 6.00% - - First short 500 300 0.33 7.00%" in out


@pytest.mark.parametrize(
    ("choice", "key", "label", "hidden"),
    [
        ("shorts", "no-title", "Shorts total", "Videos total"),
        ("videos", "example", "Videos total", "Shorts total"),
    ],
)
def test_select_format(choice, key, label, hidden, send, capsys):
    title = response({"items": [{"id": key, "snippet": {"title": "Selected"}}]})
    send.side_effect = [latest(), total(), formats(), *top(), title, response({})]
    cli.main(["analytics", "--type", choice])
    out = capsys.readouterr().out
    query = parse_qs(urlsplit(send.call_args_list[5].args[0].url).query)
    assert query["id"] == [key]
    assert label in out and "Selected" in out
    assert hidden not in out and "Channel total" not in out


@pytest.mark.parametrize("selection", [[], ["--type", "posts"]])
def test_posts_have_their_own_links_and_skip_video_metadata(selection, send, capsys):
    groups = query(
        "creatorContentType views engagedViews estimatedMinutesWatched",
        ["posts", 40, 20, 6],
        ["shorts", 90, 60, 10],
        ["videoOnDemand", 100, 95, 120],
    )
    ranking = ranking_responses(
        ("video1", "videoOnDemand", 100, 95, 120),
        ("short1", "shorts", 90, 60, 10),
        ("post1", "posts", 40, 20, 6),
    )
    titles = response(
        {
            "items": [
                {"id": "video1", "snippet": {"title": "First video"}},
                {"id": "short1", "snippet": {"title": "First short"}},
            ]
        }
    )
    send.side_effect = [
        latest(),
        total(),
        groups,
        *ranking,
        *([] if selection else [titles]),
        response({}),
    ]
    cli.main(["analytics", *selection])
    out, err = capsys.readouterr()
    assert (
        "Posts total 40 20 0.10 - - - https://www.youtube.com/watch?v=post1"
        in " ".join(out.split())
    )
    assert "Title unavailable" not in out and "HTTP 400" not in err
    if selection:
        assert "Videos total" not in out and "Shorts total" not in out
        assert not any(
            c.args[0].url.startswith(reports.VIDEOS) for c in send.call_args_list
        )
    else:
        assert (
            out.index("Videos total")
            < out.index("Shorts total")
            < out.index("Posts total")
        )
        assert parse_qs(urlsplit(send.call_args_list[5].args[0].url).query)["id"] == [
            "video1,short1"
        ]


def test_unclassified_and_live_content_stay_separate(send, capsys):
    groups = query(
        "creatorContentType views engagedViews estimatedMinutesWatched",
        ["UNSPECIFIED", 50, 20, 6],
        ["LIVE_STREAM", 300, 295, 900],
    )
    ranked = ranking_responses(
        ["live", "LIVE_STREAM", 300, 295, 900],
        ["unknown", "UNSPECIFIED", 50, 20, 6],
    )
    title = response({"items": [{"id": "live", "snippet": {"title": "Live build"}}]})
    send.side_effect = [latest(), total(), groups, *ranked, title, response({})]
    cli.main(["analytics"])
    out = " ".join(capsys.readouterr().out.split())
    assert "Videos total" not in out and "Shorts total" not in out
    assert "Live streams total 300 295 15.00 - - - Live build" in out
    assert "Unclassified total 50 20 0.10" in out
    assert (
        "Title unavailable Unclassified 50 20 0.10 - - - https://www.youtube.com/watch?v=unknown"
        in out
    )


def test_absent_format_does_not_invent_zeroes(send, capsys):
    send.side_effect = [latest(), total(), query("creatorContentType"), query("video")]
    cli.main(["analytics", "--type", "shorts"])
    assert "No analytics for shorts" in capsys.readouterr().out


def rejected():
    return response(
        {"error": {"message": "The query is not supported. test-token"}}, 400
    )


def test_rejected_format_total_uses_daily_rows(send, capsys):
    daily = query(
        "day creatorContentType views engagedViews estimatedMinutesWatched",
        ["2025-03-09", "SHORTS", 500, 300, 10],
        ["2025-03-10", "SHORTS", 1000, 210, 25],
        ["2025-03-10", "VIDEO_ON_DEMAND", 1000, 980, 100],
    )
    send.side_effect = [
        latest(),
        total(),
        rejected(),
        daily,
        *top(),
        response({}),
        response({}),
    ]
    cli.main(["analytics", "--days", "7", "--limit", "25"])
    out, err = capsys.readouterr()
    assert "Shorts total 1,500 510 0.58" in " ".join(out.split())
    assert "dimensions=creatorContentType" in err and "HTTP 400" in err
    assert "test-token" not in err


def test_ranking_joins_by_id_without_rejected_query(send, capsys):
    ranking = query(
        "video views engagedViews estimatedMinutesWatched",
        ["a", 900, 850, 90],
        ["b", 600, 300, 30],
    )
    labels = query(
        "video creatorContentType views",
        ["b", "SHORTS", 600],
        ["a", "VIDEO_ON_DEMAND", 900],
    )
    titles = response(
        {
            "items": [
                {"id": "a", "snippet": {"title": "First video"}},
                {"id": "b", "snippet": {"title": "First short"}},
            ]
        }
    )
    send.side_effect = [
        latest(),
        total(),
        formats(),
        ranking,
        labels,
        titles,
        response({}),
    ]
    cli.main(["analytics", "--days", "7", "--limit", "25"])
    out, err = capsys.readouterr()
    queries = [parse_qs(urlsplit(c.args[0].url).query) for c in send.call_args_list]
    assert queries[3]["dimensions"] == ["video"]
    assert queries[4]["filters"] == ["video==a,b"]
    assert queries[4]["metrics"] == ["views"]
    assert "sort" not in queries[4]
    assert all(
        q["startDate"] == ["2025-03-04"] and q["endDate"] == ["2025-03-10"]
        for q in queries[1:5]
    )
    assert "HTTP 400" not in err
    assert "test-token" not in err
    assert (
        out.index("Videos total")
        < out.index("First video")
        < out.index("Shorts total")
        < out.index("First short")
    )


def test_unavailable_format_breakdown_keeps_original_ranking(send, capsys):
    ranking = query(
        "video views engagedViews estimatedMinutesWatched", ["a", 200, 190, 30]
    )
    send.side_effect = [
        latest(),
        total(),
        rejected(),
        rejected(),
        ranking,
        rejected(),
        response({"items": [{"id": "a", "snippet": {"title": "Castle"}}]}),
        response({}),
    ]
    cli.main(["analytics", "--days", "7", "--limit", "25"])
    out, err = capsys.readouterr()
    assert "Channel total 2,500" in " ".join(out.split())
    assert "Unclassified Castle 200 190 0.50" in " ".join(out.split())
    assert "Videos total" not in out and "Shorts total" not in out
    assert "Format totals unavailable" in err and "filtered by video ID" in err
    assert "test-token" not in err


def test_rejected_core_query_names_the_request(send, capsys):
    send.side_effect = [rejected()]
    with pytest.raises(SystemExit) as exc:
        cli.main(["analytics", "--days", "7", "--limit", "25"])
    assert exc.value.code == 1
    _, err = capsys.readouterr()
    assert "dimensions=day" in err and "HTTP 400" in err
    assert "Unsupported query combination" in err
    assert "test-token" not in err
    assert send.call_count == 1


def test_custom_dates_include_both_days_across_dst(send, capsys):
    send.side_effect = [total(), formats(), *top(), response({})]
    cli.main(
        ["analytics", "--start", "2025-03-08", "--end", "2025-03-10", "--channel-only"]
    )
    assert "2025-03-08 to 2025-03-10  |  3 days" in capsys.readouterr().out
    for call in send.call_args_list[:-1]:
        assert "startDate=2025-03-08" in call.args[0].url
        assert "endDate=2025-03-10" in call.args[0].url


def test_reporting_denied_still_shows_channel_total(send, capsys):
    send.side_effect = [
        total(),
        formats(),
        *top(),
        response({"error": "test-token"}, 403),
    ]
    cli.main(["analytics", "--end", "2025-03-09", "--days", "1", "--channel-only"])
    out, err = capsys.readouterr()
    assert "2025-03-09 to 2025-03-09" in out
    assert "2,500" in out
    assert "Reporting API" in err and "test-token" not in err
    assert "Videos total" in out and "Shorts total" in out
    assert "example" not in out
    assert send.call_count == 5


def test_missing_job_explains_ctr_after_table(send, capsys, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "stderr", sys.stdout)
    send.side_effect = [total(), formats(), *top(), response({})]
    cli.main(["analytics", "--end", "2025-03-09", "--channel-only"])
    out = capsys.readouterr().out
    assert out.index("Channel total") < out.index("Thumbnail CTR unavailable")
    assert "uv run castlestudio setup-ctr" in out


def test_unavailable_titles_fall_back_to_links(send, capsys):
    send.side_effect = [
        latest(),
        total(),
        formats(),
        *top(),
        response({}, 403),
        response({}),
    ]
    cli.main(["analytics"])
    out, err = capsys.readouterr()
    assert "watch?v=example" in out and "watch?v=no-title" in out
    assert "Using video links" in err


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
        ["--start", "2025-03-09"],
        ["--start", "2025-03-09", "--end", "2025-03-08"],
        ["--start", "2025-03-09", "--end", "2025-03-12", "--days", "3"],
        ["--days", "-2"],
        ["--limit", "201"],
        ["--channel-only", "--limit", "2"],
        ["--type", "invalid"],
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
        ([latest(), total(), total()], "invalid Analytics content type"),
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


@pytest.mark.parametrize(
    ("field", "reason", "hint"),
    [
        ("details", "SERVICE_DISABLED", "library/youtubereporting.googleapis.com"),
        ("details", "ACCESS_TOKEN_SCOPE_INSUFFICIENT", "castlestudio auth login"),
        ("errors", "accessNotConfigured", "API is enabled"),
        ("errors", "quotaExceeded", "Quota or rate limit"),
        ("details", "RATE_LIMIT_EXCEEDED", "Quota or rate limit"),
        ("details", "test-token", "Access denied"),
    ],
)
def test_setup_explains_known_errors_without_raw_response(
    field, reason, hint, send, capsys
):
    send.return_value = response(
        {
            "error": {
                "message": "test-token",
                field: [{"reason": reason, "metadata": {"consumer": "test-token"}}],
            }
        },
        403,
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(["setup-ctr"])
    assert exc.value.code == 1
    _, err = capsys.readouterr()
    assert "HTTP 403" in err and "YouTube Reporting API" in err and hint in err
    assert "test-token" not in err
    assert send.call_count == 1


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
        formats(),
        *top(),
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
                b"20250309,example,200,0.065\n"
            ),
        ),
    ]
    cli.main(["analytics", "--end", "2025-03-09", "--days", "1", "--channel-only"])
    out, err = capsys.readouterr()
    assert not err
    assert "Channel total" in out and out.count("6.50%") == 2 and "2,500" in out


@pytest.mark.parametrize(
    ("options", "raw"),
    [([], "0.0526"), (["--ctr-unit", "percent"], "5.26")],
)
def test_daily_ctr_sample_and_percentage_output(send, capsys, tmp_path, options, raw):
    export = tmp_path / "new.csv"
    export.write_text("video_id,new_viewer_ctr_percent\nexample,3.8\n")
    daily = Mock(status_code=200)
    daily.content = (
        f"date,video_id,{reach.CTR},{reach.IMPRESSIONS}\n"
        "20250310,no-title,0,5000\n"
        f"20250310,example,{raw},5000\n"
    ).encode()
    file = {
        "startTime": "2025-03-10T07:00:00Z",
        "createTime": "2025-03-12T07:00:00Z",
        "downloadUrl": "https://youtubereporting.googleapis.com/v1/media/test",
    }
    send.side_effect = [
        total(),
        formats(),
        *top(),
        response({"items": [{"id": "example", "snippet": {"title": "Castle"}}]}),
        response({"jobs": [{"id": "test", "reportTypeId": reach.REACH}]}),
        response({"reports": [file]}),
        daily,
    ]
    cli.main(
        [
            "analytics",
            "--days",
            "1",
            "--end",
            "2025-03-10",
            "--show-raw-ctr",
            "--new-viewers-csv",
            str(export),
            *options,
        ]
    )
    out, err = capsys.readouterr()
    table = " ".join(out.split())
    assert "Castle 200 180 0.50 5.26% 3.80%" in table
    assert "Videos total 1,000 980 1.67 5.26%" in table
    assert "Channel total 2,500 1,490 2.25 2.63%" in table
    assert f"Daily Reach sample (2025-03-10): {raw!r} -> 5.26%" in err
    assert send.call_count == 8


def test_subscribers_follow_the_video_and_channel_views(send, capsys):
    send.side_effect = [
        latest(),
        query(
            "subscribersGained estimatedMinutesWatched views engagedViews",
            [10, 135, 2500, 1490],
        ),
        formats(),
        query(
            "video views subscribersGained engagedViews estimatedMinutesWatched",
            ["v", 200, 3, 120, 60],
        ),
        query("creatorContentType views", ["videoOnDemand", 200]),
        response({"items": [{"id": "v", "snippet": {"title": "Drawbridge"}}]}),
        response({}),
    ]
    cli.main(["analytics"])
    out = " ".join(capsys.readouterr().out.split())
    assert "Subs/1K" in out
    assert "Channel total 2,500 1,490 2.25 - - 4.00" in out
    assert "Drawbridge 200 120 1.00 - - 15.00" in out
