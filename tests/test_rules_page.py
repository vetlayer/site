"""The /rules page: made from content/rules.md and the example's results, not typed into HTML."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import write_post
from tests.test_layout import links
from tests.test_pages import make_client, parse
from vetlayer_site.app import create_app
from vetlayer_site.content import RulesError
from vetlayer_site.example import load_example
from vetlayer_site.settings import Settings

RULE_IDS = [f"R{n}" for n in range(1, 16)]
SESSION_RULES = {"R8", "R10", "R12", "R14"}


class Rules(HTMLParser):
    """Each <article class="rule"> as {id, text pieces by class, chips, links}."""

    def __init__(self):
        super().__init__()
        self.articles = {}
        self.cur = None
        self.stack = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "article" and a.get("class") == "rule":
            self.cur = {"id": a["id"], "parts": {}, "chips": [], "links": [], "dds": []}
            self.articles[a["id"]] = self.cur
        if self.cur is None:
            return
        cls = a.get("class", "")
        self.stack.append((tag, cls))
        if tag == "span" and cls.startswith("chip"):
            self.cur["chips"].append([cls, ""])
        if tag == "a":
            self.cur["links"].append([a.get("href"), ""])
        if tag == "dd":
            self.cur["dds"].append("")

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "article":
            self.cur = None
            self.stack = []
            return
        while self.stack:
            if self.stack.pop()[0] == tag:
                break

    def handle_data(self, data):
        if self.cur is None or not self.stack:
            return
        tag, cls = self.stack[-1]
        key = cls or tag
        self.cur["parts"][key] = self.cur["parts"].get(key, "") + data
        for chip in self.cur["chips"][-1:]:
            if any(t == "span" and c.startswith("chip") for t, c in self.stack):
                chip[1] += data
        if any(t == "a" for t, _ in self.stack):
            self.cur["links"][-1][1] += data
        if any(t == "dd" for t, _ in self.stack):
            self.cur["dds"][-1] += data


@pytest.fixture(scope="module")
def example():
    return load_example()


@pytest.fixture
def html(client):
    return client.get("/rules").text


@pytest.fixture
def articles(html):
    p = Rules()
    p.feed(html)
    return p.articles


def test_the_page_title_and_hero(html):
    assert "<title>Fifteen design rules for MCP servers - VetLayer</title>" in html
    assert '<h1 class="h1 md">Fifteen design rules for MCP servers</h1>' in html
    assert (
        '<p class="lede">Each rule says how a tool list should be written for an agent, and '
        "when the linter fires. Every finding in a report links to its rule on this page.</p>"
    ) in html
    assert '<a class="btn" href="/">Lint a server</a>' in html


def test_the_post_button_appears_only_when_that_post_exists(content_dir):
    without = make_client(content_dir).get("/rules").text
    assert "Read the post" not in without and "/posts/design-rules" not in without
    write_post(content_dir, "design-rules", "Design rules", "2026-01-02")
    write_post(content_dir, "other", "Other", "2026-01-03")
    with_post = make_client(content_dir).get("/rules").text
    assert '<a class="btn ghost" href="/posts/design-rules">Read the post</a>' in with_post
    write_post(content_dir, "design-rules", "Design rules", "2026-01-02")
    only_other = content_dir / "posts" / "design-rules.md"
    only_other.unlink()
    assert "Read the post" not in make_client(content_dir).get("/rules").text


def test_the_severity_legend_has_the_mockups_words(html):
    assert "Fails a run." in html
    assert "Reported. A run still passes unless you pass <code>--fail-on warning</code>." in html
    assert "Reported only." in html


def test_anchors_r1_to_r15_exist_once_and_r0_does_not(html):
    ids = parse(html).ids
    for rid in RULE_IDS:
        assert ids.count(rid.lower()) == 1, rid
    assert "r0" not in ids


def test_four_groups_with_their_ranges(html):
    heads = re.findall(r'<h2 class="h2">(.*?)</h2><span class="rid">(.*?)</span>', html)
    assert heads == [
        ("The surface", "R1 to R4"),
        ("Each tool", "R5 to R8"),
        ("Writes and safety", "R9 to R12"),
        ("Workflows and results", "R13 to R15"),
    ]


def test_the_rule_columns_link_every_rule_to_its_anchor(html):
    cols = html[html.index('<div class="rulecols">') : html.index('<section class="group">')]
    found = re.findall(r'<span class="rid">(R\d+)</span><a href="#(r\d+)">(.*?)</a>', cols)
    assert [(a, b) for a, b, _ in found] == [(r, r.lower()) for r in RULE_IDS]
    assert cols.count("<h2>") == 4 and "<h3>" not in cols  # under the h1, so h2


def test_the_rule_columns_macro_takes_a_link_prefix(app):
    from tests.conftest import REAL_CONTENT
    from vetlayer_site.content import load_rules

    page = load_rules((REAL_CONTENT / "rules.md").read_text())
    render = lambda prefix: app.state.env.from_string(  # noqa: E731
        '{% from "_rulecols.html" import rulecols %}{{ rulecols(page, prefix) }}'
    ).render(page=page, prefix=prefix)
    assert 'href="#r1"' in render("") and 'href="/rules#r15"' in render("/rules")
    assert 'href="#r1"' not in render("/rules")


def test_each_rule_is_an_article_with_its_text_from_the_file(articles):
    from tests.conftest import REAL_CONTENT
    from vetlayer_site.content import load_rules

    rules = [r for g in load_rules((REAL_CONTENT / "rules.md").read_text()).groups for r in g.rules]
    assert list(articles) == [r.id.lower() for r in rules]
    for rule in rules:
        parts = articles[rule.id.lower()]["parts"]
        assert parts["rn"] == rule.id
        assert parts["h3"] == rule.title
        assert parts["rp"] == rule.principle
        if rule.built:
            assert parts.get("rf") == rule.fires  # None when the file has no sentence
        else:
            assert parts["rf"] == f"When it fires, once the check is built: {rule.fires}"


FIRES_OF_THE_LATER_RULES = {
    "r8": "Fires for an error of fewer than 15 words, or one that names no tool and no parameter.",
    "r10": "Fires for one static key shared by every session.",
    "r12": "Fires for sessions past the cap with no clear refusal.",
    "r13": "Fires for a playbook that names a tool the server does not have.",
    "r14": "Fires for a result larger than the cap.",
}


def test_every_rule_says_when_it_fires(articles):
    """The maintainer's words for the rules the linter does not run yet, and none is left without."""
    assert len(articles) == 15
    for rid, article in articles.items():
        assert article["parts"].get("rf"), rid
    for rid, sentence in FIRES_OF_THE_LATER_RULES.items():
        label = "When it fires, once the check is built: "
        assert articles[rid]["parts"]["rf"] == label + sentence


