"""POST /lint, GET /lint/<id>, POST /updates and /healthz. Refusals first."""

import logging
import math
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.servers import BikeServer
from tests.test_app import SECURITY_HEADERS, assert_security_headers
from vetlayer_site import runner
from vetlayer_site.app import create_app
from vetlayer_site.guards import Target
from vetlayer_site.settings import Settings
from vetlayer_site.storage import TTL_SECONDS

HERE = Path(__file__).resolve().parent
FAKE = str(HERE / "fake_child.py")
LOOPBACK = str(HERE / "child_loopback.py")
HEADER_MARKER = "marker-for-the-header-value-one"
PATH_MARKER = "pathmarker7731"
EMAIL_MARKER = "emailmarker4492"
PEER = "203.0.113.9"
URL = "https://shop.example/mcp"


class Clocks:
    def __init__(self):
        self.mono = 1000.0
        self.wall = 1_700_000_000.0

    def advance(self, seconds):
        self.mono += seconds
        self.wall += seconds


def fake(mode, countfile=None):
    return (sys.executable, "-I", FAKE, mode, *([str(countfile)] if countfile else []))


@pytest.fixture
def clocks():
    return Clocks()


@pytest.fixture
def make(content_dir, data_dir, clocks):
    def build(command=None, *, max_concurrent=2, **kwargs):
        settings = Settings(
            content_dir=content_dir, data_dir=data_dir, max_concurrent=max_concurrent
        )
        app = create_app(
            settings,
            lint_command=command or fake("ok"),
            clock=lambda: clocks.mono,
            wall_clock=lambda: clocks.wall,
            **kwargs,
        )
        return app, TestClient(
            app, client=(PEER, 50000), raise_server_exceptions=False, follow_redirects=False
        )

    return build


def lint(client, url=URL, name="", value="", **extra):
    data = {"url": url, "header_name": name, "header_value": value, **extra}
    return client.post("/lint", data=data)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    handle_startendtag = handle_starttag


def parse(html):
    p = Page()
    p.feed(html)
    return p


def report_id(response):
    assert response.status_code == 303, response.text[:300]
    match = re.fullmatch(r"/lint/([A-Za-z0-9_-]{22})", response.headers["location"])
    assert match
    return match.group(1)


# ---------------------------------------------------------------- form refusals


def test_wrong_content_type_is_415(make):
    _, client = make()
    r = client.post("/lint", json={"url": URL})
    assert r.status_code == 415 and r.headers["content-type"].startswith("text/html")


def test_oversize_body_is_413(make):
    _, client = make()
    r = client.post("/lint", data={"url": URL, "header_value": "x" * 9000})
    assert r.status_code == 413


def test_repeated_field_is_400(make):
    _, client = make()
    r = client.post(
        "/lint",
        content="url=a&url=b",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400


def test_missing_url_is_400(make):
    _, client = make()
    assert client.post("/lint", data={"header_name": ""}).status_code == 400
    assert lint(client, url="").status_code == 400


@pytest.mark.parametrize(
    "url",
    [
        "http://shop.example/mcp",
        f"https://user:{HEADER_MARKER}@shop.example/mcp",
        "https://shop.example:0/",
        f"https://shop.example/{PATH_MARKER} x",
        "https://2130706433/",
        "ftp://shop.example/",
        "https://[::1%25eth0]/",
        "x" * 3000,
    ],
)
def test_bad_urls_are_400_pages_that_echo_the_url_only_in_the_address_box(make, url):
    _, client = make()
    r = lint(client, url=url)
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
    # Since the design pass the address may come back, in the value of the #url input and
    # nowhere else, once; an address with a user name, an over-long or a non-ASCII one never.
    box = [a for t, a in parse(r.text).tags if t == "input" and a.get("id") == "url"][0]
    value = box.get("value")
    rest = r.text.replace(value, "", 1) if value else r.text
    assert value is None or r.text.count(value) == 1
    assert HEADER_MARKER not in r.text
    assert PATH_MARKER not in rest and "shop.example" not in rest
    if "@" in url or len(url) > 2048:
        assert value is None
    assert 'href="/"' in r.text
    assert_security_headers(r)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("Cookie", "a=b"),
        ("authorization", "x" * 20),
        ("Authorization ", "x" * 20),
        ("X-Api-Key", "x" * 20),
        ("Authorization", ""),
        ("Authorization", "   "),
        ("", HEADER_MARKER),
        ("Authorization", "x" * 4097),
        ("Authorization", f"Bearer {HEADER_MARKER}\r\nX-Evil: 1"),
        ("Authorization", f"{HEADER_MARKER}\n"),
        ("Authorization", f"{HEADER_MARKER}\tinner"),
        ("Authorization", f"{HEADER_MARKER}\x00"),
        ("Authorization", f"{HEADER_MARKER}\x7f"),
        ("Authorization", f"{HEADER_MARKER}\u00e9"),
        ("X-API-Key", f"{HEADER_MARKER}\u2028"),
    ],
)
def test_bad_headers_are_400_and_the_value_is_never_echoed(make, name, value):
    _, client = make()
    r = lint(client, name=name, value=value)
    assert r.status_code == 400
    assert HEADER_MARKER not in r.text and "Cookie" not in r.text
    assert "Evil" not in r.text


@pytest.mark.parametrize(
    "value", ["tok-value-12345  ", "\ttok-value-12345", " \t tok-value-12345\t "]
)
def test_header_value_spaces_and_tabs_at_the_ends_are_stripped(value):
    from vetlayer_site.app import header_from_form

    assert header_from_form("Authorization", value) == ("Authorization", "tok-value-12345")


