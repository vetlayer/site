"""GET /badge/<host>.svg: refusals first, then the picture, the cache and the lookup rules."""

import socket
import sqlite3
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.servers import BikeServer
from tests.test_app import assert_security_headers
from vetlayer_site import app as app_module
from vetlayer_site.app import create_app
from vetlayer_site.badge import render_badge, render_not_enabled
from vetlayer_site.guards import Target
from vetlayer_site.settings import Settings
from vetlayer_site.storage import TTL_SECONDS

HERE = Path(__file__).resolve().parent
LOOPBACK = str(HERE / "child_loopback.py")
FAKE = str(HERE / "fake_child.py")
SVG = "{http://www.w3.org/2000/svg}"
ONE_HOUR = "public, max-age=3600"


class Clocks:
    def __init__(self):
        self.mono = 1000.0
        self.wall = 1_700_000_000.0

    def advance(self, seconds):
        self.mono += seconds
        self.wall += seconds


@pytest.fixture
def clocks():
    return Clocks()


# The hosts the tests below use; each has a badge. Others are "not enabled".
LISTED = frozenset(
    {
        "shop.example",
        "clean.example",
        "cdn.svg",
        "2001:db8::1",
        "marker7731.example",
        "127.0.0.1",
        "xn--bcher-kva.example",
        "203.0.113.5",
    }
)


@pytest.fixture
def make(content_dir, data_dir, clocks):
    def build(command=(sys.executable, "-I", FAKE, "ok"), hosts=LISTED, **kwargs):
        app = create_app(
            Settings(content_dir=content_dir, data_dir=data_dir, badge_hosts=hosts),
            lint_command=command,
            clock=lambda: clocks.mono,
            wall_clock=lambda: clocks.wall,
            **kwargs,
        )
        return app, TestClient(
            app,
            client=("203.0.113.9", 50000),
            raise_server_exceptions=False,
            follow_redirects=False,
        )

    return build


def badge_text(response):
    root = ET.fromstring(response.text)
    return [t.text for t in root.iter(f"{SVG}text")][1]


# ---------------------------------------------------------------- not a bare host: the normal 404


@pytest.mark.parametrize(
    "path",
    [
        "/badge/shop.example",  # no .svg
        "/badge/shop.example.png",
        "/badge/shop.example.SVG",
        "/badge/.svg",
        "/badge/",
        "/badge",
        "/badge/shop.example:8443.svg",  # a port
        "/badge/shop.example:443.svg",
        "/badge/[2001:db8::1]:8443.svg",
        "/badge/user@shop.example.svg",  # userinfo
        "/badge/user%40shop.example.svg",
        "/badge/shop.example/mcp.svg",  # a path
        "/badge/shop.example%2Fmcp.svg",  # percent-encoded slash
        "/badge/shop.example%2fmcp.svg",
        "/badge/shop.example%5Cmcp.svg",
        "/badge/shop.example%3Fx=1.svg",  # a query trick
        "/badge/shop.example%23x.svg",
        "/badge/shop.example%00.svg",
        "/badge/%20shop.example.svg",
        "/badge/shop.example%20.svg",
        "/badge/shop.example%0a.svg",
        "/badge/shop.example..svg",
        "/badge/shop.example..example.svg",
        "/badge/shop.example..svg.svg",
        "/badge/-shop.example.svg",
        "/badge/shop_example.svg",
        "/badge/shop.example./.svg",
        "/badge/shop.example..svg",
        "/badge/b%C3%BCcher.example.svg",  # IDN in Unicode: /lint refuses it too
        "/badge/shop.example%E3%80%82.svg",
        "/badge/" + "a" * 64 + ".example.svg",  # over-long label
        "/badge/" + ".".join(["abcdefghi"] * 30) + ".svg",  # over-long name
        "/badge/" + "a" * 3000 + ".svg",
        "/badge/12345.svg",  # a number a resolver may read as an address
        "/badge/0x7f.1.svg",
        "/badge/[::1.svg",
        "/badge/[::1]x.svg",
        "/badge/[fe80::1%25eth0].svg",
        "/badge/xn--a.example.svg",  # punycode that does not decode
    ],
)
def test_not_a_bare_host_is_the_normal_404_without_the_hour_cache(client, path):
    r = client.get(path)
    assert r.status_code == 404, path
    assert r.headers["content-type"].startswith("text/html")
    assert "cache-control" not in r.headers
    assert "There is no page here." in r.text
    assert_security_headers(r)


