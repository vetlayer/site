"""How often the home page and each post are opened, and how many lints are run: a number a day,
and nothing about who. What is not counted comes first."""

# ruff: noqa: F811  (the fixtures are imported from test_lint_routes and used by name)

import inspect
import os
import sqlite3
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

from tests.conftest import write_post
from tests.test_lint_form import saying
from tests.test_lint_routes import HEADER_MARKER, PEER, clocks, fake, lint, make  # noqa: F401
from vetlayer_site import app as app_module
from vetlayer_site import guards, show_counts
from vetlayer_site.app import create_app
from vetlayer_site.counts import LINT_NO_REPORT, LINT_REPORT, Counts, names_itself_a_program
from vetlayer_site.settings import Settings
from vetlayer_site.storage import TTL_SECONDS, Storage

BROWSER = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
)
DAY = "2023-11-14"  # the day of the test clock


def opened(client, path, agent=BROWSER, method="GET", **headers):
    return client.request(method, path, headers={"user-agent": agent, **headers})


def counted(app) -> dict[tuple[str, str], int]:
    app.state.counts.flush()
    rows = app.state.storage._db.execute("select day, what, n from counts").fetchall()
    return {(day, what): n for day, what, n in rows}


# ---------------------------------------------------------------- not counted


@pytest.mark.parametrize(
    "path",
    [
        "/rules", "/example", "/posts", "/privacy", "/scorecard", "/healthz", "/static/site.css",
        "/posts/not-a-post", "/nope", "/lint", "/lint/" + "b" * 22, "/badge/shop.example.svg",
    ],
)  # fmt: skip
def test_nothing_else_is_counted_and_an_unknown_path_adds_no_row(make, path):
    app, client = make()
    opened(client, path)
    assert counted(app) == {}


def test_a_head_is_not_counted(make, content_dir):
    write_post(content_dir, "first", "First", "2026-01-02")
    app, client = make()
    assert opened(client, "/", method="HEAD").status_code == 200
    opened(client, "/posts/first", method="HEAD")
    assert counted(app) == {}


def test_the_home_page_shown_with_an_error_is_not_counted(make):
    app, client = make()
    assert lint(client, url="nope").status_code == 400
    assert opened(client, "/", method="POST").status_code == 405
    assert counted(app) == {}


@pytest.mark.parametrize(
    "agent",
    [
        "",
        "LinkedInBot/1.0 (compatible; Mozilla/5.0; Apache-HttpClient +http://www.linkedin.com)",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0) Chrome/1 Safari/1",
        "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
        "facebookexternalhit/1.1",
        "WhatsApp/2.23.20.0",
        "Mozilla/5.0 (compatible; Yahoo! Slurp)",
        "Sogou web spider/4.0",
        "curl/8.7.1",
        "Wget/1.21",
        "Python-urllib/3.12",
        "python-requests/2.32",
        "Go-http-client/2.0",
        "Mastodon/4.3.1 (http.rb/5.2.0; +https://social.example/)",
        "Mozilla/5.0 (compatible; GoogleOther)",
        "Mozilla/5.0 (compatible; Embedly/0.2; +http://support.embed.ly/)",
        "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; Claude-User/1.0)",
        "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Some-Crawler",
        "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 BingPreview/1.0b",
        "Mozilla/5.0 (Windows NT; Windows NT 10.0; en-US) WindowsPowerShell/5.1",
        "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Chrome-Lighthouse",
        "axios/1.7.7",
        "node",
        "PostmanRuntime/7.42.0",
        "Uptime-Kuma/1.23",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 HeadlessChrome/130.0 Safari/537.36",
    ],
)
def test_a_program_that_names_itself_is_not_counted(make, agent):
    app, client = make()
    assert opened(client, "/", agent=agent).status_code == 200
    assert counted(app) == {}


def test_no_user_agent_at_all_is_a_program():
    assert names_itself_a_program(None)


@pytest.mark.parametrize(
    "agent",
    [
        BROWSER,
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/130.0.0.0 Safari/537.36 Edg/130.0.0.0",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:132.0) Gecko/20100101 Firefox/132.0",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like "
        "Gecko) Mobile/15E148 [LinkedInApp]/9.30",
        "Mozilla/5.0 (Linux; Android 13; CUBOT P80) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/1",
    ],
)
def test_a_browser_is_counted(make, agent):
    app, client = make()
    opened(client, "/", agent=agent)
    assert counted(app) == {(DAY, "/"): 1}