def test_header_checks_run_before_a_slot_or_the_limiter_is_used(make, tmp_path):
    count = tmp_path / "count"
    app, client = make(fake("count", count))
    for _ in range(5):
        assert lint(client, name="Cookie", value="x").status_code == 400
        assert lint(client, url="http://x").status_code == 400
    assert not count.exists()
    assert app.state.slots.in_use == 0
    assert report_id(lint(client))  # the visitor's minute was not used up


def test_busy_is_503_straight_away_and_does_not_use_the_visitors_minute(make, tmp_path):
    count = tmp_path / "count"
    app, client = make(fake("count", count), max_concurrent=1)
    assert app.state.slots.try_acquire()
    r = lint(client)
    assert r.status_code == 503
    assert int(r.headers["retry-after"]) >= 1
    assert runner.BUSY in r.text
    assert not count.exists()
    app.state.slots.release()
    assert report_id(lint(client))  # not rate limited: the 503 did not count


def test_second_request_inside_a_minute_is_429_with_retry_after(make, clocks, tmp_path):
    count = tmp_path / "count"
    _, client = make(fake("count", count))
    assert report_id(lint(client))
    clocks.advance(20)
    r = lint(client)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) == 40
    assert "wait" in r.text.lower()
    assert count.read_text().count("run") == 1  # the child was not started again
    clocks.advance(40)
    assert report_id(lint(client))


def test_the_slot_is_released_after_a_429(make, clocks):
    app, client = make()
    lint(client)
    assert lint(client).status_code == 429
    assert app.state.slots.in_use == 0


def test_each_client_has_its_own_minute(make):
    app, _ = make()
    a = TestClient(app, client=("203.0.113.1", 1), follow_redirects=False)
    b = TestClient(app, client=("203.0.113.2", 1), follow_redirects=False)
    assert report_id(lint(a))
    assert report_id(lint(b))
    assert lint(a).status_code == 429


def test_fly_header_is_ignored_unless_trusted(content_dir, data_dir, clocks):
    def build(trust):
        s = Settings(
            content_dir=content_dir, data_dir=data_dir / str(trust), trust_fly_client_ip=trust
        )
        app = create_app(
            s, lint_command=fake("ok"), clock=lambda: clocks.mono, wall_clock=lambda: clocks.wall
        )
        return TestClient(app, client=(PEER, 1), follow_redirects=False)

    untrusted, trusted = build(False), build(True)
    assert report_id(lint(untrusted)) and report_id(lint(trusted))
    # a different Fly-Client-IP is a different visitor only when trusted
    r = untrusted.post("/lint", data={"url": URL}, headers={"Fly-Client-IP": "198.51.100.7"})
    assert r.status_code == 429
    r = trusted.post("/lint", data={"url": URL}, headers={"Fly-Client-IP": "198.51.100.7"})
    assert r.status_code == 303


def test_a_failed_run_counts_against_the_minute(make, tmp_path):
    count = tmp_path / "count"
    _, client = make(fake("count-crash", count))
    r = lint(client)
    assert r.status_code == 502
    assert lint(client).status_code == 429


@pytest.mark.parametrize(
    ("mode", "status", "sentence"),
    [
        ("crash", 502, runner.CRASHED),
        ("garbage", 502, runner.BAD_OUTPUT),
        ("refused", 400, "That host does not have a public internet address."),
        ("failed", 502, "No answer from https://a.example within 8s."),
    ],
)
def test_run_errors_are_html_pages_with_the_fixed_sentence(make, mode, status, sentence):
    _, client = make(fake(mode))
    r = lint(client, name="Authorization", value=HEADER_MARKER, url=f"{URL}/{PATH_MARKER}")
    assert r.status_code == status
    assert r.headers["content-type"].startswith("text/html")
    assert sentence in r.text.replace("&#39;", "'")
    # the address comes back in the address box (only there, once); the header value never
    box = [a for t, a in parse(r.text).tags if t == "input" and a.get("id") == "url"][0]
    assert box["value"] == f"{URL}/{PATH_MARKER}"
    assert r.text.count(PATH_MARKER) == 1
    assert HEADER_MARKER not in r.text
    assert 'href="/"' in r.text
    assert_security_headers(r)


def test_a_report_too_large_to_keep_is_502_with_a_fixed_sentence_and_evicts_nothing(make):
    app, client = make()
    keep = report_id(lint(client))
    app.state.lint_limiter._hits.clear()
    _, big = make(fake("bigname"))
    r = lint(big)
    assert r.status_code == 502
    assert "too large to keep" in r.text
    assert app.state.storage.get(keep) is not None


def test_a_run_that_times_out_is_504(content_dir, data_dir, clocks):
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=fake("hang", None),
        run_timeout_s=0.5,
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
    )
    r = lint(TestClient(app, follow_redirects=False))
    assert r.status_code == 504 and runner.TIMEOUT in r.text


