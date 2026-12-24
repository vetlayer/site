"""The lint form on the landing, could-not-lint and report-gone pages, and which refusal shows
where. Refusals first, then the states the form can be in."""

# ruff: noqa: F811  (the fixtures are imported from test_lint_routes and used by name)

import html as htmllib
import logging
import re
import sys
from html.parser import HTMLParser

import pytest

from tests.test_app import assert_security_headers
from tests.test_lint_routes import (  # noqa: F401
    HEADER_MARKER,
    PATH_MARKER,
    URL,
    clocks,
    fake,
    lint,
    make,
    parse,
    report_id,
)
from vetlayer_site import guards, runner
from vetlayer_site.app import (
    RATE_LIMITED,
    echoable_url,
    refused_with_status,
)

MOCKUP_URL_SENTENCE = "Enter an address that starts with https:// and names a host."
HELPER = (
    "One public https MCP server URL. A run takes a few seconds and never calls a tool. "
    'Or <a href="{href}">run it locally</a>.'
)
REFUSED_401 = (
    "https://shop.example refused the request (HTTP 401). If you sent a header, check its name "
    "and value; if not, choose a header and enter its value."
)
SENTENCES = {
    "refused-401": REFUSED_401,
    "refused-403": REFUSED_401.replace("401", "403"),
    "refused-404": REFUSED_401.replace("401", "404"),
    "timeout": (
        "No answer from https://shop.example within 8 seconds. Check that it speaks MCP over "
        "streamable HTTP, or try again later."
    ),
    "connect": (
        "Could not connect to https://shop.example. Check the address and that the server is "
        "reachable."
    ),
    "handshake": (
        "https://shop.example did not complete the MCP handshake. Check that the address is a "
        "streamable HTTP MCP endpoint."
    ),
    "private": "That host does not have a public internet address.",
}


def saying(sentence: str, status_flag: bool = False):
    """A child that stops with `sentence`, as the real child does."""
    code = (
        "import json, sys; sys.stdin.read(); "
        f"print(json.dumps({{'ok': False, 'error': {sentence!r}, 'refused': {status_flag}}}))"
    )
    return (sys.executable, "-I", "-c", code)


def is_landing(html: str) -> bool:
    return '<section class="hero">' in html


def is_could_not_lint(html: str) -> bool:
    return "Nothing was linted, so there is no report." in html


def form_state(html: str) -> dict:
    tags = parse(html).tags
    (url,) = [a for t, a in tags if t == "input" and a.get("id") == "url"]
    select = [a for t, a in tags if t == "select"]
    assert len(select) == 1
    options = []
    for t, a in tags:
        if t == "option":
            options.append(a)
    details = re.search(r'<details class="hdr"( open)?>', html)
    err = re.search(r'<p class="err" id="url-err" role="alert">(.*?)</p>', html, re.S)
    return {
        "url": url,
        "options": options,
        "header_open": bool(details and details.group(1)),
        "error": htmllib.unescape(re.sub(r"<[^>]+>", "", err.group(1))).strip() if err else None,
        "forms": [a for t, a in tags if t == "form" and a.get("action") == "/lint"],
    }


def selected(state) -> str:
    chosen = [o["value"] for o in state["options"] if "selected" in o]
    assert len(chosen) == 1
    return chosen[0]


def no_secret(html: str) -> None:
    assert HEADER_MARKER not in html


# ---------------------------------------------------------------- refusals by parse_target


@pytest.mark.parametrize(
    ("typed", "sentence"),
    [
        ("http://shop.example/mcp", MOCKUP_URL_SENTENCE),  # URL_SCHEME
        ("ftp://shop.example/", MOCKUP_URL_SENTENCE),
        ("shop.example/mcp", MOCKUP_URL_SENTENCE),
        ("", MOCKUP_URL_SENTENCE),  # URL_EMPTY
        ("   ", MOCKUP_URL_SENTENCE),
        ("https://", MOCKUP_URL_SENTENCE),  # URL_HOST
        ("https:///mcp", MOCKUP_URL_SENTENCE),
        ("https://shop.example:0/", guards.URL_PORT),  # every other refusal keeps its own
        ("https://shop.example/a b", guards.URL_BAD_CHARS),
        ("https://shop.example\\x", guards.URL_BACKSLASH),
        ("https://user:pw@shop.example/", guards.URL_USERINFO),
        ("https://" + "x" * 3000, guards.URL_TOO_LONG),
        ("https://b\u00fccher.example/", guards.URL_NON_ASCII),
    ],
)
def test_a_refused_address_is_the_landing_page_with_the_sentence_under_the_input(
    make, typed, sentence
):
    _, client = make()
    r = lint(client, url=typed)
    assert r.status_code == 400
    assert r.headers["content-type"].startswith("text/html")
    assert is_landing(r.text) and not is_could_not_lint(r.text)
    state = form_state(r.text)
    assert state["error"] == sentence
    assert state["url"]["aria-invalid"] == "true"
    assert state["url"]["aria-describedby"] == "url-err"
    assert selected(state) == ""
    assert not state["header_open"]
    assert_security_headers(r)


