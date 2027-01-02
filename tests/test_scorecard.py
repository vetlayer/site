"""The numbers of the December 2026 registry run: `/scorecard` and the home page's band.

Totals only. The file holds counts, a date and a commit; nothing on either page names a server.
The page is public: the home page and the post on tool lists link to it, no menu does.
"""

import html as htmllib
import json
import re

import pytest

from tests.all_pages import build_all
from tests.test_layout import links
from tests.test_unlisted import crawl, robots_meta
from vetlayer_site.scorecard import SCORECARD_FILE, ScorecardError, load_scorecard, percent

DATA = json.loads(SCORECARD_FILE.read_text(encoding="utf-8"))
N = DATA["totals"]
RULE_IDS = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11")


def words(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html.split("<main>")[1].split("</main>")[0])
    return " ".join(htmllib.unescape(text).split())


@pytest.fixture
def page(client):
    r = client.get("/scorecard")
    assert r.status_code == 200
    return r.text


# ---------------------------------------------------------------- nothing but counts


def test_the_file_holds_counts_a_date_and_a_commit_and_nothing_else():
    assert set(DATA) == {"date", "commit", "totals"}
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", DATA["date"])
    assert re.fullmatch(r"[0-9a-f]{40}", DATA["commit"])
    for key, value in N.items():
        assert re.fullmatch(r"(registry|contacted|answered|rules|limits)(\.\w+)+", key), key
        assert type(value) is int and value >= 0, key


def test_the_page_has_no_address_but_the_commit_and_the_sites_own_links(page):
    main = page.split("<main>")[1].split("</main>")[0]
    outside = re.findall(r'href="(https?:[^"]*)"', main)
    assert outside == [f"https://github.com/vetlayer/vetlayer/commit/{DATA['commit']}"]
    assert "://" not in words(page)
    assert not re.search(r"\b[a-z0-9-]+\.(com|dev|io|ai|app|net|org|sh|run|cloud)\b", words(page))


@pytest.mark.parametrize("bad", ["not json", "[]", "{}", '{"date": "2026-12-24"}'])
def test_a_file_that_is_not_a_scorecard_stops_the_site_at_startup(tmp_path, bad):
    path = tmp_path / "x.json"
    path.write_text(bad)
    with pytest.raises(ScorecardError):
        load_scorecard(path)


@pytest.mark.parametrize("value", ["shop.example", -1, 1.5, True, None])
def test_a_value_that_is_not_a_count_is_refused(tmp_path, value):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({**DATA, "totals": {**N, "contacted.ok": value}}))
    with pytest.raises(ScorecardError):
        load_scorecard(path)


def refused(tmp_path, data):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ScorecardError):
        load_scorecard(path)


@pytest.mark.parametrize("key", sorted(N))
def test_a_file_without_one_of_the_counts_is_refused(tmp_path, key):
    refused(tmp_path, {**DATA, "totals": {k: v for k, v in N.items() if k != key}})


def test_a_count_the_page_does_not_know_is_refused(tmp_path):
    refused(tmp_path, {**DATA, "totals": {**N, "shop.example": 5}})


@pytest.mark.parametrize("key", ["contacted.hosts", "answered.servers"])
def test_a_run_of_nothing_is_refused(tmp_path, key):
    refused(tmp_path, {**DATA, "totals": {**N, key: 0}})


@pytest.mark.parametrize(
    "change",
    [
        {"date": "2026-13-01"},
        {"date": "2026-02-31"},
        {"date": "2026-12-00"},
        {"date": "2026-12-24 shop.example"},
        {"commit": "f703f77"},
        {"commit": "shop.example"},
        {"server": "shop.example"},
    ],
)
def test_a_bad_date_a_bad_commit_or_another_field_is_refused(tmp_path, change):
    refused(tmp_path, {**DATA, **change})


def test_the_two_numbers_that_point_at_one_owner_are_left_out(page):
    """The longest list and the largest domain name nobody, but anyone with the public registry
    could work out whose they are. The maintainer decides whether they are shown."""
    assert "answered.tools.largest" not in N and "limits.hosts_under_largest_domain" not in N
    assert "longest" not in words(page) and "one of them" not in words(page)


