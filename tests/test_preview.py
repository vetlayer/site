"""Link previews: every page names its title, description and image, and nothing a visitor or
a linted server wrote reaches a meta tag."""

import hashlib
import re
import struct
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests import report_sets
from tests.conftest import write_post
from tests.test_app import assert_security_headers
from tests.test_lint_routes import fake
from vetlayer_site.app import SITE_URL, create_app
from vetlayer_site.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "vetlayer_site" / "static" / "preview.png"
HOME_DESCRIPTION = (
    "VetLayer checks an MCP server's tool list against published design rules. "
    "Paste a URL. No tool is called."
)
RULES_DESCRIPTION = (
    "Fifteen design rules for MCP servers: how a tool list should be written for an agent, "
    "and when the linter fires."
)
EXAMPLE_DESCRIPTION = (
    "The lint report of a made-up bike shop server with nine tools, written to break the rules."
)
POSTS_DESCRIPTION = "Posts from VetLayer about tools for agents."
REPORT_TITLE = "A VetLayer lint report"
REPORT_DESCRIPTION = (
    "One MCP server's tool list, checked against published design rules. The link is unlisted."
)
HOSTILE = '"><script>alert(1)</script>&amp;'
FIXED = {
    "/": ("VetLayer: lint an MCP server", HOME_DESCRIPTION, "/"),
    "/rules": (None, RULES_DESCRIPTION, "/rules"),
    "/example": (None, EXAMPLE_DESCRIPTION, "/example"),
    "/posts": ("Posts - VetLayer", POSTS_DESCRIPTION, "/posts"),
}


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta: list[dict[str, str | None]] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            self.meta.append(dict(attrs))
        self._in_title = tag == "title"

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def head(html: str) -> Head:
    h = Head()
    h.feed(html)
    return h


def tag_values(html: str) -> dict[str, list[str]]:
    """Every name/property meta tag as {key: [content, ...]}."""
    out: dict[str, list[str]] = {}
    for m in head(html).meta:
        key = m.get("property") or m.get("name")
        if key:
            out.setdefault(key, []).append(m["content"])
    return out


def one(html: str, key: str) -> str:
    values = tag_values(html).get(key, [])
    assert len(values) == 1, (key, values)
    return values[0]


@pytest.fixture
def site(content_dir, data_dir):
    write_post(
        content_dir,
        "first",
        'First <post> "quoted"',
        "2026-01-02",
        "A short opening paragraph with `code` and a [link](/rules) in it.\n\nSecond paragraph.\n",
    )
    write_post(content_dir, "long", "Long", "2026-01-03", ("words " * 80).strip() + "\n\nMore.\n")
    app = create_app(Settings(content_dir=content_dir, data_dir=data_dir), lint_command=fake("ok"))
    return app, TestClient(app, raise_server_exceptions=False, follow_redirects=False)


# ---------------------------------------------------------------- the image


def test_the_image_is_1200_by_630_png_under_200_kb():
    data = IMAGE.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    assert struct.unpack(">II", data[16:24]) == (1200, 630)
    assert len(data) < 200 * 1024


def test_the_image_is_served_as_png_with_the_security_headers(site):
    _, client = site
    r = client.get("/static/preview.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == IMAGE.read_bytes()
    assert_security_headers(r)


def test_the_image_policy_stays_self(site):
    _, client = site
    policy = client.get("/healthz").headers["content-security-policy"]
    assert "img-src 'self';" in policy


def test_the_image_ships_in_the_wheel(tmp_path):
    out = tmp_path / "wheel"
    out.mkdir()
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(out), str(ROOT)],
        check=True,
        capture_output=True,
    )
    (wheel,) = out.glob("*.whl")
    assert "vetlayer_site/static/preview.png" in zipfile.ZipFile(wheel).namelist()


def test_the_image_was_made_from_the_source_as_it_is_now():
    """Nobody reads the words in a picture for us. After a change to the source, make the picture
    again with the command in design/README.md, look at it, and put both new numbers here."""
    made = {
        "design/preview.html": "e757b7bde62f33183b6a7a4b47839b99796865e202f6008f4494e799f30fd4d6",
        "vetlayer_site/static/preview.png": "ae25866d334726b0710c75b3ef09d9d5d36f7bc046bf47d1c2f18c25bcd99b87",
    }
    for name, digest in made.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name


