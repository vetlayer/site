from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from vetlayer.rules import RULES, doc_url

from tests.conftest import SITE_SCRIPT, without_site_script, write_post
from tests.test_app import assert_security_headers
from vetlayer_site.app import SITE_URL, create_app
from vetlayer_site.content import PostError
from vetlayer_site.settings import Settings


class Page(HTMLParser):
    """Collects what the security tests look at."""

    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.ids: list[str] = []
        self.text = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if "id" in attrs:
            self.ids.append(attrs["id"])

    handle_startendtag = handle_starttag

    def handle_data(self, data):
        self.text += data


def parse(html: str) -> Page:
    page = Page()
    page.feed(html)
    return page


def make_client(content_dir) -> TestClient:
    settings = Settings(content_dir=content_dir, data_dir=content_dir.parent / "data")
    return TestClient(create_app(settings), raise_server_exceptions=False)


def all_pages(content_dir):
    write_post(content_dir, "first", "First <post>", "2026-01-02", "Hi <b>there</b>\n")
    client = make_client(content_dir)
    paths = ["/", "/rules", "/posts", "/posts/first", "/nope"]
    return {p: client.get(p) for p in paths}


def test_every_page_is_clean(content_dir):
    responses = all_pages(content_dir)
    for path, r in responses.items():
        assert r.text.count(SITE_SCRIPT) == 1, path
        assert "<script" not in without_site_script(r.text).lower(), path
        page = parse(without_site_script(r.text))
        for tag, attrs in page.tags:
            assert tag not in {"script", "iframe", "object", "embed", "img", "video", "audio"}, path
            for name, value in attrs.items():
                assert not name.startswith("on"), f"{path}: {name}"
                if tag == "a" and name == "href":
                    continue
                if tag == "link" and attrs == {"itemprop": "url", "href": SITE_URL}:
                    continue  # the site's address as microdata: no rel, so nothing is fetched
                if name in {"src", "href", "action", "data", "srcset", "poster", "formaction"}:
                    assert value and value.startswith("/") and not value.startswith("//"), (
                        f"{path}: <{tag} {name}={value}>"
                    )
        assert_security_headers(r)


def test_home_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    page = parse(r.text)
    hrefs = [a["href"] for t, a in page.tags if t == "a"]
    assert "https://github.com/vetlayer/vetlayer" in hrefs
    assert "/rules" in hrefs
    assert "never stored" in r.text
    assert "<title>VetLayer: lint an MCP server</title>" in r.text
    assert '<h1 class="h1">Agents can’t ask what you meant.</h1>' in r.text
    assert (
        "An agent picks a tool from its name, its description and its parameters, and nothing "
        "else. VetLayer checks that list against nine of its fourteen published design rules and shows you "
        "where an agent will have to guess." in r.text
    )


def test_home_form_fields(client):
    page = parse(client.get("/").text)
    tags = {t: a for t, a in page.tags if t == "select"}
    forms = {a["action"]: a for t, a in page.tags if t == "form"}
    assert set(forms) == {"/lint", "/updates"}  # the lint form, and the email form
    assert all(f["method"].lower() == "post" for f in forms.values())
    inputs = {a.get("name"): a for t, a in page.tags if t == "input"}
    assert inputs["url"]["type"] == "url"
    assert inputs["header_value"]["type"] == "password"
    assert inputs["header_value"]["autocomplete"] == "off"
    assert "value" not in inputs["header_value"]
    assert tags["select"]["name"] == "header_name"
    options = [a.get("value") for t, a in page.tags if t == "option"]
    assert options == ["", "Authorization", "X-API-Key"]


def test_home_labels_every_field(client):
    page = parse(client.get("/").text)
    labelled = {a["for"] for t, a in page.tags if t == "label" and "for" in a}
    assert labelled == {"url", "em"}
    for t, a in page.tags:
        if t in {"input", "select"} and a.get("name") in {"header_name", "header_value"}:
            assert a.get("aria-label")


def test_rules_anchors_r1_to_r14_exist_exactly_once_and_r0_is_gone(client):
    page = parse(client.get("/rules").text)
    for n in range(1, 15):
        assert page.ids.count(f"r{n}") == 1, f"r{n}"
    assert "r0" not in page.ids


