"""The stylesheet and the report markup: every class of `report_sections()` has a rule, and every
rule of the tool's REPORT_CSS (after its root and base part, and without print) is in site.css
with the same declarations."""

import re
from pathlib import Path

import pytest
from vetlayer.render import report_sections
from vetlayer.report_css import REPORT_CSS

from tests import report_sets
from tests.test_design import CSS_NO_COMMENTS, parse_rules

ROOT = Path(__file__).resolve().parent.parent
SITE = parse_rules(CSS_NO_COMMENTS)


def selectors_of(rules) -> set[str]:
    return {s for _, sels, _ in rules for s in sels}


def classes_in(html: str) -> set[str]:
    found = set()
    for value in re.findall(r'\sclass="([^"]*)"', html):
        found.update(value.split())
    return found


def site_classes() -> set[str]:
    return set(re.findall(r"\.([A-Za-z][\w-]*)", " ".join(selectors_of(SITE))))


def effective(rules):
    """(scope, selector) -> the declarations that selector ends up with there, in order."""
    out: dict[tuple[str, str], dict[str, str]] = {}
    for scope, sels, decls in rules:
        for sel in sels:
            out.setdefault((scope, sel), {}).update(decls)
    return out


@pytest.mark.parametrize("name", sorted(report_sets.ALL))
def test_every_class_of_the_report_markup_has_a_rule_in_site_css(name):
    html = report_sections(
        report_sets.ALL[name](), meta="x", actions=[("a", "/x")], rules_url="/rules"
    )
    assert classes_in(html) <= site_classes(), classes_in(html) - site_classes()


def test_the_sets_reach_every_branch_of_the_markup():
    seen = set()
    for make in report_sets.ALL.values():
        seen |= classes_in(report_sections(make(), meta="x", rules_url="/rules"))
    for needed in (
        "lead", "long", "nl", "off", "more-rows", "names", "ev", "chip", "c-crit", "c-warn",
        "c-info", "t-need", "t-ok", "t-crit", "t-warn", "five", "wide", "soft", "tl", "ft",
        "cmd", "sprite", "vh", "served", "scope", "steps", "seg", "rlink", "note", "fix",
    ):  # fmt: skip
        assert needed in seen, needed
    mixed = report_sections(report_sets.mixed_severity(), meta="x", rules_url="/rules")
    assert "chip c-crit" in mixed and "chip c-warn" in mixed
    many = report_sections(report_sets.many_names(), meta="x", rules_url="/rules")
    assert "Show the other" in many and "names</summary>" in many or "name</summary>" in many
    assert 'class="soft"' in report_sections(
        report_sets.no_description(), meta="x", rules_url="/rules"
    )


def test_the_page_around_the_sections_uses_only_classes_with_rules():
    # the closing band and the email form, from the real page
    import tempfile
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.conftest import REAL_CONTENT  # noqa: F401
    from vetlayer_site.app import create_app
    from vetlayer_site.settings import Settings

    with tempfile.TemporaryDirectory() as tmp:
        content = Path(tmp) / "content"
        (content / "posts").mkdir(parents=True)
        (content / "rules.md").write_text((REAL_CONTENT / "rules.md").read_text())
        client = TestClient(create_app(Settings(content_dir=content, data_dir=Path(tmp) / "d")))
        html = client.get("/example").text
    assert classes_in(html) <= site_classes(), classes_in(html) - site_classes()


# Declarations of REPORT_CSS that site.css deliberately does not repeat, with the reason.
EXCEPTIONS = {
    (".cmd", "padding"): "the Copy button sits at the right end, so the block pads 8px at that end",
    (".cmd", "max-width"): "the homepage's command is as wide as its column; on a report it is "
    "limited by `.block .cmd`",
}


def test_every_rule_of_the_report_stylesheet_is_in_site_css_with_the_same_declarations():
    body = REPORT_CSS[REPORT_CSS.index("/* type */") : REPORT_CSS.index("/* print:")]
    body += REPORT_CSS[REPORT_CSS.index("/* narrow screens */") :]
    extra_base = (
        ".vh { position: absolute; width: 1px; height: 1px; margin: -1px; padding: 0; border: 0; "
        "overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }\n"
        ".sprite { position: absolute; width: 0; height: 0; overflow: hidden; }\n"
        ".soft { color: var(--soft); }\n"
    )
    wanted = effective(parse_rules(re.sub(r"/\*.*?\*/", "", extra_base + body, flags=re.S)))
    assert len(wanted) > 150
    have = effective(SITE)
    problems = []
    for key, decls in wanted.items():
        scope, selector = key
        if key not in have:
            problems.append(f"missing: {scope} {selector}")
            continue
        for prop, value in decls.items():
            if (selector, prop) in EXCEPTIONS:
                continue
            if have[key].get(prop) != value:
                problems.append(
                    f"{scope} {selector} {prop}: report {value!r}, site {have[key].get(prop)!r}"
                )
    assert not problems, "\n".join(problems)


def test_the_exceptions_are_few_and_each_has_a_reason():
    assert len(EXCEPTIONS) <= 3
    assert all(len(reason) > 20 for reason in EXCEPTIONS.values())


def test_the_print_rules_are_one_block_at_the_end_and_only_there():
    """The linter's own print rules (a switch told by an outline) are replaced by the site's:
    the switch is hidden on paper, see tests/test_print.py."""
    assert CSS_NO_COMMENTS.count("@media print") == 1
    assert CSS_NO_COMMENTS.rstrip().endswith("}")
    assert CSS_NO_COMMENTS.rindex("@media print") > CSS_NO_COMMENTS.rindex("@media (max-width")


def test_mark_is_styled_as_in_the_report():
    assert ("", "mark") in effective(SITE)
    assert effective(SITE)[("", "mark")].get("text-decoration") == "underline"


def test_no_rule_of_the_report_part_is_left_that_nothing_uses():
    """A class that is in site.css but in no page template and no report set is unused."""
    templates = " ".join(
        p.read_text() for p in (ROOT / "vetlayer_site" / "templates").glob("*.html")
    )
    script = (ROOT / "vetlayer_site" / "static" / "site.js").read_text()
    used = set(re.findall(r"[A-Za-z][\w-]*", templates + script))
    for make in report_sets.ALL.values():
        used |= classes_in(
            report_sections(
                make(), meta="x", actions=[("a", "/x")], rules_url="/rules", ci_command="x y"
            )
        )
    # state classes the stylesheet itself builds on, and the classes the content renderer makes
    ignore = {"date", "flat", "prose", "post-list", "tscroll"}
    unused = sorted(c for c in site_classes() if c not in used and c not in ignore)
    assert not unused, unused
