import os
import re
import sqlite3
import zlib

import pytest

from vetlayer_site.storage import (
    DAY,
    ID_PATTERN,
    MAX_REPORT_BYTES,
    TTL_SECONDS,
    ReportTooLarge,
    Storage,
    valid_email,
)

REPORT = '{"server": "bikeshop", "summary": {"critical": 2}}'


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock)
    yield s
    s.close()


# ---------------------------------------------------------------- ids and lookups: refusals first


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "x",
        "a" * 21,
        "a" * 23,
        "a" * 22 + "\n",
        "../../etc/passwd" + "a" * 6,
        "a b" + "c" * 19,
        "é" * 22,
        "a" * 21 + "=",
        "a" * 21 + "%",
        "A" * 21 + "/",
        None,
        5,
    ],
)
def test_malformed_ids_are_not_found(store, bad):
    assert store.get(bad) is None  # type: ignore[arg-type]


def test_unknown_id_is_not_found(store):
    assert store.get("a" * 22) is None


def test_ids_are_22_url_safe_characters_and_unique(store):
    ids = {store.put("a.example", 0, REPORT) for _ in range(50)}
    assert len(ids) == 50
    assert all(re.fullmatch(ID_PATTERN, i) and len(i) == 22 for i in ids)


def test_a_report_is_never_served_at_or_after_expiry(store, clock):
    rid = store.put("a.example", 1, REPORT)
    clock.now += TTL_SECONDS - 1
    assert store.get(rid) is not None
    clock.now += 1  # exactly 7 days old
    assert store.get(rid) is None
    clock.now += DAY
    assert store.get(rid) is None


def test_expired_rows_are_deleted_by_purge_at_the_boundary(store, clock):
    old = store.put("a.example", 0, REPORT)
    clock.now += TTL_SECONDS - 1
    young = store.put("b.example", 0, REPORT)
    assert store.purge() == 0
    clock.now += 1
    assert store.purge() == 1
    assert store.count() == 1
    assert store.get(old) is None and store.get(young) is not None


def test_insert_purges_expired_reports(store, clock):
    store.put("a.example", 0, REPORT)
    clock.now += TTL_SECONDS
    store.put("b.example", 0, REPORT)
    assert store.count() == 1


def test_startup_purges_expired_reports(tmp_path, clock):
    first = Storage(tmp_path / "site.db", clock=clock)
    first.put("a.example", 0, REPORT)
    first.close()
    clock.now += TTL_SECONDS + 5
    second = Storage(tmp_path / "site.db", clock=clock)
    assert second.count() == 0
    second.close()


def test_size_cap_deletes_the_oldest_reports_first(tmp_path, clock):
    big = '{"pad": "' + "".join(chr(65 + (i * 7919) % 26) for i in range(4000)) + '"}'
    size = len(zlib.compress(big.encode()))
    store = Storage(tmp_path / "site.db", clock=clock, max_bytes=size * 3 + 10)
    ids = []
    for i in range(5):
        clock.now += 1
        ids.append(store.put(f"h{i}.example", 0, big))
    assert store.total_bytes() <= size * 3 + 10
    assert [store.get(i) is not None for i in ids] == [False, False, True, True, True]
    store.close()


def test_a_single_report_over_the_cap_is_refused(tmp_path, clock):
    store = Storage(tmp_path / "site.db", clock=clock, max_bytes=10)
    with pytest.raises(ReportTooLarge):
        store.put("a.example", 0, REPORT)
    assert store.count() == 0
    store.close()


def test_update_signups_survive_report_expiry_and_are_unique(store, clock):
    assert store.add_update("a@example.com", "x.example") is True
    assert store.add_update("a@example.com", "x.example") is False
    assert store.add_update("a@example.com", "y.example") is True
    clock.now += TTL_SECONDS * 10
    store.purge()
    assert store.update_count() == 2


def test_updates_are_case_insensitive_duplicates(store):
    assert store.add_update("A@Example.com", "x.example") is True
    assert store.add_update("a@example.COM", "x.example") is False


