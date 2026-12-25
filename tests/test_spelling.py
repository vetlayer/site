"""Everything a person reads in this repository is in American English: the pages, the notes,
docstrings, comments and test names. The list holds the British spellings that were here once and
the ones most likely to come next; it is not a dictionary. A word is found inside a longer name
too. Left out: the maintainer's own files (`.claude/` and CLAUDE.md) and this file."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
THIS = "tests/test_spelling.py"

# British -> American, as a person would look it up.
WORDS = {
    "acknowledgement": "acknowledgment", "ageing": "aging", "aluminium": "aluminum",
    "amongst": "among", "analyse": "analyze", "analysing": "analyzing", "artefact": "artifact",
    "behaviour": "behavior", "cancelled": "canceled", "cancelling": "canceling",
    "catalogue": "catalog", "centre": "center", "cheque": "check", "colour": "color",
    "defence": "defense", "dialled": "dialed", "dialling": "dialing", "favour": "favor",
    "flavour": "flavor", "focussed": "focused", "fulfilment": "fulfillment", "full stop": "period",
    "grey": "gray", "honour": "honor", "instalment": "installment", "judgement": "judgment",
    "kerb": "curb", "labelled": "labeled", "labelling": "labeling", "learnt": "learned",
    "licence": "license", "manoeuvre": "maneuver", "modelled": "modeled", "modelling": "modeling",
    "mould": "mold", "neighbour": "neighbor", "offence": "offense", "plough": "plow",
    "practise": "practice", "programme": "program", "queueing": "queuing", "sceptic": "skeptic",
    "signalled": "signaled", "signalling": "signaling", "skilful": "skillful", "spelt": "spelled",
    "storey": "story", "straight away": "right away", "travelled": "traveled", "travelling": "traveling", "tyre": "tire",
    "whilst": "while",
}  # fmt: skip
# Verbs in -ise: the stem and any ending. "Otherwise", "promise" and "raise" are not among them.
ISE_STEMS = (
    "author capital categor character custom emphas final general initial item local maxim "
    "minim modern normal optim organ priorit random real recogn sanit serial special standard "
    "summar synchron token util visual"
).split()
# Names other programs chose, which stay: a class in Python's asyncio, an attribute in HTML, and
# the words "programmed" and "programmer", which are spelled so in American English too.
KEPT = ["CancelledError", "aria-labelledby", "labelledby", "programmed", "programmer"]

BRITISH = re.compile(
    "|".join([re.escape(w).replace(r"\ ", r"[\s_-]+") for w in WORDS])
    + rf"|(?:{'|'.join(ISE_STEMS)})is(?:e|es|ed|er|ers|ing|able|ation|ations)(?![a-z])",
    re.IGNORECASE,
)
KEPT_RE = re.compile("|".join(KEPT))

# A day written in words is "December 24, 2026". The two font licenses are other people's text.
MONTH = "(?:January|February|March|April|May|June|July|August|September|October|November|December)"
DAY_FIRST = re.compile(rf"\b\d{{1,2}} {MONTH}\b")


def british(text: str) -> list[str]:
    return [m.group() for m in BRITISH.finditer(KEPT_RE.sub("", text))]


def tracked() -> dict[str, str]:
    """name -> text, for every tracked file that is text."""
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    out = {}
    for name in listed.split("\0"):
        if not name or name.startswith(".claude/") or name in {"CLAUDE.md", THIS}:
            continue
        try:
            out[name] = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue  # a font or a picture, or a file deleted but not committed yet
    return out


@pytest.fixture(scope="module")
def files() -> dict[str, str]:
    found = tracked()
    assert {"README.md", "DEPLOY.md", "vetlayer_site/app.py", "design/tokens.md"} <= set(found)
    return found


def test_no_british_spelling_in_any_tracked_file(files):
    found = [
        f"{name}:{number}: {', '.join(words)}"
        for name, text in files.items()
        for number, line in enumerate([name, *text.splitlines()])
        if (words := british(line))
    ]
    assert not found, "\n".join(found)


def test_a_day_in_words_is_written_month_first(files):
    found = [
        f"{name}: {m.group()}"
        for name, text in files.items()
        if not name.endswith("-LICENSE.txt")
        for m in DAY_FIRST.finditer(text)
    ]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("word", WORDS)
def test_each_word_is_found_and_its_american_spelling_is_not(word):
    assert british(f"a {word} here") == [word]
    assert british(f"test_the_{word.replace(' ', '_')}_is") and british(word.capitalize())
    assert british(WORDS[word]) == []


@pytest.mark.parametrize("ending", ["e", "ed", "es", "er", "ing", "ation"])
def test_a_verb_in_ise_is_found_in_every_form(ending):
    assert british(f"normalis{ending}") and british(f"unrecognis{ending}")
    assert british(f"normaliz{ending}") == []


@pytest.mark.parametrize(
    "text", [*KEPT, "otherwise", "raised", "a promise", "exercise", "realistic", "specialist"]
)
def test_words_that_are_right_as_they_are_are_left_alone(text):
    assert british(text) == []


def test_a_british_date_is_found_and_an_american_one_is_not():
    assert DAY_FIRST.search("read on 24 December 2026") and not DAY_FIRST.search(
        "read on December 24, 2026, at 10:00"
    )