def test_the_error_sentence_sits_directly_under_the_input_with_the_critical_sign(make):
    _, client = make()
    html = lint(client, url="nope").text
    assert re.search(
        r'</button></div>\s*<p class="err" id="url-err" role="alert"><svg class="g"[^>]*>'
        r"(?:<rect[^>]*/>){2}</svg>Enter an address",
        html,
    )
    assert html.index('id="url-err"') < html.index("One public https MCP server URL")


@pytest.mark.parametrize(
    ("typed", "written_back"),
    [
        ("shop.example/mcp", "shop.example/mcp"),
        ("http://shop.example/mcp", "http://shop.example/mcp"),
        ("https://shop.example:0/", "https://shop.example:0/"),
        ("https://shop.example/a b", "https://shop.example/a b"),
        (" https://shop.example:0/", " https://shop.example:0/"),
        ("https://user:pw@shop.example/", None),  # a user name or password may be in it
        ("http://shop.example/a@b", None),  # any "@"
        ("https://" + "x" * 3000, None),  # longer than MAX_URL_LENGTH
        ("https://b\u00fccher.example/", None),  # not printable ASCII
        ("https://shop.example/\x01", None),
        ("", None),
    ],
)
def test_what_is_written_back_for_a_refused_address(make, typed, written_back):
    _, client = make()
    state = form_state(lint(client, url=typed).text)
    assert state["url"].get("value") == written_back


@pytest.mark.parametrize(
    "url",
    [
        f"http://shop.example/{HEADER_MARKER}",  # the value is in the address
        f"http://shop.example/?k=a%20{HEADER_MARKER}",
    ],
)
def test_a_refused_address_that_holds_the_header_value_is_blank(make, url):
    _, client = make()
    r = lint(client, url=url, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 400
    assert form_state(r.text)["url"].get("value") is None
    no_secret(r.text)


def test_the_address_is_checked_against_the_percent_decoded_text(make):
    _, client = make()
    secret = "my secret value 91"
    url = "http://shop.example/my%20secret%20value%2091"
    r = lint(client, url=url, name="Authorization", value=secret)
    assert form_state(r.text)["url"].get("value") is None
    assert secret not in r.text and "secret%20value" not in r.text
    # a value that is not in the address does not blank it
    r = lint(client, url=url, name="Authorization", value="something-else")
    assert form_state(r.text)["url"]["value"] == url


@pytest.mark.parametrize(
    "url",
    [
        f"https://user:{HEADER_MARKER}@shop.example/mcp",
        f"https://shop.example/{PATH_MARKER} x",
        "https://2130706433/",
        "x" * 3000,
        "http://shop.example/mcp",
    ],
)
def test_the_address_appears_only_in_the_value_of_the_url_input_and_only_once(make, url):
    _, client = make()
    r = lint(client, url=url)
    html = r.text
    state = form_state(html)
    value = state["url"].get("value")
    if value is None:
        assert "shop.example" not in html and PATH_MARKER not in html
    else:
        assert html.count(htmllib.escape(value)) == 1
        stripped = html.replace(htmllib.escape(value), "")
        assert PATH_MARKER not in stripped and "shop.example" not in stripped
    no_secret(html)


def test_a_hostile_address_is_escaped_in_the_value_attribute(make):
    _, client = make()
    typed = 'https://x.example/"><b>'
    r = lint(client, url=typed.replace("https", "http"))  # refused: written back as typed
    assert '/"><b>' not in r.text and "&lt;b&gt;" in r.text
    assert 'value="http://x.example/&#34;&gt;&lt;b&gt;"' in r.text
    assert form_state(r.text)["url"]["value"] == typed.replace("https", "http")
    # and the same after a run that failed (target.url)
    _, client = make(fake("crash"))
    r = lint(client, url=typed)
    assert '/"><b>' not in r.text and is_could_not_lint(r.text)
    assert form_state(r.text)["url"]["value"].startswith("https://x.example/")
    assert 'value="https://x.example/&#34;&gt;&lt;b&gt;"' in r.text


def test_nothing_is_checked_after_a_refused_address(make, tmp_path):
    count = tmp_path / "count"
    app, client = make(fake("count", count))
    for _ in range(3):
        assert lint(client, url="nope").status_code == 400
    assert not count.exists() and app.state.slots.in_use == 0
    assert report_id(lint(client))  # the visitor's minute was not used up


# ---------------------------------------------------------------- refusals by header_from_form


@pytest.mark.parametrize(
    ("name", "value", "sentence", "chosen"),
    [
        ("Cookie", "a=b", "Choose Authorization or X-API-Key, or no header.", ""),
        ("Authorization", "", "Enter the header value, or choose no header.", "Authorization"),
        ("X-API-Key", "  ", "Enter the header value, or choose no header.", "X-API-Key"),
        ("", HEADER_MARKER, "Choose which header the value belongs to, or clear the value.", ""),
        ("Authorization", "x" * 4097, "The header value must be 1 to 4096", "Authorization"),
        ("X-API-Key", f"{HEADER_MARKER}\n", "The header value must be 1 to 4096", "X-API-Key"),
    ],
)
def test_a_refused_header_is_the_landing_page_with_the_option_open_and_the_address_kept(
    make, name, value, sentence, chosen
):
    _, client = make()
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name=name, value=value)
    assert r.status_code == 400
    assert is_landing(r.text) and not is_could_not_lint(r.text)
    state = form_state(r.text)
    assert state["error"].startswith(sentence)
    assert state["header_open"]
    assert state["url"]["value"] == f"{URL}/{PATH_MARKER}"
    assert "aria-invalid" not in state["url"] and "aria-describedby" not in state["url"]
    assert selected(state) == (chosen or "Authorization")  # open: a header is preselected
    no_secret(r.text)
    assert_security_headers(r)


