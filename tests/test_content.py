import datetime
from pathlib import Path

import pytest

from vetlayer_site.content import (
    PostError,
    RulesError,
    load_posts,
    load_rules,
    parse_front_matter,
    render_markdown,
)


def test_raw_html_is_escaped():
    html = render_markdown('Hello <script>alert(1)</script> <b>x</b>\n\n<div onclick="x()">y</div>')
    assert "<script" not in html and "<b>" not in html and "<div" not in html
    assert "&lt;script&gt;" in html


def test_javascript_links_are_not_rendered_as_links():
    assert "href" not in render_markdown("[x](javascript:alert(1))")


def test_tables_render():
    html = render_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert "<table>" in html and '<th scope="col">a</th>' in html


GOOD = """# Title here

The lead.

## First group

**R1. One.** Principle one.

- When it fires: Fires when one.
- Severity: critical
- Checked from: a tool list

**R2. Two.** Principle two.

- Severity: warning, critical
- Checked from: a recorded session

## Second group

**R3. Three.** Principle three.

- When it fires: Fires when three.
- Severity: critical, warning, info
- Checked from: your playbooks
"""


def test_load_rules_reads_the_strict_format():
    page = load_rules(GOOD)
    assert (page.title, page.lead) == ("Title here", "The lead.")
    assert [g.name for g in page.groups] == ["First group", "Second group"]
    first, second, third = (r for g in page.groups for r in g.rules)
    assert (first.id, first.title, first.principle) == ("R1", "One", "Principle one.")
    assert first.fires == "Fires when one."
    assert first.severities == ("critical",) and first.checked_from == "a tool list"
    assert second.fires is None and second.severities == ("warning", "critical")
    assert second.checked_from == "a recorded session"
    assert third.severities == ("critical", "warning", "info")
    assert third.checked_from == "your playbooks"
    assert [r.id for r in page.groups[1].rules] == ["R3"]


LATER_LINE = "- When it fires, once the check is built: Fires when one."


def break_rules(old, new):
    assert old in GOOD
    return GOOD.replace(old, new, 1)


BAD = {
    "duplicate id": (break_rules("**R3. Three.**", "**R2. Three.**"), "R2"),
    "missing severity": (break_rules("- Severity: critical\n- Checked from: a tool list\n", "- Checked from: a tool list\n"), "R1"),
    "unknown severity": (break_rules("- Severity: critical\n", "- Severity: fatal\n"), "fatal"),
    "empty severity": (break_rules("- Severity: critical\n", "- Severity: \n"), "R1"),
    "unknown checked from": (break_rules("a tool list", "a magic wand"), "magic wand"),
    "missing checked from": (break_rules("- Checked from: a tool list\n", ""), "R1"),
    "rule outside a group": (break_rules("## First group\n\n", ""), "R1"),
    "unknown key": (break_rules("- When it fires:", "- Why it fires:"), "Why it fires"),
    "key twice": (break_rules("- Severity: critical\n", "- Severity: critical\n- Severity: warning\n"), "Severity"),
    "out of order": (break_rules("**R3. Three.**", "**R4. Three.**"), "R4"),
    "starts at two": (break_rules("**R1. One.**", "**R2. One.**").replace("**R2. Two.**", "**R3. Two.**").replace("**R3. Three.**", "**R4. Three.**"), "R2"),
    "no title": (break_rules("# Title here\n\n", ""), "line 1"),
    "no lead": (break_rules("The lead.\n\n", ""), "lead"),
    "stray text": (break_rules("Principle one.\n", "Principle one.\n\nStray words.\n"), "line"),
    "bullet outside a rule": (break_rules("## First group\n", "## First group\n\n- Severity: critical\n"), "line"),
    "a rule with no principle": (break_rules("**R1. One.** Principle one.", "**R1. One.**"), "R1"),
    "an empty group": (GOOD + "\n## Empty group\n", "Empty group"),
    "a tool list rule with no 'When it fires'": (break_rules("- When it fires: Fires when one.\n", ""), "R1.*When it fires"),
    "a repeated severity": (break_rules("- Severity: warning, critical\n", "- Severity: critical, critical\n"), "line 1[0-9]: R2.*critical.*twice"),
    "an empty title": (break_rules("**R1. One.**", "**R1. .**"), "R1: the title is empty.*line 7"),
    "a title of spaces": (break_rules("**R1. One.**", "**R1.   .**"), "R1: the title is empty.*line 7"),
    "no groups at all": ("# Title\n\nThe lead.\n", "no groups"),
    "two groups with one name": (break_rules("## Second group", "## First group"), "line 18: group .First group. appears twice"),
    "R01": (break_rules("**R1. One.**", "**R01. One.**"), "line 7.*R01"),
    "R001": (break_rules("**R3. Three.**", "**R003. Three.**"), "line 20: R003"),
}  # fmt: skip