def test_a_trailing_dot_is_refused_as_lint_refuses_it(client):
    assert client.get("/badge/shop.example..svg").status_code == 404
    refused = client.post("/lint", data={"url": "https://shop.example./mcp"})
    assert refused.status_code == 400


def test_post_to_a_badge_is_405(client):
    assert client.post("/badge/shop.example.svg").status_code == 405


# ---------------------------------------------------------------- the picture


def test_not_linted_when_nothing_is_stored(make):
    _, client = make()
    r = client.get("/badge/shop.example.svg")
    assert r.status_code == 200
    assert r.content.decode() == render_badge(None)
    assert badge_text(r) == "not linted"


def test_a_stored_count_is_shown(make):
    app, client = make()
    app.state.storage.put("shop.example", 3, "{}", source="owner")
    r = client.get("/badge/shop.example.svg")
    assert r.status_code == 200
    assert r.text == render_badge(3)
    assert badge_text(r) == "3 critical"
    app.state.storage.put("clean.example", 0, "{}", source="owner")
    assert badge_text(client.get("/badge/clean.example.svg")) == "0 critical"


def test_headers_on_every_200_including_not_linted_and_not_enabled(make):
    app, client = make()
    app.state.storage.put("shop.example", 3, "{}", source="owner")
    for host in ("shop.example", "clean.example", "never.example"):
        r = client.get(f"/badge/{host}.svg")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/svg+xml"
        assert r.headers["cache-control"] == ONE_HOUR
        assert_security_headers(r)
        assert "cross-origin-resource-policy" not in r.headers
        assert "set-cookie" not in r.headers


def test_head_has_the_same_headers_and_no_body(make):
    app, client = make()
    app.state.storage.put("shop.example", 3, "{}", source="owner")
    get = client.get("/badge/shop.example.svg")
    head = client.head("/badge/shop.example.svg")
    assert head.status_code == 200
    assert head.content == b""
    for name in ("content-type", "cache-control", "content-length"):
        assert head.headers[name] == get.headers[name]
    assert_security_headers(head)


def test_a_host_whose_name_ends_in_svg_works(make):
    app, client = make()
    app.state.storage.put("cdn.svg", 4, "{}", source="owner")
    assert badge_text(client.get("/badge/cdn.svg.svg")) == "4 critical"
    # without the extra .svg the name is just "cdn", which is not listed
    assert badge_text(client.get("/badge/cdn.svg")) == "not enabled"


# ---------------------------------------------------------------- the host is normalized as /lint stores it


def own_all(app):
    """Mark every stored report as the owner's: a visitor's report never counts on a badge."""
    with app.state.storage._locked():
        app.state.storage._db.execute("update reports set source = 'owner'")


def lint_host(client, url):
    r = client.post("/lint", data={"url": url})
    assert r.status_code == 303, r.text[:200]
    host = client.app.state.storage.get(r.headers["location"].rsplit("/", 1)[1]).host
    own_all(client.app)
    return host


@pytest.mark.parametrize(
    ("url", "stored", "paths"),
    [
        (
            "https://Shop.EXAMPLE/mcp",
            "shop.example",
            ["Shop.EXAMPLE", "shop.example", "SHOP.example"],
        ),
        (
            "https://XN--BCHER-KVA.example:8443/mcp",
            "xn--bcher-kva.example",
            ["xn--bcher-kva.example", "XN--BCHER-KVA.EXAMPLE"],
        ),
        ("https://203.0.113.5/mcp", "203.0.113.5", ["203.0.113.5"]),
        (
            "https://[2001:DB8:0:0::1]/mcp",
            "2001:db8::1",
            [
                "[2001:db8::1]",
                "[2001:DB8:0:0:0:0:0:1]",
                "2001:db8::1",
                "2001:DB8::1",
                "2001:db8:0:0:0:0:0:1",
            ],
        ),
    ],
)
def test_the_badge_finds_what_lint_stored_whatever_the_spelling(make, url, stored, paths):
    app, client = make()
    assert lint_host(client, url) == stored
    for path in paths:
        r = client.get(f"/badge/{path}.svg")
        assert r.status_code == 200, path
        assert badge_text(r) == "0 critical", path