def test_ping(store):
    assert store.ping() is True
    store.close()
    assert store.ping() is False


# ---------------------------------------------------------------- what is kept


def test_round_trip_and_fields(store, clock):
    rid = store.put("Shop.Example", 3, REPORT)
    got = store.get(rid)
    assert got.report_json == REPORT
    assert got.host == "shop.example"
    assert got.critical == 3
    assert got.created == int(clock.now)
    assert got.expires == int(clock.now) + TTL_SECONDS


def test_the_report_is_stored_compressed(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock)
    rid = s.put("a.example", 0, REPORT)
    s.close()
    raw = sqlite3.connect(tmp_path / "site.db").execute("select report from reports").fetchone()[0]
    assert zlib.decompress(raw).decode() == REPORT
    assert rid


def test_tables_hold_only_the_documented_columns(store):
    cols = lambda t: [r[1] for r in store._db.execute(f"pragma table_info({t})")]  # noqa: E731
    assert cols("reports") == ["id", "host", "created", "critical", "report", "source"]
    assert cols("updates") == ["email", "host", "created"]
    tables = {r[0] for r in store._db.execute("select name from sqlite_master where type='table'")}
    assert cols("counts") == ["day", "what", "n"]
    assert tables == {"reports", "updates", "counts"}


def test_secure_delete_is_on(store):
    assert store._db.execute("pragma secure_delete").fetchone()[0] == 1


def test_deleted_report_bytes_do_not_stay_in_the_file(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock)
    marker = "MARKER-" + "q" * 40
    s.put("a.example", 0, f'{{"server": "{marker}"}}')
    clock.now += TTL_SECONDS
    s.purge()
    s.close()
    data = (tmp_path / "site.db").read_bytes()
    assert marker.encode() not in data
    assert b"a.example" not in data


# ---------------------------------------------------------------- email


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "a",
        "a@b",
        "@example.com",
        "a@",
        "a@@example.com",
        "a@b@example.com",
        "a b@example.com",
        "a@exa mple.com",
        "a@example.com ",
        " a@example.com",
        "a\n@example.com",
        "a@example.com\r\n",
        "a\x00@example.com",
        "a@.com",
        "a@example.",
        "a@example..com",
        "a@example",
        "a" * 250 + "@example.com",
        "a\u00a0@example.com",
        "a\t@example.com",
        None,
        5,
    ],
)
def test_bad_emails_are_refused(bad):
    assert valid_email(bad) is False  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "good",
    [
        "a@example.com",
        "first.last+tag@sub.example.co",
        "x@y.zz",
        "a" * 64 + "@" + "b" * 60 + ".com",
    ],
)
def test_good_emails_are_accepted(good):
    assert valid_email(good) is True


def test_email_length_limit_is_254():
    local = "a" * 64
    ok = local + "@" + "b" * (254 - 65 - 4) + ".com"
    assert len(ok) == 254 and valid_email(ok) is True
    assert valid_email(ok + "c") is False


# ---------------------------------------------------------------- one report is capped


