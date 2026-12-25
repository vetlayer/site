"""The report page: the tool's sections inside the site's layout, the two downloads, the closing
band, and the example. Refusals (dead links, odd shapes, hostile text) come first."""

import json
import re
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from vetlayer.render import Report, report_sections, to_markdown

from tests import report_sets
from tests.test_app import assert_security_headers
from tests.test_layout import links
from vetlayer_site import app as app_module
from vetlayer_site.app import CI_COMMAND, LOCAL_COMMAND, create_app
from vetlayer_site.settings import Settings

NOW = 1_700_000_000.0  # 2023-11-14 22:13 UTC
GONE_ID = "b" * 22
BADGE = "Badges are enabled per host, on request; this report does not change any badge."
MAIL_SENTENCE = (
    "The address is kept with this server's host name and the time you sent it, and nothing else."
)
HOME_SENTENCE = "We keep the address and the time you sent it, and nothing else."


@pytest.fixture
def site(content_dir, data_dir):
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), wall_clock=lambda: NOW)
    return app, TestClient(app, raise_server_exceptions=False)


def store(app, report: Report, host="shop.example") -> str:
    return app.state.storage.put(host, report.summary.critical, report.model_dump_json())


def raw_store(app, text: str, host="shop.example") -> str:
    return app.state.storage.put(host, 0, text)


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    handle_startendtag = handle_starttag


def tags(html: str):
    p = Tags()
    p.feed(html)
    return p.tags


def marked(html: str) -> list[str]:
    return [a[2].strip() for a in links(html) if a[1].get("aria-current")]


# ---------------------------------------------------------------- dead links, both downloads


@pytest.mark.parametrize("suffix", ["", "/report.json", "/report.md"])
def test_a_dead_malformed_or_expired_id_is_the_report_gone_page_everywhere(site, suffix):
    app, client = site
    gone = client.get("/lint/" + GONE_ID).text
    for bad in (GONE_ID, "short", "x" * 40, "a%20b", "." * 22):
        r = client.get(f"/lint/{bad}{suffix}")
        assert r.status_code == 404 and r.text == gone, bad
        assert r.headers["content-type"].startswith("text/html")
        assert_security_headers(r)
    rid = store(app, report_sets.clean())
    app_module_time = app.state.storage._clock
    app.state.storage._clock = lambda: NOW + 8 * 86400
    try:
        r = client.get(f"/lint/{rid}{suffix}")
        assert r.status_code == 404 and r.text == gone
    finally:
        app.state.storage._clock = app_module_time


@pytest.mark.parametrize("suffix", ["/report.json", "/report.md"])
def test_an_unreadable_stored_report_is_gone_and_deleted_on_both_downloads(site, suffix):
    app, client = site
    rid = raw_store(app, "not a report")
    r = client.get(f"/lint/{rid}{suffix}")
    assert r.status_code == 404 and "This report is gone" in r.text
    assert app.state.storage.count() == 0


@pytest.mark.parametrize(
    "path",
    [
        "/lint/{id}/report.json",
        "/lint/{id}/report.md",
        "/example/report.json",
        "/example/report.md",
    ],
)
def test_the_downloads_answer_get_only(site, path):
    app, client = site
    rid = store(app, report_sets.clean())
    assert client.post(path.format(id=rid)).status_code == 405
    assert client.get(path.format(id=rid)).status_code == 200


# ---------------------------------------------------------------- older shapes never give a 500


OLD_SHAPE = {
    "server": "oldshop",
    "server_version": "1",
    "tools": [
        {
            "name": "delete_ticket",
            "findings": [{"rule": "R9", "severity": "critical", "message": "a write: add a token"}],
        }
    ],
    "summary": {"tools": 1, "findings": 1, "critical": 1, "warning": 0, "info": 0},
}


@pytest.mark.parametrize(
    "shape",
    [
        OLD_SHAPE,  # findings inside the tools, no top-level list
        {
            **OLD_SHAPE,
            "findings": [
                {
                    "rule": "R9",
                    "severity": "critical",
                    "tool": "delete_ticket",
                    "message": "a write: add a token",
                    "doc": "https://x.example/",
                }
            ],
        },
        {**OLD_SHAPE, "findings": []},  # loads: the stored per-tool list is dropped
        {"server": "x"},
        [],
    ],
    ids=["no-top-level", "no-fix-or-evidence", "loads", "tiny", "not-an-object"],
)
@pytest.mark.parametrize("suffix", ["", "/report.json", "/report.md"])
def test_a_report_in_an_older_shape_is_a_page_or_the_gone_page_never_a_500(site, shape, suffix):
    app, client = site
    rid = raw_store(app, json.dumps(shape))
    r = client.get(f"/lint/{rid}{suffix}")
    assert r.status_code in (200, 404), r.text[:200]
    if r.status_code == 404:
        assert "This report is gone" in r.text


