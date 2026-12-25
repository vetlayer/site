"""The shared layout: header, footer, favicon, status signs, and templates with no inline code."""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests.conftest import write_post
from tests.test_pages import make_client, parse
from vetlayer_site.app import make_environment

ROOT = Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "vetlayer_site" / "templates"
TOKENS = (ROOT / "design" / "tokens.md").read_text()
PAGES = ["/", "/rules", "/posts", "/posts/first", "/nope"]
NAV = [
    ("Lint a server", "/"),
    ("Rules", "/rules"),
    ("Example report", "/example"),
    ("GitHub", "https://github.com/vetlayer/vetlayer"),
]


class Links(HTMLParser):
    """Anchors with their text, and the region (header, footer or main) each sits in."""

    def __init__(self):
        super().__init__()
        self.region = None
        self.anchors = []
        self._open = None

    def handle_starttag(self, tag, attrs):
        if tag in {"header", "footer", "main"}:
            self.region = tag
        if tag == "a":
            self._open = [self.region, dict(attrs), ""]

    def handle_endtag(self, tag):
        if tag == "a" and self._open:
            self.anchors.append(tuple(self._open))
            self._open = None

    def handle_data(self, data):
        if self._open:
            self._open[2] += data


def links(html: str):
    p = Links()
    p.feed(html)
    return p.anchors


@pytest.fixture
def pages(content_dir):
    write_post(content_dir, "first", "First", "2026-01-02")
    client = make_client(content_dir)
    return {path: client.get(path) for path in PAGES}


def test_the_example_page_is_in_the_layout_too(content_dir):
    client = make_client(content_dir)
    html = client.get("/example").text
    assert 'class="mast"' in html and "/static/site.css" in html and 'class="foot pine"' in html


def test_every_page_links_the_stylesheet_and_the_favicon(pages):
    for path, r in pages.items():
        tags = parse(r.text).tags
        rels = {a.get("rel"): a for t, a in tags if t == "link"}
        assert rels["stylesheet"]["href"] == "/static/site.css", path
        assert rels["icon"]["href"] == "/static/favicon.svg", path
        assert rels["icon"]["type"] == "image/svg+xml", path


