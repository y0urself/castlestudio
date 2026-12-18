"""Exercise real SQLite files and the HTTP boundary with synthetic YouTube data."""

from argparse import Namespace
from datetime import timedelta
from unittest.mock import Mock

import pytest
from fake_youtube import YouTube, response
from google.auth.transport.requests import AuthorizedSession
from google.oauth2.credentials import Credentials

from castlestudio import auth, cli, dashboard, history, insights, reach, reports


@pytest.fixture
def yt(monkeypatch):
    monkeypatch.setenv("COLUMNS", "132")
    creds = Credentials(
        token="test-access",
        refresh_token="test-grant",
        client_id="test",
        client_secret="secret",
        token_uri="https://example.test",
        scopes=auth.SCOPES,
    )
    auth._save(creds)
    monkeypatch.setattr(auth, "get_credentials", lambda: creds)
    yt = YouTube()
    monkeypatch.setattr(AuthorizedSession, "send", yt.send)
    return yt


def options(end=None):
    return Namespace(
        days=28, end=end, new_viewers_csv=None, ctr_unit="ratio", offline=True
    )


def test_separate_history_directory(yt, monkeypatch, tmp_path):
    volume = tmp_path / "volume" / "history"
    monkeypatch.setenv("CASTLESTUDIO_HISTORY_DIR", str(volume))
    cli.main(["sync"])
    assert (volume / "active").is_file()
    assert len(list(volume.glob("*.sqlite3"))) == 1
    assert not (auth.TOKEN_FILE.parent / "history").exists()
    assert dashboard.load_report(None, options())["total"]["views"] == 200
    cli.main(["sync", "--clear"])
    assert not list(volume.iterdir())
    assert auth.TOKEN_FILE.is_file()


def test_reject_relative_history_directory(monkeypatch):
    monkeypatch.setenv("CASTLESTUDIO_HISTORY_DIR", "relative")
    with pytest.raises(reports.ReportError, match="absolute"):
        history.directory()


def test_local_dashboard_and_cli_without_google(yt, monkeypatch, capsys):
    cli.main(["sync"])
    assert len(yt.downloads) == 8
    db = next(history.directory().glob("*.sqlite3"))
    assert b"test-grant" not in db.read_bytes()
    assert b"test-access" not in db.read_bytes()
    monkeypatch.setattr(
        auth, "get_credentials", lambda: pytest.fail("Unexpected token refresh")
    )
    monkeypatch.setattr(
        AuthorizedSession, "send", lambda *a, **kw: pytest.fail("Network request")
    )
    result = dashboard.load_report(None, options())
    assert (
        result["total"]["views"] == 200
    )  # Never infer the channel from the video ranking.
    assert result["total"]["ctr"] == pytest.approx(2.8)
    assert result["total"]["hours"] == 3
    assert {i["kind"] for i in result["items"]} == {"SHORTS", "VIDEO_ON_DEMAND"}
    assert result["items"][0]["views"] == 60
    assert result["items"][0]["perK"] == pytest.approx(4000 / 60)
    assert dashboard.load_report(1, options(), end=yt.start)["total"]["ctr"] == 10
    assert dashboard.load_report(1, options())["previous"]["views"] == 100
    with history.session(options()) as local:
        detail = dashboard._detail_routes(result, "ratio")
        assert detail["sources"](local)["vid1"]["5"]["ctr"] == pytest.approx(2.8)
        assert detail["screens"](local)["vid1"]["all"]["ctr"] == 3
        assert detail["destinations"](local) == {"vid2": {"vid1": 14}}
        with pytest.raises(reports.ReportError, match="--live"):
            detail["retention-0"](local)
    cli.main(["analytics", "--start", str(yt.start), "--end", str(yt.end)])
    out, err = capsys.readouterr()
    assert "Local history" in err
    assert "Title vid1" in out and "2.80%" in out
    with pytest.raises(reports.ReportError, match="Local analytics end"):
        dashboard.load_report(1, options(), end=yt.end + timedelta(days=1))


def test_sync_idempotent_and_retries_replaced_files(yt):
    cli.main(["sync"])
    yt.analytics.clear()
    yt.downloads.clear()
    cli.main(["sync"])
    assert yt.downloads == []
    assert len(yt.analytics) == 1  # Latest available day only
    assert all(yt.cursors[-4:])
    yt.revision = 2
    yt.broken = True
    with pytest.raises(SystemExit):
        cli.main(["sync"])
    assert dashboard.load_report(2, options())["total"]["ctr"] == pytest.approx(2.8)
    yt.broken = False
    cli.main(["sync"])
    assert len(yt.downloads) == 2
    assert dashboard.load_report(2, options())["total"]["ctr"] == pytest.approx(3.8)
    yt.views = 72
    cli.main(["sync", "--full"])
    assert dashboard.load_report(2, options())["items"][0]["views"] == 144


def test_partial_history_does_not_invent_rates(yt):
    yt.missing = [yt.start]
    cli.main(["sync"])
    result = dashboard.load_report(2, options())
    assert result["total"]["ctr"] is None
    assert "1/2" in result["ctrMessage"] or "1 of 2" in result["ctrMessage"]
    assert dashboard.load_report(1, options())["total"]["ctr"] == 2
    yt.missing = []
    cli.main(["sync"])
    assert dashboard.load_report(2, options())["total"]["ctr"] == pytest.approx(2.8)