def test_a_report_the_renderer_fails_on_is_an_error_page_and_is_not_deleted(site, monkeypatch):
    """The fault is then ours, not the report's: the next deploy may show it again."""
    app, client = site
    rid = store(app, hostile_report())

    def broken(*args, **kwargs):
        raise RuntimeError("hunter2")

    with monkeypatch.context() as m:
        m.setattr(app_module, "report_sections", broken)
        r = client.get(f"/lint/{rid}")
    assert r.status_code == 500 and "hunter2" not in r.text
    assert_security_headers(r)
    assert client.get(f"/lint/{rid}").status_code == 200


# ---------------------------------------------------------------- hostile text


HOSTILE = "</h1><script>alert(1)</script><img src=x onerror=alert(2)>&amp;\u202e\u2066\x07\x1b[31m"


def hostile_report() -> Report:
    bad = HOSTILE
    tools = [
        report_sets.tool(
            f"get_{bad}",
            f"{bad} " + report_sets.varied(1),
            {bad: {"type": "string", "description": bad}},
        ),
        report_sets.tool("post_" + bad, bad),
        report_sets.tool("delete_ticket", report_sets.varied(2)),
        report_sets.tool("get_a_b", report_sets.varied(3)),
        report_sets.tool("get_c_d", report_sets.varied(4)),
    ]
    from vetlayer.render import build_report
    from vetlayer.rules import run
    from vetlayer.surface import Surface

    surface = Surface(tools=tools, server_name=bad, server_version=bad)
    return build_report(surface, run(surface))


@pytest.mark.parametrize("where", ["stored", "example-shaped"])
def test_hostile_server_text_is_escaped_on_the_page(site, where):
    app, client = site
    rid = store(app, hostile_report(), host="shop.example")
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 200
    html = r.text
    assert (
        "<script" not in html.replace('<script src="/static/site.js" defer></script>', "").lower()
    )
    assert "onerror" not in "".join(k for _, a in tags(html) for k in a)
    for name, attrs in ((t, a) for t, a in tags(html)):
        assert name not in {"img", "iframe", "object", "embed", "link"} or name == "link"
        assert not any(k.startswith("on") or k == "style" for k in attrs)
    for bad in ("\u202e", "\u2066", "\x07", "\x1b"):
        assert bad not in html
    assert html.count("<h1") == 1
    assert "&lt;" in html
    assert_security_headers(r)
    md = client.get(f"/lint/{rid}/report.md")
    assert md.status_code == 200 and "\u202e" not in md.text and "\x1b" not in md.text
    for name, value in r.headers.items():
        assert "alert" not in name + value


def test_no_server_text_reaches_a_header_or_a_filename(site):
    app, client = site
    rid = store(app, hostile_report())
    for path in (f"/lint/{rid}", f"/lint/{rid}/report.json", f"/lint/{rid}/report.md"):
        r = client.get(path)
        head = "".join(f"{k}: {v}\n" for k, v in r.headers.items())
        assert "alert" not in head and "</h1>" not in head and "shop.example" not in head
    assert (
        client.get(f"/lint/{rid}/report.json").headers["content-disposition"]
        == 'attachment; filename="vetlayer-report.json"'
    )


# ---------------------------------------------------------------- the stored page


def test_the_stored_page_is_the_layout_with_the_sections_inside_main(site):
    app, client = site
    rid = store(app, report_sets.example())
    r = client.get(f"/lint/{rid}")
    html = r.text
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<link rel="stylesheet" href="/static/site.css">' in html
    assert html.count('<header class="mast">') == 1 and html.count("<footer") == 1
    assert "<style" not in html and "REPORT_CSS" not in html
    sections = report_sections(
        report_sets.example(),
        meta="9 tools read on November 14, 2023. Unlisted link, kept for up to 7 days.",
        actions=[
            ("Download JSON", f"/lint/{rid}/report.json"),
            ("Copy as Markdown", f"/lint/{rid}/report.md"),
        ],
        rules_url="/rules",
        ci_command=CI_COMMAND,
    )
    main = html[html.index("<main>") : html.index("</main>")]
    assert sections in main
    assert html.index("</main>") < html.index("<footer")
    assert main.index(sections) < main.index('class="closing pine"')