def noise(n):
    import os

    return '{"server": "' + os.urandom(n // 2).hex() + '"}'


def test_the_report_cap_is_256_kib_compressed():
    assert MAX_REPORT_BYTES == 256 * 1024 == 262144


def hex_report(n):
    """A report of n random hex characters from a fixed seed: it compresses to about 0.57 n."""
    import random

    rng = random.Random(7)
    return '{"server": "' + "".join(rng.choices("0123456789abcdef", k=n)) + '"}'


def test_a_report_between_64_and_256_kib_compressed_is_stored_and_read_back(store):
    text = hex_report(300_000)
    size = len(zlib.compress(text.encode(), 6))
    assert 64 * 1024 < size < 256 * 1024
    rid = store.put("a.example", 0, text)
    assert store.get(rid).report_json == text


def test_a_report_of_exactly_the_cap_is_kept_and_one_byte_more_is_refused(tmp_path, clock):
    # The cap is set from the size itself: another zlib build compresses to another size.
    text = hex_report(20_000)
    size = len(zlib.compress(text.encode(), 6))
    exact = Storage(tmp_path / "exact.db", clock=clock, max_report_bytes=size)
    assert exact.get(exact.put("a.example", 0, text)).report_json == text
    exact.close()
    under = Storage(tmp_path / "under.db", clock=clock, max_report_bytes=size - 1)
    kept = under.put("a.example", 0, REPORT)
    with pytest.raises(ReportTooLarge):
        under.put("b.example", 0, text)
    assert under.count() == 1  # nothing stored and nothing evicted
    assert under.get(kept) is not None
    under.close()


def test_a_report_over_the_cap_raises_a_named_error_and_stores_nothing(store):
    with pytest.raises(ReportTooLarge):
        store.put("a.example", 0, noise(700_000))
    assert store.count() == 0


def test_a_report_just_under_the_cap_is_stored(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock, max_report_bytes=2000)
    ok = noise(1900)  # hex noise compresses to about half
    assert len(zlib.compress(ok.encode(), 6)) < 2000
    assert s.put("a.example", 0, ok)
    over = noise(5000)
    with pytest.raises(ReportTooLarge):
        s.put("a.example", 0, over)
    s.close()


def test_the_cap_is_on_the_compressed_size_not_the_json_size(store):
    huge_but_compressible = '{"pad": "' + "a" * 5_000_000 + '"}'
    assert store.put("a.example", 0, huge_but_compressible)


def test_a_report_larger_than_the_whole_store_is_the_same_named_error(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock, max_bytes=10)
    with pytest.raises(ReportTooLarge):
        s.put("a.example", 0, REPORT)
    s.close()


# ---------------------------------------------------------------- file, timeout, delete


def test_the_database_file_is_private_to_the_owner(tmp_path, clock):
    s = Storage(tmp_path / "data" / "site.db", clock=clock)
    s.put("a.example", 0, REPORT)
    s.close()
    assert (tmp_path / "data" / "site.db").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "data").stat().st_mode & 0o777 == 0o700


def test_an_existing_world_readable_file_is_made_private(tmp_path, clock):
    path = tmp_path / "site.db"
    path.write_bytes(b"")
    os.chmod(path, 0o644)
    Storage(path, clock=clock).close()
    assert path.stat().st_mode & 0o777 == 0o600


def test_default_lock_wait_is_two_seconds():
    import inspect

    assert inspect.signature(Storage).parameters["timeout_s"].default == 2.0


def test_a_locked_database_raises_after_the_timeout_not_five_seconds(tmp_path, clock):
    import time

    s = Storage(tmp_path / "site.db", clock=clock, timeout_s=0.2)
    blocker = sqlite3.connect(tmp_path / "site.db", isolation_level=None)
    blocker.execute("begin exclusive")
    started = time.monotonic()
    with pytest.raises(sqlite3.OperationalError):
        s.put("a.example", 0, REPORT)
    assert time.monotonic() - started < 2
    blocker.close()
    s.close()


def test_delete_removes_one_report(store):
    keep = store.put("a.example", 0, REPORT)
    gone = store.put("b.example", 0, REPORT)
    store.delete(gone)
    assert store.get(gone) is None and store.get(keep) is not None
    store.delete("not an id")  # no error


# ---------------------------------------------------------------- latest_critical (the badge)


def test_latest_critical_is_none_for_an_unknown_host(store):
    assert store.latest_critical("nobody.example") is None


def test_latest_critical_is_the_newest_report_of_that_host_only(store, clock):
    store.put("a.example", 5, REPORT, source="owner")
    clock.now += 10
    store.put("b.example", 9, REPORT, source="owner")
    clock.now += 10
    store.put("a.example", 2, REPORT, source="owner")
    assert store.latest_critical("a.example") == 2
    assert store.latest_critical("b.example") == 9