def test_an_ipv6_literal_is_not_confused_with_a_port(make):
    app, client = make()
    app.state.storage.put("2001:db8::1", 2, "{}", source="owner")
    assert badge_text(client.get("/badge/2001:db8::1.svg")) == "2 critical"
    assert client.get("/badge/2001:db8::1:443.svg").status_code == 200  # another address
    assert badge_text(client.get("/badge/2001:db8::1:443.svg")) == "not enabled"


# ---------------------------------------------------------------- newest wins, 7 days, shared host


def test_newest_report_wins_and_the_later_insert_wins_a_tie(make, clocks):
    app, client = make()
    store = app.state.storage
    store.put("shop.example", 5, "{}", source="owner")
    clocks.advance(60)
    store.put("shop.example", 1, "{}", source="owner")
    assert badge_text(client.get("/badge/shop.example.svg")) == "1 critical"
    store.put("shop.example", 8, "{}", source="owner")  # same second
    assert badge_text(client.get("/badge/shop.example.svg")) == "8 critical"


def test_the_badge_is_for_any_path_or_port_of_the_host(make, clocks):
    app, client = make()
    app.state.storage.put("shop.example", 5, "{}", source="owner")
    assert badge_text(client.get("/badge/shop.example.svg")) == "5 critical"
    clocks.advance(100)
    # a lint of another port and path of the same host (the fake child reports 0 critical)
    assert client.post("/lint", data={"url": "https://shop.example:8443/b"}).status_code == 303
    assert app.state.storage.count() == 2
    own_all(app)
    assert badge_text(client.get("/badge/shop.example.svg")) == "0 critical"


def test_under_7_days_counts_and_7_days_does_not_even_before_the_purge(make, clocks):
    app, client = make()
    app.state.storage.put("shop.example", 6, "{}", source="owner")
    clocks.advance(TTL_SECONDS - 1)
    assert badge_text(client.get("/badge/shop.example.svg")) == "6 critical"
    clocks.advance(1)
    r = client.get("/badge/shop.example.svg")
    assert badge_text(r) == "not linted"
    assert r.headers["cache-control"] == ONE_HOUR
    assert app.state.storage.count() == 1  # the purge has not run, the badge does not delete


def test_an_older_report_does_not_come_back_when_the_newer_one_expires(make, clocks):
    app, client = make()
    app.state.storage.put("shop.example", 6, "{}", source="owner")
    clocks.advance(100)
    app.state.storage.put("shop.example", 2, "{}", source="owner")
    clocks.advance(TTL_SECONDS - 100)  # the first is 7 days old, the second is not
    assert badge_text(client.get("/badge/shop.example.svg")) == "2 critical"
    clocks.advance(100)
    assert badge_text(client.get("/badge/shop.example.svg")) == "not linted"


# ---------------------------------------------------------------- no request text in the picture


def test_no_request_text_can_get_into_the_output(make):
    app, client = make()
    marker = "marker7731"
    app.state.storage.put(f"{marker}.example", 3, "{}", source="owner")
    paths = [
        f"/badge/{marker}.example.svg",
        f"/badge/{marker.upper()}.example.svg",
        f"/badge/never-{marker}.example.svg",
        f"/badge/{marker}.example.svg?x={marker}q&y=<script>",
        f"/badge/<{marker}>.svg",
        f"/badge/%22%3E{marker}.svg",
    ]
    for path in paths:
        r = client.get(path, headers={"Referer": f"https://{marker}.test/", "X-Test": marker})
        assert marker not in r.text.lower(), path
        assert marker not in "".join(f"{k}{v}" for k, v in r.headers.items()).lower(), path
    ok = client.get(f"/badge/{marker}.example.svg")
    assert ok.text == render_badge(3)


# ---------------------------------------------------------------- never resolves, connects or lints


def test_a_badge_lookup_never_resolves_connects_or_starts_a_lint(make, monkeypatch):
    app, client = make()
    app.state.storage.put("shop.example", 1, "{}", source="owner")

    def forbidden(*args, **kwargs):
        raise AssertionError("the badge touched the network or started a lint")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(app_module, "run_lint", forbidden)
    monkeypatch.setattr(app_module, "resolve_public", forbidden, raising=False)
    for host in ("shop.example", "never.example", "203.0.113.5", "[2001:db8::1]"):
        assert client.get(f"/badge/{host}.svg").status_code == 200
    assert app.state.slots.in_use == 0
    assert app.state.storage.count() == 1


# ---------------------------------------------------------------- a locked database