def test_the_title_is_the_stored_host_not_the_servers_own_name(site):
    app, client = site
    rid = store(app, hostile_report(), host="shop.example")
    html = client.get(f"/lint/{rid}").text
    assert "<title>shop.example: VetLayer lint report</title>" in html
    assert "<title>" in html and html.count("<title>") == 1


@pytest.mark.parametrize(
    ("report", "meta"),
    [
        (
            report_sets.example,
            "9 tools read on November 14, 2023. Unlisted link, kept for up to 7 days.",
        ),
        (
            lambda: report_sets.report_of([report_sets.tool("find_one", report_sets.WHEN)]),
            "1 tool read on November 14, 2023. Unlisted link, kept for up to 7 days.",
        ),
    ],
)
def test_the_meta_line_says_the_count_the_utc_date_and_the_kept_time(site, report, meta):
    app, client = site
    rid = store(app, report())
    assert f'<p class="meta">{meta}</p>' in client.get(f"/lint/{rid}").text


def test_the_day_has_no_leading_zero_and_the_date_is_utc(site):
    app, client = site
    app.state.storage._clock = lambda: 1_704_153_600 + 3600  # January 2, 2024, 00:00 UTC + 1 h
    rid = store(app, report_sets.clean())
    assert " read on January 2, 2024." in client.get(f"/lint/{rid}").text


def test_the_stored_page_carries_the_private_headers_and_the_security_headers(site):
    app, client = site
    r = client.get(f"/lint/{store(app, report_sets.clean())}")
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert_security_headers(r)


def test_the_two_actions_are_plain_links_to_the_two_downloads(site):
    app, client = site
    rid = store(app, report_sets.clean())
    html = client.get(f"/lint/{rid}").text
    acts = re.search(r'<div class="acts">(.*?)</div>', html, re.S).group(1)
    assert re.findall(r'<a class="btn ghost" href="([^"]+)"[^>]*>([^<]+)</a>', acts) == [
        (f"/lint/{rid}/report.json", "Download JSON"),
        (f"/lint/{rid}/report.md", "Copy as Markdown"),
    ]
    assert "<button" not in acts


def test_no_link_of_a_stored_page_is_marked_current(site):
    app, client = site
    assert marked(client.get(f"/lint/{store(app, report_sets.clean())}").text) == []


# ---------------------------------------------------------------- the closing band


def band(html: str) -> str:
    return html[
        html.index('<section class="closing pine">') : html.index(
            "</section>", html.index('<section class="closing pine">')
        )
    ]


def test_the_closing_band_of_a_stored_page(site):
    app, client = site
    rid = store(app, report_sets.clean())
    html = client.get(f"/lint/{rid}").text
    b = band(html)
    assert '<h2 class="h2">Five rules need more than a tool list</h2>' in b
    assert (
        "R8, R10, R12 and R14 are decided from recorded sessions, and R13 from your playbooks. "
        "A URL cannot show either, so this report leaves them open."
    ) in b
    assert re.search(r'<a class="more" href="/rules#r8">See what those five check</a>', b)
    form = re.search(
        r'<form class="mail" method="post" action="/updates">.*?</form>', b, re.S
    ).group(0)
    assert f'<input type="hidden" name="report" value="{rid}">' in form
    assert 'type="email"' in form and 'name="email"' in form and "Send me updates" in form
    assert "Email me about VetLayer updates" in form
    assert MAIL_SENTENCE in form
    assert form.count("7 days") == 1
    assert (
        "This report is kept for up to 7 days, until 2023-11-21 22:13 UTC at the latest. "
        "Anyone with this link can open it."
    ) in form
    assert BADGE in form
    assert form.index(MAIL_SENTENCE) < form.index("This report is kept")
    assert html.count("<form") == 1 and html.count('class="mail"') == 1
    assert html.index("</main>") > html.index('class="closing pine"')


def test_the_closing_band_of_the_example_is_the_homepages_form(site):
    _, client = site
    html = client.get("/example").text
    b = band(html)
    assert "Five rules need more than a tool list" in b
    assert HOME_SENTENCE in b
    assert 'name="report"' not in html
    assert "kept for up to 7 days" not in html and "Anyone with this link" not in html
    assert "Badges are enabled" not in html
    home = client.get("/").text
    assert re.search(r'<form class="mail".*?</form>', home, re.S).group(0) == re.search(
        r'<form class="mail".*?</form>', b, re.S
    ).group(0)


