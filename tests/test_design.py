"""The stylesheet matches design/tokens.md: every color, every contrast pair, no banned features."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOKENS = (ROOT / "design" / "tokens.md").read_text()
CSS = (ROOT / "vetlayer_site" / "static" / "site.css").read_text()
CSS_NO_COMMENTS = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)

HEX = r"`(#[0-9A-Fa-f]{6})`"
COLOR_ROW = re.compile(rf"^\| `(--[a-z0-9-]+)` \| {HEX} \| {HEX} \|", re.M)
CONTRAST_ROW = re.compile(
    r"^\| `(--[a-z0-9-]+)` \| `(--[a-z0-9-]+)` \| ([0-9.]+) \| ([0-9.]+) \|$", re.M
)
FIXED_MARKS = {"--mk-crit": "#EE6A5A", "--mk-warn": "#EFC348"}


def color_table() -> dict[str, tuple[str, str]]:
    return {name: (a.upper(), b.upper()) for name, a, b in COLOR_ROW.findall(TOKENS)}


def block(selector: str) -> dict[str, str]:
    """Custom properties declared in the first rule whose selector is exactly `selector`."""
    m = re.search(rf"(?:^|}})\s*{re.escape(selector)}\s*{{([^}}]*)}}", CSS_NO_COMMENTS)
    assert m, f"no {selector} rule in site.css"
    return {k: v.strip() for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))}


def luminance(hex_color: str) -> float:
    channels = []
    for i in (1, 3, 5):
        c = int(hex_color[i : i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = channels
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg: str, bg: str) -> float:
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def test_the_color_table_was_found():
    table = color_table()
    assert len(table) == 25
    assert table["--ground"] == ("#D3E6D9", "#092920")


def test_light_tokens_are_on_root_with_exactly_the_tables_values():
    declared = block(":root")
    for name, (light, _) in color_table().items():
        assert declared.get(name, "").upper() == light, name


def test_pine_tokens_are_on_one_class_with_exactly_the_tables_values():
    declared = block(".pine")
    for name, (_, pine) in color_table().items():
        assert declared.get(name, "").upper() == pine, name
    assert re.search(r"\.pine\s*{[^}]*background:\s*var\(--ground\)", CSS_NO_COMMENTS)
    assert re.search(r"\.pine\s*{[^}]*color:\s*var\(--ink\)", CSS_NO_COMMENTS)


def test_no_color_token_outside_the_table_except_the_marks():
    table = color_table()
    for selector in (":root", ".pine"):
        for name, value in block(selector).items():
            if re.fullmatch(r"#[0-9A-Fa-f]{6}", value):
                assert name in table or FIXED_MARKS.get(name) == value.upper(), name


def test_mark_colors_are_fixed_and_not_in_the_pine_column():
    root = block(":root")
    for name, value in FIXED_MARKS.items():
        assert root[name].upper() == value
        assert name not in block(".pine")


def test_the_contrast_table_was_found():
    assert len(CONTRAST_ROW.findall(TOKENS)) == 22


@pytest.mark.parametrize("column", [0, 1], ids=["light page", "pine band"])
def test_every_contrast_pair_is_at_least_4_5_and_matches_the_printed_number(column):
    table = color_table()
    for fg, bg, printed_light, printed_pine in CONTRAST_ROW.findall(TOKENS):
        ratio = contrast(table[fg][column], table[bg][column])
        printed = float((printed_light, printed_pine)[column])
        assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.4f}"
        assert abs(ratio - printed) <= 0.06, f"{fg} on {bg}: {ratio:.3f} vs {printed}"


def test_one_breakpoint_at_640px():
    widths = re.findall(r"@media\s*([^{]+){", CSS_NO_COMMENTS)
    # one breakpoint, and the print block, which is not a breakpoint (see test_print.py)
    assert widths and {w.strip() for w in widths} == {"(max-width: 640px)", "print"}
    assert [w.strip() for w in widths].count("(max-width: 640px)") == 1
    assert "@container" not in CSS_NO_COMMENTS


@pytest.mark.parametrize(
    "banned",
    ["prefers-color-scheme", "box-shadow", "gradient", "@import", "http://", "https://", "//"],
)
def test_banned_features_are_absent(banned):
    assert banned not in CSS_NO_COMMENTS


def test_color_scheme_is_light_only():
    assert re.search(r"color-scheme:\s*light\s*;", CSS_NO_COMMENTS)


def test_focus_ring_is_three_pixels_two_away_in_the_accent():
    assert re.search(
        r":focus-visible\s*{[^}]*outline:\s*3px solid var\(--accent\)[^}]*outline-offset:\s*2px",
        CSS_NO_COMMENTS,
    )


def test_one_breakpoint_collapses_the_content_column():
    assert "min(1180px, 100% - 128px)" in CSS_NO_COMMENTS
    assert "calc(100% - 40px)" in CSS_NO_COMMENTS


def test_command_text_selects_whole_and_the_prompt_does_not():
    assert re.search(r"\.cmd code\s*{[^}]*user-select:\s*all", CSS_NO_COMMENTS)
    assert re.search(r"\.cmd \.p\s*{[^}]*user-select:\s*none", CSS_NO_COMMENTS)


def test_has_rules_sit_inside_a_supports_guard():
    # Without :has() the server URL part shows, the options disclosure is hidden and both
    # findings views show.
    css = CSS_NO_COMMENTS
    assert ":has(" in css
    guarded = re.search(r"@supports selector\(:has\(\*\)\)\s*{", css)
    assert guarded
    assert ":has(" not in css[: guarded.start()]
    assert re.search(r"\.optsb\s*{[^}]*display:\s*none", css[: guarded.start()])


def test_no_dark_theme_and_no_animation():
    assert "prefers-reduced-motion" not in CSS_NO_COMMENTS
    assert "@keyframes" not in CSS_NO_COMMENTS


def test_a_short_page_ends_in_the_pine_of_the_footer():
    m = re.search(r"(?:^|})\s*html\s*{([^}]*)}", CSS_NO_COMMENTS)
    assert m
    assert (
        re.search(r"background:\s*(#[0-9A-Fa-f]{6})", m.group(1)).group(1).upper()
        == (color_table()["--ground"][1])
    )


# ---------------------------------------------------------------- layout and type, rule by rule


def _split_top(text: str, sep: str = ",") -> list[str]:
    parts, depth, start = [], 0, 0
    for i, c in enumerate(text):
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [" ".join(p.split()) for p in parts if p.strip()]


def parse_rules(css: str = CSS_NO_COMMENTS):
    """(scope, [selectors], {property: value}) for every style rule. The scope is "" at the top
    level and the text of the at-rule ("(max-width: 640px)", "@supports ...") inside one."""
    found = []

    def walk(text: str, scope: str) -> None:
        i = 0
        while (j := text.find("{", i)) >= 0:
            head, depth, k = text[i:j].strip(), 1, j + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(text[k], 0)
                k += 1
            body = text[j + 1 : k - 1]
            if head.startswith("@media"):
                walk(body, head.removeprefix("@media").strip())
            elif head.startswith("@supports"):
                walk(body, head)
            elif not head.startswith("@"):
                decls = {}
                for d in body.split(";"):
                    if ":" in d:
                        name, _, value = d.partition(":")
                        decls[name.strip()] = " ".join(value.split())
                found.append((scope, _split_top(head), decls))
            i = k

    walk(css, "")
    return found


RULES = parse_rules()
M = "(max-width: 640px)"


def declared(scope: str, selector: str, prop: str, value: str) -> bool:
    return any(
        s == scope and selector in sels and decls.get(prop) == value for s, sels, decls in RULES
    )


def test_the_css_parser_finds_the_known_rules():
    assert declared("", ".chip", "border-radius", "5px")
    assert declared(M, ".wrap", "width", "calc(100% - 40px)")
    assert not declared("", ".wrap", "width", "calc(100% - 40px)")


# (scope, selector, property, value): the type table of tokens.md, base and at 640px and under.
TYPE = [
    ("", "body", "font", "400 17px/1.5 var(--sans)"),
    ("", ".h1", "font-size", "76px"),
    ("", ".h1", "line-height", "1"),
    ("", ".h1", "font-weight", "800"),
    ("", ".h1", "letter-spacing", "-.024em"),
    (M, ".h1", "font-size", "40px"),
    ("", ".h1.md", "font-size", "58px"),
    ("", ".h1.md", "line-height", "1.03"),
    (M, ".h1.md", "font-size", "34px"),
    ("", ".h1.sm", "font-size", "46px"),
    ("", ".h1.sm", "line-height", "1"),
    ("", ".h1.sm", "letter-spacing", "-.018em"),
    (M, ".h1.sm", "font-size", "31px"),
    ("", ".h2", "font-size", "34px"),
    ("", ".h2", "line-height", "1.12"),
    ("", ".h2", "font-weight", "700"),
    ("", ".h2", "letter-spacing", "-.012em"),
    (M, ".h2", "font-size", "26px"),
    ("", ".lead", "font-size", "38px"),
    ("", ".lead", "line-height", "1.1"),
    ("", ".lead", "font-weight", "700"),
    ("", ".lead", "letter-spacing", "-.014em"),
    (M, ".lead", "font-size", "26px"),
    ("", ".big", "font-size", "38px"),
    (M, ".big", "font-size", "26px"),
    ("", ".h3", "font-size", "20px"),
    ("", ".h3", "line-height", "1.25"),
    ("", ".h3", "font-weight", "700"),
    ("", ".lede", "font-size", "21px"),
    ("", ".lede", "line-height", "1.45"),
    (M, ".lede", "font-size", "18px"),
    ("", ".mono", "font-size", ".88em"),
    ("", ".stats dd", "font-size", "32px"),
    ("", ".stats dd", "line-height", "1.15"),
    ("", ".stats dd", "font-family", "var(--mono)"),
    (M, ".stats dd", "font-size", "26px"),
    ("", ".digest dd", "font-size", "32px"),
    ("", ".digest dd", "line-height", "1.15"),
    ("", ".digest dd", "font-family", "var(--mono)"),
    (M, ".digest dd", "font-size", "26px"),
]


@pytest.mark.parametrize(("scope", "selector", "prop", "value"), TYPE)
def test_the_type_table(scope, selector, prop, value):
    assert declared(scope, selector, prop, value), f"{scope} {selector} {{ {prop}: {value} }}"


@pytest.mark.parametrize("selector", [".h1", ".h2", ".lead", ".big"])
def test_balanced_headlines(selector):
    assert declared("", selector, "text-wrap", "balance") or any(
        selector in sels and d.get("text-wrap") == "balance" for s, sels, d in RULES if s == ""
    )


def test_tracking_does_not_change_on_phones():
    for scope, sels, decls in RULES:
        if scope == M and any(s.startswith(".h1") or s.startswith(".h2") for s in sels):
            assert "letter-spacing" not in decls, sels


# corners: 12px panels and the form, 10px small cards, 8px tiles and the command block,
# 6px buttons and inputs, 5px chips
CORNERS = [
    *[(s, "12px") for s in (".ask", ".start", ".card", ".panel", ".rec", ".tools", ".mail", ".legend")],
    *[(s, "10px") for s in (".rc",)],
    *[(s, "8px") for s in ("a.tile", ".cmd", ".seg")],
    *[(s, "6px") for s in (".btn", ".field", ".cmd .copy")],
    *[(s, "5px") for s in (".chip",)],
]  # fmt: skip


@pytest.mark.parametrize(("selector", "radius"), CORNERS)
def test_corners(selector, radius):
    assert declared("", selector, "border-radius", radius), selector


def test_the_form_grid_has_the_wide_and_the_phone_order():
    wide = '"lab lab" "in btn" "under under" "help help" "hdr hdr"'
    phone = '"lab" "in" "under" "hdr" "btn" "help"'
    assert declared("", ".ask", "grid-template-areas", wide)
    assert declared(M, ".ask", "grid-template-areas", phone)


def test_the_header_option_sits_at_the_right_end_of_the_helper_line_and_then_in_flow():
    assert declared("", ".ask .hdr summary", "position", "absolute")
    assert declared("", ".ask .hdr summary", "right", "0")
    assert declared("", ".ask .hdr summary", "bottom", "100%")
    assert declared(M, ".ask .hdr summary", "position", "static")


def test_long_text_wraps_inside_its_box():
    wrapping = {
        sel
        for scope, sels, decls in RULES
        if scope == "" and decls.get("overflow-wrap") == "anywhere"
        for sel in sels
    }
    assert {
        "h1", "h2", "h3", ".lede", ".lead", ".sub", "p", "li", "td", "th", "dd", "dt", ".tn",
        ".rid", "summary", ".chip", ".meta", ".names code",
    } <= wrapping  # fmt: skip


def test_no_view_is_hidden_outside_the_has_guard():
    views = [(s, sels, d) for s, sels, d in RULES if any(".view" in x for x in sels)]
    assert views
    for scope, sels, decls in views:
        if not scope.startswith("@supports"):
            assert decls.get("display") != "none", sels
    assert any(
        s.startswith("@supports") and d.get("display") == "none" for s, _, d in views
    )  # and the guarded rule that does hide them is there


def test_nothing_on_the_alternate_band_uses_faint():
    # --faint falls to 4.1 on --ground2: text on the band uses --soft. The band's own rules and
    # the run line steps never set it. (tests/test_landing.py checks every class the landing
    # page puts inside the band against every rule that does set it.)
    banded = [
        (sels, decls)
        for _, sels, decls in RULES
        if any(re.match(r"\.(sec\.tint|step)(?![\w-])", s) for s in sels)
    ]
    assert any(".sec.tint" in sels for sels, _ in banded)
    for sels, decls in banded:
        assert all("--faint" not in v for v in decls.values()), sels


# focus: the ring must be visible on every ground and must not be cut off


def test_the_focus_ring_on_the_command_block_is_light():
    assert declared("", ".cmd :focus-visible", "outline-color", "var(--code-ink)")


def test_nothing_that_holds_focusable_rows_clips_its_ring():
    for _scope, sels, decls in RULES:
        if any(s in {".rec", ".tools"} for s in sels):
            assert decls.get("overflow") != "hidden", sels


# the three visual fixes of D0 (the mockups' cascade)


def test_border_box_reaches_pseudo_elements():
    for sel in ("*", "*::before", "*::after"):
        assert declared("", sel, "box-sizing", "border-box"), sel


def test_the_more_links_are_fifteen_pixels_with_twelve_above():
    assert declared("", ".more", "font-size", "15px")
    assert declared("", ".more", "margin-top", "12px")


def test_the_footer_has_its_rule_on_top():
    assert declared("", ".foot", "border-top", "1px solid var(--line)")


def test_the_homepage_lead_has_the_measure_of_a_reports_lead():
    """The same sentence is on both, so it breaks into lines the same way."""
    lead = re.search(r"\.lead\s*{[^}]*max-width:\s*(\d+ch)", CSS_NO_COMMENTS)
    big = re.search(r"\.start \.big\s*{[^}]*max-width:\s*(\d+ch)", CSS_NO_COMMENTS)
    assert lead and big and big.group(1) == lead.group(1)


def test_the_corner_cell_and_the_rules_page_group_names_keep_their_look():
    """The tags changed for a reader of the markup (a td, an h2); the look must not."""
    assert declared("", ".ways thead :is(th, td)", "border-bottom", "2px solid var(--ink)")
    assert declared("", ".rulecols :is(h2, h3)", "font-size", "17px")
    assert declared("", ".rulecols :is(h2, h3)", "border-bottom", "2px solid var(--ink)")


def test_the_corner_cell_of_the_two_ways_table_has_its_own_width():
    """`.ways td { width: 44% }` would stretch the empty corner cell of the header row (a td, so
    that it is not an empty header) and push the label column from 138px to 500px."""
    assert declared("", ".ways td", "width", "44%")
    assert declared("", ".ways thead td", "width", "auto")
    # and it must be a rule that beats `.ways td` without beating the phone block
    specificity = lambda sel: (sel.count("."), len(re.findall(r"(?<![.\w-])[a-z]+", sel)))  # noqa: E731
    assert specificity(".ways thead td") > specificity(".ways td")


def test_the_section_after_the_rules_does_not_double_the_space_above_the_footer():
    assert re.search(r"\.group \.prose \{ padding-bottom: 0; \}", CSS_NO_COMMENTS)
    assert re.search(r"\.group:last-of-type \{ padding-bottom: 80px; \}", CSS_NO_COMMENTS)
