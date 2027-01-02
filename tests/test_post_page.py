"""The post page, set for long reading (design/tokens.md, "Post page"). The post here is made up."""

import re

import pytest

from tests.conftest import write_post
from tests.long_post import BODY, DATE, TITLE
from tests.test_design import RULES, M, declared
from tests.test_pages import make_client
from tests.test_print import decls
from vetlayer_site.content import render_markdown


@pytest.fixture
def post(content_dir) -> str:
    write_post(content_dir, "spring", TITLE, DATE, BODY)
    return make_client(content_dir).get("/posts/spring").text


def test_the_made_up_post_has_every_element_the_page_is_set_for(post):
    prose = post.split('<div class="prose">')[1]
    for tag in ("p", "h2", "h3", "h4", "ul", "ol", "li", "blockquote", "pre", "code", "table",
                "th", "td", "hr", "a", "em", "strong"):  # fmt: skip
        assert re.search(rf"<{tag}[ >]", prose), tag


def test_the_date_is_written_out_and_kept_for_machines(post, content_dir):
    assert '<time datetime="2026-03-02">March 2, 2026</time>' in post
    listing = make_client(content_dir).get("/posts").text
    assert '<time datetime="2026-03-02">March 2, 2026</time>' in listing


def test_code_and_tables_that_scroll_can_be_reached_with_the_keyboard():
    html = render_markdown("```json\n{}\n```\n\n    indented\n\n| a | b |\n|---|--:|\n| 1 | 2 |\n")
    assert (
        html.count("<pre") == html.count('<pre tabindex="0" role="group" aria-label="Code">') == 2
    )
    box = '<div class="tscroll" tabindex="0" role="group" aria-label="Table">\n<table>'
    assert html.count("<table") == html.count(box) == 1
    assert "</table>\n</div>" in html
    assert html.count("<div") == html.count("</div>")


def test_a_tables_column_heads_say_so_and_keep_their_alignment():
    html = render_markdown("| a | b |\n|---|--:|\n| 1 | 2 |\n")
    assert '<th scope="col">a</th>' in html
    assert '<th scope="col" style="text-align:right">b</th>' in html
    assert "<thead>" in html


@pytest.mark.parametrize("text", ["<pre>", "<table>", "</table>", "<th>"])
def test_markup_written_in_a_post_stays_text(text):
    escaped = text.replace("<", "&lt;").replace(">", "&gt;")
    for source in (f"Say {text} here.", f"`{text}`", f"```\n{text}\n```"):
        html = render_markdown(source)
        assert escaped in html
        assert "tscroll" not in html and "scope=" not in html


# (scope, selector, property, value), as in design/tokens.md
SET = [
    ("", ".prose", "max-width", "60ch"),
    ("", ".prose", "line-height", "1.6"),
    ("", ".prose p", "text-wrap", "pretty"),
    ("", ".prose :where(code)", "box-decoration-break", "clone"),
    ("", ".prose :where(code)", "-webkit-box-decoration-break", "clone"),
    ("", ".prose li > :is(ul, ol)", "margin-top", ".4em"),
    ("", ".prose > :first-child", "margin-top", "0"),
    ("", ".prose .tscroll", "overflow-x", "auto"),
    ("", ".prose pre", "overflow-x", "auto"),
    ("", ".prose pre", "border-radius", "8px"),
    ("", ".prose td", "min-width", "8em"),
    (M, ".prose td", "min-width", "5em"),  # four short columns fit a phone without scrolling
    (M, ".prose th", "min-width", "5em"),
    ("", ".prose h2", "font-size", "34px"),
    (M, ".prose h2", "font-size", "26px"),
    ("", ".prose h3", "font-size", "20px"),
    ("", ".prose h4", "margin-bottom", "0"),
    ("", ".prose :is(h2, h3, h4) + *", "margin-top", "12px"),
]


@pytest.mark.parametrize(("scope", "selector", "prop", "value"), SET)
def test_the_post_page_is_set_as_the_tokens_say(scope, selector, prop, value):
    assert declared(scope, selector, prop, value), f"{scope} {selector} {{ {prop}: {value} }}"


def test_the_space_under_a_heading_wins_over_the_space_above_one():
    """The two have the same weight, so the later one counts when a heading follows a heading."""
    order = [sel for scope, sels, _ in RULES if scope == "" for sel in sels]
    under = order.index(".prose :is(h2, h3, h4) + *")
    assert under > max(order.index(f".prose {h}") for h in ("h2", "h3", "h4"))
    assert order.index(".prose li > :is(ul, ol)") > order.index(
        ".prose :is(li, blockquote) > * + *"
    )


def test_a_table_stays_a_table():
    """display: block on the table itself takes its rows and columns away from some screen
    readers, so the box around it scrolls."""
    assert not declared("", ".prose table", "display", "block")


def test_on_paper_code_wraps_and_nothing_is_cut_at_the_edge():
    assert decls(".prose pre").get("white-space") == "pre-wrap"
    assert decls(".prose pre").get("overflow-wrap") == "anywhere"
    assert decls(".prose tr").get("break-inside") == "avoid"
    assert decls("h4").get("break-after") == "avoid"
    assert "border" in decls(".prose pre")
    assert decls(".prose .tscroll").get("overflow") == "visible"
    assert decls(".prose td").get("min-width") == decls(".prose th").get("min-width") == "0"
    assert decls(".prose").get("max-width") == "none"


def test_there_is_no_posts_link_in_the_header_or_the_footer(post):
    for part in (post.split('<div class="prose">')[0], post.split("</main>")[1]):
        assert 'href="/posts"' not in part