# ---------------------------------------------------------------- the example


def test_the_example_page_is_the_layout_with_its_own_title_meta_and_actions(site):
    _, client = site
    r = client.get("/example")
    html = r.text
    assert r.status_code == 200
    assert "<title>bikeshop: VetLayer lint report</title>" in html
    assert (
        '<p class="meta">9 tools, from a saved list. A made-up server, written to break the rules.</p>'
    ) in html
    assert marked(html) == ["Example report"]
    acts = re.search(r'<div class="acts">(.*?)</div>', html, re.S).group(1)
    assert re.findall(r'href="([^"]+)"[^>]*>([^<]+)</a>', acts) == [
        ("/example/report.json", "Download JSON"),
        ("/example/report.md", "Copy as Markdown"),
    ]
    assert "x-robots-tag" not in r.headers and "no-store" not in r.headers.get("cache-control", "")
    assert CI_COMMAND not in html or "Nothing to fix" in html


def test_the_example_downloads_are_the_example_report_and_are_indexable(site):
    _, client = site
    report = report_sets.example()
    js = client.get("/example/report.json")
    assert js.status_code == 200 and js.headers["content-type"].split(";")[0] == "application/json"
    assert js.headers["content-disposition"] == 'attachment; filename="vetlayer-report.json"'
    assert json.loads(js.text) == report.model_dump()
    md = client.get("/example/report.md")
    assert md.headers["content-type"] == "text/plain; charset=utf-8"
    assert "content-disposition" not in md.headers
    assert md.text == to_markdown(report)
    for r in (js, md):
        assert "x-robots-tag" not in r.headers and "no-store" not in r.headers.get(
            "cache-control", ""
        )
        assert_security_headers(r)


# ---------------------------------------------------------------- the stored downloads


def test_the_json_download_is_compact_and_the_report(site):
    app, client = site
    report = report_sets.example()
    rid = store(app, report)
    r = client.get(f"/lint/{rid}/report.json")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == "application/json"
    assert r.headers["content-disposition"] == 'attachment; filename="vetlayer-report.json"'
    body = r.text
    assert json.loads(body) == report.model_dump()
    assert body == json.dumps(json.loads(body), separators=(",", ":"), ensure_ascii=True)
    assert "\n" not in body  # never indented
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert_security_headers(r)


def test_the_markdown_download_is_plain_text_and_inline(site):
    app, client = site
    report = report_sets.mixed_severity()
    rid = store(app, report)
    r = client.get(f"/lint/{rid}/report.md")
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/plain; charset=utf-8"
    assert "content-disposition" not in r.headers
    assert r.text == to_markdown(report)
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert_security_headers(r)


# ---------------------------------------------------------------- the markup and the cost


@pytest.mark.parametrize("name", sorted(report_sets.ALL))
def test_every_report_set_renders_a_page_and_both_downloads(site, name):
    app, client = site
    rid = store(app, report_sets.ALL[name]())
    for suffix in ("", "/report.json", "/report.md"):
        assert client.get(f"/lint/{rid}{suffix}").status_code == 200, (name, suffix)


def test_the_example_still_renders_at_startup_and_touches_no_database(
    content_dir, data_dir, monkeypatch
):
    from vetlayer_site import storage

    def refuse(*a, **k):
        raise AssertionError("no database")

    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir))
    for name in ("get", "put", "ping", "purge", "latest_critical", "count"):
        monkeypatch.setattr(app.state.storage, name, refuse)
    client = TestClient(app, raise_server_exceptions=False)
    for path in ("/example", "/example/report.json", "/example/report.md"):
        assert client.get(path).status_code == 200
    assert storage  # imported for the monkeypatch targets' module


def test_ci_command_is_the_local_command_with_the_url_and_the_fail_on():
    assert CI_COMMAND == f"{LOCAL_COMMAND} --url https://mcp.example.com/mcp --fail-on warning"
    assert CI_COMMAND == "uvx vetlayer lint --url https://mcp.example.com/mcp --fail-on warning"


def test_the_template_marks_the_sections_safe_in_exactly_one_place():
    from pathlib import Path

    text = (Path(app_module.__file__).parent / "templates" / "report.html").read_text()
    assert text.count("| safe") + text.count("|safe") == 1
    assert 'extends "base.html"' in text
    assert not hasattr(app_module, "wrap_report") and not hasattr(app_module, "REPORT_HEADER")
