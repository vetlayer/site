import datetime

import pytest

from vetlayer_site.content import (
    PostError,
    load_posts,
    parse_front_matter,
    render_markdown,
    render_rules,
)


def test_raw_html_is_escaped():
    html = render_markdown('Hello <script>alert(1)</script> <b>x</b>\n\n<div onclick="x()">y</div>')
    assert "<script" not in html and "<b>" not in html and "<div" not in html
    assert "&lt;script&gt;" in html


def test_javascript_links_are_not_rendered_as_links():
    assert "href" not in render_markdown("[x](javascript:alert(1))")


def test_tables_render():
    html = render_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert "<table>" in html and "<th>a</th>" in html


def test_rule_paragraphs_get_ids():
    html = render_rules("**R9. Title.** text\n\n**R14. Other.** more\n\n**R0. Zero.** z\n")
    assert '<p id="r9">' in html
    assert '<p id="r14">' in html
    assert '<p id="r0">' in html


@pytest.mark.parametrize(
    "text",
    [
        "**Note.** plain bold",
        "Text first **R9. Title.** later",
        "**R. No digits.** x",
        "**R9 no dot** x",
        "*R9. Italic.* x",
        "- **R9. In a list.** x",
        "> **R9. In a quote.** x",
    ],
)
def test_only_a_paragraph_starting_with_r_bold_gets_an_id(text):
    assert ' id="r9"' not in render_rules(text + "\n")


def test_front_matter_parses_by_hand():
    meta, body = parse_front_matter("---\ntitle: A: b\ndate: 2026-02-03\n---\nBody\n", "p.md")
    assert meta == {"title": "A: b", "date": datetime.date(2026, 2, 3)}
    assert body == "Body\n"


@pytest.mark.parametrize(
    "text",
    [
        "no front matter\n",
        "---\ntitle: T\ndate: 2026-01-01\nBody without closing\n",
        "---\ndate: 2026-01-01\n---\nx\n",
        "---\ntitle: T\n---\nx\n",
        "---\ntitle:   \ndate: 2026-01-01\n---\nx\n",
        "---\ntitle: T\ndate: 01/02/2026\n---\nx\n",
        "---\ntitle: T\ndate: 2026-13-45\n---\nx\n",
        "---\ntitle: T\ndate: 20260101\n---\nx\n",
        "---\ntitle: T\ndate: 2026-01-01\nauthor: me\n---\nx\n",
        "---\ntitle: T\ntitle: U\ndate: 2026-01-01\n---\nx\n",
        "---\ntitle T\ndate: 2026-01-01\n---\nx\n",
    ],
)
def test_malformed_front_matter_is_rejected_naming_the_file(text):
    with pytest.raises(PostError, match="bad-post.md"):
        parse_front_matter(text, "bad-post.md")


def test_load_posts_newest_first_ties_by_slug(content_dir):
    posts = content_dir / "posts"
    for slug, date in [("old", "2025-01-01"), ("b-new", "2026-05-05"), ("a-new", "2026-05-05")]:
        (posts / f"{slug}.md").write_text(f"---\ntitle: {slug}\ndate: {date}\n---\nx\n")
    loaded = load_posts(posts)
    assert [p.slug for p in loaded] == ["a-new", "b-new", "old"]


def test_load_posts_ignores_non_markdown_files(content_dir):
    (content_dir / "posts" / ".gitkeep").write_text("")
    (content_dir / "posts" / "notes.txt").write_text("not a post")
    assert load_posts(content_dir / "posts") == []


@pytest.mark.parametrize("name", ["Upper.md", "with_underscore.md", "has space.md", "dots.x.md"])
def test_bad_slug_filenames_fail_naming_the_file(content_dir, name):
    (content_dir / "posts" / name).write_text("---\ntitle: T\ndate: 2026-01-01\n---\nx\n")
    with pytest.raises(PostError, match=name.replace(".", r"\.")):
        load_posts(content_dir / "posts")


def test_missing_posts_folder_means_no_posts(tmp_path):
    assert load_posts(tmp_path / "absent") == []


def test_every_rule_the_pinned_linter_registers_has_an_anchor_on_the_rules_page():
    from pathlib import Path

    from vetlayer.rules import RULES, doc_url

    html = render_rules(
        (Path(__file__).resolve().parent.parent / "content" / "rules.md").read_text()
    )
    for rule in RULES:
        anchor = doc_url(rule.id).rsplit("#", 1)[1]
        assert f'<p id="{anchor}">' in html, rule.id
