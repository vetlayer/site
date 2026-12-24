"""The example report: the invented bike shop's saved tool list, linted once at startup.

Every number and sentence the pages show about it is worked out from the report or the saved
list. Nothing here is typed in, so the example cannot drift from what the pinned linter says.
"""

from dataclasses import dataclass
from pathlib import Path

from vetlayer.render import Report, build_report
from vetlayer.rules import RULES, run
from vetlayer.summary import WORDING
from vetlayer.surface import Surface, load_file

EXAMPLE_FILE = Path(__file__).resolve().parent / "example_data" / "bikeshop.json"
CARD_RULE = "R9"
CARD_TOOL = "delete_ticket"
WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
SEVERITY_ORDER = ("critical", "warning", "info")


def number_word(n: int) -> str:
    """One to nine as words, any other number as numerals."""
    return WORDS[n - 1] if 1 <= n <= 9 else str(n)


def fix_sentence(fix: str) -> str:
    """A finding's `fix` field as a sentence: a capital first letter and a full stop."""
    text = fix.strip()
    text = text[:1].upper() + text[1:]
    return text if text.endswith(".") else text + "."


@dataclass(frozen=True)
class RuleResult:
    severity: str  # the worst severity found, or "clean"
    where: str  # "The whole surface", "1 pair", "4 tools" or "No findings"


@dataclass(frozen=True)
class Card:
    rule: str
    title: str
    severity: str
    tool: str
    description: str
    parameters: tuple[str, ...]  # every parameter the schema declares
    required: tuple[str, ...]
    fix: str


@dataclass(frozen=True)
class Example:
    report: Report
    server: str
    tools: int
    critical: int
    warning: int
    r9_tools: int  # distinct tools with an R9 finding
    r9_sentence: str | None  # the tool's own R9 lead for this report; None with no R9 finding
    results: dict[str, RuleResult]  # rule id -> result, for each rule the linter ran
    card: Card | None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _result(rule_id: str, findings: list) -> RuleResult:
    if not findings:
        return RuleResult("clean", "No findings")
    worst = min((f.severity for f in findings), key=SEVERITY_ORDER.index)
    named = {f.tool for f in findings if f.tool is not None}
    if not named:
        return RuleResult(worst, "The whole surface")
    if rule_id == "R4":
        return RuleResult(worst, _plural(len(findings), "pair", "pairs"))
    return RuleResult(worst, _plural(len(named), "tool", "tools"))


def _card(surface: Surface, report: Report) -> Card | None:
    """The `delete_ticket` R9 finding, or the first R9 finding that names a listed tool."""
    candidates = [f for f in report.findings if f.rule == CARD_RULE and f.tool is not None]
    candidates.sort(key=lambda f: f.tool != CARD_TOOL)  # stable: delete_ticket first
    titles = {rule.id: rule.title for rule in RULES}
    for found in candidates:
        tool = next((t for t in surface.tools if t.name == found.tool), None)
        if tool is None:
            continue
        declared = tool.input_schema.get("properties") or {}
        required = tool.input_schema.get("required") or []
        return Card(
            rule=found.rule,
            title=titles[found.rule],
            severity=found.severity,
            tool=tool.name,
            description=tool.description,
            parameters=tuple(str(name) for name in declared),
            required=tuple(str(name) for name in required),
            fix=fix_sentence(found.fix),
        )
    return None


def _r9_sentence(server: str, tools: int, k: int) -> str | None:
    """The tool's own wording for "k of the server's tools look like writes with no confirmation
    step" (`WORDING["R9"]` of vetlayer.summary, in its three forms)."""
    if not k:
        return None
    row = WORDING[CARD_RULE]
    if tools == 1:
        return row.lead_only.format(S=server[:1].upper() + server[1:])
    template = row.lead_one if k == 1 else row.lead
    return template.format(K=number_word(k).capitalize(), s=server, N=number_word(tools))


def load_example(path: Path = EXAMPLE_FILE) -> Example:
    surface = load_file(path)
    report = build_report(surface, run(surface))
    results = {
        rule.id: _result(rule.id, [f for f in report.findings if f.rule == rule.id])
        for rule in RULES
    }
    r9_tools = len({f.tool for f in report.findings if f.rule == CARD_RULE and f.tool})
    return Example(
        report=report,
        server=report.server or "",
        tools=report.summary.tools,
        critical=report.summary.critical,
        warning=report.summary.warning,
        r9_tools=r9_tools,
        r9_sentence=_r9_sentence(report.server or "", report.summary.tools, r9_tools),
        results=results,
        card=_card(surface, report),
    )
