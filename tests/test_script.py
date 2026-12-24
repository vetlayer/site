"""The site's one script (D45): what it may contain, how it is served and loaded, and that every
page works when it is missing. What it does in a browser is checked by hand (see the pull
request); the suite has no browser."""

# ruff: noqa: F811  (the fixtures are imported from test_lint_routes and used by name)

import inspect
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import SITE_SCRIPT, without_site_script, write_post
from tests.test_app import assert_security_headers
from tests.test_lint_routes import URL, clocks, fake, lint, make, parse, report_id  # noqa: F401
from vetlayer_site import app as app_module
from vetlayer_site.app import create_app
from vetlayer_site.lint_child import LINT_TIMEOUT_S
from vetlayer_site.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "vetlayer_site"
SOURCE = (PACKAGE / "static" / "site.js").read_text(encoding="utf-8")
MOCKUP = (ROOT / "design" / "mockups" / "form-states.html").read_text(encoding="utf-8")


# ---------------------------------------------------------------- the file


def test_it_is_served_as_javascript_with_the_security_headers(client):
    r = client.get("/static/site.js")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] in {"text/javascript", "application/javascript"}
    assert_security_headers(r)
    assert r.text == SOURCE


def test_the_policy_allows_scripts_from_the_site_and_nothing_else(client):
    policy = client.get("/static/site.js").headers["content-security-policy"]
    assert "script-src 'self'" in policy and "default-src 'none'" in policy
    assert "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
    assert "unsafe-eval" not in policy


BANNED = [
    "fetch", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "import", "require",
    "cookie", "localStorage", "sessionStorage", "indexedDB", "caches",
    "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "document.writeln",
    "eval", "Function", "setInterval", "Worker", "postMessage", "location", "window.open",
    "srcdoc", "createContextualFragment", "DOMParser",
]  # fmt: skip


@pytest.mark.parametrize("word", BANNED)
def test_the_source_never_uses(word):
    assert not re.search(rf"(?<![\w$]){re.escape(word)}(?![\w$])", SOURCE), word


def test_the_source_has_no_url_no_timer_string_and_is_strict_and_small():
    assert "http" not in SOURCE and "//" not in SOURCE.replace("/*", "").split("*/", 1)[-1]
    assert re.search(r'^"use strict";$', SOURCE, flags=re.M)
    assert re.findall(r"setTimeout\(\s*(\S)", SOURCE) == [
        "f",
        "f",
    ]  # two timers, each a function, never a string
    assert len(SOURCE.splitlines()) < 200 and len(SOURCE.encode()) < 8000


def test_text_goes_in_with_textcontent_only():
    assert "textContent" in SOURCE
    assert "createElement" in SOURCE and "innerText" in SOURCE  # innerText is only read


# ---------------------------------------------------------------- the words


def mockup_busy_and_label():
    busy = re.search(r'<p class="busy" role="status">(.*?)</p>', MOCKUP, flags=re.S)
    label = re.search(r'<button class="btn" type="submit" disabled>(.*?)</button>', MOCKUP)
    assert busy and label
    return busy.group(1), label.group(1)


def test_the_sentence_and_the_label_are_the_mockups_word_for_word():
    busy, label = mockup_busy_and_label()
    assert label == "Reading the tool list"
    assert f'"{busy}"' in SOURCE
    assert f'"{label}"' in SOURCE


def test_the_number_of_seconds_is_the_runs_deadline():
    assert LINT_TIMEOUT_S == 8
    busy, _ = mockup_busy_and_label()
    assert f"stops after {int(LINT_TIMEOUT_S)} seconds" in busy
    assert f"A run stops after {int(LINT_TIMEOUT_S)} seconds if there is no answer." in SOURCE


def test_the_copy_button_words_and_class():
    assert '"Copy"' in SOURCE and '"Copied"' in SOURCE and '"copy"' in SOURCE
    assert "aria-live" in SOURCE and '"polite"' in SOURCE
    assert "2000" in SOURCE and "writeText" in SOURCE


# ---------------------------------------------------------------- how pages load it


def test_every_page_has_exactly_the_one_script_tag_in_the_head_with_an_empty_body(content_dir):
    write_post(content_dir, "first", "First", "2026-01-02")
    client = TestClient(
        create_app(Settings(content_dir=content_dir, data_dir=content_dir.parent / "d")),
        raise_server_exceptions=False,
    )
    for path in ("/", "/rules", "/posts", "/posts/first", "/nope", "/posts/nope"):
        text = client.get(path).text
        assert text.count(SITE_SCRIPT) == 1, path
        assert len(re.findall(r"<script\b", text, flags=re.I)) == 1, path
        assert re.search(r"<script src=\"/static/site.js\" defer></script>", text), path
        head, body = text.split("</head>")[0], text.split("</head>")[1]
        assert SITE_SCRIPT not in body, path  # in the head, so it loads while the page parses
        assert "<script" in head, path


