"""Check container-only behavior without requiring Docker for unit tests."""

from argparse import Namespace
from unittest.mock import Mock

import pytest

from castlestudio import auth, cli, dashboard, history, reports, sync


def test_container_binding_is_explicit(monkeypatch):
    server = Mock(server_port=8765)
    bind = Mock(return_value=server)
    monkeypatch.setattr(dashboard, "ThreadingHTTPServer", bind)
    monkeypatch.setattr(dashboard, "page", lambda args: b"html")
    monkeypatch.setattr(history, "active", lambda: "test")
    dashboard.make_server(
        Namespace(container_port=8765, demo=False, days=28, new_viewers_csv=None)
    )
    assert bind.call_args.args[0] == ("0.0.0.0", 8765)
    assert server.url.startswith("http://127.0.0.1:8765/")


@pytest.mark.parametrize("port", [0, -1, 65536])
def test_bad_port(port):
    with pytest.raises(reports.ReportError, match="port"):
        dashboard.make_server(Namespace(container_port=port))


def test_container_mode_requires_offline():
    with pytest.raises(reports.ReportError, match="--demo"):
        dashboard.make_server(Namespace(container_port=8765, live=True))
    with pytest.raises(reports.ReportError, match="sync"):
        dashboard.make_server(Namespace(container_port=8765, demo=False))


def test_daily_sync_intervals_and_retry(monkeypatch, capsys):
    run = Mock(side_effect=[None, auth.AuthError("Sign in again."), None])
    sleep = Mock(side_effect=[None, None, KeyboardInterrupt])
    monkeypatch.setattr(sync, "_once", run)
    monkeypatch.setattr(sync.time, "sleep", sleep)
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--daily"])
    assert exc.value.code == 130
    assert [c.args[0] for c in sleep.call_args_list] == [86400, 3600, 86400]
    assert "Retrying in one hour" in capsys.readouterr().err


@pytest.mark.parametrize("other", ["--full", "--clear"])
def test_daily_excludes_one_off_actions(other):
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--daily", other])
    assert exc.value.code == 2