@pytest.mark.parametrize("name", BAD)
def test_load_rules_refuses_each_malformed_file_naming_the_place(name):
    text, needle = BAD[name]
    with pytest.raises(RulesError, match=needle):
        load_rules(text)


def later(fires="- When it fires, once the check is built: Fires for two.\n"):
    """GOOD with a fourth rule, one whose check does not exist yet."""
    return (
        GOOD
        + "\n**R4. Four.** Principle four.\n\n"
        + fires
        + "- Severity: critical\n- Checked from: two tool lists\n"
    )


AFTER = "\n---\n\n## The end\n\nSome *text*:\n\n1. **One.** First.\n2. **Two.** Second.\n"


def test_a_rule_can_say_when_it_will_fire_once_its_check_is_built():
    rules = [r for g in load_rules(later()).groups for r in g.rules]
    assert [r.built for r in rules] == [True, True, True, False]
    assert (rules[3].fires, rules[3].checked_from) == ("Fires for two.", "two tool lists")


@pytest.mark.parametrize(
    "text,needle",
    [
        (
            later("- When it fires: Fires.\n- When it fires, once the check is built: Fires.\n"),
            "R4.*twice",
        ),
        (later("- When it fires, once the check is built:\n"), "R4.*empty"),
        (
            break_rules("- When it fires: Fires when one.", LATER_LINE),
            "R1.*a tool list.*'When it fires' line",
        ),
    ],
)
def test_the_two_ways_to_say_when_a_rule_fires_do_not_mix(text, needle):
    with pytest.raises(RulesError, match=needle):
        load_rules(text)


def test_the_text_after_the_rules_is_kept_as_markdown():
    assert load_rules(GOOD).after == ""
    page = load_rules(GOOD + AFTER)
    assert page.after == AFTER.split("---\n")[1].strip()
    assert page.groups == load_rules(GOOD).groups
    assert page.after_id == "the-end"


@pytest.mark.parametrize(
    "text,needle",
    [
        (GOOD + "\n---\n", "line 26.*nothing after"),
        (GOOD + "\n---\n\nNo heading.\n", "line 26.*'## ' heading"),
        ("# Title\n\nThe lead.\n" + AFTER, "no groups"),
        (break_rules("## Second group", "---\n\n## Second group"), "line 22: a rule after"),
        (GOOD + AFTER + "\n# A title\n", "line 35: .*one '## ' heading"),
        (GOOD + AFTER + "\n## Another\n", "line 35: .*one '## ' heading"),
        (GOOD + "\n---\n\n## \n\nText.\n", "line 26.*'## ' heading"),
    ],
)
def test_a_line_that_ends_the_rules_needs_rules_before_it_and_a_section_after_it(text, needle):
    with pytest.raises(RulesError, match=needle):
        load_rules(text)


def test_rules_error_names_the_line_number():
    with pytest.raises(RulesError, match="line 10"):
        load_rules(break_rules("- Severity: critical\n", "- Severity: fatal\n"))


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


def real_rules():
    from pathlib import Path

    return load_rules((Path(__file__).resolve().parent.parent / "content" / "rules.md").read_text())


def test_the_real_rules_file_has_r1_to_r15_once_each_and_no_r0():
    rules = [r for g in real_rules().groups for r in g.rules]
    assert [r.id for r in rules] == [f"R{n}" for n in range(1, 16)]
    assert [g.name for g in real_rules().groups] == [
        "The surface",
        "Each tool",
        "Writes and safety",
        "Workflows and results",
    ]
    assert [len(g.rules) for g in real_rules().groups] == [4, 4, 4, 3]
    assert "R0" not in (Path(__file__).resolve().parent.parent / "content/rules.md").read_text()


def test_every_rule_the_pinned_linter_registers_has_its_anchor_and_title_on_the_page():
    from vetlayer.rules import RULES, doc_url

    by_id = {r.id: r for g in real_rules().groups for r in g.rules}
    for rule in RULES:
        assert doc_url(rule.id).rsplit("#", 1)[1] == rule.id.lower()
        assert by_id[rule.id].title == rule.title, rule.id
