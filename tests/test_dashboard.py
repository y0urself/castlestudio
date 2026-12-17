"""Exercise the local dashboard without Google credentials or a browser."""

import json
from argparse import Namespace
from contextlib import contextmanager
from datetime import date
from http.client import HTTPConnection
from threading import Thread
from urllib.parse import urlsplit

import pytest
from google.oauth2.credentials import Credentials

from castlestudio import auth, channel, cli, dashboard, reach, reports


@pytest.fixture
def options():
    return Namespace(
        days=7,
        start=None,
        end=date(2024, 1, 7),
        new_viewers_csv=None,
        ctr_unit="ratio",
        skin="standard",
        mode=None,
        demo=False,
    )


@contextmanager
def serve(options):
    with dashboard.make_server(options) as server:
        assert server.server_address[0] == "127.0.0.1"
        path = urlsplit(server.url).path
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()

        def request(name="", **headers):
            connection = HTTPConnection(*server.server_address, timeout=5)
            try:
                connection.request(
                    "GET",
                    name if name.startswith("/") else path + name,
                    headers=headers,
                )
                response = connection.getresponse()
                assert response.getheader("Cache-Control") == "no-store"
                return response.status, response.read().decode()
            finally:
                connection.close()

        try:
            yield request
        finally:
            server.shutdown()
            thread.join()


def test_offline_demo(options):
    options.demo = True
    with serve(options) as request:
        status, html = request()
        assert status == 200
        assert 'data-theme="castle"' in html and 'data-theme="standard"' in html
        assert (
            '<button data-mode="light"' in html and '<button data-mode="dark"' in html
        )
        assert "function sampleReport" in html
        assert "<!--" not in html
        assert request("7.json", **{"X-CastleStudio": "dashboard"})[0] == 404


def test_private_report_routes(options, monkeypatch):
    calls = []

    def fetch(days, args):
        calls.append(days)
        if days == 90:
            raise auth.AuthError("Sign in first.")
        return {"days": days, "start": "2024-01-01", "end": "2024-01-28", "items": []}

    monkeypatch.setattr(dashboard, "load_report", fetch)
    headers = {"X-CastleStudio": "dashboard"}
    with serve(options) as request:
        assert request("/")[0] == 404
        assert request(Host="example.org")[0] == 403
        assert request("28.json")[0] == 403
        assert request("1.json", **headers)[0] == 404
        assert "function sampleReport" not in request()[1]
        assert calls == []
        assert json.loads(request("28.json", **headers)[1])["days"] == 28
        status, body = request("90.json", **headers)
        assert status == 502 and json.loads(body)["error"] == "Sign in first."
        assert request("lifetime.json", **headers)[0] == 200
        assert calls == [28, 90, None]


def test_export_locks_range(options, tmp_path):
    options.new_viewers_csv = tmp_path / "studio.csv"
    with serve(options) as request:
        assert '"locked": true' in request()[1]
        assert request("28.json", **{"X-CastleStudio": "dashboard"})[0] == 404
        assert request("lifetime.json", **{"X-CastleStudio": "dashboard"})[0] == 404


@pytest.mark.parametrize(
    "args",
    [
        ["--demo", "--end", "2024-01-07"],
        ["--demo", "--new-viewers-csv", "test.csv"],
        ["--new-viewers-csv", "test.csv"],
        ["--days", "8"],
        ["--start", "2024-01-01"],
        ["--start", "2024-01-07", "--end", "2024-01-01"],
        ["--start", "2024-01-01", "--end", "2024-01-07", "--lifetime"],
        ["--start", "2024-01-01", "--end", "2024-01-07", "--days", "7"],
        ["--days", "7", "--lifetime"],
        ["--mode", "invalid"],
    ],
)
def test_bad_options(args):
    with pytest.raises(SystemExit) as exc:
        cli.main(["dashboard", *args])
    assert exc.value.code != 0


@pytest.mark.parametrize(
    "flags, skin, mode",
    [
        ([], "castle", "dark"),
        (["--skin", "standard"], "standard", "light"),
        (["--skin", "castle", "--mode", "light"], "castle", "light"),
        (["--skin", "standard", "--mode", "dark"], "standard", "dark"),
    ],
)
def test_initial_appearance(monkeypatch, flags, skin, mode):
    pages = []
    monkeypatch.setattr(
        dashboard, "run", lambda args: pages.append(dashboard.page(args))
    )
    cli.main(["dashboard", *flags])
    assert f'data-skin="{skin}" data-mode="{mode}"' in pages[0].decode()


@pytest.fixture
def fake_channel(monkeypatch):
    monkeypatch.setattr(
        auth, "get_credentials", lambda: Credentials(token="private-token")
    )
    info = channel.Channel("test-id", "Test channel", 100, 2, 1)
    monkeypatch.setattr(channel, "get_channel", lambda credentials: info)
    stats = reports.Stats(12, 4, 90, gained=3)
    report = reports.Report(
        stats,
        {"SHORTS": stats},
        {"SHORTS": [reports.Stats(12, 4, 90, "abc", 1)]},
        {"abc": "SHORTS"},
        False,
        [],
    )
    monkeypatch.setattr(reports, "statistics", lambda *args: report)
    return report


