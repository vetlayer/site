"""The post /posts/tool-lists: every number in it that the scorecard's file also has is that
number, and its links land where the sentence says."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vetlayer_site.app import create_app
from vetlayer_site.scorecard import SCORECARD_FILE
from vetlayer_site.settings import Settings

CONTENT = Path(__file__).resolve().parent.parent / "content"
POST = (CONTENT / "posts" / "tool-lists.md").read_text(encoding="utf-8")
TEXT = re.sub(r"\]\([^)]*\)", "]", POST.split("---\n", 2)[2]).replace("[", "").replace("]", "")
N = json.loads(SCORECARD_FILE.read_text(encoding="utf-8"))["totals"]

unread = N["contacted.unreachable"] + N["contacted.compressed"] + N["contacted.error"]
# Every passage of the post with a number in digits. A number the file has is worked out here.
# The file does not have 62,414, 89%, 83%, 67%, 91,111 and 23% (the maintainer's reviewer
# recounted them from the scan's own data), nor 92% and 326, which follow from the run's full
# totals. The last two passages are the cited study's.
PASSAGES = [
    f"the {N['contacted.hosts']:,} hosts in the registry",
    f"{N['contacted.ok']:,} sent a list.",
    f"{N['contacted.auth_required']:,} asked for credentials",
    f"The other {unread:,} didn’t answer, or sent something the linter couldn’t read.",
    f"read all {N['answered.tools.total']:,} tools",
    f"nine in ten have {N['answered.tools.p90']} or fewer",
    f"{N['answered.no_write_tool']:,} servers, about two thirds, don’t list a single write",
    f"neither on {N['rules.R9.findings']:,} of 62,414 writes, or 89%.",
    f"{N['rules.R11.findings']:,} writes, or 67%, have neither.",
    f"Another {N['answered.findings.info']:,} have a longer one",
    f"{N['answered.no_critical_no_warning']:,} servers had no critical findings and no warnings",
    "One problem makes up 92% of the critical findings",
    "83% of the servers with a critical finding have it.",
    "Only 326 tools have an empty description",
    "But 91,111 tools, or 23%, have one under 20 words.",
    "It sampled 1,000 MCP server repositories",
    "about 90% of destructive tools have no confirmation on the server.",
]


def numbers(text: str) -> list[str]:
    return re.findall(r"(?<!\w)\d[\d,]*%?(?<!,)", text)


@pytest.mark.parametrize("passage", PASSAGES)
def test_each_number_stands_in_its_sentence_and_is_the_files_if_the_file_has_it(passage):
    assert TEXT.count(passage) == 1


def test_no_other_number_is_in_the_post():
    left = TEXT
    for passage in PASSAGES:
        left = left.replace(passage, "")
    assert numbers(left) == []


def test_the_title_and_the_numbers_written_as_words():
    assert f"title: What {N['contacted.ok']:,} tool lists look like\n" in POST
    assert N["answered.tools.median"] == 6 and "The median list has six tools" in TEXT
    assert round(N["answered.no_write_tool"] / N["answered.servers"], 1) == 0.6
    assert "## Two thirds of writes don’t say they’re safe to repeat" in TEXT  # 67%
    assert "One in four had nothing serious" in TEXT
    assert round(N["answered.no_critical_no_warning"] / N["answered.servers"], 2) == 0.26
    rules = {k.split(".")[1] for k in N if k.startswith("rules.")}
    assert len(rules) == 9 and "It checks nine of the fourteen rules" in TEXT


def test_the_shares_agree_with_the_files_counts():
    """The whole of each share is not in the file, so it is taken from the post."""
    assert f"{N['rules.R9.findings'] / 62_414:.0%}" == "89%"
    assert f"{N['rules.R11.findings'] / 62_414:.0%}" == "67%"
    assert f"{91_111 / N['answered.tools.total']:.0%}" == "23%"
    assert 326 + 91_111 + N["answered.findings.info"] == N["rules.R5.findings"]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    data = tmp_path_factory.mktemp("two")
    return TestClient(create_app(Settings(content_dir=CONTENT, data_dir=data)))


def test_the_page_is_served_listed_first_and_may_be_indexed(site):
    r = site.get("/posts/tool-lists")
    assert r.status_code == 200 and "x-robots-tag" not in r.headers and "noindex" not in r.text
    assert '<h1 class="h1 sm">What 31,649 tool lists look like</h1>' in r.text
    assert '<time datetime="2026-12-29">December 29, 2026</time>' in r.text
    listed = re.findall(r'<li><a href="(/posts/[^"]*)">', site.get("/posts").text)
    assert listed == ["/posts/tool-lists", "/posts/design-rules"]


def test_its_links(site):
    html = site.get("/posts/tool-lists").text
    prose = html.split('<div class="prose">')[1].split("</main>")[0]
    linked = re.findall(r'<a href="([^"]*)"[^>]*>(.*?)</a>', prose)
    assert linked == [
        ("/rules", "fourteen rules"),
        ("/rules#r9", "a write with no confirmation step"),
        ("https://arxiv.org/pdf/2611.02527", "recent study"),
        ("/rules#r11", "an idempotency key"),
        ("/rules#r5", "one under 20 words"),
        ("/scorecard", "scorecard"),
        ("/", "vetlayer.dev"),
        ("https://github.com/vetlayer/vetlayer/issues", "let me know"),
    ]
    rules = site.get("/rules").text
    for anchor, title in (
        ("r5", "A description says when to use the tool and when not to"),
        ("r9", "Every write proposes, then confirms, then executes"),
        ("r11", "Writes are idempotent"),
    ):
        assert rules.count(f'id="{anchor}"') == 1
        assert title in rules.split(f'id="{anchor}"')[1][:600], anchor
