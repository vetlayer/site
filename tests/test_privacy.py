"""The page /privacy ("Privacy and contact"): its words, the links to it, and what it promises
that a test can look at. Each sentence was read against the code before it was put here."""

import ast
import re
import sqlite3
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests.all_pages import PAGE_NAMES, build_all
from tests.test_layout import links
from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings
from vetlayer_site.storage import Storage

ROOT = Path(__file__).resolve().parent.parent

TEXT = {
    "When you lint a server": [
        "We connect to the address you give, ask for its tool list and disconnect. We never call a "
        "tool. We keep the report and the server's host name. Anyone with the report's link can "
        "open it for up to 7 days. After that we delete both, normally within an hour. If you sent "
        "us your email address from the report, we keep the host name with it. If you send a "
        "header, we use it for that one run and never store or log it."
    ],
    "When you give us your email address": [
        "We keep the address and the time you sent it. If you sent it from a report, we also keep "
        "that server's host name. We use it only to send VetLayer updates. We don't sell it or "
        "share it. To be removed, write to hello@vetlayer.dev and we will delete it."
    ],
    "When you visit": [
        "We set no cookies and use no outside analytics. We count how many times the homepage and "
        "each post are opened each day, and how many lints are run. We store nothing about who "
        "opened or ran them. We use your IP address to limit how often one visitor can run a lint "
        "or send an email address; it is held in memory and never stored. "
        "The site runs on Fly.io, which handles the traffic and may keep logs of its own."
    ],
    "Contact": [
        "VetLayer is run by Nick Wisehart. Write to hello@vetlayer.dev. If our December scan of the "
        "public MCP registry contacted your server and you would rather we didn't, tell us there "
        "too. To report a security problem in the linter, use the form at https://github.com/vetlayer/vetlayer/security."
    ],
}


class Sections(HTMLParser):
    """The page's text: h1, and each h2 with its paragraphs."""

    def __init__(self):
        super().__init__()
        self.title, self.sections, self._into = "", {}, None

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self._head = ""
        if tag == "p" and self.sections:
            list(self.sections.values())[-1].append("")
        if tag in {"h1", "h2", "p"}:
            self._into = tag

    def handle_endtag(self, tag):
        if tag == "h2":
            self.sections[self._head] = []
        if tag == self._into:
            self._into = None

    def handle_data(self, data):
        if self._into == "h1":
            self.title += data
        elif self._into == "h2":
            self._head += data
        elif self._into == "p" and self.sections:
            list(self.sections.values())[-1][-1] += data


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    return build_all(tmp_path_factory.mktemp("privacy"))


def main_of(html: str) -> str:
    return html.split("<main>")[1].split("</main>")[0]


def test_the_page_answers_with_exactly_these_words(client):
    r = client.get("/privacy")
    assert r.status_code == 200
    assert "<title>Privacy and contact - VetLayer</title>" in r.text
    page = Sections()
    page.feed(main_of(r.text))
    assert page.title == "Privacy and contact"
    assert {h: [" ".join(p.split()) for p in ps] for h, ps in page.sections.items()} == TEXT
    # And nothing beside them, in whatever element it might stand.
    everything = " ".join(re.sub(r"<[^>]+>", "", unescape(main_of(r.text))).split())
    expected = [page.title, *(words for h, ps in TEXT.items() for words in (h, *ps))]
    assert everything == " ".join(expected)


def test_its_links_and_nothing_of_its_own_that_runs(client):
    html = client.get("/privacy").text
    assert [a[1]["href"] for a in links(html) if a[0] == "main"] == [
        "mailto:hello@vetlayer.dev",
        "mailto:hello@vetlayer.dev",
        "https://github.com/vetlayer/vetlayer/security",
    ]
    assert "<script" not in main_of(html) and "<form" not in main_of(html)


@pytest.mark.parametrize("name", PAGE_NAMES)
def test_every_page_links_it_from_the_footer_and_none_from_the_header(pages, name):
    html = pages[name].html
    header = html.split('<header class="mast">')[1].split("</header>")[0]
    footer = html.split('<footer class="foot pine">')[1].split("</footer>")[0]
    assert footer.count('<a href="/privacy">Privacy</a>') == 1
    assert "/privacy" not in header and "Privacy" not in header


@pytest.mark.parametrize("name", PAGE_NAMES)
def test_every_email_form_links_it_under_the_form(pages, name):
    forms = re.findall(r'<form class="mail".*?</form>', pages[name].html, flags=re.DOTALL)
    for form in forms:
        after_the_button = form.split("</button>")[1]
        assert after_the_button.count('<a href="/privacy">Privacy</a>') == 1
    if name in {"home", "report-clean", "report-bikeshop", "example"}:
        assert len(forms) == 1  # so that the loop above has looked at something


@pytest.mark.parametrize("name", PAGE_NAMES)
def test_no_page_sets_a_cookie(pages, name):
    assert pages[name].set_cookie is None


def test_no_other_response_sets_a_cookie_and_no_code_could(client):
    paths = [
        "/healthz", "/example/report.json", "/example/report.md", "/static/site.css",
        "/static/site.js", "/static/favicon.svg", "/static/preview.png",
        "/badge/shop.example.svg", "/lint",
    ]  # fmt: skip
    for path in paths:
        r = client.get(path, follow_redirects=False)
        assert r.status_code < 400 and "set-cookie" not in r.headers, path
    code = "".join(p.read_text() for p in (ROOT / "vetlayer_site").rglob("*.py"))
    script = (ROOT / "vetlayer_site" / "static" / "site.js").read_text()
    assert "cookie" not in code.lower() and "cookie" not in script.lower()


def test_a_lint_and_its_report_set_no_cookie(content_dir, data_dir):
    from fastapi.testclient import TestClient

    from tests.test_lint_routes import fake, lint

    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), lint_command=fake("ok"))
    client = TestClient(app, follow_redirects=False)
    sent = lint(client)
    assert sent.status_code == 303 and "set-cookie" not in sent.headers
    for tail in ("", "/report.json", "/report.md"):
        r = client.get(sent.headers["location"] + tail)
        assert r.status_code == 200 and "set-cookie" not in r.headers


def removal_commands() -> str:
    guide = (ROOT / "DEPLOY.md").read_text()
    section = guide[guide.index("Remove one address") :]
    return re.search(r"```python\n(.*?)```", section, flags=re.DOTALL).group(1)


def test_the_removal_commands_of_the_guide_remove_an_address_for_good(tmp_path):
    """Run as printed, on a real file, for an address typed with capitals: every row of it goes,
    the others stay, and it can no longer be read in the file's bytes. No statement leaves a
    transaction open: at a prompt, a last line without its Enter would then have removed nothing
    and would hold the lock that the site needs."""
    path = tmp_path / "site.db"
    store = Storage(path)
    for email, host in (
        ("Someone@Example.com", ""),
        ("someone@example.com", "shop.example"),
        ("rider@shop.example", ""),
    ):
        store.add_update(email, host)
    commands = removal_commands()
    assert commands.count('"/data/site.db"') == 1 and "someone@example.com" in commands
    commands = commands.replace("/data/site.db", str(path))
    commands = commands.replace("someone@example.com", " Someone@Example.com ")
    names = {}
    for statement in ast.parse(commands).body:
        exec(ast.unparse(statement), names)  # noqa: S102
        assert "db" not in names or not names["db"].in_transaction, ast.unparse(statement)
    left = sqlite3.connect(path).execute("select email from updates").fetchall()
    assert left == [("rider@shop.example",)]
    store.close()
    assert b"someone@example.com" not in path.read_bytes()
