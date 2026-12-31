"""Markdown rendering, the rules page text and posts."""

import datetime
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt

SLUG = re.compile(r"[a-z0-9-]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
FRONT_MATTER_KEYS = ("title", "date")


class PostError(ValueError):
    """A post file that cannot be loaded. The message names the file."""


def _markdown() -> MarkdownIt:
    """CommonMark plus tables, with raw HTML turned off (it is escaped, not passed through)."""
    return MarkdownIt("commonmark", {"html": False}).enable("table")


# Code and tables scroll sideways inside their own box when they are wider than the text, so the
# box takes keyboard focus and has a name. Raw HTML in a post is escaped, so these tags in the
# rendered text are always the renderer's own, never a post's words.
RENDERED_TAGS = (
    ("<pre>", '<pre tabindex="0" role="group" aria-label="Code">'),
    ("<table>", '<div class="tscroll" tabindex="0" role="group" aria-label="Table">\n<table>'),
    ("</table>", "</table>\n</div>"),
    ("<th ", '<th scope="col" '),  # one with an alignment; before the next line, which adds a space
    ("<th>", '<th scope="col">'),
)


def render_markdown(text: str) -> str:
    html = _markdown().render(text)
    for tag, ours in RENDERED_TAGS:
        html = html.replace(tag, ours)
    return html


SEVERITIES = ("critical", "warning", "info")
CHECKED_FROM = ("a tool list", "two tool lists", "a recorded session", "your playbooks")
NOT_BUILT = "When it fires, once the check is built"  # the page shows this label, these words
RULE_KEYS = {
    "When it fires": "fires",
    NOT_BUILT: "fires",
    "Severity": "severities",
    "Checked from": "checked_from",
}
AFTER_THE_RULES = "---"
RULE_LINE = re.compile(r"\*\*R(\d+)\. (.*?)\.\*\*(?: (.+))?")
BULLET = re.compile(r"- ([^:]+):(?: (.*))?")


class RulesError(ValueError):
    """A rules file that cannot be loaded. The message names the line or the rule."""


@dataclass(frozen=True)
class RuleText:
    id: str
    title: str
    principle: str
    fires: str | None
    severities: tuple[str, ...]
    checked_from: str
    built: bool  # False when `fires` says what a check will do that does not exist yet

    @property
    def fires_label(self) -> str:
        """What the page puts before the sentence: nothing for a check that exists."""
        return "" if self.built else f"{NOT_BUILT}: "


@dataclass(frozen=True)
class Group:
    name: str
    rules: tuple[RuleText, ...]

    @property
    def span(self) -> str:
        """ "R1 to R4", "R13 and R14" (two rules), or the one id."""
        first, last = self.rules[0].id, self.rules[-1].id
        if len(self.rules) == 1:
            return first
        return f"{first} and {last}" if len(self.rules) == 2 else f"{first} to {last}"


@dataclass(frozen=True)
class RulesPage:
    title: str
    lead: str
    groups: tuple[Group, ...]
    after: str  # Markdown: the one section after the rules, or ""

    @property
    def after_html(self) -> str:
        return render_markdown(self.after)

    @property
    def after_id(self) -> str:
        """The section's anchor, made from its heading: "the-life-of-a-tool"."""
        heading = self.after.split("\n", 1)[0]
        return "-".join(re.findall(r"[a-z0-9]+", heading.lower()))


def _finish_rule(draft: dict[str, Any]) -> RuleText:
    rid = draft["id"]
    for key, label in (("severities", "Severity"), ("checked_from", "Checked from")):
        if key not in draft:
            raise RulesError(f"{rid}: missing '{label}' (rule starts at line {draft['line']})")
    if not draft["title"].strip():
        raise RulesError(f"{rid}: the title is empty (line {draft['line']})")
    if not draft["principle"]:
        raise RulesError(f"{rid}: no principle sentence after the title (line {draft['line']})")
    if draft.get("checked_from") == "a tool list" and not ("fires" in draft and draft["built"]):
        raise RulesError(
            f"{rid}: checked from a tool list, so it needs a 'When it fires' line "
            f"(rule starts at line {draft['line']})"
        )
    return RuleText(
        id=rid,
        title=draft["title"],
        principle=draft["principle"],
        fires=draft.get("fires"),
        severities=draft["severities"],
        checked_from=draft["checked_from"],
        built=draft["built"],
    )


def load_rules(text: str) -> RulesPage:
    """Read the rules page: `# title`, one lead line, then `## group`s of rules.

    A rule is `**R<n>. Title.** Principle.` and up to three `- Key: value` lines (When it
    fires, Severity, Checked from). Everything else is an error. Plain text only: the page
    escapes every field. A `---` line ends the rules: what follows is Markdown, one section
    with one `## ` heading, and is no part of a rule.
    """
    after = ""
    lines = text.splitlines()
    if AFTER_THE_RULES in lines:
        end = lines.index(AFTER_THE_RULES)
        after = "\n".join(lines[end + 1 :]).strip()
        lines = lines[:end]
        if not after:
            raise RulesError(f"line {end + 1}: there is nothing after the '---' line")
        if not re.match(r"## +\S", after):
            raise RulesError(f"line {end + 1}: what follows '---' must start with a '## ' heading")
        for number, line in enumerate(text.splitlines()[end + 1 :], start=end + 2):
            if RULE_LINE.match(line):
                raise RulesError(f"line {number}: a rule after the '---' line that ends the rules")
            if re.match(r"##? ", line) and line.strip() != after.split("\n", 1)[0].strip():
                raise RulesError(f"line {number}: what follows '---' has one '## ' heading")
    title: str | None = None
    lead: str | None = None
    groups: list[tuple[str, list[RuleText]]] = []
    draft: dict[str, Any] | None = None
    seen: set[str] = set()
    last = 0

    def close() -> None:
        nonlocal draft
        if draft is not None:
            groups[-1][1].append(_finish_rule(draft))
            draft = None

    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        if line.startswith("# "):
            if title is not None or number != 1:
                raise RulesError(f"line {number}: the one '# ' title must be the first line")
            title = line[2:].strip()
        elif title is None:
            raise RulesError(f"line {number}: the file must start with a '# ' title (line 1)")
        elif line.startswith("## "):
            close()
            if lead is None:
                raise RulesError(f"line {number}: the lead sentence is missing before the groups")
            name = line[3:].strip()
            if name == "":
                raise RulesError(f"line {number}: a group needs a name")
            if any(name == other for other, _ in groups):
                raise RulesError(f"line {number}: group {name!r} appears twice")
            groups.append((name, []))
        elif line.startswith("**"):
            close()
            match = RULE_LINE.fullmatch(line)
            if match is None:
                raise RulesError(f"line {number}: not a rule line: {line[:40]!r}")
            rid = f"R{int(match.group(1))}"
            if match.group(1) != str(int(match.group(1))):
                raise RulesError(f"line {number}: R{match.group(1)} must be written {rid}")
            if not groups:
                raise RulesError(f"line {number}: {rid} is outside a group")
            if rid in seen:
                raise RulesError(f"line {number}: duplicate rule {rid}")
            if int(match.group(1)) != last + 1:
                raise RulesError(f"line {number}: {rid} is out of order, expected R{last + 1}")
            seen.add(rid)
            last += 1
            draft = {
                "id": rid,
                "title": match.group(2),
                "principle": match.group(3) or "",
                "line": number,
                "built": True,
            }
        elif line.startswith("- "):
            match = BULLET.fullmatch(line)
            if draft is None or match is None:
                raise RulesError(f"line {number}: a '- Key: value' line must follow a rule")
            key, value = match.group(1), (match.group(2) or "").strip()
            if key not in RULE_KEYS:
                raise RulesError(f"line {number}: {draft['id']}: unknown key {key!r}")
            field = RULE_KEYS[key]
            if field in draft:
                raise RulesError(f"line {number}: {draft['id']}: {key!r} appears twice")
            if value == "":
                raise RulesError(f"line {number}: {draft['id']}: {key!r} is empty")
            if field == "severities":
                levels = tuple(s.strip() for s in value.split(","))
                for index, level in enumerate(levels):
                    if level not in SEVERITIES:
                        raise RulesError(
                            f"line {number}: {draft['id']}: unknown severity {level!r}"
                        )
                    if level in levels[:index]:
                        raise RulesError(
                            f"line {number}: {draft['id']}: severity {level!r} appears twice"
                        )
                draft[field] = levels
            elif field == "checked_from" and value not in CHECKED_FROM:
                raise RulesError(f"line {number}: {draft['id']}: unknown 'Checked from' {value!r}")
            else:
                draft[field] = value
                if key == NOT_BUILT:
                    draft["built"] = False
        elif lead is None and not groups:
            lead = line.strip()
        else:
            raise RulesError(f"line {number}: unexpected text: {line[:40]!r}")
    close()
    if title is None:
        raise RulesError("line 1: the file must start with a '# ' title")
    if lead is None:
        raise RulesError("the lead sentence is missing after the title")
    if not groups:
        raise RulesError("the file has no groups: add a '## ' group of rules")
    for name, rules in groups:
        if not rules:
            raise RulesError(f"group {name!r} has no rules")
    return RulesPage(title, lead, tuple(Group(n, tuple(r)) for n, r in groups), after)


DESCRIPTION_LIMIT = 200


class _FirstParagraph(HTMLParser):
    """The text of the first <p> in rendered Markdown, tags dropped, entities decoded."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text = ""
        self._depth = 0
        self.done = False

    def handle_starttag(self, tag, attrs):
        if tag == "p" and not self.done:
            self._depth += 1

    def handle_endtag(self, tag):
        if tag == "p" and self._depth:
            self._depth -= 1
            self.done = True

    def handle_data(self, data):
        if self._depth and not self.done:
            self.text += data


def preview_description(html: str, limit: int = DESCRIPTION_LIMIT) -> str:
    """A post's first paragraph as plain text, cut at a word end so that the result, with its
    "…", is at most `limit` characters. "" when the post has no paragraph."""
    parser = _FirstParagraph()
    parser.feed(html)
    text = " ".join(parser.text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if text[limit - 1] != " ":  # the cut falls inside a word: drop that word
        cut = cut.rpartition(" ")[0] or cut
    return cut.rstrip() + "…"


@dataclass(frozen=True)
class Post:
    slug: str
    title: str
    date: datetime.date
    html: str

    @property
    def description(self) -> str:
        return preview_description(self.html)


def parse_front_matter(text: str, name: str) -> tuple[dict[str, object], str]:
    """Split `---` / `title: ...` / `date: YYYY-MM-DD` / `---` from the body. Hand parsed."""
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise PostError(f"{name}: front matter must start with a --- line")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise PostError(f"{name}: front matter is not closed with a --- line") from None
    raw: dict[str, str] = {}
    for line in lines[1:end]:
        key, sep, value = line.partition(":")
        if not sep:
            raise PostError(f"{name}: front matter line has no colon: {line!r}")
        key, value = key.strip(), value.strip()
        if key not in FRONT_MATTER_KEYS:
            raise PostError(f"{name}: unknown front matter key {key!r}")
        if key in raw:
            raise PostError(f"{name}: front matter key {key!r} appears twice")
        raw[key] = value
    for key in FRONT_MATTER_KEYS:
        if not raw.get(key):
            raise PostError(f"{name}: front matter needs a non-empty {key}")
    if not DATE.fullmatch(raw["date"]):
        raise PostError(f"{name}: date must be YYYY-MM-DD, got {raw['date']!r}")
    try:
        date = datetime.date.fromisoformat(raw["date"])
    except ValueError:
        raise PostError(f"{name}: not a real date: {raw['date']!r}") from None
    body = "\n".join(lines[end + 1 :]) + "\n"
    return {"title": raw["title"], "date": date}, body


def load_posts(posts_dir: Path) -> list[Post]:
    """Every post in the folder, newest first. Raises PostError naming a bad file."""
    if not posts_dir.is_dir():
        return []
    posts = []
    for path in posts_dir.glob("*.md"):
        if not path.is_file():
            continue
        if not SLUG.fullmatch(path.stem):
            raise PostError(f"{path.name}: file name must match [a-z0-9-]+.md")
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"), path.name)
        posts.append(Post(path.stem, str(meta["title"]), meta["date"], render_markdown(body)))  # type: ignore[arg-type]
    return sorted(posts, key=lambda p: (-p.date.toordinal(), p.slug))
