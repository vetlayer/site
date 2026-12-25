"""The numbers of one run over the public MCP registry: counts, a date and a commit.

The file holds totals only. Anything that is not a count is refused when the site starts, so a
name, a host or a description cannot reach a page through it.
"""

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

SCORECARD_FILE = Path(__file__).resolve().parent / "scorecard_data" / "2026-12.json"
# The rules the run counted, and every count the two pages use: no more and no less.
RULES = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R9", "R11")
WHOLES = ("contacted.hosts", "answered.servers")  # what the shares are shares of
KEYS = frozenset(
    (
        "registry.remote_endpoints",
        *WHOLES,
        *(f"contacted.{k}" for k in "ok auth_required unreachable compressed error".split()),
        *(f"answered.tools.{k}" for k in "total median p90 budget over_budget empty_lists".split()),
        "answered.with_critical",
        "answered.warnings_only",
        "answered.no_critical_no_warning",
        "answered.no_findings",
        *(f"answered.findings.{k}" for k in "critical warning info".split()),
        "answered.read_or_destructive_hint",
        "answered.no_write_tool",
        *(f"rules.{rule}.{k}" for rule in RULES for k in ("servers", "findings")),
        "limits.endpoints_not_contacted",
        "limits.hosts_under_ten_largest_domains",
        "limits.not_answered",
    )
)


class ScorecardError(Exception):
    """The file is not a scorecard."""


@dataclass(frozen=True)
class Scorecard:
    date: date
    commit: str  # the linter's commit every list was read with
    totals: dict[str, int]


def grouped(n: int) -> str:
    return f"{n:,}"


def percent(part: int, whole: int, places: int = 1) -> str:
    """The share, rounded; one that would round to nothing says "under 0.1%", never "0.0%"."""
    shown = f"{part / whole * 100:.{places}f}"
    if part and float(shown) == 0:
        return f"under {10**-places:.{places}f}%"
    return f"{shown}%"


def load_scorecard(path: Path = SCORECARD_FILE) -> Scorecard:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        day, commit, totals = date.fromisoformat(data["date"]), data["commit"], data["totals"]
        good = (
            set(data) == {"date", "commit", "totals"}
            and re.fullmatch(r"[0-9a-f]{40}", commit) is not None
            and set(totals) == KEYS
            and all(type(n) is int and n >= 0 for n in totals.values())
            and all(totals[whole] > 0 for whole in WHOLES)
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise ScorecardError(
            f"{path.name} is not a scorecard: a date, a commit and the known counts only"
        )
    return Scorecard(day, commit, totals)