def test_latest_critical_zero_is_zero_not_none(store):
    store.put("a.example", 0, REPORT, source="owner")
    assert store.latest_critical("a.example") == 0


def test_latest_critical_same_second_later_insert_wins(store):
    store.put("a.example", 1, REPORT, source="owner")
    store.put("a.example", 4, REPORT, source="owner")
    store.put("a.example", 3, REPORT, source="owner")
    assert store.latest_critical("a.example") == 3


def test_latest_critical_ignores_an_expired_row_before_the_purge_runs(store, clock):
    store.put("a.example", 7, REPORT, source="owner")
    clock.now += TTL_SECONDS - 1
    assert store.latest_critical("a.example") == 7
    clock.now += 1  # exactly 7 days: gone, as for get()
    assert store.latest_critical("a.example") is None
    assert store.count() == 1  # still in the table: the lookup did not delete it


def test_latest_critical_falls_back_to_none_not_to_an_older_expired_report(store, clock):
    store.put("a.example", 7, REPORT, source="owner")
    clock.now += TTL_SECONDS - 5
    store.put("a.example", 1, REPORT, source="owner")
    clock.now += 4  # the first is expired, the second is not
    assert store.latest_critical("a.example") == 1


def test_latest_critical_does_not_read_the_report_blob(store, tmp_path):
    store.put("a.example", 3, REPORT, source="owner")
    store._db.execute("update reports set report = x'00ff'")  # not valid zlib
    assert store.latest_critical("a.example") == 3


def real_plan(store):
    """The query plan of the statement latest_critical really runs, captured with a trace."""
    statements = []
    store._db.set_trace_callback(statements.append)
    try:
        store.latest_critical("a.example")
    finally:
        store._db.set_trace_callback(None)
    select = [s for s in statements if s.lstrip().lower().startswith("select")]
    assert len(select) == 1, statements
    rows = store._db.execute("explain query plan " + select[0]).fetchall()
    return " | ".join(str(r[3]) for r in rows)


def assert_badge_plan(store):
    plan = real_plan(store)
    assert "reports_badge" in plan and "host=?" in plan and "created>?" in plan, plan
    assert "TEMP B-TREE" not in plan, plan
    assert "reports_host_created" not in plan


def test_the_real_query_uses_the_badge_index_with_no_sort(store):
    store.put("a.example", 1, REPORT, source="owner")
    assert_badge_plan(store)
    names = {r[1] for r in store._db.execute("pragma index_list(reports)")}
    assert "reports_badge" in names and "reports_host_created" not in names


def test_the_real_query_uses_the_badge_index_on_a_migrated_file_too(tmp_path, clock):
    path = tmp_path / "site.db"
    make_old_file(path, clock, with_old_index=True)
    s = Storage(path, clock=clock)
    try:
        names = {r[1] for r in s._db.execute("pragma index_list(reports)")}
        assert "reports_badge" in names and "reports_host_created" not in names
        assert_badge_plan(s)
    finally:
        s.close()


def test_the_badge_index_holds_only_counting_rows(store):
    sql = store._db.execute(
        "select sql from sqlite_master where name = 'reports_badge'"
    ).fetchone()[0]
    assert "(host, created)" in sql and "source in ('scanner', 'owner')" in sql


def make_old_file(path, clock, with_old_index=False):
    """A database file from before the badge: no source column; maybe the first badge index."""
    old = sqlite3.connect(path)
    old.executescript(
        """
        create table reports (id text primary key, host text not null, created integer not null,
            critical integer not null, report blob not null);
        create index reports_created on reports (created);
        create table updates (email text not null, host text not null, created integer not null,
            unique (email, host));
        """
    )
    if with_old_index:
        old.execute("create index reports_host_created on reports (host, created)")
    old.execute(
        "insert into reports values ('x', 'a.example', ?, 6, ?)",
        (int(clock.now), zlib.compress(b"{}")),
    )
    old.commit()
    old.close()