@pytest.mark.parametrize(
    "command,options",
    [
        (saying(guards.ADDRESS_NOT_PUBLIC, True), {}),  # refused before any connection
        (fake("refused"), {}),
    ],
)
def test_an_address_refused_before_anything_is_contacted_is_not_a_run(make, command, options):
    app, client = make(command, **options)
    assert lint(client).status_code == 400
    assert counted(app) == {}


def test_a_refused_form_the_rate_limit_and_a_busy_site_are_not_runs(make):
    app, client = make()
    lint(client, url="http://shop.example/mcp")
    lint(client, name="Cookie", value="x")
    client.post("/lint", json={"url": "x"})
    assert counted(app) == {}
    assert lint(client).status_code == 303
    assert lint(client).status_code == 429
    assert counted(app) == {(DAY, LINT_REPORT): 1}
    for _ in range(2):
        assert app.state.slots.try_acquire()
    assert lint(client).status_code == 503
    assert counted(app) == {(DAY, LINT_REPORT): 1}


# ---------------------------------------------------------------- a failed write


@pytest.mark.parametrize("error", [sqlite3.OperationalError("database is locked"), MemoryError()])
def test_a_failed_write_breaks_no_page_and_is_tried_again(make, monkeypatch, error):
    app, client = make()
    tried = []

    def failing(rows):
        tried.append(rows)
        opened(client, "/")  # one more comes in while the write is failing
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(app.state.counts, "_write", failing)
        assert opened(client, "/").status_code == 200
        app.state.counts.flush()
    assert tried == [[(DAY, "/", 1)]]
    assert app.state.storage._db.execute("select * from counts").fetchall() == []
    assert opened(client, "/").status_code == 200
    assert counted(app) == {(DAY, "/"): 3}


def test_a_database_locked_by_another_program_is_waited_out(make, data_dir):
    app, client = make(db_timeout_s=0.05)
    other = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    other.execute("begin immediate")
    opened(client, "/")
    app.state.counts.flush()
    assert opened(client, "/").status_code == 200
    other.execute("rollback")
    other.close()
    assert counted(app) == {(DAY, "/"): 2}


def test_a_flush_waits_for_one_that_is_running_and_takes_over_what_it_failed_to_write():
    started, go, written = threading.Event(), threading.Event(), []

    def write(rows):
        if not started.is_set():
            started.set()
            assert go.wait(5)
            raise sqlite3.OperationalError("database is locked")
        written.append(rows)

    counts = Counts(write, lambda: 1_700_000_000.0)
    counts.add("/")
    first = threading.Thread(target=counts.flush)
    last = threading.Thread(target=counts.flush)  # the one at shutdown
    first.start()
    assert started.wait(5)
    last.start()
    time.sleep(0.1)
    go.set()
    first.join(5)
    last.join(5)
    assert written == [[(DAY, "/", 1)]]


def test_a_write_that_fails_half_way_writes_nothing(tmp_path):
    store = Storage(tmp_path / "site.db")
    with pytest.raises(sqlite3.Error):
        store.add_counts([(DAY, "/", 5), (DAY, None, 1)])
    assert store._db.execute("select * from counts").fetchall() == []
    store.add_counts([(DAY, "/", 5)])  # no transaction was left open
    assert store._db.execute("select n from counts").fetchall() == [(5,)]


# ---------------------------------------------------------------- counted


def test_the_home_page_and_each_post_are_counted_by_day(make, content_dir, clocks):
    write_post(content_dir, "first", "First", "2026-01-02")
    write_post(content_dir, "second", "Second", "2026-01-03")
    app, client = make()
    for path in ("/", "/?utm_source=x", "/posts/first", "/posts/first?a=b", "/posts/second"):
        assert opened(client, path).status_code == 200
    app.state.counts.flush()
    clocks.advance(86400)
    opened(client, "/")
    assert counted(app) == {
        (DAY, "/"): 2,
        (DAY, "/posts/first"): 2,
        (DAY, "/posts/second"): 1,
        ("2023-11-15", "/"): 1,
    }


def test_an_open_belongs_to_the_day_it_happened_not_the_day_it_is_written(make, clocks):
    app, client = make()
    opened(client, "/")
    clocks.advance(86400)
    assert counted(app) == {(DAY, "/"): 1}


