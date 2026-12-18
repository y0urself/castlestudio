"""Private per-channel SQLite history and local report queries."""

import hashlib
import os
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from google.auth.transport.requests import AuthorizedSession

from castlestudio import auth, reports

MAX_AGE = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS metrics (
    day TEXT NOT NULL, scope TEXT NOT NULL, item TEXT NOT NULL, kind TEXT NOT NULL,
    views INTEGER NOT NULL, engaged INTEGER NOT NULL, minutes INTEGER NOT NULL,
    gained INTEGER,
    PRIMARY KEY (day, scope, item)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS titles (video TEXT PRIMARY KEY, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pending (video TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS files (
    report TEXT NOT NULL, day TEXT NOT NULL, job TEXT NOT NULL,
    created TEXT NOT NULL, revision TEXT NOT NULL, payload BLOB NOT NULL,
    PRIMARY KEY (report, day)
) WITHOUT ROWID;
PRAGMA user_version=1;
"""


def directory() -> Path:
    location = os.environ.get("CASTLESTUDIO_HISTORY_DIR")
    if location:
        path = Path(location)
        if not path.is_absolute():
            raise reports.ReportError("CASTLESTUDIO_HISTORY_DIR must be absolute.")
        return path
    return auth.TOKEN_FILE.parent / "history"


def identity(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def add_options(parser):
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Query YouTube directly")
    mode.add_argument("--offline", action="store_true", help="Require a local sync")


def use_local(args) -> bool:
    return not getattr(args, "live", False) and (
        getattr(args, "offline", False) or (directory() / "active").is_file()
    )


@contextmanager
def database(path: Path, *, write=False):
    try:
        if write:
            path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            path.touch(mode=0o600, exist_ok=True)
        mode = "rw" if write else "ro"
        with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if write and version == 0:
                db.executescript(SCHEMA)
            elif version != 1:
                raise reports.ReportError("Unsupported local history version.")
            if not write:
                db.execute("BEGIN")  # One consistent snapshot for the whole report.
            yield db
    except (sqlite3.Error, OSError, UnicodeError) as exc:
        raise reports.ReportError(
            "Cannot access CastleStudio history. Check the local database."
        ) from exc


def activate(path: Path) -> None:
    with NamedTemporaryFile(dir=directory(), delete=False) as f:
        f.write(path.stem.encode())
    Path(f.name).replace(directory() / "active")


def clear():
    """Only remove CastleStudio databases. Keep the Google login intact."""
    root = directory()
    for path in root.glob("*.sqlite3"):
        if len(path.stem) == 64 and all(c in "0123456789abcdef" for c in path.stem):
            path.unlink()
    (root / "active").unlink(missing_ok=True)


class Live(AuthorizedSession):
    """Match the local reader using the existing YouTube queries."""

    def period(self, days, end):
        return reports.report_period(self, days, end)

    def daily(self, period):
        return reports.daily_statistics(self, period)

    def total(self, period):
        return reports.channel_total(self, period)

    def statistics(self, period, limit):
        return reports.statistics(self, period, limit)

    def titles(self, ids):
        return reports.video_titles(self, ids)


class Local:
    """Read the same report types as the YouTube backend."""

    def __init__(self, db):
        self.db = db
        meta = dict(db.execute("SELECT key,value FROM metadata"))
        if meta.get("grant") != identity(auth.saved_credentials().refresh_token):
            raise reports.ReportError(
                "The login changed. Run 'castlestudio sync' for this channel."
            )
        if time.time() - int(meta["verified"]) >= MAX_AGE:
            raise reports.ReportError(
                "Revalidate access to local history with 'castlestudio sync'."
            )
        self.title = meta["name"]
        self.published_at = meta["published"]
        self.latest = date.fromisoformat(meta["latest"])

    def period(self, days, end):
        if end and end > self.latest:
            raise reports.ReportError(
                f"Local analytics end on {self.latest}. Run 'castlestudio sync' or choose an earlier date."
            )
        return reports._window(end or self.latest, days)

    def daily(self, period):
        rows = self.db.execute(
            "SELECT day,views,engaged,minutes,gained FROM metrics "
            "WHERE scope='channel' AND day BETWEEN ? AND ? ORDER BY day",
            (period.start.isoformat(), period.end.isoformat()),
        )
        return {
            date.fromisoformat(day): reports.Stats(v, e, m, gained=g)
            for day, v, e, m, g in rows
        }

    def _totals(self, period, scope):
        rows = self.db.execute(
            """SELECT item, CASE WHEN MIN(kind)=MAX(kind) THEN MIN(kind) ELSE 'UNSPECIFIED' END,
               SUM(views),SUM(engaged),SUM(minutes),
               CASE WHEN COUNT(gained)=COUNT(*) THEN SUM(gained) END
               FROM metrics WHERE scope=? AND day BETWEEN ? AND ?
               GROUP BY item ORDER BY SUM(views) DESC, item""",
            (scope, period.start.isoformat(), period.end.isoformat()),
        )
        for item, kind, v, e, m, g in rows:
            yield kind, reports.Stats(v, e, m, item if scope == "video" else None, g)

    def total(self, period):
        row = next(self._totals(period, "channel"), None)
        if row is None:
            raise reports.ReportError(
                "No local analytics for this period. Run 'castlestudio sync'."
            )
        return row[1]

    def statistics(self, period, limit):
        kinds = {}
        videos = {}
        for kind, row in self._totals(period, "video"):
            kinds[row.video] = kind
            group = videos.setdefault(kind, [])
            if len(group) < limit:
                group.append(row)
        totals = dict(self._totals(period, "format"))
        warnings = []
        first = reports.channel_lifetime(self.published_at, self.latest).start
        expected = reports.Period(max(first, period.start), period.end).days
        count = self.db.execute(
            "SELECT count(*) FROM metrics WHERE scope='channel' AND day BETWEEN ? AND ?",
            (period.start.isoformat(), period.end.isoformat()),
        ).fetchone()[0]
        if 0 < count < expected:
            warnings.append(
                f"Daily analytics cover {count}/{expected} days. Totals include available days only."
            )
        # Do not present partial format totals alongside a complete channel total.
        missing = self.db.execute(
            """SELECT day FROM metrics WHERE scope='channel' AND views>0 AND day BETWEEN ? AND ?
               EXCEPT SELECT day FROM metrics WHERE scope='format' AND day BETWEEN ? AND ?
               LIMIT 1""",
            (period.start.isoformat(), period.end.isoformat()) * 2,
        ).fetchone()
        if not totals or missing:
            totals = {}
            warnings.append("Format totals unavailable for this period.")
        return reports.Report(
            self.total(period), totals, videos, kinds, False, warnings
        )

    def titles(self, ids):
        wanted = set(ids)
        return {
            v: t
            for v, t in self.db.execute("SELECT video,title FROM titles")
            if v in wanted
        }


def active() -> str:
    try:
        name = (directory() / "active").read_text(encoding="ascii")
    except (OSError, UnicodeError) as exc:
        raise reports.ReportError(
            "No active local history. Run 'castlestudio sync'."
        ) from exc
    if len(name) != 64 or any(c not in "0123456789abcdef" for c in name):
        raise reports.ReportError("Invalid history selection. Run 'castlestudio sync'.")
    return name


@contextmanager
def session(args):
    """Use a fresh read-only snapshot for every dashboard request."""
    if getattr(args, "command", None) in (
        "setup-ctr",
        "setup-insights",
    ) or not use_local(args):
        with Live(auth.get_credentials(), max_refresh_attempts=0) as live:
            yield live
        return
    name = active()
    if name != getattr(args, "history_id", name):
        raise reports.ReportError("The active channel changed. Restart the dashboard.")
    with database(directory() / (name + ".sqlite3")) as db:
        yield Local(db)
