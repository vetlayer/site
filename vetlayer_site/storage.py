"""SQLite storage: reports (zlib-compressed JSON, 7 days), update signups and counts by day.

Nothing about a visitor is kept: no IP, no URL (its path can hold a key), no header and not even
the header name. A report row has the host name of the server that was checked, a timestamp, the
critical count and the report itself.
"""

import os
import re
import secrets
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

DAY = 86400
TTL_SECONDS = 7 * DAY
DEFAULT_MAX_BYTES = 300 * 1024 * 1024
MAX_REPORT_BYTES = 256 * 1024  # one report, compressed
ID_PATTERN = r"[A-Za-z0-9_-]{22}"  # secrets.token_urlsafe(16)
_ID = re.compile(ID_PATTERN)

SOURCES = ("visitor", "scanner", "owner")  # who caused a report to be stored
_SOURCE_COLUMN = (
    "source text not null default 'visitor' check (source in ('visitor', 'scanner', 'owner'))"
)

_SCHEMA = f"""
create table if not exists reports (
    id text primary key,
    host text not null,
    created integer not null,
    critical integer not null,
    report blob not null,
    {_SOURCE_COLUMN}
);
create index if not exists reports_created on reports (created);
create table if not exists updates (
    email text not null,
    host text not null,
    created integer not null,
    unique (email, host)
);
create table if not exists counts (
    day text not null,
    what text not null,
    n integer not null,
    primary key (day, what)
) without rowid;
"""


class ReportTooLarge(ValueError):
    """A single report is over the per-report cap (or the whole store's cap)."""


@dataclass(frozen=True)
class StoredReport:
    id: str
    host: str
    created: int
    critical: int
    report_json: str

    @property
    def expires(self) -> int:
        return self.created + TTL_SECONDS


def valid_email(text: object) -> bool:
    """A conservative check: at most 254 characters, one @, no spaces or control characters,
    a dot in the domain."""
    if not isinstance(text, str) or not 3 <= len(text) <= 254:
        return False
    if not text.isascii() or any(not c.isprintable() or c == " " for c in text):
        return False
    if text.count("@") != 1:
        return False
    local, domain = text.split("@")
    if not local or len(local) > 64 or "." not in domain:
        return False
    labels = domain.split(".")
    return all(labels) and len(labels[-1]) >= 2


