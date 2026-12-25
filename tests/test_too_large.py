"""A report this page cannot show: three ways in, one answer.

(a) the child's output passes the 1 MiB cap, (b) the stored report would pass its cap,
(c) the rendered page would pass MAX_PAGE_BYTES.
Each is a 502 with nothing stored, the could-not-lint layout headed "No report for {host}", the
one sentence, the local command, and the form under it with the address filled in.
Refusals first: every case is checked the same way.

A server that lists more than 2000 tools is not one of them. The tool stops there
whenever it reads a live server, so nothing was linted, and the `--url` command would stop too:
it is a could-not-lint page with no command.
"""

# ruff: noqa: F811  (the fixtures are imported from test_lint_routes and used by name)

import asyncio
import html as htmllib
import json
import re
from pathlib import Path

import pytest

from tests.test_app import assert_security_headers
from tests.test_lint_form import form_state, no_secret, saying
from tests.test_lint_routes import (  # noqa: F401
    HEADER_MARKER,
    PATH_MARKER,
    URL,
    clocks,
    fake,
    lint,
    make,
    report_id,
)
from vetlayer_site import app as app_module
from vetlayer_site import lint_child
from vetlayer_site.app import LOCAL_COMMAND, MAX_PAGE_BYTES

ROOT = Path(__file__).resolve().parent.parent
SENTENCE = (
    "This server's report is too large for this page. Run the linter on your machine instead."
)
SENTENCE_HTML = SENTENCE.replace("'", "&#39;")  # the page writes the apostrophe as an entity
TOO_MANY_HTML = (
    "This server lists more than 2,000 tools. "
    "The linter reads at most 2,000 from a server, here and on your machine."
)
COMMAND = f"{LOCAL_COMMAND} --url https://mcp.example.com/mcp"
CMD_BLOCK = f'<div class="cmd"><pre><span class="p">$ </span><code>{COMMAND}</code></pre></div>'


def is_no_report(html: str) -> bool:
    return '<h1 class="h1 sm">No report for ' in html


def assert_the_too_large_page(r, app, *, host="shop.example", address=f"{URL}/{PATH_MARKER}"):
    assert r.status_code == 502
    assert r.headers["content-type"].startswith("text/html")
    html = r.text
    assert is_no_report(html)
    assert f"<title>No report for {host}</title>" in html
    assert f'<h1 class="h1 sm">No report for {host}</h1>' in html
    assert "Could not lint" not in html
    assert "Nothing was linted, so there is no report." not in html
    assert html.count(SENTENCE_HTML) == 1
    assert html.count(CMD_BLOCK) == 1  # the command: ours, never the visitor's address or header
    assert html.index(SENTENCE_HTML) < html.index(CMD_BLOCK) < html.index('<form class="ask"')
    state = form_state(html)
    assert state["url"].get("value") == address  # the address, for the next try
    assert address not in html.replace(htmllib.escape(address), "")
    no_secret(html)
    assert "location" not in r.headers
    assert app.state.storage.count() == 0  # nothing stored
    assert app.state.slots.in_use == 0
    assert_security_headers(r)


# ---------------------------------------------------------------- the sentence is one constant


def test_the_sentence_is_one_constant_used_everywhere():
    assert lint_child.REPORT_TOO_LARGE == SENTENCE
    from vetlayer_site import runner

    assert runner.REPORT_TOO_LARGE is lint_child.REPORT_TOO_LARGE
    assert not hasattr(runner, "TOO_MUCH")  # the old runner sentence is gone
    assert lint_child.TOO_LARGE_ANSWER == "The server's answer was too large to check."
    assert MAX_PAGE_BYTES == 2 * 1024 * 1024


# ---------------------------------------------------------------- (a) the child's output cap


def test_a_child_that_prints_more_than_the_cap_gets_the_too_large_page(make):
    app, client = make(fake("huge"))
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    assert_the_too_large_page(r, app)


# ---------------------------------------------------------------- (b) the stored report's cap


def test_a_report_over_the_stored_cap_gets_the_too_large_page(make):
    app, client = make(fake("bigname"))
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    assert_the_too_large_page(r, app)


def test_a_report_over_the_stored_cap_evicts_nothing(make):
    app, client = make()
    keep = report_id(lint(client))
    app.state.lint_limiter._hits.clear()
    _, big = make(fake("bigname"))
    assert lint(big).status_code == 502
    assert app.state.storage.get(keep) is not None


# ---------------------------------------------------------------- (c) the page's own limit


def test_a_page_over_the_page_limit_gets_the_too_large_page_before_anything_is_stored(
    make, monkeypatch
):
    monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", 1000)
    app, client = make()  # a small, valid report whose page is more than 1000 bytes
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    assert_the_too_large_page(r, app)


def test_the_page_limit_counts_utf8_bytes_of_the_whole_page(make, monkeypatch):
    # The same page passes at its own size and fails one byte under it.
    app, client = make()
    first = lint(client)
    html = client.get(first.headers["location"]).content
    assert 0 < len(html) < MAX_PAGE_BYTES
    app.state.lint_limiter._hits.clear()
    monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", len(html))
    assert lint(client).status_code == 303
    app.state.lint_limiter._hits.clear()
    monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", len(html) - 1)
    assert lint(client).status_code == 502


def test_the_page_limit_counts_bytes_not_characters(make, monkeypatch):
    app, client = make()
    rid = report_id(lint(client))
    stored = json.loads(app.state.storage.get(rid).report_json)
    stored["server"] = "Fahrradgesch\u00e4ft"
    wide = app.state.storage.put("shop.example", 0, json.dumps(stored))
    page = client.get(f"/lint/{wide}")
    assert page.status_code == 200 and len(page.text) < len(page.content)
    monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", len(page.text))
    assert client.get(f"/lint/{wide}").status_code == 502


