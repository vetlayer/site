"""Every kind of page the site serves, built once, for the checks that look at all of them
(accessibility, page weight, print). The invented bike shop and made-up reports only."""

from dataclasses import dataclass
from pathlib import Path

from fastapi.testclient import TestClient

from tests import report_sets
from tests.conftest import REAL_CONTENT, write_post
from tests.test_lint_routes import fake, lint
from tests.test_report_page import hostile_report
from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

GONE_ID = "b" * 22
PEER = "203.0.113.9"


@dataclass(frozen=True)
class Served:
    name: str
    status: int
    html: str
    path: str = ""


def _site(root: Path, label: str, command=None, **kw):
    content = root / f"content-{label}"
    (content / "posts").mkdir(parents=True)
    (content / "rules.md").write_text((REAL_CONTENT / "rules.md").read_text())
    write_post(content, "first", "First", "2026-01-02", "A short post.\n\nSecond paragraph.\n")
    app = create_app(
        Settings(content_dir=content, data_dir=root / f"data-{label}"),
        lint_command=command or fake("ok"),
        **kw,
    )
    return app, TestClient(
        app, client=(PEER, 50000), raise_server_exceptions=False, follow_redirects=False
    )


def build_all(root: Path) -> dict[str, Served]:
    """name -> the page, as served. `root` is an empty folder to work in."""
    out: dict[str, Served] = {}

    def add(name, r, path=""):
        assert "text/html" in r.headers["content-type"], name
        out[name] = Served(name, r.status_code, r.text, path)

    app, c = _site(root, "main")
    add("home", c.get("/"), "/")
    add("home-refused", lint(c, url="not a url"))
    add("rules", c.get("/rules"), "/rules")
    add("example", c.get("/example"), "/example")
    add("posts", c.get("/posts"), "/posts")
    add("post", c.get("/posts/first"), "/posts/first")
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

    app5, c5 = _site(root, "boom")

    def boom(*_):
        raise RuntimeError("boom")

    app5.state.storage.get = boom
    add("500", c5.get(f"/lint/{clean_id}"))

    expected = {
        "home": 200, "home-refused": 400, "rules": 200, "example": 200, "posts": 200,
        "post": 200, "report-clean": 200, "report-hostile": 200, "report-bikeshop": 200,
        "report-gone": 404, "thanks": 200, "email-refused": 400, "404": 404, "405": 405,
        "could-not-lint": 502, "no-report": 502, "500": 500,
    }  # fmt: skip
    for name, status in expected.items():
        assert out[name].status == status, (name, out[name].status)
    return out
