"""design/README.md says how a report's summary is worked out: its wording table is the tool's own
`WORDING`, and the text around it says what the tool does."""

import re
from pathlib import Path

from vetlayer.summary import (
    CLEAN_LINE,
    MAX_STEPS,
    NOT_FOUND_TOOLS,
    NOTHING_TO_FIX,
    SENTENCE_CLEAN,
    SENTENCE_FOUND,
    SENTENCE_NEEDS,
    SOME_CRITICAL,
    WORDING,
)

README = (Path(__file__).resolve().parent.parent / "design" / "README.md").read_text()


def table() -> dict[str, tuple[str, str, str]]:
    rows = {}
    for line in README.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) == 4 and re.fullmatch(r"R\d+", cells[0]):
            rows[cells[0]] = (cells[1], cells[2], cells[3])
    return rows


def test_the_wording_table_is_the_tools_wording_row_for_row():
    rows = table()
    assert set(rows) == set(WORDING)
    for rule_id, (heading, sentence, lead) in rows.items():
        row = WORDING[rule_id]
        assert (heading, sentence, lead) == (row.heading, row.sentence, row.lead), rule_id


def test_the_table_is_in_rule_order_and_has_no_rule_the_tool_lacks():
    ids = [
        line.split(" | ")[0].strip("| ")
        for line in README.splitlines()
        if re.match(r"\| R\d+ \|", line)
    ]
    assert ids == sorted(ids, key=lambda i: int(i[1:])) and len(ids) == len(WORDING)


def test_the_text_above_the_table_says_what_the_tool_does():
    start = README.index("## How a report's summary is worked out")
    text = " ".join(README[start : README.index("## Wording that stays")].split())
    assert SENTENCE_FOUND.format(a="{a}") in text and SENTENCE_CLEAN.format(b="{b}") in text
    assert SENTENCE_NEEDS.format(c="{c}") in text
    assert f"up to {['zero', 'one', 'two', 'three'][MAX_STEPS]} steps" in text.lower()
    assert SOME_CRITICAL.format(c=1).lstrip(", ") in text  # "1 of them critical"
    assert "R9" in text and "warning" in text
    assert "`fix` field" in text and "never split" in text
    assert NOTHING_TO_FIX in text
    assert CLEAN_LINE.split("{ids} ")[1] in text and NOT_FOUND_TOOLS.split("{c} ")[1] in text
    assert "whole surface" in text
    assert "the rule that touches the most tools" in text
    assert "A rule that is a warning" not in text


def test_the_placeholders_of_the_table_are_all_explained():
    text = README[
        README.index("## How a report's summary is worked out") : README.index(
            "## Wording that stays"
        )
    ]
    used = set()
    for row in WORDING.values():
        for cell in (row.heading, row.sentence, row.lead):
            used |= set(re.findall(r"\{(\w+)\}", cell))
    for name in used:
        assert f"`{{{name}}}`" in text, name