def test_a_day_is_a_day_in_utc(monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        now, writes = [1_700_006_399.0], []  # 23:59:59 UTC on November 14, 2023
        counts = Counts(writes.extend, lambda: now[0])
        counts.add("/")
        now[0] += 1
        counts.add("/")
        counts.flush()
    finally:
        monkeypatch.undo()
        time.tzset()
    assert writes == [("2023-11-14", "/", 1), ("2023-11-15", "/", 1)]


@pytest.mark.parametrize(
    "mode,status,what",
    [
        ("ok", 303, LINT_REPORT),
        ("failed", 502, LINT_NO_REPORT),
        ("crash", 502, LINT_NO_REPORT),
        ("garbage", 502, LINT_NO_REPORT),
        ("huge", 502, LINT_NO_REPORT),
    ],
)
def test_a_run_is_counted_as_with_or_without_a_report(make, mode, status, what):
    app, client = make(fake(mode))
    assert lint(client).status_code == status
    assert counted(app) == {(DAY, what): 1}


def test_a_run_whose_report_cannot_be_stored_is_one_without_a_report(make, monkeypatch):
    app, client = make()

    def locked(*_, **__):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app.state.storage, "put", locked)
    assert lint(client).status_code == 503
    assert counted(app) == {(DAY, LINT_NO_REPORT): 1}


def test_a_run_that_takes_too_long_is_one_without_a_report(make):
    app, client = make(fake("hang"), run_timeout_s=0.3)
    assert lint(client).status_code == 504
    assert counted(app) == {(DAY, LINT_NO_REPORT): 1}


def test_a_report_too_large_to_show_or_to_store_is_a_run_without_a_report(
    make, monkeypatch, clocks
):
    app, client = make()
    with monkeypatch.context() as patch:
        patch.setattr(app.state.storage, "_max_report_bytes", 10)
        assert lint(client).status_code == 502
    clocks.advance(61)
    with monkeypatch.context() as patch:
        patch.setattr(app_module, "MAX_PAGE_BYTES", 10)
        assert lint(client).status_code == 502
    assert counted(app) == {(DAY, LINT_NO_REPORT): 2}


def test_a_run_that_ends_in_an_unexpected_error_is_one_without_a_report(make, monkeypatch):
    app, client = make()
    monkeypatch.setattr(app.state.storage, "put", lambda *_, **__: 1 / 0)
    assert lint(client).status_code == 500
    assert counted(app) == {(DAY, LINT_NO_REPORT): 1}


def test_counts_are_kept_when_the_reports_expire(make, clocks):
    app, client = make()
    opened(client, "/")
    lint(client)
    before = counted(app)
    clocks.advance(TTL_SECONDS + 1)
    assert app.state.storage.purge() == 1
    assert counted(app) == before == {(DAY, "/"): 1, (DAY, LINT_REPORT): 1}


# ---------------------------------------------------------------- nothing about a visitor


def test_nothing_about_a_visitor_or_a_server_is_in_the_counts(make, data_dir):
    app, client = make()
    opened(client, "/", referer="https://refmarker.example/", **{"fly-client-ip": "198.51.100.77"})
    lint(client, name="Authorization", value=HEADER_MARKER)
    rows = counted(app)
    assert set(rows) == {(DAY, "/"), (DAY, LINT_REPORT)}
    columns = [r[1] for r in app.state.storage._db.execute("pragma table_info(counts)")]
    assert columns == ["day", "what", "n"]
    app.state.storage.delete(app.state.storage._db.execute("select id from reports").fetchone()[0])
    data = b"".join(p.read_bytes() for p in data_dir.iterdir())
    for word in ("refmarker", "198.51.100.77", PEER, "iPhone", "shop.example", HEADER_MARKER):
        assert word.encode() not in data, word


def test_no_route_shows_the_counts(make):
    app, client = make()
    opened(client, "/")
    assert not [r.path for r in app.routes if "count" in r.path or "stat" in r.path.split("/")[1:]]
    for path in ("/counts", "/stats", "/metrics"):
        assert client.get(path).status_code == 404


# ---------------------------------------------------------------- when it is written


def test_a_flood_is_one_write_and_nothing_new_is_none():
    writes = []
    counts = Counts(writes.append, lambda: 1_700_000_000.0)
    for _ in range(5000):
        counts.add("/")
    assert writes == []
    counts.flush()
    counts.flush()
    assert writes == [[(DAY, "/", 5000)]]


