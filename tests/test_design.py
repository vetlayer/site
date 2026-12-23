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
    assert widths and {w.strip() for w in widths} == {"(max-width: 640px)"}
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


def test_nothing_on_the_alternate_band_uses_faint():
    # --faint falls to 4.1 on --ground2; the only user of that band is the run line section.
    for rule in re.findall(r"\.step\b[^{]*{([^}]*)}", CSS_NO_COMMENTS):
        assert "--faint" not in rule