def test_a_rule_without_a_fires_sentence_has_no_empty_paragraph(content_dir):
    """The file may leave it out for a rule that is not checked from a tool list."""
    path = content_dir / "rules.md"
    line = f"- When it fires, once the check is built: {FIRES_OF_THE_LATER_RULES['r14']}\n"
    text = path.read_text()
    assert text.count(line) == 1
    path.write_text(text.replace(line, ""))
    html = make_client(content_dir).get("/rules").text
    page = Rules()
    page.feed(html)
    assert "rf" not in page.articles["r14"]["parts"] and "rf" in page.articles["r13"]["parts"]
    assert '<p class="rf"></p>' not in html


@pytest.mark.parametrize(
    ("rid", "words"),
    [
        ("r1", ["Critical"]), ("r2", ["Warning"]), ("r3", ["Warning", "Critical"]),
        ("r5", ["Critical", "Warning", "Info"]), ("r8", ["Warning"]), ("r9", ["Critical"]),
        ("r13", ["Critical"]), ("r14", ["Warning"]),
    ],
)  # fmt: skip
def test_the_severity_line_is_one_chip_per_severity_in_the_files_order(articles, rid, words):
    chips = articles[rid]["chips"]
    assert [t for _, t in chips[: len(words)]] == words
    assert chips[0][0].startswith("chip c-")


def test_on_bikeshop_has_the_examples_chip_and_where_for_tool_list_rules(articles, example):
    for rid, result in example.results.items():
        a = articles[rid.lower()]
        assert a["parts"]["dt"].endswith("On bikeshop")
        chip_cls, chip_word = a["chips"][-1]
        assert chip_word == result.severity.capitalize()
        assert ["/example", result.where] in a["links"], rid
        assert "Checked from" not in "".join(a["parts"].values())
    assert example.results["R1"].where == "The whole surface"


