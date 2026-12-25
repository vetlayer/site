"""The badge picture: pure rendering, no storage and no request."""

import re
import xml.etree.ElementTree as ET

import pytest

from vetlayer_site.badge import CHAR_WIDTHS, render_badge, render_not_enabled

SVG = "{http://www.w3.org/2000/svg}"

EXPECTED_ZERO = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="119.7" height="20" '
    'viewBox="0 0 119.7 20" role="img" aria-label="VetLayer: 0 critical">'
    "<title>VetLayer: 0 critical</title>"
    '<clipPath id="c1197"><rect width="119.7" height="20" rx="3"/></clipPath>'
    '<g clip-path="url(#c1197)">'
    '<rect width="119.7" height="20" fill="#2e7d32"/>'
    '<rect width="60.9" height="20" fill="#424242"/></g>'
    '<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" '
    'text-anchor="middle">'
    '<text x="30.4" y="14" textLength="48.9" lengthAdjust="spacingAndGlyphs">VetLayer</text>'
    '<text x="90.3" y="14" textLength="46.8" lengthAdjust="spacingAndGlyphs">0 critical</text>'
    "</g></svg>"
)


def parse(svg):
    return ET.fromstring(svg)


def luminance(hex_colour):
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_exact_output_for_zero_critical():
    assert render_badge(0) == EXPECTED_ZERO


@pytest.mark.parametrize(
    ("critical", "message"),
    [(0, "0 critical"), (1, "1 critical"), (3, "3 critical"), (None, "not linted")],
)
def test_message_and_accessible_name(critical, message):
    root = parse(render_badge(critical))
    assert root.get("role") == "img"
    assert root.get("aria-label") == f"VetLayer: {message}"
    assert root.find(f"{SVG}title").text == f"VetLayer: {message}"
    assert [t.text for t in root.iter(f"{SVG}text")] == ["VetLayer", message]


def test_three_different_colours_and_each_has_enough_contrast_with_the_white_text():
    fills = {}
    for key, critical in (("none", 0), ("some", 3), ("unknown", None)):
        rects = parse(render_badge(critical)).findall(f"{SVG}g/{SVG}rect")
        fills[key] = [r.get("fill") for r in rects]
    messages = {k: v[0] for k, v in fills.items()}
    assert len(set(messages.values())) == 3
    for key, (message, label) in fills.items():
        assert contrast("#ffffff", label) >= 4.5, key
        assert contrast("#ffffff", message) >= 4.5, key


def test_the_text_colour_is_white_in_the_one_group():
    root = parse(render_badge(2))
    assert root.find(f"{SVG}g[@fill]").get("fill") == "#fff"


@pytest.mark.parametrize("critical", [0, 7, 12345, 10**12, None])
def test_text_never_overflows_its_box(critical):
    root = parse(render_badge(critical))
    message, label = root.findall(f"{SVG}g/{SVG}rect")
    texts = root.findall(f"{SVG}g/{SVG}text")
    assert len(texts) == 2
    boxes = [
        (0.0, float(label.get("width"))),
        (float(label.get("width")), float(message.get("width"))),
    ]
    for text, (left, right) in zip(texts, boxes, strict=True):
        length = float(text.get("textLength"))
        centre = float(text.get("x"))
        assert text.get("lengthAdjust") == "spacingAndGlyphs"
        assert left + 4 <= centre - length / 2 and centre + length / 2 <= right - 4
    assert float(root.get("width")) == pytest.approx(boxes[1][1])
    assert float(root.get("viewBox").split()[2]) == pytest.approx(boxes[1][1])


def test_a_larger_number_makes_a_wider_badge():
    widths = [float(parse(render_badge(n)).get("width")) for n in (0, 10, 1000, 10**9)]
    assert widths == sorted(widths) and len(set(widths)) == 4


def test_every_character_the_badge_can_show_has_a_width():
    shown = set("VetLayer critical not linted not enabled0123456789")
    assert shown <= set(CHAR_WIDTHS)