class Storage:
    def __init__(
        self,
        path: Path,
        *,
        clock: Callable[[], float] = time.time,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_report_bytes: int = MAX_REPORT_BYTES,
        timeout_s: float = 2.0,
    ) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # The file holds email addresses: create it private, and make an older one private too.
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(path, 0o600)
        self._clock = clock
        self._max_bytes = max_bytes
        self._max_report_bytes = max_report_bytes
        self._lock = threading.Lock()
        self._timeout_s = timeout_s
        self._db = sqlite3.connect(
            path, timeout=timeout_s, check_same_thread=False, isolation_level=None
        )
        self._db.execute("pragma secure_delete = on")
        self._db.executescript(_SCHEMA)
        self._migrate()
        self.purge()

    def _migrate(self) -> None:
        """Bring an older file up to date, in one transaction.

        An older file has no source column: add it (its rows become visitor reports). The badge
        index covers only the rows a badge reads, so the query never opens a visitor row. It
        replaces the first badge index. Taking the write lock before the check means two
        processes opening an old file at once cannot both try to add the column.
        """
        self._db.execute("begin immediate")
        try:
            columns = [row[1] for row in self._db.execute("pragma table_info(reports)")]
            if "source" not in columns:
                self._db.execute(f"alter table reports add column {_SOURCE_COLUMN}")
            self._db.execute(
                "create index if not exists reports_badge on reports (host, created) "
                "where source in ('scanner', 'owner')"
            )
            self._db.execute("drop index if exists reports_host_created")
            self._db.execute("commit")
        except BaseException:
            self._db.execute("rollback")
            raise

    @contextmanager
    def _locked(self):
        """Hold the lock, waiting no longer than the database timeout.

        SQLite's own timeout starts only once this lock is held, so without a limit here a locked
        database makes every caller wait its turn for the full timeout, one after another.
        """
        if not self._lock.acquire(timeout=self._timeout_s):
            raise sqlite3.OperationalError("database is locked")
        try:
            yield
        finally:
            self._lock.release()

    def close(self) -> None:
        with self._locked():
            self._db.close()

    def _now(self) -> int:
        return int(self._clock())

    def ping(self) -> bool:
        try:
            with self._locked():
                # a read of a table: `select 1` never touches the file
                self._db.execute("select id from reports limit 1").fetchall()
                return True
        except sqlite3.Error:
            return False

    def _purge(self) -> int:
        cutoff = self._now() - TTL_SECONDS
        return self._db.execute("delete from reports where created <= ?", (cutoff,)).rowcount

    def purge(self) -> int:
        """Delete reports that are 7 days old or older; the number deleted."""
        with self._locked():
            return self._purge()

    def put(self, host: str, critical: int, report_json: str, source: str = "visitor") -> str:
        if not isinstance(source, str) or source not in SOURCES:
            raise ValueError("source must be one of visitor, scanner, owner")
        blob = zlib.compress(report_json.encode("utf-8"), 6)
        if len(blob) > min(self._max_report_bytes, self._max_bytes):
            raise ReportTooLarge("report too large to keep")
        report_id = secrets.token_urlsafe(16)
        with self._locked():
            self._purge()
            self._db.execute(
                "insert into reports (id, host, created, critical, report, source) "
                "values (?,?,?,?,?,?)",
                (report_id, host.lower(), self._now(), int(critical), blob, source),
            )
            self._trim()
        return report_id

    def _trim(self) -> None:
        """Delete reports until the stored bytes fit the cap: visitor reports first, oldest first.

        A visitor can store many reports, so they must not push out the reports a badge reads.
        """
        total = self._db.execute("select coalesce(sum(length(report)), 0) from reports").fetchone()[
            0
        ]
        if total <= self._max_bytes:
            return
        rows = self._db.execute(
            "select id, length(report) from reports order by source <> 'visitor', created, rowid"
        )
        doomed = []
        for rid, size in rows.fetchall():
            if total <= self._max_bytes:
                break
            doomed.append(rid)
            total -= size
        self._db.executemany("delete from reports where id = ?", [(r,) for r in doomed])

    def delete(self, report_id: str) -> None:
        with self._locked():
            self._db.execute("delete from reports where id = ?", (report_id,))

    def get(self, report_id: object) -> StoredReport | None:
        """The report, or None for an unknown, malformed or expired id (all alike)."""
        if not isinstance(report_id, str) or _ID.fullmatch(report_id) is None:
            return None
        with self._locked():
            row = self._db.execute(
                "select id, host, created, critical, report from reports where id = ?",
                (report_id,),
            ).fetchone()
        if row is None or row[2] + TTL_SECONDS <= self._now():
            return None
        try:
            text = zlib.decompress(row[4]).decode("utf-8")
        except (zlib.error, UnicodeDecodeError):
            text = ""  # unreadable: the caller treats an empty report as invalid and deletes it
        return StoredReport(row[0], row[1], row[2], row[3], text)

    def latest_critical(self, host: str) -> int | None:
        """The critical count of the newest unexpired scanner or owner report for a host.

        None when there is none. A visitor's report never counts, however new.

        Reads only the count, never the report. An expired row counts as none even before the
        purge deletes it (the same 7 days as get()). In the same second the later insert wins.
        """
        cutoff = self._now() - TTL_SECONDS
        with self._locked():
            row = self._db.execute(
                "select critical from reports where host = ? and created > ? "
                "and source in ('scanner', 'owner') "
                "order by created desc, rowid desc limit 1",
                (host.lower(), cutoff),
            ).fetchone()
        return None if row is None else int(row[0])

    def add_update(self, email: str, host: str) -> bool:
        """Remember an address for a host; False when the pair was already there."""
        with self._locked():
            cur = self._db.execute(
                "insert or ignore into updates (email, host, created) values (?,?,?)",
                (email.lower(), host.lower(), self._now()),
            )
            return cur.rowcount == 1

    def add_counts(self, rows: list[tuple[str, str, int]]) -> None:
        """Add to the counts of a day, all rows or none. They are never purged."""
        with self._locked():
            self._db.execute("begin immediate")
            try:
                self._db.executemany(
                    "insert into counts (day, what, n) values (?,?,?) "
                    "on conflict (day, what) do update set n = n + excluded.n",
                    rows,
                )
                self._db.execute("commit")
            except BaseException:
                self._db.execute("rollback")
                raise

    def count(self) -> int:
        with self._locked():
            return self._db.execute("select count(*) from reports").fetchone()[0]

    def update_count(self) -> int:
        with self._locked():
            return self._db.execute("select count(*) from updates").fetchone()[0]

    def total_bytes(self) -> int:
        with self._locked():
            return self._db.execute(
                "select coalesce(sum(length(report)), 0) from reports"
            ).fetchone()[0]
