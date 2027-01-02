"""What a report looks like on paper. These tests read the stylesheet and the pages; how the
paper really looks was checked by printing to PDF in Chromium (see the branch's report). Rows that
are closed on screen are opened on paper by `details::details-content`; whether a browser does it
cannot be tested here and is not claimed for browsers other than Chromium."""

import re
from pathlib import Path

import pytest

from tests import report_sets
from tests.test_design import CSS_NO_COMMENTS, color_table, parse_rules

TEMPLATES = "".join(
    p.read_text()
    for p in (Path(__file__).resolve().parent.parent / "vetlayer_site" / "templates").glob("*.html")
)
PRINT = "print"
RULES = [r for r in parse_rules(CSS_NO_COMMENTS) if r[0] == PRINT]
ALL = parse_rules(CSS_NO_COMMENTS)
SUPPORTS = "@supports selector(details::details-content)"
SUPPORT_RULES = [r for r in ALL if r[0] == SUPPORTS]

# Gone on paper: the header, the footer, every form (the lint form, the closing band's email
# form), the Copy button of a command block, the report's Download and Copy links, the switch.
HIDDEN = {
    ".mast", ".foot", "form", ".ask", ".mail", ".cmd .copy", ".rhead .acts", ".seg", ".rec-head",
}  # fmt: skip
# Gone only where the browser opens the closed rows by itself (see ::details-content): the
# chevron says "closed" and the "Show the other N tools" line says there is more behind it.
# Where the rows stay closed, both stay too, and the line is the only way to know there are more.
HIDDEN_WITH_SUPPORT = {".more-rows > summary", ".chev"}
# Kept on paper, so no print rule may hide any of them.
KEPT = [
    ".rhead", ".rhead .narrow", ".k", ".h1", ".meta", ".digest", ".digest dd", ".strip",
    ".tiles", ".tile", ".steps", ".steps li", ".block", ".view", ".view-rule", ".view-tool",
    ".rec", ".rec-row", ".rec-body", ".tool", ".tool-body", ".ev", ".ev td", ".chip", ".fix",
    ".closing", ".next", ".names", ".more-rows", ".lead", ".sub", ".panel",
]  # fmt: skip