def test_favicon_is_the_mark_on_pine_with_fixed_colors(client):
    r = client.get("/static/favicon.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert "#EE6A5A" in r.text and "#EFC348" in r.text
    assert (
        "var(" not in r.text
        and "<script" not in r.text
        and "http" not in r.text.replace("http://www.w3.org/2000/svg", "")
    )


def test_header_has_the_four_links_in_order(pages):
    for path, r in pages.items():
        header = [(a[2].strip(), a[1]["href"]) for a in links(r.text) if a[0] == "header"]
        assert header == [("VetLayer", "/")] + NAV, path


def test_footer_has_the_sentence_and_three_links(pages):
    for path, r in pages.items():
        assert "The vetting layer for MCP servers. Open source, Apache 2.0." in r.text, path
        footer = [(a[2].strip(), a[1]["href"]) for a in links(r.text) if a[0] == "footer"]
        assert r.text.count("</span>VetLayer</span>") == 1, path  # the name in the footer
        assert footer == [
            ("Rules", "/rules"),
            ("GitHub", "https://github.com/vetlayer/vetlayer"),
            ("Privacy", "/privacy"),
        ]
        assert re.search(r'<footer class="foot pine">', r.text)


@pytest.mark.parametrize(
    ("path", "current"),
    [
        ("/", "Lint a server"),
        ("/rules", "Rules"),
        ("/posts", None),
        ("/posts/first", None),
        ("/nope", None),
    ],
)
def test_aria_current_marks_only_the_matching_link(pages, path, current):
    marked = [a[2].strip() for a in links(pages[path].text) if a[1].get("aria-current")]
    assert marked == ([current] if current else [])
    for a in links(pages[path].text):
        assert a[1].get("aria-current") in (None, "page")


def test_no_posts_link_anywhere_in_header_or_footer(pages):
    for path, r in pages.items():
        for region, attrs, text in links(r.text):
            if region in {"header", "footer"}:
                assert not attrs["href"].startswith("/posts"), path
                assert "Posts" not in text, path


def test_the_posts_routes_still_work(pages):
    assert pages["/posts"].status_code == 200 and pages["/posts/first"].status_code == 200


def test_the_mark_is_inline_in_the_header_and_the_footer(pages):
    mark = (
        '<svg viewBox="0 0 20 20" width="22" height="22" aria-hidden="true">'
        '<rect x="2" y="4" width="16" height="4" rx="1" fill="var(--mk-crit)"/>'
        '<rect x="2" y="12" width="16" height="4" rx="1" fill="var(--mk-warn)"/></svg>'
    )
    for r in pages.values():
        assert r.text.count(mark) == 2


def test_short_pages_use_the_short_page_layout(pages, app):
    html = pages["/nope"].text
    assert '<h1 class="h1 sm">Not found</h1>' in html
    assert '<p class="lede">There is no page here.</p>' in html
    assert ('<a href="/">Back to the home page</a>') in html
    thanks = app.state.env.get_template("thanks.html").render()
    assert '<h1 class="h1 sm">Thanks</h1>' in thanks
    assert '<p class="lede">If that address is valid, you will hear from us when there is' in thanks
    assert '<a href="/">Back to the home page</a>' in thanks


def test_a_post_page_has_its_title_and_date_in_the_head_and_the_text_in_prose(content_dir):
    write_post(content_dir, "hello", "Hello", "2026-01-02", "Some text.\n")
    html = make_client(content_dir).get("/posts/hello").text
    assert '<h1 class="h1 sm">Hello</h1>' in html
    assert '<div class="prose">' in html and "Some text." in html


def test_the_empty_posts_page_says_so(client):
    assert "<p>No posts yet.</p>" in client.get("/posts").text


# the status signs and the chip


def tokens_sign(kind: str) -> str:
    m = re.search(rf"<!-- {kind} -->\s+(<svg.*?</svg>)", TOKENS)
    assert m, kind
    return m.group(1)


@pytest.fixture
def macros(app):
    env = app.state.env
    return lambda src: env.from_string('{% from "_signs.html" import sign, chip %}' + src).render()


@pytest.mark.parametrize(
    ("kind", "name"),
    [("clean", "clean"), ("warning", "warning"), ("critical", "critical"), ("needs", "needs"),
     ("info", "info")],
)  # fmt: skip
def test_each_sign_is_the_svg_from_tokens_md(macros, kind, name):
    assert macros(f'{{{{ sign("{kind}") }}}}') == tokens_sign(name)


@pytest.mark.parametrize(
    ("kind", "css", "word"),
    [
        ("critical", "c-crit", "Critical"),
        ("warning", "c-warn", "Warning"),
        ("clean", "c-ok", "Clean"),
        ("info", "c-info", "Info"),
        ("needs", "c-need", "Needs a session"),
    ],
)
def test_chip_is_the_sign_then_the_word(macros, kind, css, word):
    out = macros(f'{{{{ chip("{kind}") }}}}')
    assert (
        out
        == f'<span class="chip {css}">{tokens_sign(kind if kind != "needs" else "needs")}{word}</span>'
    )


def test_chip_text_is_escaped_and_replaces_the_default(macros):
    out = macros('{{ chip("needs", "Needs your <playbooks> for R13") }}')
    assert out.endswith("Needs your &lt;playbooks&gt; for R13</span>")
    assert "<playbooks>" not in out and "Needs a session" not in out


def test_the_macro_file_is_autoescaped_in_the_site_environment():
    assert make_environment().autoescape is True


# no inline code in any template


@pytest.mark.parametrize("path", sorted(TEMPLATES.glob("*.html")), ids=lambda p: p.name)
def test_templates_have_no_inline_style_event_attribute_or_script_body(path):
    text = path.read_text()
    assert not re.search(r"\sstyle\s*=", text), path.name
    assert not re.search(r"<[a-zA-Z][^>]*\son[a-z]+\s*=", text), path.name
    for m in re.finditer(r"<script\b[^>]*>(.*?)</script>", text, flags=re.S | re.I):
        assert m.group(1).strip() == "", path.name