def test_an_existing_database_file_without_the_index_gets_it(tmp_path, clock):
    path = tmp_path / "site.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        create table reports (id text primary key, host text not null, created integer not null,
            critical integer not null, report blob not null);
        create index reports_created on reports (created);
        create table updates (email text not null, host text not null, created integer not null,
            unique (email, host));
        """
    )
    old.execute(
        "insert into reports values ('x', 'a.example', ?, 6, ?)",
        (int(clock.now), zlib.compress(b"{}")),
    )
    old.commit()
    old.close()
    s = Storage(path, clock=clock)
    try:
        names = {r[1] for r in s._db.execute("pragma index_list(reports)")}
        assert "reports_badge" in names
        assert s.latest_critical("a.example") is None  # a migrated row is a visitor row
        assert s._db.execute("select source from reports").fetchall() == [("visitor",)]
        s._db.execute("update reports set source = 'owner'")
        assert s.latest_critical("a.example") == 6
    finally:
        s.close()


# ---------------------------------------------------------------- the source of a report


@pytest.mark.parametrize(
    "bad", ["", "Owner", "owner ", "admin", "visitor;", "scanner,owner", "not visitor", None, 1]
)
def test_put_refuses_any_source_but_the_three(store, bad):
    with pytest.raises(ValueError):
        store.put("a.example", 1, REPORT, source=bad)
    assert store.count() == 0


def test_put_defaults_to_visitor_and_keeps_the_source(store):
    store.put("a.example", 1, REPORT)
    store.put("a.example", 1, REPORT, source="scanner")
    store.put("a.example", 1, REPORT, source="owner")
    rows = store._db.execute("select source from reports order by rowid").fetchall()
    assert rows == [("visitor",), ("scanner",), ("owner",)]


def test_visitor_reports_never_count(store, clock):
    store.put("a.example", 9, REPORT)
    assert store.latest_critical("a.example") is None


@pytest.mark.parametrize("source", ["scanner", "owner"])
def test_scanner_and_owner_reports_count(store, source):
    store.put("a.example", 4, REPORT, source=source)
    assert store.latest_critical("a.example") == 4


def test_a_newer_visitor_report_does_not_hide_an_older_counting_one(store, clock):
    store.put("a.example", 5, REPORT, source="owner")
    clock.now += 10
    store.put("a.example", 9, REPORT)  # visitor
    clock.now += 10
    store.put("a.example", 7, REPORT, source="scanner")
    clock.now += 10
    store.put("a.example", 0, REPORT)  # visitor
    assert store.latest_critical("a.example") == 7


def test_the_query_names_the_sources_it_counts(store):
    statements = []
    store._db.set_trace_callback(statements.append)
    store.latest_critical("a.example")
    store._db.set_trace_callback(None)
    select = [s for s in statements if s.lstrip().lower().startswith("select")][0]
    assert "source in ('scanner', 'owner')" in select
    assert "visitor" not in select and "<>" not in select and "!=" not in select


def test_the_source_column_is_added_to_an_old_file_and_its_rows_become_visitor(tmp_path, clock):
    path = tmp_path / "site.db"
    old = sqlite3.connect(path)
    old.executescript(
        """
        create table reports (id text primary key, host text not null, created integer not null,
            critical integer not null, report blob not null);
        create table updates (email text not null, host text not null, created integer not null,
            unique (email, host));
        """
    )
    for n in range(3):
        old.execute(
            "insert into reports values (?, 'a.example', ?, ?, ?)",
            (f"id{n}", int(clock.now) + n, n, zlib.compress(b"{}")),
        )
    old.commit()
    old.close()
    for _ in range(2):  # opening it again changes nothing
        s = Storage(path, clock=clock)
        try:
            cols = [r[1] for r in s._db.execute("pragma table_info(reports)")]
            assert cols == ["id", "host", "created", "critical", "report", "source"]
            sources = s._db.execute("select source from reports").fetchall()
            assert sources == [("visitor",)] * 3
            assert s.count() == 3
            assert s.latest_critical("a.example") is None
        finally:
            s.close()


def test_a_new_database_has_the_same_columns_as_a_migrated_one(store):
    cols = [r[1] for r in store._db.execute("pragma table_info(reports)")]
    assert cols == ["id", "host", "created", "critical", "report", "source"]


# ---------------------------------------------------------------- the size cap: visitors go first


def noisy(n=1500):
    return '{"x": "' + os.urandom(n).hex() + '"}'  # does not compress much


def test_the_size_cap_deletes_visitor_reports_first_and_keeps_an_owner_report(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock, max_bytes=9000, max_report_bytes=9000)
    try:
        owner = s.put("a.example", 4, noisy(), source="owner")
        scanner = s.put("a.example", 2, noisy(), source="scanner")
        for _ in range(30):
            clock.now += 1
            s.put("a.example", 0, noisy())  # many later visitor reports
        assert s.total_bytes() <= 9000
        assert s.get(owner) is not None and s.get(scanner) is not None
        assert s.latest_critical("a.example") == 2  # the newer of the two counting reports
        assert s.count() < 32  # the cap really removed rows
    finally:
        s.close()


def test_visitor_reports_are_deleted_oldest_first(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock, max_bytes=9000, max_report_bytes=9000)
    try:
        ids = []
        for _ in range(12):
            clock.now += 1
            ids.append(s.put("a.example", 0, noisy()))
        gone = [i for i in ids if s.get(i) is None]
        assert gone and gone == ids[: len(gone)]
    finally:
        s.close()


def test_when_only_counting_reports_remain_the_oldest_goes(tmp_path, clock):
    s = Storage(tmp_path / "site.db", clock=clock, max_bytes=5000, max_report_bytes=5000)
    try:
        first = s.put("a.example", 1, noisy(), source="owner")
        clock.now += 1
        second = s.put("a.example", 2, noisy(), source="owner")
        clock.now += 1
        third = s.put("a.example", 3, noisy(), source="owner")
        assert s.get(first) is None and s.get(second) is not None and s.get(third) is not None
    finally:
        s.close()


# ---------------------------------------------------------------- two processes migrating at once


class PausingConnection:
    """The first connection pauses right after it looks at the table's columns, so a second one
    can open the same old file in between: the check and the alter must be one step."""

    def __init__(self, real, paused, release):
        self._real, self._paused, self._release = real, paused, release

    def __getattr__(self, name):
        return getattr(self._real, name)

    def execute(self, sql, *args):
        result = self._real.execute(sql, *args)
        if sql.strip().lower().startswith("pragma table_info(reports)"):
            rows = result.fetchall()
            self._paused.set()
            self._release.wait(10)
            return _Rows(rows)
        return result


class _Rows(list):
    def fetchall(self):
        return list(self)


def test_two_openers_of_an_old_file_cannot_fail_with_a_duplicate_column(
    tmp_path, clock, monkeypatch
):
    import threading

    path = tmp_path / "site.db"
    make_old_file(path, clock)
    paused, release = threading.Event(), threading.Event()
    real_connect = sqlite3.connect
    calls = []

    def connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        calls.append(1)
        return PausingConnection(conn, paused, release) if len(calls) == 1 else conn

    monkeypatch.setattr("vetlayer_site.storage.sqlite3.connect", connect)
    errors, stores = [], []

    def open_one():
        try:
            stores.append(Storage(path, clock=clock))
        except Exception as err:  # noqa: BLE001
            errors.append(err)

    first = threading.Thread(target=open_one)
    first.start()
    assert paused.wait(10)  # the first opener has looked at the columns and is waiting
    second = threading.Thread(target=open_one)
    second.start()
    second.join(0.5)  # with one transaction the second waits for the first's lock
    release.set()
    first.join(10)
    second.join(10)
    monkeypatch.undo()
    try:
        assert errors == []
        assert len(stores) == 2
        cols = [r[1] for r in stores[0]._db.execute("pragma table_info(reports)")]
        assert cols.count("source") == 1
    finally:
        for s in stores:
            s.close()