def test_the_form_mockup_has_both_sentences():
    mockup = (ROOT / "design" / "mockups" / "form-states.html").read_text(encoding="utf-8")
    assert f"<td>{lint_child.TOO_MANY_TOOLS}</td>" in mockup
    assert f"<td>{SENTENCE}</td>" in mockup


def test_a_stored_report_whose_page_has_become_too_large_gets_the_too_large_page(make, monkeypatch):
    app, client = make()
    rid = report_id(lint(client))
    monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", 1000)
    r = client.get(f"/lint/{rid}")
    assert r.status_code == 502
    assert is_no_report(r.text) and r.text.count(SENTENCE_HTML) == 1 and CMD_BLOCK in r.text
    assert r.headers["x-robots-tag"] == "noindex, nofollow"
    assert r.headers["cache-control"] == "private, no-store"
    assert app.state.storage.get(rid) is not None  # it is not deleted: it is just not shown
    assert_security_headers(r)


# ---------------------------------------------------------------- more than 2000 tools


def test_more_than_2000_tools_is_a_could_not_lint_page_with_no_command(make):
    app, client = make(saying(lint_child.TOO_MANY_TOOLS))
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 502
    assert '<h1 class="h1 sm">Could not lint shop.example</h1>' in r.text
    assert r.text.count(TOO_MANY_HTML) == 1
    assert "Nothing was linted, so there is no report." in r.text
    # a run on the visitor's machine stops at the same number, so the page does not send them there
    assert SENTENCE_HTML not in r.text and '<div class="cmd">' not in r.text
    assert not is_no_report(r.text)
    assert form_state(r.text)["url"].get("value") == f"{URL}/{PATH_MARKER}"
    no_secret(r.text)
    assert app.state.storage.count() == 0 and app.state.slots.in_use == 0
    assert_security_headers(r)


# ---------------------------------------------------------------- what stays as it was


def test_the_servers_own_answer_being_too_large_keeps_its_own_sentence_and_the_could_not_lint_page(
    make,
):
    _, client = make(saying(lint_child.TOO_LARGE_ANSWER))
    r = lint(client)
    assert r.status_code == 502
    assert "Could not lint shop.example" in r.text
    assert "The server&#39;s answer was too large to check." in r.text
    assert "Nothing was linted, so there is no report." in r.text
    assert SENTENCE_HTML not in r.text and CMD_BLOCK not in r.text


def test_a_plain_failure_is_still_the_could_not_lint_page(make):
    _, client = make(fake("crash"))
    r = lint(client)
    assert "Could not lint shop.example" in r.text and SENTENCE_HTML not in r.text


def test_the_command_never_holds_the_visitors_address_or_header(make):
    for typed in (f"{URL}/{PATH_MARKER}", "https://other.example:8443/x?k=1"):
        app, client = make(fake("huge"))
        r = lint(client, url=typed, name="Authorization", value=HEADER_MARKER)
        block = re.search(r'<div class="cmd">.*?</div>', r.text, re.S).group(0)
        assert block == CMD_BLOCK
        app.state.lint_limiter._hits.clear()


THREE_WAYS = {
    "child-output": fake("huge"),
    "stored-cap": fake("bigname"),
    "page-limit": None,  # an ordinary report, with the page limit lowered
}


@pytest.fixture(params=list(THREE_WAYS))
def too_large(request, make, monkeypatch):
    command = THREE_WAYS[request.param]
    if command is None:
        monkeypatch.setattr(app_module, "MAX_PAGE_BYTES", 1000)
        return make()
    return make(command)


def test_the_header_value_in_the_host_is_not_shown(too_large):
    # The host is replaced by "that server" when it holds the header value, as for any failure.
    _, client = too_large
    r = lint(
        client,
        url=f"https://{HEADER_MARKER}.example/mcp",
        name="Authorization",
        value=HEADER_MARKER,
    )
    assert r.status_code == 502 and "No report for that server" in r.text
    no_secret(r.text)
    assert form_state(r.text)["url"].get("value") is None


@pytest.mark.parametrize("encode", [str, lambda v: "".join(f"%{ord(c):02x}" for c in v)])
def test_the_header_value_in_the_path_is_not_written_back(too_large, encode):
    _, client = too_large
    typed = f"{URL}/{encode(HEADER_MARKER)}"
    r = lint(client, url=typed, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 502 and is_no_report(r.text)
    no_secret(r.text)
    assert typed not in r.text and encode(HEADER_MARKER) not in r.text
    assert form_state(r.text)["url"].get("value") is None


# ---------------------------------------------------------------- rendering is off the loop


def on_the_event_loop() -> bool:
    """True in the event loop's own thread. TestClient runs the loop outside the main thread, so
    comparing threads would prove nothing."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_the_page_and_the_markdown_are_made_off_the_event_loop(make, monkeypatch):
    seen = []

    def spy_on(name):
        real = getattr(app_module, name)

        def spy(report, **kw):
            seen.append((name, on_the_event_loop()))
            return real(report, **kw)

        monkeypatch.setattr(app_module, name, spy)

    _, client = make()  # the example is built here, at startup
    spy_on("report_sections")
    spy_on("to_markdown")
    rid = report_id(lint(client))
    assert client.get(f"/lint/{rid}").status_code == 200
    assert client.get(f"/lint/{rid}/report.md").status_code == 200
    assert seen == [("report_sections", False), ("report_sections", False), ("to_markdown", False)]
