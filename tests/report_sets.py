"""Made-up reports that reach every branch of the report markup. The bike shop, nothing real."""

import random

from vetlayer.render import Report, build_report
from vetlayer.rules import run
from vetlayer.surface import Surface

from vetlayer_site.example import EXAMPLE_FILE, load_example

LONG_QUIET = (
    "Lists the open support tickets of one customer of the bike shop, newest first, together "
    "with the name of the mechanic who owns each ticket and the day it was opened in the shop"
)
WHEN = (
    "Finds the open tickets of one customer and returns them, newest first. Use it when you "
    "need the list; use get_ticket instead when you already know the ticket number."
)


_SYLLABLES = ["ba", "ke", "ri", "do", "mu", "sa", "te", "lo", "vi", "na", "po", "gu"]
_VOCAB = [a + b + c for a in _SYLLABLES for b in _SYLLABLES for c in _SYLLABLES[:5]]


def varied(i: int) -> str:
    """A description that shares almost nothing with any other, so R4 finds no pair."""
    words = random.Random(i).sample(_VOCAB, 26)
    return "Use it when you need to read " + " ".join(words) + " for one customer of the shop."


def tool(name, description, properties=None, required=None, **extra):
    schema = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = required
    return {"name": name, "description": description, "inputSchema": schema, **extra}


def report_of(tools) -> Report:
    surface = Surface(tools=tools)
    return build_report(surface, run(surface))


def example() -> Report:
    return load_example(EXAMPLE_FILE).report


def clean() -> Report:
    return report_of(
        [
            tool("find_open_tickets", WHEN, {"customer": {"type": "string"}}, ["customer"]),
            tool("show_invoice_total", varied(2)),
        ]
    )


def info_only() -> Report:
    return report_of([tool("find_open_tickets", LONG_QUIET), tool("show_invoice_total", varied(3))])


def mixed_severity() -> Report:
    """R9 with both a critical and a warning row: a write by name and one by the word run."""
    return report_of(
        [
            tool("delete_ticket", varied(4)),
            tool("run_nightly_report", varied(5)),
            tool("find_open_tickets", varied(6)),
        ]
    )


def many_names() -> Report:
    """R1 with 50 endpoint-shaped names, so the names list is longer than 40."""
    names = [f"get_{_VOCAB[i]}s" for i in range(50)] + ["post_part_notes", "find_parts"]
    return report_of([tool(n, varied(i)) for i, n in enumerate(names)])


def no_description() -> Report:
    return report_of([tool("find_open_tickets", ""), tool("show_invoice_total", varied(3))])


def large() -> Report:
    """139 tools, endpoint-shaped, half of them writes: long tables and a long names list."""
    verbs = ["get", "post"]
    return report_of(
        [
            tool(f"{verbs[i % 2]}_{_VOCAB[i]}s", varied(i), {"q": {"type": "string"}})
            for i in range(139)
        ]
    )


ALL = {
    "example": example,
    "clean": clean,
    "info_only": info_only,
    "large": large,
    "mixed_severity": mixed_severity,
    "many_names": many_names,
    "no_description": no_description,
}