def test_session_and_playbook_rules_say_checked_from_and_link_nowhere(articles):
    for rid in SESSION_RULES | {"R13"}:
        a = articles[rid.lower()]
        text = "".join(a["parts"].values())
        assert "Checked from" in text and "On bikeshop" not in text, rid
        assert a["links"] == [], rid
        assert a["dds"][-1] == ("Your playbooks" if rid == "R13" else "A recorded session")


def test_r15_is_checked_from_two_tool_lists_and_its_check_is_not_built(articles):
    a = articles["r15"]
    assert [t for _, t in a["chips"]] == ["Critical"]
    assert a["dds"][-1] == "Two tool lists" and a["links"] == []
    assert a["parts"]["rf"].startswith(
        "When it fires, once the check is built: Fires for a removed"
    )


def test_exactly_the_rules_the_linter_does_not_run_say_that_their_check_is_not_built(articles):
    from vetlayer.rules import RULES

    label = "When it fires, once the check is built: Fires for "
    labeled = {rid.upper() for rid, a in articles.items() if a["parts"]["rf"].startswith(label)}
    assert labeled == SESSION_RULES | {"R13", "R15"} == set(RULE_IDS) - {r.id for r in RULES}
    assert sum("once the check" in a["parts"]["rf"] for a in articles.values()) == 6


APPROVED = {  # the maintainer's words, December 29, 2026
    "r8": (
        "Errors are instructions",
        "An error tells the agent what to do next: which parameter was wrong, what a valid value "
        "looks like, which tool to call instead, or how long to wait before trying again. When a "
        "call did part of its job, the error says which part, so a retry repeats nothing.",
    ),
    "r14": (
        "Bound every result",
        "Cap inline results, page every list, and return a summary with a pointer for large "
        "payloads. A result that stops at a limit says so, and says how to get the rest.",
    ),
    "r15": (
        "Don't break a tool an agent already uses",
        "Removing a tool, changing a parameter, or narrowing an enum breaks agents that learned "
        "the old list. Add a new tool or an optional parameter instead, and say in the old "
        "tool's description that it is deprecated.",
    ),
}
R15_FIRES = (
    "When it fires, once the check is built: Fires for a removed tool; a parameter that was "
    "removed, made required, or retyped so that an old value no longer fits; a new required "
    "parameter; or a narrowed enum. Two tool lists cannot show a rename: it is reported as a "
    "parameter removed, and as a new required parameter when the new one is required. A removed "
    "tool is not a finding when the earlier list marked it: its description began with "
    '"Deprecated", in any case.'
)


@pytest.mark.parametrize("rid", APPROVED)
def test_the_rules_changed_after_readers_asked_say_the_approved_words(articles, rid):
    parts = articles[rid]["parts"]
    assert (parts["h3"], parts["rp"]) == APPROVED[rid]


def test_r15_says_the_approved_words_on_when_it_will_fire(articles):
    assert articles["r15"]["parts"]["rf"] == R15_FIRES


LIFE = """## The life of a tool

This isn't a rule, but the tooling leans on it. A tool goes through four stages:

1. **Active.** In the list and working.
2. **Deprecated.** Still in the list and working. Its description opens with "Deprecated, use X."
3. **Retired.** Out of the list. A call still gets an answer: an error that names the tool to use instead (R8).
4. **Removed.** Gone.

How long a tool stays deprecated depends on who still holds its name. An agent that reads the list fresh moves on in its next session. A client with a cached list moves on when the cache runs out. A saved workflow or a config moves on when a person edits it. Wait for the slowest of these, and say up front how long that will be.

If you have no policy yet, 90 days deprecated and 30 days retired is a place to start."""  # noqa: E501


def test_the_life_of_a_tool_stands_after_the_rules_word_for_word(html):
    from tests.conftest import REAL_CONTENT
    from vetlayer_site.content import load_rules, render_markdown

    assert load_rules((REAL_CONTENT / "rules.md").read_text()).after == LIFE
    section = html[html.index('<section class="group" id="the-life-of-a-tool">') :]
    assert render_markdown(LIFE).strip() in section
    assert html.rindex("</article>") < html.index('id="the-life-of-a-tool"')
    assert section.count("<li>") - section[section.index("</section>") :].count("<li>") == 4
    assert "The life of a tool" not in html[: html.index('<section class="group">')]  # not a rule