def test_the_image_source_has_no_script_or_request_and_names_its_command():
    source = (ROOT / "design" / "preview.html").read_text()
    assert "<script" not in source.lower()
    assert "http" not in source.lower().replace("<!--", "")
    readme = (ROOT / "design" / "README.md").read_text()
    command = re.search(r"`(uv run --no-project --with playwright python [^`]+)`", readme)
    assert command, "design/README.md must give the command that makes preview.png"
    assert command.group(1) in source  # the same command, in a comment at the top


# ---------------------------------------------------------------- fixed pages


def website_items(html: str) -> list[dict[str, str]]:
    """The page's schema.org WebSite items, as their properties."""
    items = re.findall(
        r'<div itemscope itemtype="https://schema\.org/WebSite">(.*?)</div>', html, re.S
    )
    return [
        dict(re.findall(r'<(?:meta|link) itemprop="(\w+)" (?:content|href)="([^"]*)">', item))
        for item in items
    ]


def test_the_home_page_and_no_other_names_the_site_as_structured_data(tmp_path):
    from tests.all_pages import build_all

    for name, served in build_all(tmp_path).items():
        if name == "home":
            assert website_items(served.html) == [{"name": "VetLayer", "url": SITE_URL}]
            assert served.html.count("itemprop=") == 2 and served.html.count("itemscope") == 1
            assert "ld+json" not in served.html  # microdata, so no script tag is added
        else:  # also the home page's own error and limit answers
            for word in ("itemscope", "itemprop", "schema.org"):
                assert word not in served.html, (name, word)


def test_the_site_url_is_one_constant():
    assert SITE_URL == "https://vetlayer.dev"


@pytest.mark.parametrize("path", list(FIXED))
def test_a_fixed_page_has_every_tag_once_and_absolute(site, path):
    _, client = site
    html = client.get(path).text
    title, description, url_path = FIXED[path]
    page_title = head(html).title
    if title:
        assert page_title == title
    assert one(html, "og:title") == page_title
    assert one(html, "description") == description
    assert one(html, "og:description") == description
    assert one(html, "og:type") == "website"
    assert one(html, "og:site_name") == "VetLayer"
    assert one(html, "og:image") == f"{SITE_URL}/static/preview.png"
    assert one(html, "og:image:width") == "1200"
    assert one(html, "og:image:height") == "630"
    assert one(html, "og:image:alt")
    assert one(html, "twitter:card") == "summary_large_image"
    assert one(html, "og:url") == SITE_URL + (url_path if url_path != "/" else "/")


def test_the_example_description_counts_the_tools_of_the_example(site):
    _, client = site
    assert "nine tools" in one(client.get("/example").text, "description")


def test_the_scorecards_preview_is_its_title_and_its_own_sentence(client):
    html = client.get("/scorecard").text
    title = "Tool lists in the MCP registry, December 2026 - VetLayer"
    sentence = (
        "Totals from one run over the public MCP registry: what 31,649 tool lists look like to "
        "the linter. No server is named."
    )
    assert head(html).title == title and one(html, "og:title") == title
    assert one(html, "og:description") == sentence
    assert one(html, "description") == sentence


def test_the_number_in_that_sentence_comes_from_the_file():
    source = (ROOT / "vetlayer_site" / "app.py").read_text()
    assert "31,649" not in source


def test_a_post_describes_itself_with_its_first_paragraph_as_plain_text(site):
    _, client = site
    html = client.get("/posts/first").text
    want = "A short opening paragraph with code and a link in it."
    assert one(html, "description") == want
    assert one(html, "og:description") == want
    assert one(html, "og:title") == head(html).title == 'First <post> "quoted" - VetLayer'
    assert "og:url" not in tag_values(html)
    assert "<post>" not in html


def test_a_long_first_paragraph_is_cut_at_a_word_end_within_200_characters(site):
    _, client = site
    d = one(client.get("/posts/long").text, "description")
    assert d.endswith("…") and len(d) <= 200
    assert set(d[:-1].split(" ")) == {"words"}  # the last word is whole


def test_a_title_with_markup_is_escaped_in_the_tags(site):
    _, client = site
    html = client.get("/posts/first").text
    assert "First <post>" not in html and "&lt;post&gt;" in html
    assert 'content="First &lt;post&gt; &#34;quoted&#34; - VetLayer"' in html