def test_nothing_external_and_no_script():
    svg = render_badge(3).lower()
    for needle in ("http://", "https://", "href", "<script", "<image", "@import", "url(http"):
        if needle == "http://":
            assert svg.count("http://") == 1  # only the xmlns
        else:
            assert needle not in svg
    assert re.fullmatch(r"[\x20-\x7e]+", render_badge(3))


def test_output_depends_only_on_the_number():
    assert render_badge(3) == render_badge(3)
    with pytest.raises(TypeError):
        render_badge("3")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        render_badge(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        render_badge(-1)


def test_the_clip_id_follows_the_width_so_inline_badges_do_not_clip_each_other():
    ids = {}
    for critical in (0, 3, None, 12345, 10**9):
        root = parse(render_badge(critical))
        clip = root.find(f"{SVG}clipPath")
        width = root.get("width")
        assert root.find(f"{SVG}g").get("clip-path") == f"url(#{clip.get('id')})"
        ids.setdefault(clip.get("id"), set()).add(width)
    assert all(len(widths) == 1 for widths in ids.values())  # an equal id is an equal shape
    assert len(ids) == len(
        {float(parse(render_badge(n)).get("width")) for n in (0, 3, None, 12345, 10**9)}
    )


# ---------------------------------------------------------------- "not enabled"


def test_not_enabled_says_so_in_text_title_and_label():
    svg = render_not_enabled()
    root = parse(svg)
    assert root.get("role") == "img"
    assert root.get("aria-label") == "VetLayer: not enabled"
    assert root.find(f"{SVG}title").text == "VetLayer: not enabled"
    assert [t.text for t in root.iter(f"{SVG}text")] == ["VetLayer", "not enabled"]


def test_not_enabled_is_the_same_grey_as_not_linted_and_differs_from_the_other_two():
    def message_fill(svg):
        return parse(svg).findall(f"{SVG}g/{SVG}rect")[0].get("fill")

    assert message_fill(render_not_enabled()) == message_fill(render_badge(None))
    assert message_fill(render_not_enabled()) not in {
        message_fill(render_badge(0)),
        message_fill(render_badge(3)),
    }
    assert contrast("#ffffff", message_fill(render_not_enabled())) >= 4.5


def test_not_enabled_fits_its_box():
    root = parse(render_not_enabled())
    message, label = root.findall(f"{SVG}g/{SVG}rect")
    texts = root.findall(f"{SVG}g/{SVG}text")
    left, right = float(label.get("width")), float(message.get("width"))
    length, centre = float(texts[1].get("textLength")), float(texts[1].get("x"))
    assert texts[1].get("lengthAdjust") == "spacingAndGlyphs"
    assert left + 4 <= centre - length / 2 and centre + length / 2 <= right - 4
    assert float(root.get("width")) == pytest.approx(right)


def test_not_enabled_exact_output():
    # "not enabled": n70 o67 t43 space38 e66 n70 a66 b70 l30 e66 d69 = 655 -> 65.5 px
    assert render_not_enabled() == (
        '<svg xmlns="http://www.w3.org/2000/svg" width="138.4" height="20" '
        'viewBox="0 0 138.4 20" role="img" aria-label="VetLayer: not enabled">'
        "<title>VetLayer: not enabled</title>"
        '<clipPath id="c1384"><rect width="138.4" height="20" rx="3"/></clipPath>'
        '<g clip-path="url(#c1384)">'
        '<rect width="138.4" height="20" fill="#616161"/>'
        '<rect width="60.9" height="20" fill="#424242"/></g>'
        '<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" '
        'text-anchor="middle">'
        '<text x="30.4" y="14" textLength="48.9" lengthAdjust="spacingAndGlyphs">VetLayer</text>'
        '<text x="99.6" y="14" textLength="65.5" lengthAdjust="spacingAndGlyphs">not enabled</text>'
        "</g></svg>"
    )


def test_clip_ids_stay_unique_per_shape_across_all_four_badges():
    shapes = {}
    for svg in (render_badge(0), render_badge(3), render_badge(None), render_not_enabled()):
        root = parse(svg)
        shapes.setdefault(root.find(f"{SVG}clipPath").get("id"), set()).add(root.get("width"))
    assert all(len(widths) == 1 for widths in shapes.values())
