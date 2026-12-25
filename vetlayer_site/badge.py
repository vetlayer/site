"""The badge: a small shields-style SVG made here, with no font, image or service behind it.

The only input is the number of critical findings (or None for "not linted"). Nothing from a
request reaches the output, so there is nothing to escape.
"""

# Character widths in tenths of a pixel, for 11 px Verdana. Only the characters a badge can show
# are listed. The text carries `textLength`, so a viewer whose font is wider or narrower than
# this table still draws it inside its box.
CHAR_WIDTHS: dict[str, int] = {
    **dict.fromkeys("0123456789", 70),
    " ": 38,
    "L": 61,
    "V": 75,
    "a": 66,
    "b": 70,
    "c": 57,
    "d": 69,
    "e": 66,
    "i": 30,
    "l": 30,
    "n": 70,
    "o": 67,
    "r": 47,
    "t": 43,
    "v": 65,
    "y": 65,
}

LABEL = "VetLayer"
PADDING = 60  # tenths of a pixel on each side of a text
HEIGHT = 20

LABEL_FILL = "#424242"
FILL_NONE = "#2e7d32"  # no critical findings
FILL_SOME = "#c62828"  # some critical findings
FILL_UNKNOWN = "#616161"  # not linted: no report under 7 days old


def _tenths(value: int) -> str:
    return f"{value // 10}.{value % 10}"


def _text_width(text: str) -> int:
    return sum(CHAR_WIDTHS[c] for c in text)


def render_not_enabled() -> str:
    """The badge of a host that has no badge: the same grey as "not linted"."""
    return _render("not enabled", FILL_UNKNOWN)


def render_badge(critical: int | None) -> str:
    """The SVG for a critical count, or for "not linted" when None."""
    if critical is None:
        message, fill = "not linted", FILL_UNKNOWN
    else:
        if isinstance(critical, bool) or not isinstance(critical, int):
            raise TypeError("critical must be an int or None")
        if critical < 0:
            raise ValueError("critical must not be negative")
        message = f"{critical} critical"
        fill = FILL_NONE if critical == 0 else FILL_SOME
    return _render(message, fill)


def _render(message: str, fill: str) -> str:
    label_text = _text_width(LABEL)
    message_text = _text_width(message)
    label_box = label_text + 2 * PADDING
    message_box = message_text + 2 * PADDING
    total = label_box + message_box
    name = f"{LABEL}: {message}"
    # Inline badges share one id space. The id is the width, so an equal id is an equal shape.
    clip = f"c{total}"

    def text(centre: int, length: int, content: str) -> str:
        return (
            f'<text x="{_tenths(centre)}" y="14" textLength="{_tenths(length)}" '
            f'lengthAdjust="spacingAndGlyphs">{content}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_tenths(total)}" height="{HEIGHT}" '
        f'viewBox="0 0 {_tenths(total)} {HEIGHT}" role="img" aria-label="{name}">'
        f"<title>{name}</title>"
        f'<clipPath id="{clip}">'
        f'<rect width="{_tenths(total)}" height="{HEIGHT}" rx="3"/></clipPath>'
        f'<g clip-path="url(#{clip})">'
        # the message colour fills the whole badge and the label sits on it: no seam shows
        # between the two where the edge falls inside a pixel
        f'<rect width="{_tenths(total)}" height="{HEIGHT}" fill="{fill}"/>'
        f'<rect width="{_tenths(label_box)}" height="{HEIGHT}" fill="{LABEL_FILL}"/></g>'
        f'<g fill="#fff" font-family="Verdana,DejaVu Sans,sans-serif" font-size="11" '
        f'text-anchor="middle">'
        f"{text(label_box // 2, label_text, LABEL)}"
        f"{text(label_box + message_box // 2, message_text, message)}"
        f"</g></svg>"
    )
