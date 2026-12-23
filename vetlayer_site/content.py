"""Markdown rendering, the rules page anchors and posts."""

import datetime
import re
from dataclasses import dataclass
from pathlib import Path

from markdown_it import MarkdownIt

SLUG = re.compile(r"[a-z0-9-]+")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
RULE_LABEL = re.compile(r"R(\d+)\.")
FRONT_MATTER_KEYS = ("title", "date")


class PostError(ValueError):
    """A post file that cannot be loaded. The message names the file."""


def _markdown() -> MarkdownIt:
    """CommonMark plus tables, with raw HTML turned off (it is escaped, not passed through)."""
    return MarkdownIt("commonmark", {"html": False}).enable("table")


def render_markdown(text: str) -> str:
    return _markdown().render(text)


def render_rules(text: str) -> str:
    """Render the rules page. A top-level paragraph that starts with bold `R<digits>.`
    gets the id `r<digits>`, so `/rules#r9` resolves."""
    md = _markdown()
    tokens = md.parse(text)
    for i, token in enumerate(tokens):
        if token.type != "paragraph_open" or token.level != 0:
            continue
        # The parser may emit an empty text token before the first emphasis; ignore those.
        children = [c for c in tokens[i + 1].children or [] if c.type != "text" or c.content]
        if len(children) < 3 or children[0].type != "strong_open":
            continue
        if children[1].type != "text" or children[2].type != "strong_close":
            continue
        match = RULE_LABEL.match(children[1].content)
        if match:
            token.attrSet("id", f"r{match.group(1)}")
    return md.renderer.render(tokens, md.options, {})


@dataclass(frozen=True)
class Post:
    slug: str
    title: str
    date: datetime.date
    html: str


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