def test_the_section_after_the_rules_has_an_anchor_made_from_its_heading(content_dir):
    path = content_dir / "rules.md"
    path.write_text(path.read_text().replace("## The life of a tool", "## Tools, old & <new>"))
    html = make_client(content_dir).get("/rules").text
    assert '<section class="group" id="tools-old-new">' in html
    assert "<h2>Tools, old &amp; &lt;new&gt;</h2>" in html


def test_a_file_that_ends_with_its_rules_has_no_empty_section(content_dir):
    path = content_dir / "rules.md"
    path.write_text(path.read_text().split("\n---\n")[0])
    html = make_client(content_dir).get("/rules").text
    assert "the-life-of-a-tool" not in html and "prose" not in html


def test_the_five_session_rules_have_no_result_chip(articles):
    for rid in SESSION_RULES | {"R13"}:
        severities = [t for _, t in articles[rid.lower()]["chips"]]
        assert "Clean" not in severities


def test_a_rule_is_never_hidden(html):
    assert "<details" not in html and " hidden" not in html
    assert not re.search(r"display:\s*none", html)


def test_text_from_the_file_is_escaped(content_dir):
    path = content_dir / "rules.md"
    text = path.read_text()
    for old, new in (
        ("# Fifteen design rules for MCP servers", "# T <i>"),
        ("Each rule says how", "Lead <b>x</b>. Each rule says how"),
        ("## The surface", "## G <u>"),
        ("Tools are tasks, not endpoints.**", "A <script>.**"),
        ("Agents reason in tasks, not resources.", "Principle <img src=x>."),
        ("Fires when more than half", "Fires <svg onload=x> when more than half"),
    ):
        assert old in text
        text = text.replace(old, new, 1)
    path.write_text(text)
    html = make_client(content_dir).get("/rules").text
    for raw in ("<i>", "<b>", "<u>", "<script>", "<img", "<svg onload"):
        assert raw not in html, raw
    assert "A &lt;script&gt;" in html and "Fires &lt;svg onload=x&gt; when" in html


def test_a_rule_the_linter_runs_that_the_page_lacks_stops_startup(content_dir, data_dir):
    from vetlayer.rules import RULES

    path = content_dir / "rules.md"
    text = path.read_text()
    assert "R11" in {r.id for r in RULES}
    path.write_text(text[: text.index("**R11.")])  # the page ends at R10
    with pytest.raises(RulesError, match="R11.*missing"):
        create_app(Settings(content_dir=content_dir, data_dir=data_dir))


def test_a_tool_list_rule_the_linter_does_not_run_stops_startup(content_dir, data_dir):
    path = content_dir / "rules.md"
    text = path.read_text()
    marker = "- Checked from: a recorded session"
    path.write_text(text.replace(marker, "- Checked from: a tool list", 1))  # R8 is not run
    with pytest.raises(RulesError, match="R8"):
        create_app(Settings(content_dir=content_dir, data_dir=data_dir))


def test_the_app_starts_with_a_content_folder_holding_only_rules_md(tmp_path):
    import shutil

    from tests.conftest import REAL_CONTENT

    only = tmp_path / "only"
    only.mkdir()
    shutil.copy(REAL_CONTENT / "rules.md", only / "rules.md")
    client = TestClient(create_app(Settings(content_dir=only, data_dir=tmp_path / "d")))
    assert client.get("/rules").status_code == 200


def test_rules_is_marked_current_in_the_header(client):
    marked = [a[2].strip() for a in links(client.get("/rules").text) if a[1].get("aria-current")]
    assert marked == ["Rules"]


def test_the_page_uses_the_layout_and_no_inline_style(html):
    assert '<link rel="stylesheet" href="/static/site.css">' in html
    assert "style=" not in html


R2_FIRES = "Fires when a server has writes and its reads outnumber them three to one or more."


def test_r2_says_it_needs_a_server_that_has_writes(articles):
    assert articles["r2"]["parts"]["rf"] == R2_FIRES


def surface_of(*names):
    from vetlayer.surface import Surface, Tool

    return Surface(
        server_name="bikeshop",
        tools=[Tool(name=n, description="", inputSchema={"type": "object"}) for n in names],
    )


def r2_findings(surface):
    from vetlayer.rules import run

    return [f for f in run(surface) if f.rule == "R2"]