def test_a_locked_database_is_the_503_page_and_not_cached(content_dir, data_dir, clocks):
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir, badge_hosts={"shop.example"}),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
        db_timeout_s=0.2,
    )
    client = TestClient(app, raise_server_exceptions=False)
    app.state.storage.put("shop.example", 1, "{}", source="owner")
    lock = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    lock.execute("begin exclusive")
    try:
        r = client.get("/badge/shop.example.svg")
        assert r.status_code == 503
        assert r.headers["content-type"].startswith("text/html")
        assert int(r.headers["retry-after"]) >= 1
        assert "cache-control" not in r.headers
        assert_security_headers(r)
        assert client.head("/badge/shop.example.svg").status_code == 503
    finally:
        lock.close()
    assert client.get("/badge/shop.example.svg").status_code == 200


def test_a_failing_database_call_is_the_503_page(make, monkeypatch):
    app, client = make()

    def broken(host):
        raise sqlite3.DatabaseError("disk I/O error")

    monkeypatch.setattr(app.state.storage, "latest_critical", broken)
    r = client.get("/badge/shop.example.svg")
    assert r.status_code == 503 and "cache-control" not in r.headers


# ---------------------------------------------------------------- end to end with the bike shop


def test_lint_the_loopback_bike_shop_then_read_its_badge(make, monkeypatch):
    app, client = make((sys.executable, "-I", LOOPBACK))
    with BikeServer() as server:
        target = Target(url=server.url, host="127.0.0.1", port=server.port)
        with monkeypatch.context() as patch:  # only the lint call is aimed at loopback
            patch.setattr("vetlayer_site.app.parse_target", lambda text: target)
            r = client.post("/lint", data={"url": "https://shop.example/mcp"})
        assert r.status_code == 303
    stored = app.state.storage.get(r.headers["location"].rsplit("/", 1)[1])
    assert stored.host == "127.0.0.1"
    own_all(app)
    badge = client.get("/badge/127.0.0.1.svg")
    assert badge.status_code == 200
    assert badge.text == render_badge(stored.critical)
    assert badge_text(badge) == f"{stored.critical} critical"
    assert badge_text(client.get("/badge/shop.example.svg")) == "not linted"


# ---------------------------------------------------------------- opt-in: the badge_hosts list


def hosts_app(make, *hosts):
    return make(hosts=frozenset(hosts))


def test_a_listed_host_with_a_scanner_report_shows_its_count(make):
    app, client = hosts_app(make, "shop.example")
    app.state.storage.put("shop.example", 4, "{}", source="scanner")
    assert badge_text(client.get("/badge/shop.example.svg")) == "4 critical"


def test_a_listed_host_with_an_owner_report_shows_its_count(make):
    app, client = hosts_app(make, "shop.example")
    app.state.storage.put("shop.example", 2, "{}", source="owner")
    assert badge_text(client.get("/badge/shop.example.svg")) == "2 critical"


def test_a_listed_host_with_only_visitor_reports_is_not_linted(make):
    app, client = hosts_app(make, "shop.example")
    app.state.storage.put("shop.example", 9, "{}")
    app.state.storage.put("shop.example", 9, "{}", source="visitor")
    r = client.get("/badge/shop.example.svg")
    assert r.text == render_badge(None) and r.headers["cache-control"] == ONE_HOUR


def test_a_listed_host_with_no_report_is_not_linted(make):
    _, client = hosts_app(make, "shop.example")
    assert client.get("/badge/shop.example.svg").text == render_badge(None)


def test_a_visitor_lint_through_the_real_route_does_not_change_a_listed_badge(make, clocks):
    app, client = hosts_app(make, "shop.example")
    app.state.storage.put("shop.example", 5, "{}", source="owner")
    clocks.advance(100)
    r = client.post("/lint", data={"url": "https://shop.example/mcp"})  # the fake child: 0 critical
    assert r.status_code == 303
    assert app.state.storage.count() == 2
    assert badge_text(client.get("/badge/shop.example.svg")) == "5 critical"


def test_a_visitor_lint_alone_leaves_a_listed_host_not_linted(make):
    app, client = hosts_app(make, "shop.example")
    assert client.post("/lint", data={"url": "https://shop.example/mcp"}).status_code == 303
    assert badge_text(client.get("/badge/shop.example.svg")) == "not linted"