def test_rules_has_the_four_group_headings(client):
    text = client.get("/rules").text
    for heading in ["The surface", "Each tool", "Writes and safety", "Workflows and results"]:
        assert f'<h2 class="h2">{heading}</h2>' in text


def test_every_registered_rule_doc_url_points_at_an_existing_anchor(client):
    ids = set(parse(client.get("/rules").text).ids)
    assert RULES
    for rule in RULES:
        base, _, anchor = doc_url(rule.id).partition("#")
        assert base == "https://vetlayer.dev/rules"
        assert anchor in ids, rule.id


def test_rules_source_has_every_rule_paragraph_and_no_r0():
    from tests.conftest import REAL_CONTENT

    text = (REAL_CONTENT / "rules.md").read_text().lower()
    for n in range(1, 15):
        assert text.count(f"**r{n}. ") == 1
    assert "**r0." not in text


def test_posts_empty(client):
    r = client.get("/posts")
    assert r.status_code == 200
    assert "No posts yet." in r.text


def test_posts_listing_is_newest_first(content_dir):
    write_post(content_dir, "mid", "Middle", "2026-03-01")
    write_post(content_dir, "new", "Newest", "2026-06-01")
    write_post(content_dir, "old", "Oldest", "2025-12-31")
    r = make_client(content_dir).get("/posts")
    assert "No posts yet." not in r.text
    assert r.text.index("Newest") < r.text.index("Middle") < r.text.index("Oldest")
    assert 'href="/posts/new"' in r.text
    assert "2026-06-01" in r.text


def test_post_page_renders_markdown_and_escapes_html(content_dir):
    write_post(
        content_dir, "hello", "A <i>title</i>", "2026-01-02", "# Head\n\n<script>x()</script>\n"
    )
    r = make_client(content_dir).get("/posts/hello")
    assert r.status_code == 200
    assert '<h1 class="h1 sm">A &lt;i&gt;title&lt;/i&gt;</h1>' in r.text
    assert "<h1>Head</h1>" in r.text
    assert "<script" not in without_site_script(r.text)
    assert "&lt;script&gt;" in r.text
    assert "2026-01-02" in r.text
    assert_security_headers(r)


def test_unknown_slug_is_404(client):
    r = client.get("/posts/nothing-here")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "nothing-here" not in r.text


@pytest.mark.parametrize(
    "path",
    [
        "/posts/..%2frules",
        "/posts/..%2F..%2Fsecret",
        "/posts/hello.md",
        "/posts/Hello",
        "/posts/hello%00",
        "/posts/%2Fetc%2Fpasswd",
        "/posts/hello%2f..%2fsecret",
        "/posts/%2e%2e%2fsecret",
    ],
)
def test_slug_traversal_attempts_are_404(content_dir, path):
    write_post(content_dir, "hello", "Hello", "2026-01-02")
    (content_dir.parent / "secret.md").write_text("---\ntitle: S\ndate: 2026-01-01\n---\nSECRET\n")
    r = make_client(content_dir).get(path)
    assert r.status_code == 404
    assert "SECRET" not in r.text


def test_known_slug_does_not_serve_files_outside_the_posts_folder(content_dir):
    (content_dir / "private.md").write_text("---\ntitle: P\ndate: 2026-01-01\n---\nPRIVATE\n")
    r = make_client(content_dir).get("/posts/private")
    assert r.status_code == 404


def test_malformed_post_fails_at_startup_naming_the_file(content_dir):
    (content_dir / "posts" / "broken.md").write_text("---\ntitle: T\n---\nx\n")
    with pytest.raises(PostError, match="broken.md"):
        create_app(Settings(content_dir=content_dir, data_dir=content_dir.parent / "data"))


def test_missing_rules_file_fails_at_startup(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(Settings(content_dir=tmp_path, data_dir=tmp_path / "data"))


def test_home_form_has_no_badge_sentence(client):
    # The badge sentence is on the report page (tests/test_lint_routes.py), not on the form.
    html = client.get("/").text
    assert "Badges are enabled" not in html
    assert "public badge" not in html and "shown on this host" not in html