def test_the_address_is_kept_in_its_checked_form_after_a_refused_header(make):
    _, client = make()
    r = lint(client, url="  https://SHOP.example:443/mcp#frag ", name="Cookie", value="=")
    assert form_state(r.text)["url"]["value"] == "https://shop.example:443/mcp"


def test_a_refused_header_whose_value_is_in_the_address_blanks_the_address(make):
    _, client = make()
    r = lint(client, url=f"{URL}/{HEADER_MARKER}", name="Authorization", value=f"{HEADER_MARKER}\n")
    assert r.status_code == 400
    assert form_state(r.text)["url"].get("value") is None
    no_secret(r.text)


def test_a_refused_header_never_shows_the_value_anywhere(make):
    _, client = make()
    for name, value in (("Cookie", HEADER_MARKER), ("Authorization", HEADER_MARKER + "\x00")):
        r = lint(client, name=name, value=value)
        no_secret(r.text)
        assert 'name="header_value"' in r.text
        (field,) = [a for t, a in parse(r.text).tags if a.get("name") == "header_value"]
        assert "value" not in field


# ---------------------------------------------------------------- the limiter's 429


def test_one_run_a_minute_is_the_landing_page_with_the_address_kept_and_retry_after(
    make, clocks, tmp_path
):
    count = tmp_path / "count"
    app, client = make(fake("count", count))
    assert report_id(lint(client))
    clocks.advance(20)
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="X-API-Key", value=HEADER_MARKER)
    assert r.status_code == 429
    assert r.headers["retry-after"] == "40"
    assert is_landing(r.text)
    state = form_state(r.text)
    assert state["error"] == RATE_LIMITED.format(seconds=40)
    assert state["url"]["value"] == f"{URL}/{PATH_MARKER}"
    assert "aria-invalid" not in state["url"]
    assert count.read_text().count("run") == 1
    assert app.state.slots.in_use == 0
    no_secret(r.text)
    assert_security_headers(r)