@pytest.mark.parametrize("source", ["visitor", "scanner", "owner"])
def test_an_unlisted_host_is_not_enabled_whatever_is_stored(make, source):
    app, client = hosts_app(make, "other.example")
    app.state.storage.put("shop.example", 3, "{}", source=source)
    r = client.get("/badge/shop.example.svg")
    assert r.status_code == 200
    assert r.text == render_not_enabled()
    assert r.headers["content-type"] == "image/svg+xml"
    assert r.headers["cache-control"] == ONE_HOUR
    assert "cross-origin-resource-policy" not in r.headers
    assert_security_headers(r)
    assert client.head("/badge/shop.example.svg").headers["cache-control"] == ONE_HOUR


def test_an_empty_list_means_every_host_is_not_enabled(make):
    app, client = hosts_app(make)
    app.state.storage.put("shop.example", 3, "{}", source="owner")
    assert client.get("/badge/shop.example.svg").text == render_not_enabled()


def test_an_unlisted_host_makes_no_database_query_at_all(make, monkeypatch):
    app, client = hosts_app(make, "other.example")

    def forbidden(*args, **kwargs):
        raise AssertionError("the database was used")

    monkeypatch.setattr(app.state.storage, "latest_critical", forbidden)
    monkeypatch.setattr(app.state.storage, "_db", None)
    assert client.get("/badge/shop.example.svg").text == render_not_enabled()


def locked_client(content_dir, data_dir, clocks, hosts):
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir, badge_hosts=hosts),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
        db_timeout_s=0.2,
    )
    return app, TestClient(app, raise_server_exceptions=False)


def test_an_unlisted_host_still_gets_its_badge_while_the_database_is_locked(
    content_dir, data_dir, clocks
):
    app, client = locked_client(content_dir, data_dir, clocks, {"other.example"})
    lock = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    lock.execute("begin exclusive")
    try:
        r = client.get("/badge/shop.example.svg")
        assert r.status_code == 200 and r.text == render_not_enabled()
        assert r.headers["cache-control"] == ONE_HOUR
        assert client.get("/badge/other.example.svg").status_code == 503  # listed: as before
    finally:
        lock.close()


def test_a_listed_host_gets_the_503_while_the_database_is_locked(content_dir, data_dir, clocks):
    app, client = locked_client(content_dir, data_dir, clocks, {"shop.example"})
    lock = sqlite3.connect(data_dir / "site.db", isolation_level=None)
    lock.execute("begin exclusive")
    try:
        r = client.get("/badge/shop.example.svg")
        assert r.status_code == 503 and "cache-control" not in r.headers
    finally:
        lock.close()


def test_the_list_matches_however_the_setting_and_the_address_are_spelled(make):
    app, client = hosts_app(make, "Shop.EXAMPLE", "[2001:DB8:0:0::1]")
    for host in ("shop.example", "2001:db8::1"):
        app.state.storage.put(host, 6, "{}", source="owner")
    for path in ("shop.example", "SHOP.Example", "2001:db8::1", "[2001:DB8::1]"):
        assert badge_text(client.get(f"/badge/{path}.svg")) == "6 critical", path


@pytest.mark.parametrize(
    "path", ["/badge/shop.example:8443.svg", "/badge/shop.example.png", "/badge/a%2Fb.svg"]
)
def test_not_a_bare_host_is_still_404_even_for_a_listed_host(make, path):
    _, client = hosts_app(make, "shop.example")
    assert client.get(path).status_code == 404


def test_nothing_in_a_request_can_choose_the_source(make):
    app, client = hosts_app(make, "shop.example")
    r = client.post(
        "/lint?source=owner",
        data={"url": "https://shop.example/mcp", "source": "owner", "Source": "scanner"},
        headers={"X-Source": "owner", "Cookie": "source=owner"},
    )
    assert r.status_code == 303
    rows = app.state.storage._db.execute("select source from reports").fetchall()
    assert rows == [("visitor",)]
    assert badge_text(client.get("/badge/shop.example.svg")) == "not linted"


@pytest.mark.parametrize(
    "other", ["sub.shop.example", "evilshop.example", "shop.example.evil.example", "hop.example"]
)
def test_only_the_exact_host_is_listed_not_a_subdomain_or_a_suffix_match(make, other):
    app, client = hosts_app(make, "shop.example")
    for host in ("shop.example", other):
        app.state.storage.put(host, 3, "{}", source="owner")
    assert badge_text(client.get("/badge/shop.example.svg")) == "3 critical"
    r = client.get(f"/badge/{other}.svg")
    assert r.text == render_not_enabled()
