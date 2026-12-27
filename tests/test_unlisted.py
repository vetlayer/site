"""A visitor's report is unlisted: a crawler cannot find it, and no link or log carries its id."""

import ast
import json
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests import report_sets
from tests.conftest import write_post
from tests.test_lint_routes import fake, lint, report_id
from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
GONE = "b" * 22
NOINDEX = "noindex, nofollow"
SUFFIXES = ["", "/report.json", "/report.md"]


@pytest.fixture
def site(content_dir, data_dir):
    write_post(content_dir, "first", "First", "2026-01-02", "Body.\n")
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir, badge_hosts={"shop.example"}),
        lint_command=fake("ok"),
    )
    return app, TestClient(app, raise_server_exceptions=False, follow_redirects=False)


# ---------------------------------------------------------------- the headers on every answer


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_every_answer_under_lint_id_says_noindex_even_when_gone(site, suffix):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    for path, status in ((f"/lint/{rid}{suffix}", 200), (f"/lint/{GONE}{suffix}", 404)):
        r = client.get(path)
        assert r.status_code == status, path
        assert r.headers["x-robots-tag"] == NOINDEX, path
        if status == 200:
            assert r.headers["cache-control"] == "private, no-store"
        assert client.head(path).headers["x-robots-tag"] == NOINDEX, path
    for bad in ("short", "x" * 40, "a%20b", "...."):
        assert client.get(f"/lint/{bad}{suffix}").headers["x-robots-tag"] == NOINDEX, bad


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_a_wrong_method_on_a_report_path_says_noindex(site, suffix):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    r = client.post(f"/lint/{rid}{suffix}")
    assert r.status_code == 405 and r.headers["x-robots-tag"] == NOINDEX


def test_a_storage_error_and_a_crash_on_a_report_path_say_noindex(site, monkeypatch):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())

    def broken(*_):
        raise RuntimeError("boom")

    monkeypatch.setattr(app.state.storage, "get", broken)
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 500 and r.headers["x-robots-tag"] == NOINDEX
    assert rid not in r.text

    def locked(*_):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app.state.storage, "get", locked)
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 503 and r.headers["x-robots-tag"] == NOINDEX


def test_a_report_too_large_to_show_says_noindex_and_no_store(site):
    from vetlayer_site import app as app_module

    app, client = site
    rid = report_id(lint(client))
    old = app_module.MAX_PAGE_BYTES
    app_module.MAX_PAGE_BYTES = 1000
    try:
        r = client.get(f"/lint/{rid}")
    finally:
        app_module.MAX_PAGE_BYTES = old
    assert r.status_code == 502
    assert r.headers["x-robots-tag"] == NOINDEX
    assert r.headers["cache-control"] == "private, no-store"


def test_the_public_pages_are_not_marked_noindex(site):
    _, client = site
    for path in ("/", "/rules", "/example", "/example/report.json", "/posts", "/scorecard"):
        assert "x-robots-tag" not in client.get(path).headers, path


# ---------------------------------------------------------------- the same in the page, and no robots.txt


class Robots(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_head = False
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "head":
            self.in_head = True
        if tag == "meta" and a.get("name", "").lower() == "robots":
            assert self.in_head
            self.found.append(a["content"])

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False


def robots_meta(html: str) -> list[str]:
    parser = Robots()
    parser.feed(html)
    return parser.found


def test_a_report_page_says_noindex_in_a_meta_tag_too(site):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.example().model_dump_json())
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 200 and robots_meta(r.text) == [NOINDEX]


def test_every_other_page_under_lint_says_noindex_in_a_meta_tag_too(site, monkeypatch):
    from vetlayer_site import app as app_module

    app, client = site
    rid = report_id(lint(client))
    answers = [client.get(f"/lint/{GONE}"), client.get("/lint/short"), client.post(f"/lint/{rid}")]
    with monkeypatch.context() as patch:
        patch.setattr(app_module, "MAX_PAGE_BYTES", 1000)
        answers.append(client.get(f"/lint/{rid}"))

    def broken(*_):
        raise RuntimeError("boom")

    monkeypatch.setattr(app.state.storage, "get", broken)
    answers.append(client.get(f"/lint/{rid}"))
    assert [r.status_code for r in answers] == [404, 404, 405, 502, 500]
    for r in answers:
        assert robots_meta(r.text) == [NOINDEX], r.status_code


def test_the_public_pages_have_no_robots_meta_tag(site):
    _, client = site
    for path in ("/", "/rules", "/example", "/posts", "/posts/first", "/scorecard"):
        r = client.get(path)
        assert r.status_code == 200 and robots_meta(r.text) == [], path


def test_no_robots_txt_keeps_a_crawler_from_reading_noindex(site):
    """A crawler that may not fetch a report never sees its noindex, so nothing is disallowed."""
    _, client = site
    r = client.get("/robots.txt")
    assert r.status_code == 404 and "disallow" not in r.text.lower()


# ---------------------------------------------------------------- no id on a crawlable page


class Hrefs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in {"a", "link"} and a.get("href"):
            self.hrefs.append(a["href"])

    handle_startendtag = handle_starttag


def crawl(client, start="/"):
    """Every same-site page reachable from `start` by links, as {path: response}."""
    seen, todo = {}, [start]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen[path] = client.get(path)
        parser = Hrefs()
        parser.feed(seen[path].text)
        for href in parser.hrefs:
            target = href.split("#")[0].split("?")[0]
            if target.startswith("/") and not target.startswith("//") and target not in seen:
                todo.append(target)
    return seen


