"""The landing page: the mockup's sections in its order with its words, and the numbers and the
card worked out from the example report."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import without_site_script
from tests.test_design import RULES
from tests.test_lint_form import Controls
from vetlayer_site.app import LOCAL_COMMAND, create_app
from vetlayer_site.example import EXAMPLE_FILE, load_example
from vetlayer_site.settings import Settings

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def html(client):
    return client.get("/").text


def text_of(fragment: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)).strip()


def sections(html: str) -> list[tuple[str, str]]:
    """(opening tag, inner html) of each top-level section inside <main>."""
    main = html[html.index("<main>") : html.index("</main>")]
    return [
        (m.group(1), m.group(2))
        for m in re.finditer(r"<section ([^>]*)>(.*?)</section>", main, re.S)
    ]


def test_the_sections_come_in_the_mockups_order(html):
    found = sections(html)
    assert [a for a, _ in found] == [
        'class="hero"',
        'class="sec"',
        'class="sec tint"',
        'class="sec"',
        'class="sec" id="local"',
        'class="sec pine"',
    ]
    heads = [re.search(r"<h[12][^>]*>(.*?)</h[12]>", body, re.S).group(1) for _, body in found]
    assert heads == [
        "Agents can’t ask what you meant.",
        "What comes back",
        "A run never calls a tool",
        "Fourteen rules, published in full",
        "Two ways to run it",
        "What we found on real servers",
    ]


def test_the_form_is_the_first_thing_after_the_headline(html):
    hero = sections(html)[0][1]
    assert hero.index("<h1") < hero.index('<p class="lede">') < hero.index('<form class="ask"')
    assert html.count('<form class="ask"') == 1  # the lint form is not repeated further down
    assert html.count('action="/lint"') == 1


MOCKUP_WORDS = [
    "One report, at a link you can forward. This one is bikeshop, a made-up server with nine tools, written to break the rules.",
    "Where to start",
    "Four of bikeshop’s nine tools look like writes with no confirmation step.",
    "Open the bike shop report",
    "You paste one URL",
    "A public https MCP server over streamable HTTP. If it needs a key, send one header with the run.",
    "Vetlayer connects and completes the MCP handshake.",
    "It asks for the tool list. That list is all it reads.",
    "Never sent. No tool runs.",
    "You read the report",
    "A few seconds later, at an unlisted link. It is kept for up to 7 days, then deleted.",
    "Each one says how a tool list should be written for an agent, and when the linter fires. Every finding in a report links to its rule.",
    "Read the fourteen rules",
    "The same linter and the same rules, on the site or on your machine.",
    "One public https URL. Add an Authorization or X-API-Key header if the server needs one.",
    "A URL, a command that starts a local server, or a saved tool list.",
    "Connects, asks for the tool list and never calls a tool.",
    "The same, from your machine. Nothing leaves it.",
    "A report at an unlisted link, kept for up to 7 days. Download it as JSON or copy it as Markdown.",
    "Text, JSON, Markdown or HTML, and an exit code your CI can fail on.",
    "Run it locally",
    "Add options to this command",
    "Nothing leaves your machine.",
    "In December 2026 we asked 56,444 hosts in the public MCP registry for their tool list, with no key. 31,649 sent one. Of those lists, 36% have at least one critical finding, and 9% hold more than 25 tools.",
    "We also linted three public servers, with 11, 47 and 139 tools. Every one had at least one critical finding. On the largest of the three, 93 of the 139 tools look like writes with no step where a person confirms.",
    "The registry numbers name no server. A vendor gets its own report before anything names it.",
]  # fmt: skip


@pytest.mark.parametrize("words", MOCKUP_WORDS)
def test_the_mockups_words_are_served_exactly(html, words):
    assert words in text_of(html).replace("“ ", "“").replace(" ”", "”")


def test_the_hero(html):
    assert (
        "An agent picks a tool from its name, its description and its parameters, and nothing "
        "else. Vetlayer checks that list against nine of its fourteen published design rules and shows you "
        "where an agent will have to guess."
    ) in html


def test_the_page_has_no_style_attribute_no_script_and_no_event_attribute(html):
    assert not re.search(r"\sstyle\s*=", html)
    assert "<script" not in without_site_script(html).lower()
    assert not re.search(r"<[a-zA-Z][^>]*\son[a-z]+\s*=", html)


def test_the_header_marks_only_lint_a_server_as_current(html):
    marked = re.findall(r'<a href="([^"]*)" aria-current="page">([^<]*)</a>', html)
    assert marked == [("/", "Lint a server")]


# ---------------------------------------------------------------- the numbers come from the example


def stats(html: str) -> list[tuple[str, str]]:
    block = re.search(r'<dl class="stats">(.*?)</dl>', html, re.S).group(1)
    return re.findall(r"<dt>([^<]*)</dt><dd>([^<]*)</dd>", block)


def test_the_numbers_and_the_card_of_the_bike_shop(html):
    assert stats(html) == [("Tools", "9"), ("Critical", "5"), ("Warnings", "21")]
    card = re.search(r'<article class="card">(.*?)</article>', html, re.S).group(1)
    assert "Critical</span>" in card and '<span class="tn">delete_ticket</span>' in card
    assert (
        '<div class="card-rule"><b>R9</b><span>Every write proposes, then confirms, then executes</span></div>'
        in card
    )
    assert "<dt>As served</dt><dd>“Delete ticket.”</dd>" in card
    assert '<dt>Parameters</dt><dd class="mono">ticket_id</dd>' in card
    assert "<dt>Looks like</dt><dd>A write: “delete” in its name</dd>" in card
    assert "<dt>Missing</dt><dd>A confirmation token</dd>" in card
    assert (
        '<p class="card-fix fix"><b>Fix</b>Add a confirmation token parameter or a sibling '
        "propose/confirm tool, so it runs only after a person approves.</p>"
    ) in card
    assert '<a class="more" href="/example">Open the bike shop report</a>' in html


def test_looks_like_is_tied_to_the_finding_it_describes():
    example = load_example()
    (finding,) = [
        f for f in example.report.findings if f.rule == "R9" and f.tool == "delete_ticket"
    ]
    assert '("delete" in its name)' in finding.message  # the words in the card come from this
    assert "no confirmation" in finding.message  # and "Missing: A confirmation token"


def other_list(tmp_path: Path) -> Path:
    data = json.loads(EXAMPLE_FILE.read_text())
    data["server_name"] = "pedalshop"
    data["tools"] = [
        t for t in data["tools"] if t["name"] not in {"get_customers", "get_customer_by_id"}
    ]
    path = tmp_path / "other.json"
    path.write_text(json.dumps(data))
    return path


def test_the_numbers_follow_the_example_given_not_the_bike_shop(content_dir, data_dir, tmp_path):
    path = other_list(tmp_path)
    other = load_example(path)
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), example_file=path)
    html = TestClient(app).get("/").text
    assert other.tools == 7 and other.server == "pedalshop"
    assert stats(html) == [
        ("Tools", "7"),
        ("Critical", str(other.critical)),
        ("Warnings", str(other.warning)),
    ]
    assert "This one is pedalshop, a made-up server with seven tools" in html
    assert other.r9_tools == 4
    assert "Four of pedalshop’s seven tools look like writes with no confirmation step." in html
    assert "bikeshop" not in html and "nine tools" not in html


def test_a_clean_example_says_so_and_has_no_card(content_dir, data_dir, tmp_path):
    path = tmp_path / "clean.json"
    long = (
        "Reads one ticket by its number and returns its status and notes. Use it when you already "
        "know the number; use list_tickets to search when you do not, and not to change a ticket."
    )
    tool = {
        "name": "show_thing",
        "description": long,
        "inputSchema": {"type": "object", "properties": {}},
    }
    path.write_text(json.dumps({"server_name": "calm", "tools": [tool]}))
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), example_file=path)
    html = TestClient(app).get("/").text
    assert "Nothing to fix. Every rule that reads a tool list came back clean." in html
    assert '<article class="card">' not in html
    assert stats(html) == [("Tools", "1"), ("Critical", "0"), ("Warnings", "0")]
    assert "with one tool, written" in html


# ---------------------------------------------------------------- the rules, the command, the band


def test_the_fourteen_rules_link_into_the_rules_page(html):
    hrefs = re.findall(r'<li><span class="rid">(R\d+)</span><a href="([^"]*)">([^<]*)</a>', html)
    assert [(a, b) for a, b, _ in hrefs] == [(f"R{n}", f"/rules#r{n}") for n in range(1, 15)]
    shown = [t for _, _, t in hrefs]
    assert len(shown) == 14 and all(shown)
    assert html.count('class="rulecols"') == 1
    assert "<h3>The surface</h3>" in html and "<h3>Workflows and results</h3>" in html


def test_the_command_is_the_one_that_is_true_today(html):
    assert LOCAL_COMMAND == "uvx --from git+https://github.com/vetlayer/vetlayer vetlayer lint"
    assert (
        '<pre><span class="p">$ </span><code>'
        f'{LOCAL_COMMAND} <span class="a a-url">--url https://mcp.example.com/mcp</span>'
    ) in html
    assert "uvx vetlayer lint" not in html
    assert html.count("<code>") == 1 and html.count("</code></pre>") == 1


def test_the_prompt_is_outside_the_code_and_there_is_no_copy_button(html):
    cmd = re.search(r'<div class="cmd">(.*?)</div>', html, re.S).group(1)
    assert cmd.startswith('<pre><span class="p">$ </span><code>')
    assert "<button" not in cmd and 'class="copy"' not in html


def test_each_option_on_the_command_has_a_control_and_the_other_way_round(html):
    cmd_classes = set(re.findall(r'class="a (a-[a-z]+)"', html))
    builder = re.search(r'<div class="builder">(.*?)</details>', html, re.S).group(1)
    controls = set(
        re.findall(r'<input type="(?:radio|checkbox)"(?: name="\w+")? class="([a-z-]+)"', builder)
    )
    assert cmd_classes == {
        "a-url",
        "a-stdio",
        "a-file",
        "a-header",
        "a-warn",
        "a-json",
        "a-md",
        "a-html",
    }
    assert {c.split("-", 1)[1] for c in cmd_classes} == {c.split("-", 1)[1] for c in controls}
    assert builder.count(" checked>") == 2  # a server URL and text output, to start with
    assert 'class="s-url" checked>' in builder
    assert '<details class="hdr optsb"><summary>Add options to this command</summary>' in html


def test_the_options_are_css_only(html):
    assert (
        "<script" not in without_site_script(html)
        and "onchange" not in html
        and "onclick" not in html
    )


def test_the_local_section_is_where_the_helper_link_points(html):
    assert html.count('id="local"') == 1
    assert 'Or <a href="#local">run it locally</a>.' in html


def test_the_email_form_is_in_the_bands_right_column(html):
    band = sections(html)[-1][1]
    assert "What we found on real servers" in band
    assert band.count("<form") == 1 and html.count("<form") == 2
    (form,) = re.findall(r"<form.*?</form>", band, re.S)
    assert form.startswith('<form class="mail" method="post" action="/updates">')
    assert band.index("</div>") < band.index("<form")  # after the left column
    assert '<label class="lab" for="em">Email me about Vetlayer updates</label>' in form
    (field,) = re.findall(r"<input[^>]*>", form)
    attrs = dict(re.findall(r'([\w-]+)(?:="([^"]*)")?', field.removeprefix("<input").rstrip(">")))
    assert attrs == {
        "class": "field",
        "id": "em",
        "name": "email",
        "type": "email",
        "required": "",
        "maxlength": "254",
        "autocomplete": "email",
        "placeholder": "you@example.com",
    }
    assert re.search(r'<button class="btn" type="submit">Send me updates</button>', form)
    assert "<p>We keep the address and the time you sent it, and nothing else.</p>" in form
    assert "hidden" not in form and "style=" not in form and "report" not in form


def test_the_lint_form_is_still_the_only_form_with_action_lint(html):
    actions = re.findall(r'<form[^>]*action="([^"]*)"', html)
    assert sorted(actions) == ["/lint", "/updates"]


def test_every_control_and_link_on_the_landing_page_goes_somewhere(html):
    page = Controls()
    page.feed(html)
    for href in page.hrefs:
        if href.startswith("#"):
            assert href[1:] in page.ids, href
    assert "#local" in page.hrefs and "/example" in page.hrefs


# ---------------------------------------------------------------- the alternate band and --faint


def test_nothing_the_landing_page_puts_in_the_tinted_band_can_use_faint(html):
    (band,) = [body for attrs, body in sections(html) if attrs == 'class="sec tint"']
    classes = {c for u in re.findall(r'class="([^"]*)"', band) for c in u.split()}
    assert {"step", "st", "runline", "h2", "sec-head"} <= classes
    faint = [sels for _, sels, d in RULES if any("--faint" in v for v in d.values())]
    assert faint
    for sels in faint:
        for sel in sels:
            assert not (set(re.findall(r"\.([\w-]+)", sel)) & classes), sel


def test_the_hero_numbers_are_the_pinned_rules_run_and_the_rules_on_the_rules_page(html):
    from vetlayer.rules import RULES as LINTER_RULES

    nine = {9: "nine"}[len(LINTER_RULES)]
    on_page = re.findall(
        r"^\*\*R\d+\. ", (Path(__file__).parent.parent / "content/rules.md").read_text(), re.M
    )
    fourteen = {14: "fourteen"}[len(on_page)]
    assert f"against {nine} of its {fourteen} published design rules" in html