# ---------------------------------------------------------------- the counts agree


def test_the_counts_add_up():
    parts = ("ok", "auth_required", "error", "unreachable", "compressed")
    assert sum(N[f"contacted.{p}"] for p in parts) == N["contacted.hosts"]
    assert N["contacted.ok"] == N["answered.servers"]
    assert N["limits.not_answered"] == N["contacted.hosts"] - N["contacted.ok"]
    worst = ("with_critical", "warnings_only", "no_critical_no_warning")
    assert sum(N[f"answered.{w}"] for w in worst) == N["answered.servers"]
    assert N["answered.no_findings"] <= N["answered.no_critical_no_warning"]
    found = sum(N[f"rules.{r}.findings"] for r in RULE_IDS)
    assert found == sum(N[f"answered.findings.{s}"] for s in ("critical", "warning", "info"))
    assert (
        N["contacted.hosts"] + N["limits.endpoints_not_contacted"]
        == (N["registry.remote_endpoints"])
    )


# ---------------------------------------------------------------- the page


def test_every_count_of_the_file_is_on_the_page(page):
    text = words(page)
    for key, value in N.items():
        assert re.search(rf"(?<![\d,]){value:,}(?![\d,])", text), key


def test_the_page_says_what_was_done_and_what_it_leaves_out(page):
    text = words(page)
    for sentence in (
        "On December 24, 2026, we asked 56,444 hosts in the public MCP registry for their tool list. "
        "No key was sent and no tool was called.",
        "The numbers are about tool lists as written. They do not say what a server does.",
        "The tables of lists and rules do not cover the 24,795 hosts (43.9%) whose tool list we did "
        "not read.",
        "A host we could not connect to was tried a second time.",
        "Each host was asked at one address. 13,987 other addresses on the same hosts are in the "
        "registry and were not asked. The registry's current entries list 70,431 public https "
        "addresses in all.",
        "Ten domains hold 7,116 of the hosts (12.6%). Each host counts once, so those "
        "domains weigh more than the others.",
    ):
        assert sentence in text, sentence


def test_the_shares_are_worked_out_from_the_counts(page):
    text = words(page)
    assert "31,649 56.1%" in text and "19,008 33.7%" in text  # of the hosts
    assert "11,379 36.0%" in text and "8,079 25.5%" in text  # of the lists


def rows(html: str) -> list[list[str]]:
    return [
        [" ".join(htmllib.unescape(re.sub(r"<[^>]+>", "", cell)).split()) for cell in cells]
        for cells in (
            re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)
            for row in re.findall(r"<tr>(.*?)</tr>", html, re.S)
        )
    ]


def test_every_row_has_its_own_label_count_and_share(page):
    assert rows(page) == [
        ["Answer", "Hosts", "Share"],
        ["A tool list, with no key sent", "31,649", "56.1%"],
        ["Asked for credentials (HTTP 401 or 403)", "19,008", "33.7%"],
        ["No readable tool list, for another reason", "3,987", "7.1%"],
        ["No connection, or no answer in time", "1,795", "3.2%"],
        ["A compressed reply, which the linter does not read", "5", "under 0.1%"],
        ["Lists with", "Lists", "Share"],
        ["At least one critical finding", "11,379", "36.0%"],
        ["A warning, and no critical finding", "12,191", "38.5%"],
        ["No critical finding and no warning", "8,079", "25.5%"],
        ["No finding at all (part of the line above)", "3,879", "12.3%"],
        ["More than 25 tools", "2,891", "9.1%"],
        ["No tools", "13", "under 0.1%"],
        ["No tool that looks like a write", "20,460", "64.6%"],
        ["readOnlyHint or destructiveHint on at least one tool", "25,815", "81.6%"],
        ["Rule", "Lists", "Share", "Findings"],
        ["R1 Tools are tasks, not endpoints", "1,335", "4.2%", "1,335"],
        ["R2 A direct tool only where a record moves", "5,172", "16.3%", "5,172"],
        ["R3 Budget the always-on surface", "6,008", "19.0%", "6,008"],
        ["R4 Do not ship the same action under two names", "2,806", "8.9%", "78,008"],
        ["R5 A description says when to use the tool and when not to", "24,679", "78.0%", "182,111"],
        ["R6 Six required parameters at most", "4,140", "13.1%", "16,067"],
        ["R7 Enums over free strings where the set is known", "6,692", "21.1%", "21,898"],
        ["R9 Every write proposes, then confirms, then executes", "9,964", "31.5%", "55,253"],
        ["R11 Writes are idempotent", "9,810", "31.0%", "41,925"],
    ]  # fmt: skip