def test_r2_sentence_matches_the_pinned_linter_no_writes_no_finding():
    reads = [f"get_{x}" for x in "bike part order rider shop route tire wheel".split()]
    assert len(reads) == 8
    assert r2_findings(surface_of(*reads)) == []


def test_r2_sentence_matches_the_pinned_linter_three_reads_to_one_write_fires():
    three_to_one = ["get_bike", "list_parts", "get_order", "create_order"]
    assert len(r2_findings(surface_of(*three_to_one))) == 1
    two_to_one = ["get_bike", "list_parts", "create_order"]
    assert r2_findings(surface_of(*two_to_one)) == []


def test_the_fifteen_articles_of_the_rules_mockup_match_rules_md():
    """The mockup is the spec: its text, severities and 'Checked from' equal the file's."""
    from tests.conftest import REAL_CONTENT
    from tests.test_design import ROOT
    from vetlayer_site.content import load_rules, render_markdown

    parser = Rules()
    parser.feed((ROOT / "design" / "mockups" / "rules.html").read_text())
    mock = parser.articles
    rules = [r for g in load_rules((REAL_CONTENT / "rules.md").read_text()).groups for r in g.rules]
    assert len(mock) == 15 and list(mock) == [r.id.lower() for r in rules]
    drawn = (ROOT / "design" / "mockups" / "rules.html").read_text()
    after = load_rules((REAL_CONTENT / "rules.md").read_text()).after
    assert render_markdown(after).strip() in drawn
    for rule in rules:
        a = mock[rule.id.lower()]
        assert a["parts"]["rn"] == rule.id
        assert a["parts"]["h3"] == rule.title
        assert a["parts"]["rp"] == rule.principle
        lead = "" if rule.built else "When it fires, once the check is built: "
        assert a["parts"].get("rf") == lead + rule.fires, rule.id
        assert [t.lower() for _, t in a["chips"][: len(rule.severities)]] == list(rule.severities)
        if rule.checked_from == "a tool list":
            assert a["parts"]["dt"].endswith("On bikeshop"), rule.id
        else:
            assert a["parts"]["dt"].endswith("Checked from"), rule.id
            assert a["dds"][-1] == rule.checked_from.capitalize(), rule.id


def r_findings(rule_id, *tools):
    from vetlayer.rules import run
    from vetlayer.surface import Surface

    surface = Surface(server_name="bikeshop", tools=list(tools))
    return [f for f in run(surface) if f.rule == rule_id]


def quiet_tool(name, **extra):
    return {"name": name, "description": "", "inputSchema": {"type": "object"}, **extra}


def test_r9_names_the_three_weak_write_words_of_the_pinned_linter(articles):
    from vetlayer.rules.words import WEAK_WRITE_WORDS

    text = articles["r9"]["parts"]["rf"]
    sentence = "A warning when the word that marks it as a write is "
    assert sentence in text
    named = re.split(r", | or ", text.split(sentence)[1].rstrip("."))
    assert set(named) == set(WEAK_WRITE_WORDS) and len(named) == len(WEAK_WRITE_WORDS) == 3


def test_r9_is_a_warning_for_a_weak_write_word_and_critical_for_a_plain_one():
    assert {f.severity for f in r_findings("R9", quiet_tool("run_report"))} == {"warning"}
    # the first deciding word marks it, whatever comes after
    assert {f.severity for f in r_findings("R9", quiet_tool("run_delete_tickets"))} == {"warning"}
    assert {f.severity for f in r_findings("R9", quiet_tool("delete_ticket"))} == {"critical"}


def test_r9_lists_critical_and_warning_in_rules_md():
    from tests.conftest import REAL_CONTENT
    from vetlayer_site.content import load_rules

    page = load_rules((REAL_CONTENT / "rules.md").read_text())
    rule = next(r for g in page.groups for r in g.rules if r.id == "R9")
    assert rule.severities == ("critical", "warning")


def test_r11_does_not_fire_for_a_write_declared_idempotent():
    plain = quiet_tool("delete_ticket")
    declared = quiet_tool("delete_ticket", annotations={"idempotentHint": True})
    assert len(r_findings("R11", plain)) == 1
    assert r_findings("R11", declared) == []


def test_r11_says_when_it_fires_in_the_maintainers_words():
    text = (Path(__file__).parent.parent / "content/rules.md").read_text()
    assert (
        "- When it fires: Fires for a write with no idempotency key parameter, unless it sets "
        "idempotentHint to true."
    ) in text