def test_selecting_another_channel_and_clearing_history(yt, monkeypatch):
    cli.main(["sync"])
    creds = auth.saved_credentials()
    other = Credentials(
        token="access",
        refresh_token="another",
        client_id=creds.client_id,
        client_secret=creds.client_secret,
        token_uri=creds.token_uri,
        scopes=auth.SCOPES,
    )
    auth._save(other)
    monkeypatch.setattr(auth, "get_credentials", lambda: other)
    with pytest.raises(reports.ReportError, match="login changed"):
        dashboard.load_report(2, options())
    yt.channel = "channel2"
    cli.main(["sync"])
    assert dashboard.load_report(2, options())["channel"] == "Test channel2"
    assert len(list(history.directory().glob("*.sqlite3"))) == 2
    cli.main(["sync", "--clear"])
    assert not list(history.directory().iterdir())
    assert auth.TOKEN_FILE.exists()
    with pytest.raises(reports.ReportError, match="No active"):
        dashboard.load_report(2, options())


def test_no_offline_access_after_30_days(yt, monkeypatch):
    cli.main(["sync"])
    expired = history.time.time() + history.MAX_AGE + 1
    monkeypatch.setattr(history.time, "time", lambda: expired)
    with pytest.raises(reports.ReportError, match="Revalidate"):
        dashboard.load_report(2, options())


def test_failure_keeps_previous_analytics(yt, monkeypatch):
    cli.main(["sync"])
    yt.views = 60

    def fail(*a):
        raise reports.ReportError("unavailable")

    monkeypatch.setattr(reports, "video_titles", fail)
    with pytest.raises(SystemExit):
        cli.main(["sync", "--full"])
    assert dashboard.load_report(2, options())["items"][0]["views"] == 60


def test_missing_token_and_offline_flag_never_trigger_login(monkeypatch):
    monkeypatch.setattr(
        auth, "get_credentials", lambda: pytest.fail("Unexpected login")
    )
    with pytest.raises(SystemExit):
        cli.main(["analytics", "--offline"])


def test_new_day_revisits_only_recent_analytics_and_downloads_four_files(yt):
    yt.start -= timedelta(days=27)
    yt.days = [yt.start + timedelta(days=n) for n in range(29)]
    cli.main(["sync"])
    old_end = yt.end
    yt.end += timedelta(days=1)
    yt.days.append(yt.end)
    yt.analytics.clear()
    yt.downloads.clear()
    yt.views = 44
    cli.main(["sync"])
    assert len(yt.downloads) == 4
    assert {q["startDate"] for q in yt.analytics[1:]} == {
        str(old_end - timedelta(days=6))
    }
    result = dashboard.load_report(None, options())
    assert result["total"]["views"] == 3000
    assert result["items"][0]["views"] == 22 * 30 + 8 * 44
    assert dashboard.load_report(1, options(), end=yt.start)["items"][0]["views"] == 30


def test_unavailable_video_removed_from_history_and_files(yt):
    cli.main(["sync"])
    yt.deleted.add("vid1")
    cli.main(["sync", "--full"])
    cli.main(["sync", "--full"])  # Reimporting files must not restore a deleted video.
    result = dashboard.load_report(2, options())
    assert [row["id"] for row in result["items"]] == ["vid2"]
    assert result["total"]["views"] == 200
    assert result["total"]["ctr"] is None
    with history.session(options()) as local:
        assert insights.destinations(local, reports.Period(yt.start, yt.end)) == {}


def test_live_bypasses_the_archive(yt):
    cli.main(["sync"])
    yt.views = 79
    args = options()
    args.offline = False
    args.live = True
    result = dashboard.load_report(1, args)
    assert result["localThrough"] is None
    assert result["items"][0]["views"] == 79
    assert dashboard.load_report(1, options())["items"][0]["views"] == 30


def test_rejected_video_group_falls_back_to_individual_days(yt, monkeypatch):
    query = yt.query

    def reject_multi(params):
        if params["dimensions"] == "day,video":
            reply = response({})
            reply.status_code = 400
            return reply
        return query(params)

    monkeypatch.setattr(yt, "query", reject_multi)
    cli.main(["sync"])
    assert {i["id"] for i in dashboard.load_report(2, options())["items"]} == set(
        yt.ids
    )


def test_pagination_preserves_revision_cursor():
    session = Mock()
    session.get.side_effect = [
        response({"reports": [], "nextPageToken": "next"}),
        response({"reports": [{"id": "ok"}]}),
    ]
    assert list(reach._pages(session, "url", "reports", createdAfter="stamp")) == [
        {"id": "ok"}
    ]
    assert session.get.call_args.kwargs["params"] == {
        "createdAfter": "stamp",
        "pageToken": "next",
    }


def test_rejected_format_totals_leave_channel_and_videos_available(yt, monkeypatch):
    query = yt.query

    def reject_formats(params):
        if params["dimensions"] == "day,creatorContentType":
            reply = response({})
            reply.status_code = 400
            return reply
        return query(params)

    monkeypatch.setattr(yt, "query", reject_formats)
    cli.main(["sync"])
    result = dashboard.load_report(2, options())
    assert result["total"]["views"] == 200
    assert len(result["items"]) == 2
    assert all(f["total"] is None for f in result["formats"])
    assert "Format totals unavailable" in result["warnings"][0]