def test_each_table_is_named_by_its_heading_and_the_link_sends_no_referrer(page):
    named = re.findall(r'<table class="nums[^"]*" aria-labelledby="([^"]+)">', page)
    assert named == ["answers", "lists", "by-rule"]
    assert all(f'<h2 class="h2" id="{i}">' in page for i in named)
    assert f'{DATA["commit"]}" rel="noreferrer">' in page
    assert 'property="og:url"' not in page  # the page gives a preview no address


def test_the_rules_a_list_can_show_are_counted_out_of_the_rules_on_the_rules_page(page, client):
    on_page = re.findall(r'<article class="rule" id="r\d+">', client.get("/rules").text)
    fifteen = {15: "fifteen"}[len(on_page)]
    assert f"Nine of the {fifteen} rules read one tool list." in page


def test_a_small_count_is_never_shown_as_zero_percent(page):
    text = words(page)
    assert "0.0%" not in text and " 0%" not in text
    assert "5 under 0.1%" in text and "13 under 0.1%" in text
    assert percent(0, 10) == "0.0%" and percent(1, 1000) == "0.1%"
    assert percent(1, 1000, 0) == "under 1%"


def test_each_rule_that_reads_a_tool_list_has_its_row_and_its_link(page, client):
    rows = re.findall(r'<a href="/rules#(r\d+)">', page)
    assert rows == [r.lower() for r in RULE_IDS]
    ids = set(re.findall(r'id="(r\d+)"', client.get("/rules").text))
    assert set(rows) <= ids


# ---------------------------------------------------------------- public, and in no menu


def test_it_may_be_indexed(client, page):
    assert "x-robots-tag" not in client.get("/scorecard").headers
    assert robots_meta(page) == [] and "noindex" not in page


def test_the_home_pages_sentence_about_the_run_links_to_it(client):
    html = client.get("/").text
    sentence = next(p for p in re.findall(r"<p.*?</p>", html, re.S) if "In December 2026 we" in p)
    assert re.findall(r'<a href="([^"]*)">([^<]*)</a>', sentence) == [
        ("/scorecard", "56,444 hosts in the public MCP registry")
    ]
    assert html.count('"/scorecard"') == 1
    assert "/scorecard" in crawl(client)


def test_no_header_and_no_footer_links_to_it_or_to_the_posts(tmp_path):
    for name, served in build_all(tmp_path).items():
        for where, attrs in ((a[0], a[1]) for a in links(served.html)):
            if where != "main":
                assert not attrs["href"].startswith(("/scorecard", "/posts")), (name, where)


# ---------------------------------------------------------------- the home page


def test_the_home_page_has_the_runs_numbers_and_no_promise_for_january(client):
    text = words(client.get("/").text)
    assert (
        "In December 2026 we asked 56,444 hosts in the public MCP registry for their tool list, "
        "with no key. 31,649 sent one. Of those lists, 36% have at least one critical "
        "finding, and 9% hold more than 25 tools."
    ) in text
    assert "The registry numbers name no server." in text
    assert "January" not in text and "every public server" not in text


def test_the_home_pages_numbers_come_from_the_file(client):
    assert percent(N["answered.with_critical"], N["answered.servers"], 0) == "36%"
    assert percent(N["answered.tools.over_budget"], N["answered.servers"], 0) == "9%"
    source = (SCORECARD_FILE.parent.parent / "templates" / "index.html").read_text()
    assert "56,444" not in source and "31,649" not in source and "36%" not in source