@pytest.mark.parametrize("path", ["/", "/rules", "/example", "/posts"])
def test_a_forged_host_header_changes_nothing(site, path):
    _, client = site
    plain = client.get(path).text
    forged = client.get(path, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert forged.text == plain
    assert "evil.example" not in forged.text


# ---------------------------------------------------------------- stored reports


def test_a_stored_report_gives_a_preview_nothing_of_the_server(site):
    app, client = site
    # a report with findings, so a tool name, a rule or a count in a tag would be seen
    report = report_sets.example().model_copy(update={"server": HOSTILE, "server_version": HOSTILE})
    rid = app.state.storage.put("shop.example", 0, report.model_dump_json())
    html = client.get(f"/lint/{rid}").text
    assert one(html, "og:title") == REPORT_TITLE
    assert one(html, "og:description") == REPORT_DESCRIPTION
    assert one(html, "description") == REPORT_DESCRIPTION
    assert "og:url" not in tag_values(html)
    assert head(html).title.startswith("shop.example")  # the title keeps the host as typed
    for key, values in tag_values(html).items():
        for value in values:
            assert "shop.example" not in value and rid not in value, key
            assert HOSTILE not in value and "script" not in value, key
    assert "<script>alert" not in html


def test_a_report_with_a_hostile_host_is_escaped_in_the_title_and_absent_from_meta(site):
    app, client = site
    rid = app.state.storage.put(HOSTILE, 0, report_sets.clean().model_dump_json())
    html = client.get(f"/lint/{rid}").text
    assert "<script>alert" not in html
    for values in tag_values(html).values():
        assert all("alert" not in v and "&amp;" not in v for v in values)


def test_the_generic_pages_say_only_the_site_name_and_the_homepage_description(site):
    app, client = site
    pages = [
        client.get("/nope"),
        client.get("/lint/" + "b" * 22),
        client.post("/updates", data={"email": "a@b.example"}),
        client.post("/lint", data={"url": "x.example " + HOSTILE}),
    ]
    pages.append(client.post("/lint", data={"url": "http://not-https.example/?q=marker99"}))
    for r in pages:
        html = r.text
        assert one(html, "og:title") == "VetLayer", r.url
        assert one(html, "og:description") == HOME_DESCRIPTION, r.url
        assert one(html, "description") == HOME_DESCRIPTION, r.url
        assert one(html, "og:image") == f"{SITE_URL}/static/preview.png"
        assert "og:url" not in tag_values(html), r.url
        for values in tag_values(html).values():
            assert all("marker99" not in v and "x.example" not in v for v in values)


def test_could_not_lint_and_no_report_pages_keep_the_host_out_of_every_meta_tag(
    content_dir, data_dir
):
    for mode in ("crash", "garbage"):
        app = create_app(
            Settings(content_dir=content_dir, data_dir=data_dir), lint_command=fake(mode)
        )
        client = TestClient(app, raise_server_exceptions=False, follow_redirects=False)
        r = client.post("/lint", data={"url": "https://secret-host.example/mcp"})
        assert "secret-host.example" in r.text  # the page itself says it, as typed
        assert one(r.text, "og:title") == "VetLayer"
        for values in tag_values(r.text).values():
            assert all("secret-host" not in v for v in values)


def test_every_page_has_each_tag_exactly_once(site):
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    keys = {
        "description",
        "og:type",
        "og:site_name",
        "og:title",
        "og:description",
        "og:image",
        "og:image:width",
        "og:image:height",
        "og:image:alt",
        "twitter:card",
    }
    for path in ("/", "/rules", "/example", "/posts", "/posts/first", f"/lint/{rid}", "/nope"):
        seen = tag_values(client.get(path).text)
        for key in keys:
            assert len(seen.get(key, [])) == 1, (path, key)
        for key in ("og:image", "og:url"):
            for value in seen.get(key, []):
                assert value.startswith("https://vetlayer.dev/"), (path, key)


def test_no_preview_says_a_run_covers_all_the_rules(site):
    """The linter checks a part of the rules; every report page says so itself."""
    app, client = site
    rid = app.state.storage.put("shop.example", 0, report_sets.clean().model_dump_json())
    for path in ("/", "/nope", f"/lint/{rid}"):
        description = one(client.get(path).text, "description")
        assert "fourteen" not in description and "fifteen" not in description, path


def test_the_picture_text_names_the_line_on_the_picture(site):
    _, client = site
    alt = one(client.get("/").text, "og:image:alt")
    assert "Agents can\u2019t ask what you meant." in alt
    assert "Agents can\u2019t ask what you meant." in (ROOT / "design/preview.html").read_text()