def test_it_is_written_once_a_minute_and_a_page_writes_nothing(make):
    assert inspect.signature(create_app).parameters["counts_interval_s"].default == 60.0
    app, client = make()
    opened(client, "/")
    assert app.state.storage._db.execute("select * from counts").fetchall() == []


def running(content_dir, data_dir, interval):
    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    return create_app(settings, wall_clock=lambda: 1_700_000_000.0, counts_interval_s=interval)


def test_the_running_site_writes_by_itself_again_and_again(content_dir, data_dir, monkeypatch):
    app = running(content_dir, data_dir, 0.05)
    real, tries = app.state.counts._write, []

    def first_fails(rows):
        tries.append(rows)
        if len(tries) == 1:
            raise sqlite3.OperationalError("database is locked")
        real(rows)

    monkeypatch.setattr(app.state.counts, "_write", first_fails)
    with TestClient(app) as client:
        for n in (1, 2, 3):
            opened(client, "/")
            deadline = time.monotonic() + 5
            rows = []
            while rows != [(n,)] and time.monotonic() < deadline:
                time.sleep(0.02)
                rows = app.state.storage._db.execute("select n from counts").fetchall()
            assert rows == [(n,)]


def test_what_is_left_is_written_at_shutdown(content_dir, data_dir):
    app = running(content_dir, data_dir, 3600.0)
    with TestClient(app) as client:
        opened(client, "/")
    assert app.state.storage._db.execute("select what, n from counts").fetchall() == [("/", 1)]


def test_a_locked_database_at_shutdown_is_no_error(content_dir, data_dir, monkeypatch):
    app = running(content_dir, data_dir, 3600.0)
    tried = []

    def locked(rows):
        tried.append(rows)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app.state.counts, "_write", locked)
    with TestClient(app) as client:
        opened(client, "/")
    assert tried == [[(DAY, "/", 1)]]


# ---------------------------------------------------------------- reading them


def shown(*args):
    return subprocess.run(
        [sys.executable, "-m", "vetlayer_site.show_counts", *map(str, args)],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )


def test_a_missing_file_is_said_and_not_created(tmp_path):
    before = sorted(tmp_path.iterdir())
    r = shown(tmp_path / "none.db")
    assert r.returncode == 1 and r.stdout == "" and "Could not read" in r.stderr
    assert "Traceback" not in r.stderr and sorted(tmp_path.iterdir()) == before


def test_a_file_with_no_counts_says_so(tmp_path):
    Storage(tmp_path / "site.db").close()
    r = shown(tmp_path / "site.db")
    assert (r.returncode, r.stdout) == (0, "Nothing counted yet.\n")


def test_the_command_prints_the_last_days_and_the_totals_and_nothing_else(tmp_path):
    path = tmp_path / "site.db"
    store = Storage(path)  # stays open, as on the running site
    store.add_update("someone@example.com", "shop.example")
    store.put("shop.example", 3, "{}")
    store.add_counts([(f"2026-12-{d:02}", "/", d) for d in range(10, 32)])
    store.add_counts([("2026-12-31", LINT_REPORT, 2), ("2026-12-31", "/posts/first", 1234)])
    before, files = path.read_bytes(), sorted(tmp_path.iterdir())
    r = shown(path)
    assert r.returncode == 0 and r.stderr == ""
    lines = r.stdout.splitlines()
    assert lines[0] == "By day (UTC), the last 14 days with a count"
    assert lines[1].split() == ["2026-12-18", "18", "/"]
    assert "2026-12-31  1,234  /posts/first" in [" ".join(x.split(" ")) for x in lines]
    total = lines.index("In all, since 2026-12-10")
    assert [x.split(maxsplit=1) for x in lines[total + 1 :]] == [
        ["451", "/"],
        ["1,234", "/posts/first"],
        ["2", LINT_REPORT],
    ]
    assert "@" not in r.stdout and "shop.example" not in r.stdout
    assert path.read_bytes() == before and sorted(tmp_path.iterdir()) == files


def test_the_command_cannot_write(tmp_path):
    path = tmp_path / "site.db"
    Storage(path).close()
    db = show_counts.open_read_only(path)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        db.execute("insert into counts values ('2026-01-01', '/', 1)")