def decls(selector: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for _, sels, d in RULES:
        if selector in sels:
            out.update(d)
    return out


def block_end(css: str, start: int) -> int:
    depth, i = 0, css.index("{", start)
    while True:
        depth += {"{": 1, "}": -1}.get(css[i], 0)
        i += 1
        if depth == 0:
            return i


def test_the_print_block_exists_and_is_the_last_thing_in_the_file():
    assert RULES
    assert CSS_NO_COMMENTS.count("@media print") == 1
    start = CSS_NO_COMMENTS.index("@media print")
    assert CSS_NO_COMMENTS[block_end(CSS_NO_COMMENTS, start) :].strip() == "", (
        "a rule after the print block would beat it on paper"
    )


def test_what_is_hidden_on_paper_is_exactly_the_list():
    hidden = {s for _, sels, d in RULES for s in sels if d.get("display") == "none"}
    assert hidden == HIDDEN


def test_the_chevron_and_the_show_more_line_go_only_where_closed_rows_are_opened():
    assert SUPPORT_RULES
    hidden = {s for _, sels, d in SUPPORT_RULES for s in sels if d.get("display") == "none"}
    assert hidden == HIDDEN_WITH_SUPPORT
    # and nowhere outside the guard
    assert not HIDDEN_WITH_SUPPORT & {s for _, sels, _ in RULES for s in sels}
    # the guard sits inside the print block
    start = CSS_NO_COMMENTS.index("@media print")
    inside = CSS_NO_COMMENTS[start : block_end(CSS_NO_COMMENTS, start)]
    assert SUPPORTS in inside


def hides(d: dict[str, str]) -> str | None:
    """The declaration, if any, that takes a thing off the paper without display: none."""
    zero = {"0", "0px", "0em", "0rem", "0%", "0pt", "0mm"}
    for prop, value in d.items():
        v = value.replace("!important", "").strip()
        if (
            (prop == "display" and v == "none")
            or (prop == "visibility" and v in {"hidden", "collapse"})
            or (prop == "opacity" and float(v.rstrip("%") or 0) / (100 if "%" in v else 1) < 1)
            or (prop in {"max-height", "max-width"} and v != "none")
            or (prop in {"overflow", "overflow-x", "overflow-y"} and v in {"hidden", "clip"})
            or (
                prop in {"height", "max-height", "width", "max-width", "font-size", "line-height"}
                and v in zero
            )
            or (prop == "content-visibility" and v == "hidden")
            or (prop == "color" and v.lower() in {"transparent", "white", "#fff", "#ffffff"})
            or (prop in {"clip", "clip-path"} and v not in {"auto", "none"})
            or (prop == "transform" and "scale(0" in v)
            or (prop == "text-indent" and v.startswith("-"))
            or (prop in {"left", "top", "right", "bottom"} and v.startswith("-") and len(v) > 4)
            or (prop == "position" and v == "fixed")
        ):
            return f"{prop}: {value}"
    return None


def test_nothing_takes_a_thing_off_the_paper_except_the_two_lists():
    allowed = HIDDEN | HIDDEN_WITH_SUPPORT | {".chip .vh"}  # .vh is the one that is shown
    for _, sels, d in RULES + SUPPORT_RULES:
        found = hides(d)
        if found:
            assert found == "display: none", (sels, found)  # nothing else takes a thing off

            assert set(sels) <= allowed, (sels, found)


@pytest.mark.parametrize("selector", KEPT)
def test_nothing_that_is_kept_is_hidden_on_paper(selector):
    for _, sels, d in RULES + SUPPORT_RULES:
        if selector in sels:
            assert hides(d) is None, (selector, hides(d))
            assert "clip" not in d and d.get("overflow") != "hidden" or selector == ".chip", (
                selector
            )


def test_the_chosen_view_is_the_one_printed():
    """The switch drives which `.view` shows, on screen, with :has(); a print rule that showed or
    hid a view would override the choice."""
    for _, sels, _ in RULES:
        assert not re.search(
            r"\.(view|view-rule|view-tool|views|v-r|v-t)(?![\w-])", " ".join(sels)
        ), sels
    on_screen = [
        d for s, sels, d in ALL if s.startswith("@supports") and ".view-rule" in " ".join(sels)
    ]
    assert on_screen, "the screen rule that chooses the view is the one that prints"


def test_closed_rows_are_opened_on_paper_with_their_own_rule():
    d = decls("details::details-content")
    assert d.get("content-visibility") == "visible"
    # in a rule of its own: a browser that does not know the selector drops the whole rule, and
    # must not lose the others with it
    assert all(
        sels == ["details::details-content"] or "details-content" not in " ".join(sels)
        for _, sels, _ in RULES
    )
    assert d.get("height") in {None, "auto"}


def test_every_form_class_is_hidden_by_its_name():
    """`form { display: none }` loses to `.ask { display: grid }`; found in the first PDF."""
    forms = {c for t in re.findall(r'<form class="([^"]+)"', TEMPLATES) for c in t.split()}
    assert forms and forms <= {"ask", "mail"}
    for cls in forms:
        assert f".{cls}" in HIDDEN


def test_a_closed_rows_open_chevron_and_the_show_more_line_do_not_print():
    assert ".chev" in HIDDEN_WITH_SUPPORT and ".more-rows > summary" in HIDDEN_WITH_SUPPORT


SURFACES = {
    "--ground", "--ground2", "--sheet", "--sheet2", "--field", "--crit-tint", "--warn-tint",
    "--ok-tint", "--code-bg", "--mast-bg",
}  # fmt: skip


# the command block and the header are white on paper, so their light-on-dark text takes the
# page's ink and soft (the header is hidden, and its text is dark in case it ever shows)
CODE_TEXT = {"--code-ink": "#10231C", "--code-dim": "#394E45", "--mast-ink": "#10231C"}


def test_the_ground_is_white_and_the_text_dark_on_every_band():
    """Paper has no tint, with background graphics on or off, so a print is the same either way.
    Every text token is the light page's column (its contrast pairs hold on white as they do on
    the light ground), on the light page and on the pine bands alike."""
    light = {name: values[0] for name, values in color_table().items()}
    rule = [d for _, sels, d in RULES if sels == [":root", ".pine"]]
    assert len(rule) == 1
    for name, value in light.items():
        want = "#FFFFFF" if name in SURFACES else CODE_TEXT.get(name, value)
        assert rule[0].get(name, "").upper() == want, name
    assert SURFACES <= set(light)
    assert CODE_TEXT["--code-ink"] == light["--ink"] and CODE_TEXT["--code-dim"] == light["--soft"]
    assert decls("html").get("background") == "#fff"
    assert decls("body").get("background") == "none"
    assert decls(".pine").get("background") == "none"


def test_a_button_is_an_outline_on_paper_not_white_text_on_white():
    assert decls(".btn").get("background") == "none"
    assert decls(".btn").get("color") == "var(--ink)"
    assert decls("a.btn").get("color") == "var(--ink)"


def test_the_command_block_is_light_with_a_border_on_paper():
    d = decls(".cmd")
    assert d.get("background") == "none" and d.get("color") == "var(--ink)"
    assert "border" in d
    assert decls(".cmd .p").get("color") == "var(--soft)"


def test_severity_keeps_a_word_and_a_border_when_backgrounds_do_not_print():
    assert "border" in decls(".chip")
    # the word that is visually hidden on screen is shown on paper
    d = decls(".chip .vh")
    assert d.get("position") == "static" and d.get("clip") == "auto"
    assert d.get("width") == "auto" and d.get("height") == "auto" and d.get("margin") == "0"
    assert d.get("overflow") == "visible" and d.get("white-space") == "nowrap"
    assert decls("a.tile").get("border-color") == "var(--line2)"
    # the five signs differ in shape, so a tile is readable without color; and a tile on a page
    # that is not a report has no meaning to lose
    assert decls("a.tile.t-need").get("border-style", "dashed") == "dashed"


def test_a_step_chip_wraps_inside_its_column_once_the_severity_word_shows():
    d = decls(".steps .chip")
    assert d.get("white-space") == "normal" and d.get("line-height") == "1.25"


def test_no_finding_is_cut_across_pages_and_headings_stay_with_what_follows():
    avoid = {
        s
        for _, sels, d in RULES
        for s in sels
        if d.get("break-inside") == "avoid" or d.get("page-break-inside") == "avoid"
    }
    assert {
        ".rec-row", ".tool", ".steps li", ".panel", ".digest", ".strip", ".rec-body > :not(.more-rows, .ev)", ".sub",
        ".tool-body .finds li", ".ev tr", ".cmd", ".mail", ".closing .next",
    } <= avoid  # fmt: skip
    for sel in ("h1", "h2", "h3", ".k", ".views-head", ".sub"):
        assert decls(sel).get("break-after") == "avoid", sel
    assert decls("summary").get("break-after") == "avoid"


def test_the_page_has_a_margin_and_the_content_uses_the_whole_width():
    page = re.search(r"@page\s*{([^}]*)}", CSS_NO_COMMENTS)
    assert page and "margin" in page.group(1)
    assert CSS_NO_COMMENTS.count("@page") == 1
    assert CSS_NO_COMMENTS.index("@page") > CSS_NO_COMMENTS.index("@media print")
    assert decls(".wrap").get("width") == "100%"


def test_no_print_rule_hides_a_link_that_leads_nowhere_else_on_the_page():
    """Download and Copy are the report's own links, in the head; the rule links of the tiles
    and the rows stay (a link on paper is text)."""
    assert ".rhead .acts" in HIDDEN
    assert "a.tile" not in HIDDEN and ".rlink" not in HIDDEN


def test_the_markup_has_what_the_print_rules_name():
    from vetlayer.render import report_sections

    from tests.test_report_css import classes_in

    html = report_sections(
        report_sets.example(), meta="x", actions=[("a", "/x")], rules_url="/rules"
    )
    for cls in ("rec-row", "rec-body", "tool", "tool-body", "steps", "digest", "strip", "tiles",
                "tile", "chev", "more-rows", "seg", "rec-head", "chip", "vh", "ev", "fix"):  # fmt: skip
        assert cls in classes_in(html), cls
    assert "<details" in html and "<summary" in html
    assert re.search(r'class="chip c-\w+"><svg[^>]*>.*?</svg><span class="vh">', html)


@pytest.mark.parametrize(
    "d",
    [
        {"opacity": ".0"},
        {"opacity": "0.01"},
        {"opacity": "50%"},
        {"color": "#fff"},
        {"max-height": "1px"},
        {"overflow": "hidden"},
    ],
)
def test_a_nearly_invisible_thing_counts_as_hidden(d):
    assert hides(d)


@pytest.mark.parametrize("d", [{"opacity": "1"}, {"overflow": "visible"}, {"color": "#10231C"}])
def test_a_visible_thing_does_not_count_as_hidden(d):
    assert hides(d) is None


def test_a_long_list_or_table_may_break_across_pages_between_its_rows():
    """Kept whole, the "Show the other 99" names or a long table jump to the next page and leave
    most of a page empty. A row is still never cut."""
    whole = {s for _, sels, d in RULES for s in sels if d.get("break-inside") == "avoid"}
    assert ".rec-body > :not(.more-rows, .ev)" in whole
    assert ".rec-body > *" not in whole and not {".more-rows", ".ev"} & whole
    assert ".ev tr" in whole


def test_a_rule_keeps_room_for_its_text_and_stays_on_one_page():
    rule = decls(".rule")
    first, middle, card = rule["grid-template-columns"].split()
    assert middle == "1fr" and int(first[:-2]) + int(card[:-2]) <= 300  # of about 700 on paper
    assert rule["break-inside"] == "avoid"
    assert decls(".rule .rn")["font-size"] == "30px"  # "R15" fits the narrow first column