def test_custom_ranges(options, monkeypatch):
    calls = []

    def fetch(days, args, *, end=None):
        calls.append((days, end))
        return {"start": "2024-02-29", "end": "2024-02-29", "items": []}

    monkeypatch.setattr(dashboard, "load_report", fetch)
    headers = {"X-CastleStudio": "dashboard"}
    url = "custom.json?start=2024-02-29&end="
    with serve(options) as request:
        assert request(url + "2024-03-01")[0] == 403
        assert request(url + "2024-02-30", **headers)[0] == 400
        assert request(url + "2024-02-28", **headers)[0] == 400
        assert request(url + "9999-12-31", **headers)[0] == 400
        assert request(url + "2024-03-01&end=2024-03-02", **headers)[0] == 404
        assert not calls
        status, body = request(url + "2024-02-29", **headers)
        assert status == 200
        old = json.loads(body)["detailPath"]
        assert request(url + "2024-03-03", **headers)[0] == 200
        assert request(old + "sources.json", **headers)[0] == 404
        assert calls == [(1, date(2024, 2, 29)), (4, date(2024, 3, 3))]


def test_custom_export_lock(monkeypatch, options):
    commands = []
    monkeypatch.setattr(dashboard, "run", commands.append)
    cli.main(
        [
            "dashboard",
            "--start",
            "2024-01-02",
            "--end",
            "2024-01-05",
            "--new-viewers-csv",
            "test.csv",
        ]
    )
    custom = commands[0]
    assert custom.days == 4
    monkeypatch.setattr(
        dashboard,
        "load_report",
        lambda *args, **kwargs: {
            "start": "2024-01-02",
            "end": "2024-01-05",
            "items": [],
        },
    )
    headers = {"X-CastleStudio": "dashboard"}
    url = "custom.json?start=2024-01-02&end=2024-01-05"
    with serve(custom) as request:
        assert '"days": "custom"' in request()[1]
        assert request(url, **headers)[0] == 200
        assert request(url.replace("01-05", "01-06"), **headers)[0] == 404
        assert request("28.json", **headers)[0] == 404
    options.new_viewers_csv = custom.new_viewers_csv
    with serve(options) as request:
        assert request(url, **headers)[0] == 404


def test_lifetime_uses_pacific_dates_without_comparison(
    options, fake_channel, monkeypatch
):
    info = channel.Channel("test-id", "Test", 100, 2, 1, "2021-08-03T02:05:00Z")
    monkeypatch.setattr(channel, "get_channel", lambda credentials: info)
    expected = reports.Period(date(2021, 8, 2), options.end)
    calls = []

    def statistics(session, period, limit):
        calls.append(period)
        return fake_channel

    def query(session, period, **options):
        assert options == {"dimensions": "day"}
        calls.append(period)
        return []

    def details(session, period, *args):
        calls.append(period)
        return {}, reach.ThumbnailRates(), None

    monkeypatch.setattr(reports, "statistics", statistics)
    monkeypatch.setattr(reports, "_query", query)
    monkeypatch.setattr(dashboard.analytics, "details", details)
    result = dashboard.load_report(None, options)
    assert calls == [expected] * 3
    assert (result["start"], result["end"]) == ("2021-08-02", "2024-01-07")
    assert result["previous"] is None
    assert result["items"][0]["views"] == 12


@pytest.mark.parametrize(
    "published", [None, "bad", "2022-01-01", "2024-01-09T12:00:00Z"]
)
def test_unavailable_lifetime(published, options):
    with pytest.raises(reports.ReportError):
        reports.channel_lifetime(published, options.end)


def test_lifetime_export_lock(monkeypatch):
    commands = []
    monkeypatch.setattr(dashboard, "run", commands.append)
    cli.main(
        [
            "dashboard",
            "--lifetime",
            "--end",
            "2024-01-07",
            "--new-viewers-csv",
            "test.csv",
        ]
    )
    options = commands[0]
    assert options.days is None
    monkeypatch.setattr(
        dashboard,
        "load_report",
        lambda *args: {"start": "2024-01-07", "end": "2024-01-07", "items": []},
    )
    with serve(options) as request:
        assert '"days": "lifetime"' in request()[1]
        assert request("28.json", **{"X-CastleStudio": "dashboard"})[0] == 404
        assert request("lifetime.json", **{"X-CastleStudio": "dashboard"})[0] == 200


