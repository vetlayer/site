"""The post /posts/new-mcp: each number stands in its own sentence or row, its links land where the
sentence says, its tables can be read on a phone, and its opens are counted under its name."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vetlayer_site.app import create_app
from vetlayer_site.scorecard import SCORECARD_FILE
from vetlayer_site.settings import Settings

CONTENT = Path(__file__).resolve().parent.parent / "content"
FILE = CONTENT / "posts" / "new-mcp.md"
BROWSER = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Safari/604.1"
N = json.loads(SCORECARD_FILE.read_text(encoding="utf-8"))["totals"]

# Every passage of the text with a number in digits. Only the first is in the scorecard's file;
# the others were compared with the maintainer's totals of both runs, which are not in this
# repository. 31% and "4000" are the other survey's.
PASSAGES = [
    "People call it MCP 2.0, though officially it’s just the 2026-07-28 version.",
    f"In December I read the tool lists of {N['contacted.ok']:,} public servers.",
    "Counting one server for each domain, 28% answered in the new version.",
    "Another survey got 31% from a smaller sample the same week.",
    "So on December 28 I went back to the servers",
    "31,291 answered again.",
    "The typical one is about 100 words",
    "a typical 161 words, against 87 for the rest.",
    "In a sample of 40, about 30 told an agent how to do a job with the tools.",
    "38% of servers with a write tool, 20% of those without.",
    "In a sample of 40, about half told the agent",
    "4.0% of those servers have one, against 0.3% of the older ones.",
    "Rule 13 covers skills, which it calls playbooks.",
    "The next version is planned for March 30, 2027.",
    "the server answered our client in the 2026-07-28 version",
    "are from a second run on December 28, 2026.",
]
TABLES = [
    [
        ["Servers with", "New version", "Older versions"],
        ["Read or write labels on their tools", "95%", "78%"],
        ["A description under 20 words", "39%", "49%"],
        ["More than 25 tools", "10%", "10%"],
        ["A critical finding", "38%", "35%"],
        ["A write with no confirmation, of those with writes", "95%", "84%"],
    ],
    [
        ["Servers that send", "All", "New version", "Older versions"],
        ["Instructions", "84%", "88%", "82%"],
        ["At least one prompt", "12%", "16%", "11%"],
        ["At least one skill", "1.4%", "4.0%", "0.3%"],
        ["Tools only", "15%", "11%", "17%"],
    ],
]


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    data = tmp_path_factory.mktemp("three")
    return create_app(Settings(content_dir=CONTENT, data_dir=data))


@pytest.fixture(scope="module")
def site(app):
    return TestClient(app)


@pytest.fixture(scope="module")
def prose(site):
    html = site.get("/posts/new-mcp").text
    return html.split('<div class="prose">')[1].split("</main>")[0]


def plain(html: str) -> str:
    return " ".join(re.sub(r"<[^>]*>", "", html).split())


def test_the_page_is_served_listed_first_and_may_be_indexed(site):
    r = site.get("/posts/new-mcp")
    assert r.status_code == 200 and "x-robots-tag" not in r.headers and "noindex" not in r.text
    assert '<h1 class="h1 sm">New MCP, same tool lists</h1>' in r.text
    assert '<time datetime="2027-01-04">January 4, 2027</time>' in r.text
    listed = re.findall(r'<li><a href="(/posts/[^"]*)">', site.get("/posts").text)
    assert listed == ["/posts/new-mcp", "/posts/tool-lists", "/posts/design-rules"]


def test_its_preview_is_its_title_and_the_start_of_its_first_paragraph(site):
    html = site.get("/posts/new-mcp").text
    assert '<meta property="og:title" content="New MCP, same tool lists - VetLayer">' in html
    (text,) = re.findall(r'<meta property="og:description" content="([^"]*)">', html)
    assert text.startswith("MCP had its biggest change in July. People call it MCP 2.0, though")
    assert text.endswith("…") and len(text) <= 200


@pytest.mark.parametrize("passage", PASSAGES)
def test_each_number_stands_in_its_sentence(prose, passage):
    assert plain(re.sub(r"<table>.*?</table>", "", prose, flags=re.S)).count(passage) == 1


def test_no_other_number_is_in_the_text(prose):
    left = plain(re.sub(r"<table>.*?</table>", "", prose, flags=re.S))
    for passage in PASSAGES:
        left = left.replace(passage, "")
    assert re.findall(r"\d[\d,.]*%?", left) == []


def test_the_two_tables_and_the_box_that_scrolls_on_a_phone(prose):
    boxes = re.findall(
        r'<div class="tscroll" tabindex="0" role="group" aria-label="Table">\n'
        r"<table>(.*?)</table>\n</div>",
        prose,
        re.S,
    )
    rows = [re.findall(r"<tr>(.*?)</tr>", box, re.S) for box in boxes]
    found = [
        [[plain(c) for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row)] for row in table]
        for table in rows
    ]
    assert found == TABLES and prose.count("<table>") == 2


def test_its_links(site, prose):
    spec = "https://modelcontextprotocol.io"
    assert re.findall(r'<a href="([^"]*)"[^>]*>(.*?)</a>', prose) == [
        (f"{spec}/specification/2026-07-28/changelog", "the 2026-07-28 version"),
        (
            "https://dev.to/dailycronmedia/"
            "we-probed-4000-mcp-servers-31-speak-the-new-stateless-version-ni5",
            "Another survey",
        ),
        (f"{spec}/extensions/skills/overview", "an official extension"),
        ("/rules#r13", "Rule 13"),
        (f"{spec}/development/roadmap", "planned for March 30, 2027"),
        ("https://github.com/vetlayer/vetlayer/issues", "Tell me"),
    ]
    rules = site.get("/rules").text
    assert rules.count('id="r13"') == 1
    rule = rules.split('id="r13"')[1][:700]
    assert "A playbook ships only if" in rule  # "which it calls playbooks"
    assert "cannot finish with the tools that exist" in rule and "hiding a missing tool" in rule


def test_an_open_is_counted_under_its_own_name(app, site):
    assert site.get("/posts/new-mcp", headers={"User-Agent": BROWSER}).status_code == 200
    app.state.counts.flush()
    rows = app.state.storage._db.execute("select what, n from counts").fetchall()
    assert rows == [("/posts/new-mcp", 1)]