def test_an_unexpected_exception_is_a_fixed_500_that_never_echoes(make, monkeypatch):
    app, client = make()

    async def boom(*args, **kwargs):
        raise RuntimeError(HEADER_MARKER)

    monkeypatch.setattr("vetlayer_site.app.run_lint", boom)
    r = lint(client, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 500 and HEADER_MARKER not in r.text
    assert app.state.slots.in_use == 0
    assert_security_headers(r)


def test_an_unexpected_exception_does_not_propagate_and_nothing_is_logged(
    content_dir, data_dir, clocks, monkeypatch, caplog
):
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=fake("ok"),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
    )

    async def boom(*args, **kwargs):
        raise RuntimeError(HEADER_MARKER)

    monkeypatch.setattr("vetlayer_site.app.run_lint", boom)
    caplog.set_level(logging.DEBUG)
    client = TestClient(app, raise_server_exceptions=True)  # a propagating exception would raise
    r = lint(client, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 500
    assert "The server hit an error" in r.text and HEADER_MARKER not in r.text
    assert [rec for rec in caplog.records if rec.name.startswith("vetlayer_site")] == []
    assert HEADER_MARKER not in caplog.text
    assert app.state.slots.in_use == 0


def test_the_limiter_windows_are_the_documented_ones(make):
    from vetlayer_site.app import UPDATES_WINDOWS
    from vetlayer_site.limiter import DEFAULT_WINDOWS

    app, _ = make()
    assert app.state.lint_limiter._windows == ((60.0, 1), (3600.0, 60)) == DEFAULT_WINDOWS
    assert app.state.updates_limiter._windows == ((10.0, 1), (3600.0, 20)) == UPDATES_WINDOWS


def test_twenty_updates_an_hour_is_the_most_one_visitor_can_send(make, clocks):
    _, client = make()
    rid = report_id(lint(client))
    for i in range(20):
        r = client.post("/updates", data={"report": rid, "email": f"p{i}@example.com"})
        assert r.status_code == 200, i
        clocks.advance(11)  # past the 10 second window each time: 20 inside the hour
    r = client.post("/updates", data={"report": rid, "email": "p21@example.com"})
    assert r.status_code == 429
    assert 1 <= int(r.headers["retry-after"]) <= 3600
    clocks.advance(3600)
    assert (
        client.post("/updates", data={"report": rid, "email": "p21@example.com"}).status_code == 200
    )


def test_max_store_bytes_reaches_storage_and_evicts_the_oldest(
    content_dir, data_dir, clocks, tmp_path
):
    def build(directory, cap):
        settings = Settings(content_dir=content_dir, data_dir=directory, max_store_bytes=cap)
        app = create_app(
            settings,
            lint_command=fake("ok"),
            clock=lambda: clocks.mono,
            wall_clock=lambda: clocks.wall,
        )
        return app, TestClient(app, client=(PEER, 1), follow_redirects=False)

    probe, probe_client = build(tmp_path / "probe", 10**9)
    report_id(lint(probe_client))
    size = probe.state.storage.total_bytes()
    app, client = build(data_dir, size * 2 + 5)
    assert app.state.storage._max_bytes == size * 2 + 5
    ids = []
    for _ in range(4):
        clocks.advance(100)
        ids.append(report_id(lint(client)))
    assert [app.state.storage.get(i) is not None for i in ids] == [False, False, True, True]


def test_get_lint_redirects_home_without_echoing_the_query(make):
    _, client = make()
    r = client.get(f"/lint?url=https://x.example/{PATH_MARKER}")
    assert r.status_code == 303 and r.headers["location"] == "/"


# ---------------------------------------------------------------- the stored report page


def test_ok_run_stores_and_redirects_then_serves_the_page(make):
    _, client = make()
    rid = report_id(lint(client))
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 200
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert_security_headers(r)
    assert "bikeshop" in r.text


@pytest.mark.parametrize(
    "rid",
    [
        "",
        "x",
        "a" * 21,
        "a" * 23,
        "a" * 22,
        "../../etc/passwd" + "a" * 6,
        "%2e%2e%2f" + "a" * 13,
        "a" * 21 + "!",
    ],
)
def test_unknown_and_malformed_ids_are_the_same_404(make, rid):
    _, client = make()
    first = lint(client)  # a real report exists so this is not an empty database
    assert first.status_code == 303
    r = client.get(f"/lint/{rid}")
    # a path with dot segments is cleaned by the client before it is sent: not a report link
    under_lint = r.request.url.path.startswith("/lint/")
    reference = client.get("/lint/" + "b" * 22 if under_lint else "/no-such-page")
    assert r.status_code == 404
    assert r.text == reference.text
    assert_security_headers(r)


def test_expired_id_is_the_same_404_as_unknown(make, clocks):
    _, client = make()
    rid = report_id(lint(client))
    clocks.advance(TTL_SECONDS - 1)
    assert client.get(f"/lint/{rid}").status_code == 200
    clocks.advance(1)
    expired = client.get(f"/lint/{rid}")
    unknown = client.get("/lint/" + "b" * 22)
    assert expired.status_code == 404 and expired.text == unknown.text


def test_page_has_the_site_header_expiry_note_and_updates_form_exactly_once(make, clocks):
    _, client = make()
    rid = report_id(lint(client))
    html = client.get(f"/lint/{rid}").text
    assert html.count("<body>") == 1 and html.count("</body>") == 1
    assert html.index("<body>") < html.index('href="/rules"')
    assert html.count('<a href="/">Vetlayer</a>') == 1
    expires = "2023-11-21 22:13 UTC"  # 1_700_000_000 + 7 days
    assert (
        html.count(
            f"This report is kept for up to 7 days, until {expires} at the latest. "
            "Anyone with this link can open it."
        )
        == 1
    )
    assert html.count("7 days") == 1
    assert "kept for 7 days" not in html
    assert (
        html.count(
            "The address is kept with this server's host name and the time you sent it, "
            "and nothing else."
        )
        == 1
    )
    assert html.count("<form") == 1 and html.count("</form>") == 1
    assert html.index("<form") > html.index("Where to start")  # the report comes first
    assert html.rindex("</form>") < html.index("</body>")
    page = parse(html)
    forms = [a for t, a in page.tags if t == "form"]
    assert forms[0]["action"] == "/updates" and forms[0]["method"].lower() == "post"
    hidden = [a for t, a in page.tags if t == "input" and a.get("type") == "hidden"]
    assert [(a["name"], a["value"]) for a in hidden] == [("report", rid)]
    email = [a for t, a in page.tags if t == "input" and a.get("name") == "email"]
    assert email and email[0]["type"] == "email" and email[0].get("maxlength") == "254"


def test_the_pages_own_csp_does_not_block_the_form(make):
    _, client = make()
    r = client.get(f"/lint/{report_id(lint(client))}")
    meta = [a for t, a in parse(r.text).tags if t == "meta" and a.get("http-equiv")]
    assert len(meta) == 1
    page_policy = {d.split()[0]: d.split()[1:] for d in meta[0]["content"].split(";") if d.strip()}
    header_policy = {
        d.split()[0]: d.split()[1:] for d in SECURITY_HEADERS["content-security-policy"].split(";")
    }
    # form-action does not fall back to default-src, so the page's policy leaves it to the header
    assert "form-action" not in page_policy
    assert header_policy["form-action"] == ["'self'"]
    # inline styles work under both: each policy allows 'unsafe-inline'
    assert "'unsafe-inline'" in page_policy["style-src"]
    assert "'unsafe-inline'" in header_policy["style-src"]


@pytest.fixture
def aim(monkeypatch):
    """Point the form's parsed target at a loopback server. The form itself only takes public
    https URLs; this patches the parse step in the test and nowhere else."""

    def aim_at(server):
        target = Target(url=server.url, host="127.0.0.1", port=server.port)
        monkeypatch.setattr("vetlayer_site.app.parse_target", lambda text: target)

    return aim_at


def test_a_hostile_server_name_cannot_break_out_of_the_page(make, aim):
    _, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer("hostile") as server:
        aim(server)
        rid = report_id(lint(client))
    html = client.get(f"/lint/{rid}").text
    assert html.count("<body>") == 1 and html.count("</body>") == 1
    assert "<script" not in html.lower()
    assert "&lt;/body&gt;&lt;script&gt;" in html
    for tag, attrs in parse(html).tags:
        assert tag not in {"script", "iframe", "object", "embed", "img", "link"}
        assert not any(name.startswith("on") for name in attrs)
        for name in ("src", "action", "data", "srcset", "poster"):
            if name in attrs:
                assert attrs[name].startswith("/") and not attrs[name].startswith("//")


def test_real_run_header_reaches_the_server_and_nothing_stored_or_shown_has_it(
    make, aim, data_dir, caplog, capfd
):
    caplog.set_level(logging.DEBUG)
    app, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer() as server:
        aim(server)
        r = lint(client, name="X-API-Key", value=HEADER_MARKER)
        rid = report_id(r)
        assert set(server.seen("x-api-key")) == {HEADER_MARKER}
    page = client.get(f"/lint/{rid}")
    assert page.status_code == 200 and "R9" in page.text
    assert HEADER_MARKER not in page.text and HEADER_MARKER not in r.text
    assert HEADER_MARKER not in caplog.text
    seen = capfd.readouterr()
    assert HEADER_MARKER not in seen.out + seen.err
    for path in data_dir.iterdir():
        blob = path.read_bytes()
        assert HEADER_MARKER.encode() not in blob
        assert PEER.encode() not in blob
        assert b"X-API-Key" not in blob and b"Authorization" not in blob
    assert app.state.storage.count() == 1


def test_a_server_that_echoes_the_header_gets_no_stored_report(make, aim):
    app, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer("echo") as server:
        aim(server)
        r = lint(client, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 502
    assert "contains part of the header value" in r.text
    assert HEADER_MARKER not in r.text
    assert app.state.storage.count() == 0


def test_the_database_holds_no_ip_and_no_url_path(make, data_dir):
    app, client = make()
    rid = report_id(lint(client, url=f"{URL}/{PATH_MARKER}?key=secretquery"))
    stored = app.state.storage.get(rid)
    assert stored.host == "shop.example"
    for path in data_dir.iterdir():
        blob = path.read_bytes()
        for needle in (PATH_MARKER, "secretquery", PEER, "/mcp", "https://"):
            assert needle.encode() not in blob, (path.name, needle)
    cols = [r[1] for r in app.state.storage._db.execute("pragma table_info(reports)")]
    assert cols == ["id", "host", "created", "critical", "report", "source"]


def test_the_site_logs_nothing_for_a_lint_and_an_update(make, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    _, client = make()
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    rid = report_id(r)
    page = client.get(f"/lint/{rid}")
    assert page.status_code == 200
    r = client.post("/updates", data={"report": rid, "email": f"{EMAIL_MARKER}@example.com"})
    assert r.status_code == 200
    seen = capfd.readouterr()
    everything = caplog.text + seen.out + seen.err
    for marker in (HEADER_MARKER, PATH_MARKER, EMAIL_MARKER, PEER):
        assert marker not in everything
    # libraries may log while rendering the rules page at startup; the site's own code never does
    assert [r for r in caplog.records if r.name.startswith("vetlayer_site")] == []
    assert all(
        not any(m in r.getMessage() for m in (HEADER_MARKER, PATH_MARKER, EMAIL_MARKER, PEER))
        for r in caplog.records
    )


def test_the_site_code_has_no_logging_and_no_print():
    package = HERE.parent / "vetlayer_site"
    for path in package.glob("*.py"):
        text = path.read_text()
        assert not re.search(r"^\s*(import logging|from logging)", text, re.M), path.name
        assert not re.search(r"^\s*print\(", text, re.M), path.name


# ---------------------------------------------------------------- updates


def make_report(client):
    return report_id(lint(client))


@pytest.mark.parametrize(
    "email",
    [
        "",
        "nope",
        "a@b",
        "a b@example.com",
        "a@@example.com",
        "a@example.com\n",
        "x" * 250 + "@example.com",
    ],
)
def test_bad_emails_are_400_and_not_echoed(make, email):
    app, client = make()
    rid = make_report(client)
    r = client.post("/updates", data={"report": rid, "email": email + EMAIL_MARKER})
    assert r.status_code == 400
    assert EMAIL_MARKER not in r.text
    assert app.state.storage.update_count() == 0


@pytest.mark.parametrize("rid", ["", "short", "b" * 22, "../" * 8])
def test_updates_for_an_unknown_report_is_404(make, rid):
    app, client = make()
    r = client.post("/updates", data={"report": rid, "email": "a@example.com"})
    assert r.status_code == 404
    assert app.state.storage.update_count() == 0


def test_updates_for_an_expired_report_is_404(make, clocks):
    app, client = make()
    rid = make_report(client)
    clocks.advance(TTL_SECONDS)
    r = client.post("/updates", data={"report": rid, "email": "a@example.com"})
    assert r.status_code == 404


def test_updates_wrong_content_type_and_repeated_fields(make):
    _, client = make()
    assert client.post("/updates", json={"email": "a@example.com"}).status_code == 415
    r = client.post(
        "/updates",
        content="report=a&report=b&email=a@example.com",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400


def test_updates_has_its_own_limiter(make, clocks):
    app, client = make()
    rid = make_report(client)
    assert lint(client).status_code == 429  # the lint minute is used up
    r = client.post("/updates", data={"report": rid, "email": "a@example.com"})
    assert r.status_code == 200  # a separate limiter
    assert app.state.updates_limiter is not app.state.lint_limiter
    r = client.post("/updates", data={"report": rid, "email": "b@example.com"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    clocks.advance(11)
    r = client.post("/updates", data={"report": rid, "email": "b@example.com"})
    assert r.status_code == 200


def test_the_host_comes_from_the_stored_report_never_the_form(make):
    app, client = make()
    rid = make_report(client)
    r = client.post(
        "/updates", data={"report": rid, "email": "a@example.com", "host": "evil.example"}
    )
    assert r.status_code == 200
    rows = app.state.storage._db.execute("select email, host from updates").fetchall()
    assert rows == [("a@example.com", "shop.example")]


def test_the_thank_you_is_identical_for_a_new_and_a_repeated_address(make, clocks):
    app, client = make()
    rid = make_report(client)
    first = client.post("/updates", data={"report": rid, "email": "a@example.com"})
    clocks.advance(11)
    second = client.post("/updates", data={"report": rid, "email": "A@Example.com"})
    assert first.status_code == second.status_code == 200
    assert first.text == second.text
    assert "a@example.com" not in first.text.lower()
    assert app.state.storage.update_count() == 1


# ---------------------------------------------------------------- updates from the homepage
# A request with no `report` field at all is the homepage form: the address and the time only.


@pytest.mark.parametrize(
    "email",
    [
        "",
        "nope",
        "a@b",
        "a b@example.com",
        "a@@example.com",
        "a@example.com\n",
        "x" * 250 + "@e.com",
    ],
)
def test_homepage_bad_emails_are_400_and_not_echoed(make, email):
    app, client = make()
    r = client.post("/updates", data={"email": email + EMAIL_MARKER})
    assert r.status_code == 400
    assert EMAIL_MARKER not in r.text
    assert app.state.storage.update_count() == 0


def test_homepage_form_shares_the_limiter_with_the_report_form(make, clocks):
    app, client = make()
    rid = make_report(client)
    r = client.post("/updates", data={"email": "a@example.com"})
    assert r.status_code == 200
    assert app.state.updates_limiter._windows == ((10.0, 1), (3600.0, 20))
    # an address from a report counts with the one from the homepage
    r = client.post("/updates", data={"report": rid, "email": "b@example.com"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    clocks.advance(11)
    assert (
        client.post("/updates", data={"report": rid, "email": "b@example.com"}).status_code == 200
    )
    r = client.post("/updates", data={"email": "c@example.com"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert app.state.storage.update_count() == 2


def test_twenty_homepage_addresses_an_hour_is_the_most(make, clocks):
    app, client = make()
    for i in range(20):
        assert client.post("/updates", data={"email": f"p{i}@example.com"}).status_code == 200, i
        clocks.advance(11)
    r = client.post("/updates", data={"email": "p21@example.com"})
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 3600
    assert app.state.storage.update_count() == 20


def test_homepage_wrong_content_type_and_repeated_email_field(make):
    app, client = make()
    assert client.post("/updates", json={"email": "a@example.com"}).status_code == 415
    r = client.post(
        "/updates",
        content="email=a@example.com&email=b@example.com",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400
    assert app.state.storage.update_count() == 0


@pytest.mark.parametrize("report", ["", "short", "b" * 22, "../" * 8])
def test_a_report_field_that_is_present_but_not_a_live_report_is_still_404(make, report):
    app, client = make()
    r = client.post("/updates", data={"report": report, "email": "a@example.com"})
    assert r.status_code == 404
    assert app.state.storage.update_count() == 0


def test_a_present_report_field_that_has_expired_is_404_not_the_homepage_path(make, clocks):
    app, client = make()
    rid = make_report(client)
    clocks.advance(TTL_SECONDS)
    assert (
        client.post("/updates", data={"report": rid, "email": "a@example.com"}).status_code == 404
    )
    assert app.state.storage.update_count() == 0


def test_a_locked_database_is_503_for_the_homepage_form(content_dir, data_dir, clocks, locked):
    lock, unlock = locked
    app = make_short_timeout(content_dir, data_dir, clocks)
    client = TestClient(app, follow_redirects=False, raise_server_exceptions=False)
    lock()
    try:
        r = client.post("/updates", data={"email": "a@example.com"})
    finally:
        unlock()
    assert r.status_code == 503 and int(r.headers["retry-after"]) >= 1
    assert "a@example.com" not in r.text
    clocks.advance(11)
    assert client.post("/updates", data={"email": "a@example.com"}).status_code == 200


def test_the_homepage_form_logs_nothing(make, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    _, client = make()
    assert client.post("/updates", data={"email": f"{EMAIL_MARKER}@example.com"}).status_code == 200
    seen = capfd.readouterr()
    assert EMAIL_MARKER not in caplog.text + seen.out + seen.err
    assert [r for r in caplog.records if r.name.startswith("vetlayer_site")] == []


def test_the_homepage_form_stores_the_address_and_the_time_and_nothing_else(make, clocks):
    app, client = make()
    r = client.post(
        "/updates",
        data={
            "email": "Visitor@Example.COM",
            "host": "evil.example",
            "url": "https://secret.example/mcp?key=k",
            "name": "Visitor Name",
        },
    )
    assert r.status_code == 200
    db = app.state.storage._db
    assert db.execute("select email, host, created from updates").fetchall() == [
        ("visitor@example.com", "", int(clocks.wall))
    ]
    cols = [r[1] for r in db.execute("pragma table_info(updates)")]
    assert cols == ["email", "host", "created"]
    everything = b"".join(
        str(v).encode() for row in db.execute("select * from updates") for v in row
    )
    for needle in ("evil.example", "secret.example", "Visitor Name", "key=k"):
        assert needle.encode() not in everything
    assert "evil.example" not in r.text and "visitor@example.com" not in r.text.lower()


def test_the_query_string_is_never_read_as_the_form(make):
    # an address in a URL can end up in a proxy's log, so only the body counts
    app, client = make()
    rid = make_report(client)
    r = client.post("/updates?email=a@example.com", data={"x": "1"})
    assert r.status_code == 400
    assert app.state.storage.update_count() == 0
    r = client.post(f"/updates?report={rid}", data={"email": "a@example.com"})
    assert r.status_code == 200
    rows = app.state.storage._db.execute("select email, host from updates")
    assert rows.fetchall() == [("a@example.com", "")]


def test_the_thank_you_is_the_same_for_both_forms_and_for_repeats(make, clocks):
    app, client = make()
    rid = make_report(client)
    pages = []
    for data in (
        {"email": "a@example.com"},
        {"email": "A@example.com"},
        {"report": rid, "email": "a@example.com"},
        {"report": rid, "email": "z@example.com"},
    ):
        clocks.advance(11)
        r = client.post("/updates", data=data)
        assert r.status_code == 200
        pages.append(r.text)
    assert len(set(pages)) == 1
    rows = app.state.storage._db.execute("select email, host from updates order by rowid")
    assert rows.fetchall() == [
        ("a@example.com", ""),
        ("a@example.com", "shop.example"),
        ("z@example.com", "shop.example"),
    ]


# ---------------------------------------------------------------- healthz, lifespan, settings


def test_healthz_runs_select_1_and_is_503_when_it_fails(make):
    app, client = make()
    assert client.get("/healthz").text == "ok"
    app.state.storage.close()
    r = client.get("/healthz")
    assert r.status_code == 503 and r.headers["content-type"].startswith("text/plain")
    assert_security_headers(r)
    assert client.head("/healthz").status_code == 503


def test_startup_purges_expired_reports(content_dir, data_dir, clocks):
    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    kw = dict(lint_command=fake("ok"), clock=lambda: clocks.mono, wall_clock=lambda: clocks.wall)
    first = create_app(settings, **kw)
    first.state.storage.put("a.example", 0, "{}")
    first.state.storage.close()
    clocks.advance(TTL_SECONDS)
    second = create_app(settings, **kw)
    assert second.state.storage.count() == 0


def test_an_hourly_task_in_the_lifespan_purges_expired_reports(content_dir, data_dir, clocks):
    import time

    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    app = create_app(
        settings,
        lint_command=fake("ok"),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
        purge_interval_s=0.05,
    )
    app.state.storage.put("a.example", 0, "{}")
    with TestClient(app):
        clocks.advance(TTL_SECONDS)
        deadline = time.monotonic() + 5
        while app.state.storage.count() and time.monotonic() < deadline:
            time.sleep(0.05)
    assert app.state.storage.count() == 0


def test_a_failing_purge_round_does_not_kill_the_task_and_shutdown_is_clean(
    content_dir, data_dir, clocks, monkeypatch
):
    import sqlite3
    import time

    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=fake("ok"),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
        purge_interval_s=0.05,
    )
    storage = app.state.storage
    storage.put("a.example", 0, "{}")
    real, calls = storage.purge, []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real()

    monkeypatch.setattr(storage, "purge", flaky)
    with TestClient(app):
        clocks.advance(TTL_SECONDS)
        deadline = time.monotonic() + 5
        while storage.count() and time.monotonic() < deadline:
            time.sleep(0.05)
    assert len(calls) >= 2  # the first round raised, a later one deleted
    assert storage.count() == 0


def test_default_purge_interval_is_an_hour():
    import inspect

    assert inspect.signature(create_app).parameters["purge_interval_s"].default == 3600.0


def test_settings_defaults_and_environment(monkeypatch, tmp_path):
    for name in ("DATA_DIR", "MAX_CONCURRENT", "MAX_STORE_BYTES"):
        monkeypatch.delenv(f"VETLAYER_SITE_{name}", raising=False)
    s = Settings.from_env()
    assert (s.data_dir, s.max_concurrent, s.max_store_bytes) == (Path("data"), 2, 500 * 1024 * 1024)
    monkeypatch.setenv("VETLAYER_SITE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VETLAYER_SITE_MAX_CONCURRENT", "5")
    monkeypatch.setenv("VETLAYER_SITE_MAX_STORE_BYTES", "1234")
    s = Settings.from_env()
    assert (s.data_dir, s.max_concurrent, s.max_store_bytes) == (tmp_path, 5, 1234)


def test_gitignore_keeps_the_data_folder_out():
    assert "data/" in (HERE.parent / ".gitignore").read_text().splitlines()


def test_retry_after_is_a_whole_number_of_seconds_rounded_up(make, clocks):
    _, client = make()
    lint(client)
    clocks.advance(0.5)
    r = lint(client)
    assert r.headers["retry-after"] == str(math.ceil(59.5))


# ---------------------------------------------------------------- locked database, bad stored report


@pytest.fixture
def locked(data_dir):
    import sqlite3

    holder = {}

    def lock():
        conn = sqlite3.connect(data_dir / "site.db", isolation_level=None)
        conn.execute("begin exclusive")
        holder["conn"] = conn

    def unlock():
        holder["conn"].close()

    return lock, unlock


def make_short_timeout(content_dir, data_dir, clocks, command=None):
    return create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=command or fake("ok"),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
        db_timeout_s=0.2,
    )


def test_a_locked_database_gives_the_visitor_a_503_page_on_every_route(
    content_dir, data_dir, clocks, locked
):
    lock, unlock = locked
    app = make_short_timeout(content_dir, data_dir, clocks)
    client = TestClient(app, follow_redirects=False, raise_server_exceptions=False)
    rid = report_id(lint(client))
    clocks.advance(100)
    lock()
    try:
        for response in (
            lint(client),
            client.get(f"/lint/{rid}"),
            client.post("/updates", data={"report": rid, "email": "a@example.com"}),
        ):
            assert response.status_code == 503, response.text[:200]
            assert response.headers["content-type"].startswith("text/html")
            assert int(response.headers["retry-after"]) >= 1
            assert "storage" in response.text.lower()
            assert_security_headers(response)
    finally:
        unlock()
    assert client.get(f"/lint/{rid}").status_code == 200
    assert app.state.slots.in_use == 0


def test_a_locked_database_does_not_block_the_event_loop(content_dir, data_dir, clocks, locked):
    import asyncio
    import time

    import httpx

    lock, unlock = locked
    app = make_short_timeout(content_dir, data_dir, clocks)
    app.state.storage.put("a.example", 0, "{}")
    rid = "a" * 22

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            slow = asyncio.create_task(c.get(f"/lint/{rid}"))
            await asyncio.sleep(0.05)
            started = time.monotonic()
            fast = await c.get("/rules")
            took = time.monotonic() - started
            still_waiting = not slow.done()  # the locked lookup is still inside its 0.2 s wait
            await slow
            return fast.status_code, took, still_waiting

    lock()
    try:
        status, took, still_waiting = asyncio.run(scenario())
    finally:
        unlock()
    assert status == 200 and still_waiting


def test_a_stored_report_that_no_longer_validates_is_gone_404_and_deleted(make):
    app, client = make()
    bad = app.state.storage.put("a.example", 0, '{"server": 5}')
    r = client.get(f"/lint/{bad}")
    assert r.status_code == 404
    assert app.state.storage.get(bad) is None  # deleted, not hit again on every view
    unknown = client.get("/lint/" + "b" * 22)
    assert r.text == unknown.text


def test_a_stored_report_with_broken_json_is_also_gone(make):
    app, client = make()
    bad = app.state.storage.put("a.example", 0, "not json at all")
    assert client.get(f"/lint/{bad}").status_code == 404
    assert app.state.storage.get(bad) is None


# ---------------------------------------------------------------- Fly header


def test_several_fly_client_ip_values_are_the_shared_unknown_key(content_dir, data_dir, clocks):
    s = Settings(content_dir=content_dir, data_dir=data_dir, trust_fly_client_ip=True)
    app = create_app(
        s, lint_command=fake("ok"), clock=lambda: clocks.mono, wall_clock=lambda: clocks.wall
    )
    client = TestClient(app, follow_redirects=False)
    one = [("Fly-Client-IP", "198.51.100.1")]
    two = [("Fly-Client-IP", "198.51.100.2"), ("Fly-Client-IP", "198.51.100.3")]
    three = [("Fly-Client-IP", "198.51.100.4"), ("Fly-Client-IP", "198.51.100.5")]
    assert client.post("/lint", data={"url": URL}, headers=one).status_code == 303
    # several values: the first could be the visitor's own, so all of them share one key
    assert client.post("/lint", data={"url": URL}, headers=two).status_code == 303
    assert client.post("/lint", data={"url": URL}, headers=three).status_code == 429
    # a single value is a key of its own
    assert (
        client.post(
            "/lint", data={"url": URL}, headers=[("Fly-Client-IP", "198.51.100.6")]
        ).status_code
        == 303
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("X-API-Key", "Bikeshop-Invented-Credential-For-Tests-1"),
        ("Authorization", "Bearer Bikeshop-Invented-Credential-For-Tests-1"),
    ],
)
def test_a_cut_parameter_name_that_holds_the_key_gets_no_stored_report(make, aim, name, value):
    app, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer("padparam") as server:
        aim(server)
        r = lint(client, name=name, value=value)
    assert r.status_code == 502
    assert "contains part of the header value" in r.text
    assert "Bikeshop-Inv" not in r.text
    assert app.state.storage.count() == 0


def test_a_locked_database_does_not_queue_requests_for_twice_the_timeout_each(
    content_dir, data_dir, clocks
):
    import sqlite3
    import time
    from concurrent.futures import ThreadPoolExecutor

    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    app = create_app(
        settings, wall_clock=lambda: clocks.wall, clock=lambda: clocks.mono, db_timeout_s=1.0
    )
    rid = app.state.storage.put("a.example", 0, "{}")
    blocker = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    blocker.execute("begin exclusive")
    client = TestClient(app, client=(PEER, 50000), raise_server_exceptions=False)

    def timed(path):
        started = time.monotonic()
        status = client.get(path).status_code
        return status, time.monotonic() - started

    try:
        started = time.monotonic()
        with ThreadPoolExecutor(max_workers=21) as pool:
            reports = [pool.submit(timed, f"/lint/{rid}") for _ in range(20)]
            health = pool.submit(timed, "/healthz")
            results = [f.result(timeout=60) for f in reports]
            health_status, health_took = health.result(timeout=60)
        total = time.monotonic() - started
    finally:
        blocker.close()
    # One request waits the 1 s at SQLite; the rest give up at 1 s on the lock. Before the fix
    # each waited its turn: 20 s.
    assert all(status == 503 for status, _ in results)
    assert total < 8, total
    assert health_status == 503 and health_took < 8, health_took


@pytest.mark.parametrize(
    "blob", [b"not compressed at all", __import__("zlib").compress(b"\xff\xfe")]
)
def test_a_corrupt_stored_report_is_the_unreadable_case_not_a_500(make, blob):
    app, client = make()
    storage = app.state.storage
    rid = storage.put("a.example", 0, "{}")
    storage._db.execute("update reports set report = ? where id = ?", (blob, rid))
    first = client.get(f"/lint/{rid}")
    assert first.status_code == 404
    assert first.text == client.get("/lint/" + "A" * 22).text  # the same page as an unknown id
    assert storage.count() == 0  # and the row is gone


# ---------------------------------------------------------------- what create_app wires up


def _in_event_loop_thread():
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_healthz_pings_the_database_off_the_event_loop(make, monkeypatch):
    app, client = make()
    seen = []

    def ping():
        seen.append(_in_event_loop_thread())
        return True

    monkeypatch.setattr(app.state.storage, "ping", ping)
    assert client.get("/healthz").text == "ok"
    assert seen == [False]


def test_the_hourly_purge_runs_off_the_event_loop(content_dir, data_dir, monkeypatch):
    import threading

    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    app = create_app(settings, purge_interval_s=0.01)
    seen = []
    called = threading.Event()

    def purge():
        seen.append(_in_event_loop_thread())
        called.set()
        return 0

    monkeypatch.setattr(app.state.storage, "purge", purge)
    with TestClient(app):
        assert called.wait(5)
    assert seen and not any(seen)


def test_create_app_hands_its_database_timeout_to_storage(content_dir, data_dir):
    import sqlite3
    import time

    settings = Settings(content_dir=content_dir, data_dir=data_dir)
    app = create_app(settings, db_timeout_s=0.3)
    blocker = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    blocker.execute("begin exclusive")
    try:
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError):
            app.state.storage.count()
        assert time.monotonic() - started < 1.5
    finally:
        blocker.close()


def test_the_database_timeout_defaults_to_two_seconds():
    import inspect

    assert inspect.signature(create_app).parameters["db_timeout_s"].default == 2.0


@pytest.mark.parametrize("existing", [False, True])
def test_the_database_file_is_private(content_dir, data_dir, existing):
    import os

    if existing:
        data_dir.mkdir()
        (data_dir / "site.db").write_bytes(b"")
        os.chmod(data_dir / "site.db", 0o644)
    create_app(Settings(content_dir=content_dir, data_dir=data_dir))
    assert (data_dir / "site.db").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("X-API-Key", "Bikeshop-Invented-Credential-For-Tests-1x second"),
        ("Authorization", "Bikeshop-Invented-Credential-For-Tests-1x second"),
        ("X-API-Key", "bik esh opi nve nte dcr ede nti alf ort est s01"),
    ],
)
def test_a_credential_whose_first_word_is_no_scheme_is_never_stored(make, aim, name, value):
    app, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer("padparam", pad="p" * 26) as server:
        aim(server)
        r = lint(client, name=name, value=value)
    assert r.status_code == 502
    assert "contains part of the header value" in r.text
    assert app.state.storage.count() == 0


def test_healthz_does_not_wait_behind_report_requests_and_sees_a_locked_database(
    content_dir, data_dir
):
    """One event loop and a small default thread pool, as on a one-CPU machine."""
    import asyncio
    import sqlite3
    import time
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), db_timeout_s=1.0)
    rid = app.state.storage.put("a.example", 0, "{}")
    blocker = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    blocker.execute("begin exclusive")

    async def main():
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=2))
        transport = httpx.ASGITransport(app=app, client=(PEER, 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://site") as http:
            reports = [asyncio.create_task(http.get(f"/lint/{rid}")) for _ in range(20)]
            await asyncio.sleep(0.3)  # the small pool is now full of waiting report requests
            started = time.monotonic()
            health = await http.get("/healthz")
            took = time.monotonic() - started
            answers = await asyncio.gather(*reports)
        return health, took, answers

    try:
        health, took, answers = asyncio.run(main())
    finally:
        blocker.close()
    # Before the change: a 200 (select 1 never touches the file) after waiting for the pool.
    assert health.status_code == 503 and took < 3, (health.status_code, took)
    assert all(r.status_code == 503 for r in answers)


def test_the_health_check_threads_are_shut_down_with_the_app(content_dir, data_dir):
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir))
    with TestClient(app) as client:
        assert client.get("/healthz").text == "ok"
        assert app.state.health_pool._shutdown is False
    assert app.state.health_pool._shutdown is True


def test_report_page_says_badges_are_per_host_on_request_and_this_report_changes_none(make):
    _, client = make()
    html = client.get(f"/lint/{report_id(lint(client))}").text
    note = "Badges are enabled per host, on request; this report does not change any badge."
    assert html.count(f"Anyone with this link can open it. {note}</p>") == 1
    assert "public badge" not in html
    assert html.count("7 days") == 1
