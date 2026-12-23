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
    assert cols("reports") == ["id", "host", "created", "critical", "report"]
    assert cols("updates") == ["email", "host", "created"]
    tables = {r[0] for r in store._db.execute("select name from sqlite_master where type='table'")}
    assert tables == {"reports", "updates"}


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


def test_the_report_cap_is_64_kib_compressed():
    assert MAX_REPORT_BYTES == 64 * 1024


def test_a_report_over_the_cap_raises_a_named_error_and_stores_nothing(store):
    with pytest.raises(ReportTooLarge):
        store.put("a.example", 0, noise(200_000))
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
    store.put("a.example", 5, REPORT)
    clock.now += 10
    store.put("b.example", 9, REPORT)
    clock.now += 10
    store.put("a.example", 2, REPORT)
    assert store.latest_critical("a.example") == 2
    assert store.latest_critical("b.example") == 9


def test_latest_critical_zero_is_zero_not_none(store):
    store.put("a.example", 0, REPORT)
    assert store.latest_critical("a.example") == 0


def test_latest_critical_same_second_later_insert_wins(store):
    store.put("a.example", 1, REPORT)
    store.put("a.example", 4, REPORT)
    store.put("a.example", 3, REPORT)
    assert store.latest_critical("a.example") == 3


def test_latest_critical_ignores_an_expired_row_before_the_purge_runs(store, clock):
    store.put("a.example", 7, REPORT)
    clock.now += TTL_SECONDS - 1
    assert store.latest_critical("a.example") == 7
    clock.now += 1  # exactly 7 days: gone, as for get()
    assert store.latest_critical("a.example") is None
    assert store.count() == 1  # still in the table: the lookup did not delete it


def test_latest_critical_falls_back_to_none_not_to_an_older_expired_report(store, clock):
    store.put("a.example", 7, REPORT)
    clock.now += TTL_SECONDS - 5
    store.put("a.example", 1, REPORT)
    clock.now += 4  # the first is expired, the second is not
    assert store.latest_critical("a.example") == 1


def test_latest_critical_does_not_read_the_report_blob(store, tmp_path):
    store.put("a.example", 3, REPORT)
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


def test_the_real_query_uses_the_host_created_index_with_no_sort(store):
    store.put("a.example", 1, REPORT)
    plan = real_plan(store)
    assert "reports_host_created" in plan and "host=?" in plan and "created>?" in plan, plan
    assert "TEMP B-TREE" not in plan, plan


def test_the_clock_stepping_back_the_newer_created_wins_over_the_later_rowid(store, clock):
    clock.now = 2_000_000.0
    store.put("a.example", 5, REPORT)
    clock.now = 1_999_000.0  # stepped back: this row is inserted later but is older
    store.put("a.example", 9, REPORT)
    assert store.latest_critical("a.example") == 5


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
        assert "reports_host_created" in names
        assert s.latest_critical("a.example") == 6
    finally:
        s.close()