def test_a_crawl_from_the_home_page_finds_no_report_id_and_no_lint_link(site):
    app, client = site
    first = report_id(lint(client, url="https://shop.example/mcp"))
    second = app.state.storage.put("shop.example", 0, report_sets.example().model_dump_json())
    app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    pages = crawl(client) | crawl(client, "/posts") | crawl(client, "/posts/first")
    assert {"/", "/rules", "/example", "/posts", "/posts/first"} <= set(pages)
    assert "/badge/shop.example.svg" not in pages  # not linked, so a crawler never finds it
    for path, r in pages.items():
        blob = r.text + json.dumps(dict(r.headers))
        for rid in (first, second):
            assert rid not in blob, path
        assert not re.search(r"/lint/[^\"'\s<]", r.text), path
        assert "/lint/" not in json.dumps(dict(r.headers)), path


def test_no_report_id_in_the_badge_the_thanks_page_or_an_updates_answer(site):
    app, client = site
    rid = report_id(lint(client, url="https://shop.example/mcp"))
    answers = [
        client.get("/badge/shop.example.svg"),
        client.get("/badge/other.example.svg"),
        client.post("/updates", data={"email": "a@b.example"}),
        client.post("/updates", data={"email": "a@b.example", "report": rid}),
        client.post("/updates", data={"email": "nope", "report": rid}),
        client.post("/updates", data={"email": "a@b.example", "report": GONE}),
    ]
    for r in answers:
        blob = r.text + json.dumps(dict(r.headers))
        assert rid not in blob and "/lint/" not in blob, r.url


# ---------------------------------------------------------------- no Referer to another site


@pytest.mark.parametrize("path", ["/", "/rules", "/example", "/posts", "/posts/first", "/nope"])
def test_every_kind_of_response_says_no_referrer(site, path):
    _, client = site
    assert client.get(path).headers["referrer-policy"] == "no-referrer"


def test_errors_static_files_and_downloads_say_no_referrer(site, monkeypatch):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    answers = [
        client.get("/static/site.css"),
        client.get("/static/preview.png"),
        client.get("/static/fonts/atkinson-hyperlegible-next-latin-400-normal.woff2"),
        client.get("/static/nope.css"),
        client.get("/healthz"),
        client.get("/robots.txt"),
        client.get("/badge/shop.example.svg"),
        client.get("/example/report.json"),
        client.get("/example/report.md"),
        client.get(f"/lint/{rid}"),
        client.get(f"/lint/{rid}/report.json"),
        client.get(f"/lint/{rid}/report.md"),
        client.get(f"/lint/{GONE}"),
        client.post("/lint", data={"url": "nope"}),
        client.post("/rules"),
        client.get("/lint"),
        client.post("/updates", data={"email": "x"}),
    ]
    monkeypatch.setattr(app.state.storage, "get", lambda *_: 1 / 0)
    answers.append(client.get(f"/lint/{rid}"))  # a 500
    assert answers[-1].status_code == 500
    for r in answers:
        assert r.headers["referrer-policy"] == "no-referrer", (r.url, r.status_code)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.anchors: list[dict] = []
        self.loaded: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a":
            self.anchors.append(a)
        for key in ("src", "href", "action", "data", "poster", "srcset"):
            if key in a and tag != "a":
                self.loaded.append(a[key])

    handle_startendtag = handle_starttag


def test_a_report_page_links_stay_on_the_site_or_say_noreferrer(site):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.example().model_dump_json())
    page = Page()
    page.feed(client.get(f"/lint/{rid}").text)
    assert page.anchors
    for a in page.anchors:
        href = a["href"]
        same_site = href.startswith("/") and not href.startswith("//") or href.startswith("#")
        assert same_site or "noreferrer" in a.get("rel", "").split(), href
    for url in page.loaded:  # stylesheet, icon, script: the site's own
        assert url.startswith("#") or (url.startswith("/") and not url.startswith("//")), url


# ---------------------------------------------------------------- nothing logged


def test_the_dockerfile_command_has_no_access_log():
    dockerfile = (ROOT / "Dockerfile").read_text()
    command = re.search(r"^CMD (\[.*\])$", dockerfile, re.MULTILINE)
    assert command
    words = json.loads(command.group(1))
    assert "--no-access-log" in words
    assert "--access-log" not in words and "--log-config" not in words


def test_the_app_never_calls_logging_or_print():
    for path in (ROOT / "vetlayer_site").glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert all(n.name != "logging" for n in node.names), path.name
            if isinstance(node, ast.ImportFrom):
                assert node.module != "logging", path.name
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", path.name


def test_a_request_for_a_report_writes_no_log_record(site, caplog):
    app, client = site
    rid = report_id(lint(client, url="https://shop.example/mcp"))
    caplog.set_level(0)
    caplog.clear()
    client.get(f"/lint/{rid}")
    client.get(f"/lint/{GONE}")
    client.post("/updates", data={"email": "a@b.example", "report": rid})
    # The test client's own library logs each request; the app and its server must not.
    ours = [r for r in caplog.records if not r.name.startswith(("httpx", "httpcore"))]
    assert [r for r in ours if r.name.startswith("vetlayer_site")] == []
    assert all(rid not in r.getMessage() for r in ours)


def test_the_redirect_to_a_new_report_is_private_too(site):
    """Its Location holds the id."""
    _, client = site
    r = client.post("/lint", data={"url": "https://mcp.example.com/mcp"})
    assert r.status_code == 303 and r.headers["location"].startswith("/lint/")
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