def test_the_429_page_blanks_an_address_that_holds_the_header_value(make, clocks):
    _, client = make()
    assert report_id(lint(client))
    r = lint(client, url=f"{URL}/{HEADER_MARKER}", name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 429
    assert form_state(r.text)["url"].get("value") is None
    no_secret(r.text)


# ---------------------------------------------------------------- a run that failed


@pytest.mark.parametrize(
    ("key", "opens"),
    [
        ("refused-401", True),
        ("refused-403", True),
        ("refused-404", False),
        ("timeout", False),
        ("connect", False),
        ("handshake", False),
        ("private", False),
    ],
)
def test_a_run_that_failed_is_the_could_not_lint_page(make, key, opens):
    _, client = make(saying(SENTENCES[key], key == "private"))
    r = lint(client, url=f"{URL}/{PATH_MARKER}", name="X-API-Key", value=HEADER_MARKER)
    assert r.status_code == (400 if key == "private" else 502)
    assert r.headers["content-type"].startswith("text/html")
    html = r.text
    assert "<title>Could not lint shop.example</title>" in html
    assert '<h1 class="h1 sm">Could not lint shop.example</h1>' in html
    assert htmllib.escape(SENTENCES[key], quote=True) in html or SENTENCES[key] in html
    assert f'<p class="lede">{htmllib.escape(SENTENCES[key])}</p>' in html
    assert '<p class="note">Nothing was linted, so there is no report.</p>' in html
    state = form_state(html)
    assert state["url"]["value"] == f"{URL}/{PATH_MARKER}"
    assert state["error"] is None and "aria-invalid" not in state["url"]
    assert state["header_open"] is opens
    if opens:
        assert selected(state) == "X-API-Key"  # the header the visitor sent
    assert html.index("Nothing was linted") < html.index('<form class="ask"')
    assert not is_landing(html)
    no_secret(html)
    assert_security_headers(r)


def test_the_option_opens_on_401_and_preselects_authorization_when_none_was_sent(make):
    _, client = make(saying(SENTENCES["refused-401"]))
    state = form_state(lint(client).text)
    assert state["header_open"] and selected(state) == "Authorization"


def test_the_timeout_and_crash_statuses_are_kept(make, tmp_path):
    _, client = make(fake("crash"))
    r = lint(client)
    assert r.status_code == 502 and is_could_not_lint(r.text)
    assert runner.CRASHED in r.text
    assert not form_state(r.text)["header_open"]


def test_a_run_that_timed_out_is_504_on_the_could_not_lint_page(content_dir, data_dir, clocks):
    from fastapi.testclient import TestClient

    from vetlayer_site.app import create_app
    from vetlayer_site.settings import Settings

    app = create_app(
        Settings(content_dir=content_dir, data_dir=data_dir),
        lint_command=fake("hang", None),
        run_timeout_s=0.5,
        clock=lambda: clocks.mono,
        wall_clock=lambda: clocks.wall,
    )
    r = lint(TestClient(app, follow_redirects=False))
    assert r.status_code == 504 and is_could_not_lint(r.text) and runner.TIMEOUT in r.text


@pytest.mark.parametrize(
    "sentence",
    [
        REFUSED_401,
        REFUSED_401.replace("https://shop.example", "The server URL"),
        REFUSED_401.replace("https://shop.example", "http://[::1]:8080"),
        REFUSED_401.replace("401", "403"),
    ],
)
def test_the_site_s_own_401_and_403_wording_opens_the_option(sentence):
    assert refused_with_status(sentence) in (401, 403)


@pytest.mark.parametrize(
    "sentence",
    [
        "",
        REFUSED_401.replace("401", "404"),
        REFUSED_401.replace("401", "4010"),
        REFUSED_401.replace("401", "40"),
        REFUSED_401.replace("refused the request", "refused all requests"),
        REFUSED_401 + " (HTTP 403)",
        "x " + REFUSED_401,
        "refused the request (HTTP 401)",
        "https://a.example refused the request (HTTP 401)",
        "that refused the request (HTTP 401). If you sent a header",
        REFUSED_401.replace("shop.example", "shop.example the request (HTTP 500). ok"),
        "No answer from https://shop.example within 8 seconds. (HTTP 401)",
        REFUSED_401.replace("If you sent", "if you sent"),
        REFUSED_401 + "\n",
    ],
)
def test_nothing_else_opens_the_option(sentence):
    assert refused_with_status(sentence) is None


# ---------------------------------------------------------------- what stays a plain page


def plain(r) -> bool:
    return '<form class="ask"' not in r.text and "Back to the home page" in r.text


def test_busy_is_the_plain_page_with_retry_after(make):
    app, client = make(max_concurrent=1)
    assert app.state.slots.try_acquire()
    r = lint(client)
    assert r.status_code == 503 and plain(r) and int(r.headers["retry-after"]) >= 1
    assert runner.BUSY in r.text


def test_a_bad_form_is_the_plain_page(make):
    _, client = make()
    r = client.post("/lint", json={"url": URL})
    assert r.status_code == 415 and plain(r)
    r = client.post("/lint", data={"url": URL, "header_value": "x" * 9000})
    assert r.status_code == 413 and plain(r)
    r = client.post(
        "/lint",
        content="url=a&url=b",
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400 and plain(r)


def test_a_server_error_and_a_report_too_large_to_keep_are_the_plain_page(make, monkeypatch):
    _, client = make(fake("bigname"))
    r = lint(client)
    assert r.status_code == 502 and plain(r) and "too large to keep" in r.text

    _, client = make()

    async def boom(*a, **k):
        raise RuntimeError(HEADER_MARKER)

    monkeypatch.setattr("vetlayer_site.app.run_lint", boom)
    r = lint(client, name="Authorization", value=HEADER_MARKER)
    assert r.status_code == 500 and plain(r)
    no_secret(r.text)


def test_the_storage_503_is_the_plain_page(make, monkeypatch):
    app, client = make()

    def locked(*a, **k):
        import sqlite3

        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(app.state.storage, "put", locked)
    r = lint(client)
    assert r.status_code == 503 and plain(r)


# ---------------------------------------------------------------- nothing new is logged or stored


def test_the_new_pages_log_nothing_and_store_nothing(make, caplog, capfd, data_dir):
    caplog.set_level(logging.DEBUG)
    app, client = make(saying(SENTENCES["refused-401"]))
    lint(client, url=f"{URL}/{PATH_MARKER}", name="Authorization", value=HEADER_MARKER)
    lint(client, url="nope", name="Authorization", value=HEADER_MARKER)
    lint(client, name="Cookie", value=HEADER_MARKER)
    seen = capfd.readouterr()
    everything = caplog.text + seen.out + seen.err
    for marker in (HEADER_MARKER, PATH_MARKER, "nope"):
        assert marker not in everything
    assert [r for r in caplog.records if r.name.startswith("vetlayer_site")] == []
    assert app.state.storage.count() == 0
    for path in data_dir.iterdir():
        assert HEADER_MARKER.encode() not in path.read_bytes()


# ---------------------------------------------------------------- the echo rule, as a function


@pytest.mark.parametrize(
    ("text", "secret", "expected"),
    [
        ("https://a.example/", "", "https://a.example/"),
        ("https://a.example/", "   ", "https://a.example/"),
        ("https://a.example/tok", "tok", ""),
        ("https://a.example/ tok ", " tok\t", ""),
        ("https://a.example/a%20b", "a b", ""),
        ("https://a.example/a%2520b", "a b", ""),
        ("a@b", "", ""),
        ("x" * (guards.MAX_URL_LENGTH + 1), "", ""),
        ("x" * guards.MAX_URL_LENGTH, "", "x" * guards.MAX_URL_LENGTH),
        ("caf\u00e9", "", ""),
        ("tab\there", "", ""),
        ("two words", "", "two words"),
    ],
)
def test_echoable_url(text, secret, expected):
    assert echoable_url(text, secret) == expected


# ---------------------------------------------------------------- report gone (C3)


GONE_TEXT = "Reports are kept for up to 7 days, then deleted. Lint the server again for a new one."


@pytest.mark.parametrize(
    "path",
    [
        "/lint/" + "b" * 22,  # unknown
        "/lint/short",  # malformed
        "/lint/",
        "/lint/" + "a" * 21 + "!",
        "/lint/%2e%2e%2fsecret",
        "/lint/a/b",
    ],
)
def test_an_unknown_or_malformed_report_is_the_gone_page(make, path):
    _, client = make()
    assert report_id(lint(client))
    r = client.get(path)
    reference = client.get("/lint/" + "c" * 22)
    assert r.status_code == 404
    assert r.text == reference.text
    assert "<title>This report is gone</title>" in r.text
    assert '<h1 class="h1 sm">This report is gone</h1>' in r.text
    assert f'<p class="lede">{GONE_TEXT}</p>' in r.text
    state = form_state(r.text)
    assert state["url"].get("value") is None and state["error"] is None
    assert not state["header_open"]
    assert_security_headers(r)


def test_an_expired_and_an_unreadable_report_are_the_same_gone_page(make, clocks):
    from vetlayer_site.storage import TTL_SECONDS

    app, client = make()
    rid = report_id(lint(client))
    unknown = client.get("/lint/" + "b" * 22)
    clocks.advance(TTL_SECONDS)
    expired = client.get(f"/lint/{rid}")
    assert expired.status_code == 404 and expired.text == unknown.text
    broken_id = app.state.storage.put("a.example", 0, '{"server": 5}')
    broken = client.get(f"/lint/{broken_id}")
    assert broken.status_code == 404 and broken.text == unknown.text


def test_head_is_the_gone_page_too_and_other_404s_stay_plain(make):
    _, client = make()
    head = client.head("/lint/")
    assert head.status_code == 404 and "content-length" in head.headers
    for path in ("/nope", "/posts/none", "/badge/none", "/static/none.css", "/lintx", "/example/x"):
        r = client.get(path)
        assert r.status_code == 404 and "This report is gone" not in r.text, path
        assert "There is no page here." in r.text


def test_only_get_and_head_get_the_gone_page(make):
    _, client = make()
    r = client.post("/lint/" + "b" * 22)
    assert r.status_code == 405 and "This report is gone" not in r.text


def test_a_found_report_is_not_the_gone_page(make):
    _, client = make()
    r = client.get(f"/lint/{report_id(lint(client))}")
    assert r.status_code == 200 and "This report is gone" not in r.text


# ---------------------------------------------------------------- the form itself (C1)


class Controls(HTMLParser):
    """Every control on a page, with the form it is in and the labels and ids around it."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.controls = []
        self.label_for = set()
        self.wrapped = []  # controls inside a <label>
        self.ids = set()
        self.hrefs = []
        self.in_label = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        if tag == "form":
            self.stack.append(a)
        if tag == "label":
            self.in_label += 1
            if "for" in a:
                self.label_for.add(a["for"])
        if tag == "a" and "href" in a:
            self.hrefs.append(a["href"])
        if tag in {"input", "select", "button", "textarea"}:
            self.controls.append(
                (tag, a, bool(self.stack), self.stack[-1] if self.stack else None, self.in_label)
            )

    def handle_endtag(self, tag):
        if tag == "form" and self.stack:
            self.stack.pop()
        if tag == "label":
            self.in_label -= 1


@pytest.fixture
def pages(make):
    _, client = make(fake("crash"))
    return {
        "landing": client.get("/"),
        "bad": lint(client, url="nope"),
        "failed": lint(client),
        "gone": client.get("/lint/" + "b" * 22),
    }


def test_the_same_form_markup_is_on_every_page(pages):
    seen = set()
    for name, r in pages.items():
        m = re.search(r'<form class="ask".*?</form>', r.text, re.S)
        assert m, name
        form = re.sub(r'<p class="err".*?</p>\n', "", m.group(0), flags=re.S)
        form = re.sub(r' (value|aria-invalid|aria-describedby)="[^"]*"', "", form)
        seen.add(form.replace('href="/#local"', 'href="#local"'))
    assert len(seen) == 1


def test_the_form_has_the_mockups_markup(pages):
    for name, r in pages.items():
        html = r.text
        state = form_state(html)
        (form,) = state["forms"]
        assert form == {"class": "ask", "method": "post", "action": "/lint"}, name
        url = state["url"]
        for attr, want in {
            "name": "url", "type": "url", "required": None, "inputmode": "url",
            "autocomplete": "off", "spellcheck": "false",
            "placeholder": "https://mcp.example.com/mcp", "class": "field",
        }.items():  # fmt: skip
            assert attr in url and (want is None or url[attr] == want), (name, attr)
        assert '<label class="lab" for="url">Server URL</label>' in html
        assert ">Lint this server</button>" in html
        assert "<summary>Send a header with this run</summary>" in html
        assert "<p>Used for this one run. Never logged, never stored.</p>" in html
        tags = parse(html).tags
        (select,) = [a for t, a in tags if t == "select"]
        assert select == {"class": "field", "name": "header_name", "aria-label": "Header"}
        (value,) = [a for t, a in tags if t == "input" and a.get("name") == "header_value"]
        assert value == {
            "class": "field", "type": "password", "name": "header_value",
            "aria-label": "Header value", "autocomplete": "off", "placeholder": "Header value",
        }  # fmt: skip
        assert [(o["value"]) for o in state["options"]] == ["", "Authorization", "X-API-Key"]
        assert '<option value="" selected>No header</option>' in html, name


def test_no_header_is_the_first_option_and_chosen_by_default(client):
    html = client.get("/").text
    state = form_state(html)
    assert state["options"][0] == {"value": "", "selected": None}
    assert '<option value="" selected>No header</option>' in html
    assert selected(state) == ""
    assert not state["header_open"]


def test_the_helper_sentence_links_to_the_local_section(pages):
    assert HELPER.format(href="#local") in pages["landing"].text
    for name in ("bad", "failed", "gone"):
        # the landing page's form is the same markup; the others point at the landing page
        text = pages[name].text
        if is_landing(text):
            assert HELPER.format(href="#local") in text
        else:
            assert HELPER.format(href="/#local") in text


def test_the_old_badge_sentence_is_not_in_the_form(pages):
    for r in pages.values():
        assert (
            "Badges are enabled per host, on request. This check does not change any badge."
            not in r.text
        )
        assert "Badges are enabled" not in re.search(
            r'<form class="ask".*?</form>', r.text, re.S
        ).group(0)


def test_the_form_has_no_dead_controls_and_every_control_is_named(pages):
    for name, r in pages.items():
        page = Controls()
        page.feed(r.text)
        for tag, a, in_form, _form, in_label in page.controls:
            if a.get("type") == "hidden":
                continue
            if tag == "button":
                assert in_form and a["type"] == "submit", name
            elif in_form:
                # the landing page's email form is covered in test_landing.py
                assert a.get("name") in {"url", "header_name", "header_value", "email"}, (name, a)
                assert a.get("name") != "email" or is_landing(r.text), name
                labelled = a.get("id") in page.label_for or "aria-label" in a
                assert labelled, (name, a)
            else:
                # the command builder: live through CSS, labelled by its wrapping label
                assert in_label and a.get("type") in {"radio", "checkbox"}, (name, a)
                assert "class" not in a or a["class"] in {
                    "s-url", "s-stdio", "s-file", "o-header", "o-warn", "f-json", "f-md", "f-html",
                }  # fmt: skip
        for fid in page.label_for:
            assert fid in page.ids, (name, fid)
        for href in page.hrefs:
            if href.startswith("#"):
                assert href[1:] in page.ids, (name, href)
        assert len(page.ids) == len(re.findall(r'\sid="', r.text)), name  # no id twice


def test_the_password_field_never_has_a_value_in_any_state(pages):
    for name, r in pages.items():
        (field,) = [a for t, a in parse(r.text).tags if a.get("name") == "header_value"]
        assert "value" not in field, name


# ---------------------------------------------------------------- the echo rule, through the route (E)

TOKEN = "ZebraLampPaperKite"
ENCODED = "a b+c/9secret"


def runs_of_eight(secret: str):
    assert len(secret) >= 8, "a shorter secret would make the check below empty"
    low = secret.lower()
    runs = {low[i : i + 8] for i in range(len(low) - 7)}
    assert runs
    return runs


def assert_no_part_of(html: str, secret: str) -> None:
    page = html.lower()
    for run in runs_of_eight(secret) | runs_of_eight(secret.replace(" ", "+")):
        assert run not in page, run


def box_value(html: str):
    return form_state(html)["url"].get("value")


ECHO_CASES = [
    ("path", f"https://shop.example/{TOKEN}", f"Bearer {TOKEN}", "Authorization"),
    ("query", f"https://shop.example/mcp?k={TOKEN}", f"Bearer {TOKEN}", "Authorization"),
    ("http", f"http://shop.example/{TOKEN}", f"Bearer {TOKEN}", "Authorization"),
    ("basic", f"https://shop.example/{TOKEN}", f"Basic {TOKEN}", "Authorization"),
    ("crlf", f"https://shop.example/{TOKEN}", f"Bearer {TOKEN}\r\nX: 1", "Authorization"),
    ("host", f"https://{TOKEN}.example/mcp", f"Bearer {TOKEN}", "Authorization"),
    ("twelve", f"https://shop.example/{TOKEN[:12]}", f"Bearer {TOKEN}", "Authorization"),
    ("plus", "https://shop.example/mcp?k=abc+def+ghi", "abc def ghi", "Authorization"),
    ("api-key", f"https://shop.example/{TOKEN}", TOKEN, "X-API-Key"),
]


def times_encoded(text: str, n: int) -> str:
    from urllib.parse import quote

    for _ in range(n):
        text = quote(text, safe="")
    return text


@pytest.mark.parametrize(
    ("url", "value", "name"),
    [(u, v, n) for _, u, v, n in ECHO_CASES]
    + [
        (f"https://shop.example/{times_encoded(ENCODED, n)}", ENCODED, "Authorization")
        for n in (1, 2, 3, 4)
    ],
)
def test_the_box_is_empty_when_any_decoded_form_holds_the_value(make, url, value, name):
    _, client = make(saying(SENTENCES["connect"]))
    r = lint(client, url=url, name=name, value=value)
    assert r.status_code in (400, 502)
    assert box_value(r.text) is None
    assert_no_part_of(r.text, TOKEN if TOKEN in value else value)


def test_a_normal_failed_run_keeps_an_unrelated_address(make):
    _, client = make(saying(SENTENCES["connect"]))
    url = "https://mcp.example.com/mcp"
    r = lint(client, url=url, name="Authorization", value=f"Bearer {TOKEN}")
    assert r.status_code == 502
    assert box_value(r.text) == url
    r = lint(
        client, url="https://shop.example/other/path", name="Authorization", value=f"Bearer {TOKEN}"
    )
    assert box_value(r.text) == "https://shop.example/other/path"


@pytest.mark.parametrize(
    "url",
    [
        "https://user:hunter2pw%40s.example/mcp",
        "http://user:hunter2pw%40s.example/mcp",
        "https://s.example/?u=https://user:hunter2pw%40x/",
        "https://s.example/?u=https://user:hunter2pw%2540x/",
    ],
)
def test_an_at_sign_in_any_decoded_form_blanks_the_box(make, url):
    _, client = make(saying(SENTENCES["connect"]))
    r = lint(client, url=url)
    assert r.status_code in (400, 502)
    assert box_value(r.text) is None
    assert "hunter2pw" not in r.text


def test_the_could_not_lint_title_and_heading_do_not_print_a_host_that_holds_the_value(make):
    _, client = make(saying(SENTENCES["connect"]))
    r = lint(client, url=f"https://{TOKEN}.example/mcp", name="Authorization", value=TOKEN)
    assert r.status_code == 502
    assert "<title>Could not lint that server</title>" in r.text
    assert '<h1 class="h1 sm">Could not lint that server</h1>' in r.text
    assert_no_part_of(r.text, TOKEN)


def test_the_could_not_lint_page_keeps_an_ordinary_host(make):
    _, client = make(saying(SENTENCES["connect"]))
    r = lint(client, url="https://shop.example/mcp", name="Authorization", value=TOKEN)
    assert "<title>Could not lint shop.example</title>" in r.text


def test_the_servers_error_sentence_never_holds_the_value(make):
    sentence = f"Could not connect to https://shop.example. {TOKEN} is wrong."
    _, client = make(saying(sentence))
    r = lint(client, url="https://shop.example/mcp", name="Authorization", value=f"Bearer {TOKEN}")
    assert_no_part_of(r.text, TOKEN)


def test_the_form_sentences_never_hold_the_value(make):
    _, client = make()
    for url in (f"ftp://{TOKEN}.example/", f"https://{TOKEN}@x.example/", f"https:///{TOKEN}"):
        r = lint(client, url=url, name="Authorization", value=f"Bearer {TOKEN}")
        assert r.status_code == 400
        assert_no_part_of(r.text, TOKEN)


def test_a_long_address_and_a_long_header_value_are_judged_quickly():
    import time

    url = "https://shop.example/" + "ab/" * 675 + "xx"  # 2048 characters
    value = "Bearer " + "x7Qk" * 1024
    start = time.perf_counter()
    for _ in range(3):
        echoable_url(url, value)
        echoable_url("https://shop.example/" + "%25" * 600, value)
    assert (time.perf_counter() - start) / 6 < 0.1
    assert len(url) <= guards.MAX_URL_LENGTH and len(value) >= 4096


def test_a_fixed_refusal_sentence_is_never_swapped_for_the_generic_one_by_a_short_value(make):
    _, client = make()
    r = lint(client, url=f"{URL}/mcp", name="", value="value")
    assert r.status_code == 400
    assert (
        form_state(r.text)["error"]
        == "Choose which header the value belongs to, or clear the value."
    )
