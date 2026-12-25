"""Every kind of page the site serves, built once, for the checks that look at all of them
(accessibility, page weight, print). The invented bike shop and made-up reports only."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

import jinja2
from fastapi.testclient import TestClient

from tests import report_sets
from tests.conftest import REAL_CONTENT, write_post
from tests.long_post import BODY, DATE, TITLE
from tests.test_lint_routes import fake, lint
from tests.test_report_page import hostile_report
from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

EXPECTED_STATUS = {
    "home": 200, "home-refused": 400, "rules": 200, "example": 200, "posts": 200, "scorecard": 200, "privacy": 200,
    "post": 200, "post-long": 200, "report-clean": 200, "report-hostile": 200, "report-bikeshop": 200,
    "report-gone": 404, "thanks": 200, "email-refused": 400, "404": 404, "405": 405,
    "could-not-lint": 502, "no-report": 502, "500": 500, "home-header-error": 400,
    "email-429": 429, "lint-429": 429, "posts-empty": 200, "503": 503,
}  # fmt: skip

PAGE_NAMES = list(EXPECTED_STATUS)

# Names of the templates rendered while the pages were built (a template that no page reaches
# is a page nobody checks).
RENDERED: set[str] = set()

GONE_ID = "b" * 22
PEER = "203.0.113.9"


@dataclass(frozen=True)
class Served:
    name: str
    status: int
    html: str
    path: str = ""
    set_cookie: str | None = None


def _site(root: Path, label: str, command=None, posts=True, **kw):
    content = root / f"content-{label}"
    (content / "posts").mkdir(parents=True)
    (content / "rules.md").write_text((REAL_CONTENT / "rules.md").read_text())
    if posts:
        write_post(content, "first", "First", "2026-01-02", "A short post.\n\nSecond paragraph.\n")
        write_post(content, "long", TITLE, DATE, BODY)
    app = create_app(
        Settings(content_dir=content, data_dir=root / f"data-{label}"),
        lint_command=command or fake("ok"),
        clock=lambda: 1000.0,  # the limiters' windows never pass, however slow the machine is
        **kw,
    )
    return app, TestClient(
        app, client=(PEER, 50000), raise_server_exceptions=False, follow_redirects=False
    )


def build_all(root: Path) -> dict[str, Served]:
    """name -> the page, as served. `root` is an empty folder to work in."""
    real = jinja2.Environment.get_template

    def spy(self, name, *a, **k):
        RENDERED.add(name)
        return real(self, name, *a, **k)

    jinja2.Environment.get_template = spy
    try:
        return _build_all(root)
    finally:
        jinja2.Environment.get_template = real


def _build_all(root: Path) -> dict[str, Served]:
    out: dict[str, Served] = {}

    def add(name, r, path=""):
        assert "text/html" in r.headers["content-type"], name
        out[name] = Served(name, r.status_code, r.text, path, r.headers.get("set-cookie"))

    app, c = _site(root, "main")
    add("home", c.get("/"), "/")
    add("home-refused", lint(c, url="not a url"))
    add("rules", c.get("/rules"), "/rules")
    add("example", c.get("/example"), "/example")
    add("scorecard", c.get("/scorecard"), "/scorecard")
    add("privacy", c.get("/privacy"), "/privacy")
    add("posts", c.get("/posts"), "/posts")
    add("post", c.get("/posts/first"), "/posts/first")
    add("post-long", c.get("/posts/long"), "/posts/long")
    store = app.state.storage
    clean_id = store.put("shop.example", 0, report_sets.clean().model_dump_json())
    add("report-clean", c.get(f"/lint/{clean_id}"), f"/lint/{clean_id}")
    bad = hostile_report()
    bad_id = store.put("shop.example", bad.summary.critical, bad.model_dump_json())
    add("report-hostile", c.get(f"/lint/{bad_id}"), f"/lint/{bad_id}")
    shop_id = store.put("shop.example", 0, report_sets.example().model_dump_json())
    add("report-bikeshop", c.get(f"/lint/{shop_id}"), f"/lint/{shop_id}")
    add("report-gone", c.get(f"/lint/{GONE_ID}"), f"/lint/{GONE_ID}")
    add("thanks", c.post("/updates", data={"email": "rider@shop.example"}))
    add("email-refused", c.post("/updates", data={"email": "not an email"}))
    add("404", c.get("/nope"), "/nope")
    add("405", c.post("/rules"))

    _, failing = _site(root, "failing", fake("failed"))
    add("could-not-lint", lint(failing))

    _, huge = _site(root, "huge", fake("huge"))
    add("no-report", lint(huge))

    add("home-header-error", lint(c, url="https://shop.example/mcp", name="Authorization"))
    add("email-429", c.post("/updates", data={"email": "rider@shop.example"}))

    _, limited = _site(root, "limited")
    lint(limited)
    add("lint-429", lint(limited))

    _, empty = _site(root, "empty", posts=False)
    add("posts-empty", empty.get("/posts"), "/posts")

    app6, c6 = _site(root, "busy")

    def locked(*_):
        raise sqlite3.OperationalError("database is locked")

    app6.state.storage.get = locked
    add("503", c6.get(f"/lint/{clean_id}"))

    app5, c5 = _site(root, "boom")

    def boom(*_):
        raise RuntimeError("boom")

    app5.state.storage.get = boom
    add("500", c5.get(f"/lint/{clean_id}"))

    for name, status in EXPECTED_STATUS.items():
        assert out[name].status == status, (name, out[name].status)
    assert list(out) != [] and set(out) == set(EXPECTED_STATUS)
    return out