def test_the_tag_is_in_base_html_and_in_no_other_template():
    for path in sorted((PACKAGE / "templates").glob("*.html")):
        text = path.read_text()
        expected = 1 if path.name == "base.html" else 0
        assert len(re.findall(r"<script\b", text, flags=re.I)) == expected, path.name
    assert SITE_SCRIPT in (PACKAGE / "templates" / "base.html").read_text()


def test_no_template_has_an_event_attribute_or_a_javascript_url():
    for path in sorted((PACKAGE / "templates").glob("*.html")):
        text = path.read_text()
        assert not re.search(r"<[a-zA-Z][^>]*\son[a-z]+\s*=", text), path.name
        assert "javascript:" not in text.lower(), path.name


def test_the_example_and_the_stored_report_have_no_script(make, client):
    _, lint_client = make()
    location = lint(lint_client).headers["location"]
    for path, c in (("/example", client), (location, lint_client)):
        r = c.get(path)
        assert r.status_code == 200
        assert "<script" not in without_site_script(r.text).lower(), path
        assert r.text.count(SITE_SCRIPT) == 1, path


# ---------------------------------------------------------------- with the file missing


@pytest.fixture
def without_the_file(tmp_path, monkeypatch):
    """The package folder copied without site.js, as if the file were blocked or deleted."""
    copy = tmp_path / "pkg"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__", "site.js"))
    assert not (copy / "static" / "site.js").exists()
    monkeypatch.setattr(app_module, "PACKAGE_DIR", copy)


def test_the_form_still_posts_and_gives_its_report_without_the_script(
    without_the_file, content_dir, data_dir, clocks
):
    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=fake("ok"),
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
    )
    client = TestClient(app, client=("203.0.113.9", 50000), follow_redirects=False)
    gone = client.get("/static/site.js")
    assert gone.status_code == 404 and gone.headers["content-security-policy"]
    home = client.get("/")
    assert home.status_code == 200
    forms = [(t, a) for t, a in parse(home.text).tags if t == "form" and "ask" in a["class"]]
    assert [(a["method"], a["action"]) for _, a in forms] == [("post", "/lint")]
    button = next(
        a for t, a in parse(home.text).tags if t == "button" and a.get("type") == "submit"
    )
    assert "disabled" not in button
    posted = client.post("/lint", data={"url": URL, "header_name": "", "header_value": ""})
    report = client.get(f"/lint/{report_id(posted)}")
    assert report.status_code == 200


def test_a_command_block_and_the_page_need_nothing_from_the_script(without_the_file, client_for):
    html = client_for().get("/").text
    assert '<div class="cmd">' in html
    assert 'class="copy"' not in html
    tags = parse(html).tags
    assert not [a for t, a in tags if "disabled" in a or "hidden" in a]
    assert 'class="busy"' not in html and 'role="status"' not in html
    assert "aria-live" not in html
    # the script is only ever asked for, never relied on: the markup around it is complete
    assert html.count(SITE_SCRIPT) == 1


@pytest.fixture
def client_for(content_dir, data_dir):
    def build():
        app = create_app(Settings(content_dir=content_dir, data_dir=data_dir))
        return TestClient(app, raise_server_exceptions=False)

    return build


def test_the_real_pages_have_no_disabled_hidden_or_status_element_either(client):
    html = without_site_script(client.get("/").text)
    assert 'class="copy"' not in html and 'class="busy"' not in html
    assert not [a for t, a in parse(html).tags if "disabled" in a]


def test_a_cancelled_navigation_gives_the_form_back_after_a_delay_longer_than_a_run():
    """Stop fires no pageshow, so the submit handler starts a timer that calls reset."""
    delay = re.search(r"var GIVE_UP_MS = (\d+);", SOURCE)
    assert delay, "the delay is named once"
    run_s = inspect.signature(create_app).parameters["run_timeout_s"].default
    assert int(delay.group(1)) > run_s * 1000
    submit = SOURCE.split('form.addEventListener("submit"')[1].split("});")[0]
    assert re.search(r"setTimeout\(function \(\) \{\s*reset\(\);\s*\}, GIVE_UP_MS\)", submit)
    assert (
        "clearTimeout(giveUp)"
        in SOURCE.split("function reset()")[1].split("form.addEventListener")[0]
    )