def test_report(options, fake_channel, tmp_path, monkeypatch):
    options.new_viewers_csv = tmp_path / "studio.csv"
    options.new_viewers_csv.write_text(
        "video_id,new_viewer_ctr_percent\ntotal,3.8\nabc,0\n"
    )
    monkeypatch.setattr(reports, "video_titles", lambda *args: {"abc": "A short"})
    rates = reach.ThumbnailRates({None: 5.2, "abc": 5.2}, {"SHORTS": 5.2})
    monkeypatch.setattr(reach, "thumbnail_ctr", lambda *args: rates)

    def query(session, period, **options):
        row = {"views": 0, "engagedViews": 0, "estimatedMinutesWatched": 0}
        if options:
            assert options == {"dimensions": "day"}
            return [dict(row, day="2024-01-01")]
        assert period == reports.Period(date(2023, 12, 25), date(2023, 12, 31))
        return [dict(row, views=10)]

    monkeypatch.setattr(reports, "_query", query)
    result = dashboard.load_report(7, options)
    assert result["total"] == {
        "views": 12,
        "engaged": 4,
        "hours": 1.5,
        "gained": 3,
        "perK": 250,
        "ctr": 5.2,
        "newCtr": 3.8,
    }
    assert result["items"][0]["perK"] == pytest.approx(1000 / 12)
    assert result["items"][0]["title"] == "A short"
    assert result["items"][0]["newCtr"] == 0
    assert result["formats"][0]["total"]["ctr"] == 5.2
    assert result["previous"]["views"] == 10
    assert result["daily"] == {"2024-01-01": {"views": 0, "engaged": 0, "hours": 0}}
    assert "private-token" not in json.dumps(result)


def test_partial_report(options, fake_channel, monkeypatch):
    def unavailable(*args, **kwargs):
        raise reports.ReportError("Unavailable")

    monkeypatch.setattr(reports, "_query", unavailable)
    monkeypatch.setattr(reports, "video_titles", unavailable)
    monkeypatch.setattr(reach, "thumbnail_ctr", unavailable)
    result = dashboard.load_report(7, options)
    assert result["items"][0]["views"] == 12
    assert result["daily"] == {}
    assert result["previous"] is None
    assert result["total"]["ctr"] is result["total"]["newCtr"] is None
    assert result["ctrMessage"] == "Unavailable"
    assert len(result["warnings"]) == 2


@pytest.mark.parametrize("day", ["invalid", "2024-01-01", "2024-01-08"])
def test_bad_daily_rows(options, monkeypatch, day):
    zero = {"views": 0, "engagedViews": 0, "estimatedMinutesWatched": 0}
    rows = [dict(zero, day="2024-01-01"), dict(zero, day=day)]
    monkeypatch.setattr(reports, "_query", lambda *args, **kwargs: rows)
    with pytest.raises(reports.ReportError):
        reports.daily_statistics(None, reports.Period(date(2024, 1, 1), options.end))


@pytest.mark.parametrize(
    "flags, unit", [([], "ratio"), (["--ctr-unit", "percent"], "percent")]
)
def test_dashboard_reach_unit(monkeypatch, flags, unit):
    commands = []
    monkeypatch.setattr(dashboard, "run", commands.append)
    cli.main(["dashboard", *flags])
    assert commands[0].ctr_unit == unit


def test_video_routes_are_bound_to_the_loaded_report(
    options, fake_channel, monkeypatch
):
    from castlestudio import insights

    def summary(days, args):
        return {
            "start": "2024-01-01",
            "end": "2024-01-07",
            "items": [
                {"id": "a", "kind": "SHORTS"},
                {"id": "b", "kind": "VIDEO_ON_DEMAND"},
                {"id": "p", "kind": "POSTS"},
            ],
        }

    calls = []

    def curve(session, period, video):
        calls.append((period, video))
        return [(0.01, 0.5)]

    def pending(session, period):
        raise reports.ReportError("End screens pending.")

    monkeypatch.setattr(dashboard, "load_report", summary)
    monkeypatch.setattr(reports, "retention", curve)
    monkeypatch.setattr(insights, "screens", pending)
    monkeypatch.setattr(
        insights, "sources", lambda session, period, unit: {"unit": unit}
    )
    monkeypatch.setattr(
        insights, "destinations", lambda session, period: {"a": {"b": 10}}
    )
    headers = {"X-CastleStudio": "dashboard"}
    with serve(options) as request:
        prefix = json.loads(request("7.json", **headers)[1])["detailPath"]
        route = prefix + "retention-1.json"
        assert not calls
        assert request(route)[0] == 403
        assert request(prefix + "retention-2.json", **headers)[0] == 404
        assert request(prefix + "retention-a.json", **headers)[0] == 404
        assert request(prefix + "screens.json", **headers)[0] == 502
        assert json.loads(request(prefix + "sources.json", **headers)[1]) == {
            "unit": "ratio"
        }
        assert json.loads(request(prefix + "destinations.json", **headers)[1]) == {
            "a": {"b": 10}
        }
        assert json.loads(request(route, **headers)[1]) == [[0.01, 0.5]]
        assert calls == [(reports.Period(date(2024, 1, 1), options.end), "b")]
        request("7.json", **headers)
        assert request(route, **headers)[0] == 404
        assert len(calls) == 1
