"""An automated accessibility check of every page, on the served HTML, with the standard
library's HTMLParser. Contrast and the focus ring are in test_design.py and are not repeated."""

import re
from html.parser import HTMLParser

import pytest

from tests.all_pages import Served, build_all

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}

# What the pages may carry of ARIA, and nothing else. A value of None is any non-empty text;
# a set is the only values allowed; "ids" is a list of ids that must exist on the page.
ARIA_ALLOWED = {
    "aria-hidden": {"true"},
    "aria-label": None,
    "aria-current": {"page"},
    "aria-invalid": {"true"},
    "aria-describedby": "ids",
    "aria-labelledby": "ids",
    "aria-controls": "ids",
}
ROLES_ALLOWED = {"list", "listitem", "radiogroup", "alert"}

# (check, page name) -> the reason a page may fail that check. A fault in the pinned linter's own
# markup goes here and nowhere else is silenced.
_LINTER_TH = (
    "the tool table inside report_sections() of the pinned linter writes <th> with no scope "
    "(vetlayer/render.py); the site cannot change it without changing the linter's markup"
)
EXCEPTIONS: dict[tuple[str, str], str] = {
    ("table-headers", "example"): _LINTER_TH,
    ("table-headers", "report-bikeshop"): _LINTER_TH,
    ("table-headers", "report-hostile"): _LINTER_TH,
}


class El:
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children: list[El] = []
        self.text: list[str] = []  # text and child elements, in order, for names

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def hidden(self) -> bool:
        el = self
        while el:
            if el.attrs.get("aria-hidden") == "true" or "hidden" in el.attrs:
                return True
            el = el.parent
        return False

    def name_text(self) -> str:
        """Text a screen reader would read inside: aria-hidden parts left out, img alt kept."""
        out = []
        for part in self.text:
            if isinstance(part, str):
                out.append(part)
            elif part.attrs.get("aria-hidden") == "true":
                continue
            elif part.tag == "img":
                out.append(part.attrs.get("alt") or "")
            elif part.attrs.get("aria-label"):
                out.append(part.attrs["aria-label"])
            else:
                out.append(part.name_text())
        return " ".join("".join(out).split())

    def ancestors(self):
        el = self.parent
        while el:
            yield el
            el = el.parent


class Tree(HTMLParser):
    def __init__(self):
        super().__init__()
        self.root = El("#root", [], None)
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        el = El(tag, attrs, self.cur)
        self.cur.children.append(el)
        self.cur.text.append(el)
        if tag not in VOID:
            self.cur = el

    def handle_startendtag(self, tag, attrs):
        el = El(tag, attrs, self.cur)
        self.cur.children.append(el)
        self.cur.text.append(el)

    def handle_endtag(self, tag):
        el = self.cur
        while el and el.tag != tag:
            el = el.parent
        if el and el.parent:
            self.cur = el.parent

    def handle_data(self, data):
        self.cur.text.append(data)


def tree(html: str) -> El:
    t = Tree()
    t.feed(html)
    t.close()
    return t.root


def find(root: El, tag: str):
    return [e for e in root.walk() if e.tag == tag]


# ---------------------------------------------------------------- the checks; each returns problems


def check_document(root):
    out = []
    htmls = find(root, "html")
    if len(htmls) != 1 or not htmls[0].attrs.get("lang", "").strip():
        out.append("html has no lang")
    titles = find(root, "title")
    if len(titles) != 1 or not titles[0].name_text():
        out.append("not exactly one non-empty title")
    if len(find(root, "h1")) != 1:
        out.append(f"{len(find(root, 'h1'))} h1")
    if len(find(root, "main")) != 1:
        out.append(f"{len(find(root, 'main'))} main")
    ids = {e.attrs["id"] for e in root.walk() if "id" in e.attrs}
    for a in find(root, "a"):
        if re.search(r"\bskip\b", a.name_text(), re.I):
            if a.attrs.get("href", "")[:1] != "#" or a.attrs["href"][1:] not in ids:
                out.append("a skip link reaches nothing")
    return out


def check_headings(root):
    out, last = [], 0
    for e in root.walk():
        m = re.fullmatch(r"h([1-6])", e.tag)
        if not m:
            continue
        level = int(m[1])
        if not e.name_text():
            out.append(f"empty {e.tag}")
        if level > last + 1:
            out.append(f"heading jumps from h{last} to h{level}: {e.name_text()[:40]!r}")
        last = level
    return out


def check_ids(root):
    out, seen = [], set()
    ids = [e.attrs["id"] for e in root.walk() if "id" in e.attrs]
    for i in ids:
        if i in seen:
            out.append(f"duplicate id {i!r}")
        seen.add(i)
    for e in root.walk():
        refs = []
        if e.tag == "label" and "for" in e.attrs:
            refs.append(e.attrs["for"])
        for attr in ("aria-labelledby", "aria-describedby", "aria-controls"):
            refs += e.attrs.get(attr, "").split()
        href = e.attrs.get("href", "")
        if e.tag in {"a", "use"} and href.startswith("#") and len(href) > 1:
            refs.append(href[1:])
        for r in refs:
            if r not in seen:
                out.append(f"<{e.tag}> names id {r!r}, which is not on the page")
    return out


def labelled(e, root, labels_for) -> bool:
    if e.attrs.get("aria-label", "").strip():
        return True
    if any(
        (t := root_ids(root).get(i)) is not None and t.name_text()
        for i in e.attrs.get("aria-labelledby", "").split()
    ):
        return True
    if e.attrs.get("id") in labels_for:
        return True
    return any(a.tag == "label" and a.name_text() for a in e.ancestors())


_ID_CACHE: dict[int, dict] = {}


def root_ids(root):
    if id(root) not in _ID_CACHE:
        _ID_CACHE[id(root)] = {e.attrs["id"]: e for e in root.walk() if "id" in e.attrs}
    return _ID_CACHE[id(root)]


def check_forms(root):
    out = []
    labels_for = {l.attrs["for"] for l in find(root, "label") if "for" in l.attrs and l.name_text()}  # noqa: E741
    controls = [e for e in root.walk() if e.tag in {"input", "select", "textarea"}]
    for e in controls:
        kind = e.attrs.get("type", "text").lower()
        if e.tag == "input" and kind in {"hidden", "submit", "button", "image", "reset"}:
            continue
        if not labelled(e, root, labels_for):
            out.append(f"<{e.tag} name={e.attrs.get('name')!r}> has no label")
    for e in controls:
        if e.tag == "input" and e.attrs.get("type") == "radio":
            for a in e.ancestors():
                if a.tag == "fieldset" and any(
                    c.tag == "legend" and c.name_text() for c in a.children
                ):
                    break
                if a.attrs.get("role") == "radiogroup" and (
                    a.attrs.get("aria-label", "").strip() or a.attrs.get("aria-labelledby")
                ):
                    break
            else:
                out.append(f"radio {e.attrs.get('name')!r} is in no named group")
    for e in root.walk():
        if "err" in e.attrs.get("class", "").split():
            ids = {i for c in root.walk() for i in c.attrs.get("aria-describedby", "").split()}
            if e.attrs.get("role") not in {"alert", "status"} and e.attrs.get("id") not in ids:
                out.append("an error message is tied to no field and is not a live region")
    for e in root.walk():
        if e.attrs.get("aria-invalid") == "true" and not e.attrs.get("aria-describedby"):
            out.append("an invalid field names no message")
    return out


def check_names(root):
    out = []
    for e in root.walk():
        if e.tag in {"a", "button"} or e.attrs.get("role") == "button":
            if e.tag == "a" and "href" not in e.attrs:
                continue
            named = (
                e.name_text()
                or e.attrs.get("aria-label", "").strip()
                or any(
                    (t := root_ids(root).get(i)) is not None and t.name_text()
                    for i in e.attrs.get("aria-labelledby", "").split()
                )
            )
            if not named:
                out.append(f"a <{e.tag} href={e.attrs.get('href')!r}> has no name")
        if e.tag == "img" and "alt" not in e.attrs:
            out.append("an img has no alt")
        if e.tag == "svg" and not e.hidden():
            if not (e.attrs.get("aria-label") or e.attrs.get("aria-labelledby") or e.name_text()):
                out.append("an svg is neither hidden nor named")
    return out


def check_table_headers(root):
    out = []
    for t in find(root, "table"):
        ths = [e for e in t.walk() if e.tag == "th"]
        if not ths:
            out.append("a table has no th")
        for th in ths:
            if th.attrs.get("scope") not in {"col", "row", "colgroup", "rowgroup"}:
                out.append(f"a th has no scope: {th.name_text()[:30]!r}")
            if not (th.name_text() or th.attrs.get("aria-label")):
                out.append("a th is empty")
    return out


def check_structure(root):
    out = []
    for lst in find(root, "ul") + find(root, "ol"):
        for c in lst.children:
            if c.tag not in {"li", "script", "template"}:
                out.append(f"<{c.tag}> sits directly in a <{lst.tag}>")
    for dl in find(root, "dl"):
        kids = []
        for c in dl.children:
            kids += [g.tag for g in c.children] if c.tag == "div" else [c.tag]
        if not kids or kids[0] != "dt" or kids[-1] != "dd" or set(kids) - {"dt", "dd"}:
            out.append("a dl is not made of dt then dd")
        for a, b in zip(kids, kids[1:], strict=False):
            if a == "dt" and b not in {"dd"}:
                out.append("a dt is not followed by a dd")
    for e in root.walk():
        ti = e.attrs.get("tabindex")
        if ti is not None and (not re.fullmatch(r"-?\d+", ti.strip()) or int(ti) > 0):
            out.append(f"tabindex={ti!r}")
    return out


def check_aria(root):
    out = []
    ids = {e.attrs["id"] for e in root.walk() if "id" in e.attrs}
    for e in root.walk():
        for attr, value in e.attrs.items():
            if attr == "role":
                if value not in ROLES_ALLOWED:
                    out.append(f"role={value!r} is not in the allowed list")
            elif attr.startswith("aria-"):
                rule = ARIA_ALLOWED.get(attr, "missing")
                if rule == "missing":
                    out.append(f"{attr} is not in the allowed list")
                elif rule == "ids":
                    if not value.split() or any(v not in ids for v in value.split()):
                        out.append(f"{attr}={value!r} names no id on the page")
                elif rule is None:
                    if not (value or "").strip():
                        out.append(f"{attr} is empty")
                elif value not in rule:
                    out.append(f"{attr}={value!r} is not in the allowed values")
    return out


def check_viewport(root):
    metas = [e for e in find(root, "meta") if e.attrs.get("name") == "viewport"]
    if len(metas) != 1:
        return ["not exactly one viewport meta"]
    content = metas[0].attrs.get("content", "").replace(" ", "").lower()
    out = []
    if re.search(r"user-scalable=(no|0)", content):
        out.append("viewport stops zooming (user-scalable)")
    m = re.search(r"maximum-scale=([\d.]+)", content)
    if m and float(m[1]) < 5:
        out.append("viewport limits zoom (maximum-scale)")
    return out


CHECKS = {
    "document": check_document,
    "headings": check_headings,
    "ids": check_ids,
    "forms": check_forms,
    "names": check_names,
    "table-headers": check_table_headers,
    "structure": check_structure,
    "aria": check_aria,
    "viewport": check_viewport,
}


@pytest.fixture(scope="module")
def pages(tmp_path_factory) -> dict[str, Served]:
    return build_all(tmp_path_factory.mktemp("pages"))


def test_the_page_list_is_every_kind_of_page(pages):
    assert set(pages) == {
        "home", "home-refused", "rules", "example", "posts", "post", "report-clean",
        "report-hostile", "report-bikeshop", "report-gone", "thanks", "email-refused", "404",
        "405", "could-not-lint", "no-report", "500",
    }  # fmt: skip


@pytest.mark.parametrize("check", sorted(CHECKS))
@pytest.mark.parametrize(
    "name",
    [
        "home", "home-refused", "rules", "example", "posts", "post", "report-clean",
        "report-hostile", "report-bikeshop", "report-gone", "thanks", "email-refused", "404",
        "405", "could-not-lint", "no-report", "500",
    ],
)  # fmt: skip
def test_every_page_passes_every_check(pages, name, check):
    problems = CHECKS[check](tree(pages[name].html))
    if (check, name) in EXCEPTIONS:
        assert EXCEPTIONS[(check, name)] and problems, "an exception that no longer fires"
        return
    assert not problems, "\n".join(sorted(set(problems)))


def test_each_exception_has_a_reason_and_names_a_real_page(pages):
    for (check, name), reason in EXCEPTIONS.items():
        assert check in CHECKS and name in pages and len(reason) > 20


# ---------------------------------------------------------------- each check must see a broken page

GOOD = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1"><title>T</title></head>'
    '<body><main><h1>One</h1><h2>Two</h2><label for="a">A</label><input id="a">'
    "<ul><li>x</li></ul></main></body></html>"
)

BROKEN = {
    "document": [
        GOOD.replace(' lang="en"', ""),
        GOOD.replace("<title>T</title>", "<title> </title>"),
        GOOD.replace("<h1>One</h1>", "<h1>One</h1><h1>Again</h1>"),
        GOOD.replace("<main>", "<div>").replace("</main>", "</div>"),
        GOOD.replace("<main>", '<a href="#nope">Skip to content</a><main>'),
    ],
    "headings": [GOOD.replace("<h2>", "<h3>").replace("</h2>", "</h3>"), GOOD + "<h4>x</h4>"],
    "ids": [
        GOOD.replace("<ul>", '<p id="a"></p><ul>'),
        GOOD.replace('for="a"', 'for="zz"'),
        GOOD.replace("<ul>", '<a href="#gone">x</a><ul>'),
        GOOD.replace('<input id="a">', '<input id="a" aria-describedby="nope">'),
    ],
    "forms": [
        GOOD.replace('<label for="a">A</label>', ""),
        GOOD.replace("<ul>", '<input type="radio" name="r"><ul>'),
        GOOD.replace("<ul>", '<p class="err">Bad</p><ul>'),
        GOOD.replace('<input id="a">', '<input id="a" aria-invalid="true">'),
    ],
    "names": [
        GOOD.replace("<ul>", '<a href="/x"></a><ul>'),
        GOOD.replace("<ul>", "<button></button><ul>"),
        GOOD.replace("<ul>", '<img src="/x.png"><ul>'),
        GOOD.replace("<ul>", '<svg viewBox="0 0 1 1"><rect/></svg><ul>'),
        GOOD.replace("<ul>", '<a href="/x"><svg aria-hidden="true"></svg></a><ul>'),
    ],
    "table-headers": [
        GOOD.replace("<ul>", "<table><tr><td>1</td></tr></table><ul>"),
        GOOD.replace("<ul>", "<table><tr><th>1</th></tr></table><ul>"),
        GOOD.replace("<ul>", '<table><tr><th scope="col"></th></tr></table><ul>'),
    ],
    "structure": [
        GOOD.replace("<li>x</li>", "<li>x</li><p>y</p>"),
        GOOD.replace("<ul>", "<dl><dd>x</dd></dl><ul>"),
        GOOD.replace("<ul>", "<dl><dt>x</dt></dl><ul>"),
        GOOD.replace("<ul>", '<div tabindex="3"></div><ul>'),
    ],
    "aria": [
        GOOD.replace("<ul>", '<div aria-live="polite"></div><ul>'),
        GOOD.replace("<ul>", '<div role="tablist"></div><ul>'),
        GOOD.replace("<ul>", '<div aria-hidden="false"></div><ul>'),
        GOOD.replace("<ul>", '<div aria-label=" "></div><ul>'),
        GOOD.replace("<ul>", '<div aria-controls="nope"></div><ul>'),
    ],
    "viewport": [
        GOOD.replace("initial-scale=1", "initial-scale=1, user-scalable=no"),
        GOOD.replace("initial-scale=1", "initial-scale=1, maximum-scale=1"),
        GOOD.replace('<meta name="viewport" content="width=device-width, initial-scale=1">', ""),
    ],
}


def test_the_good_page_passes_every_check():
    for name, check in CHECKS.items():
        assert check(tree(GOOD)) == [], name


@pytest.mark.parametrize(
    ("check", "i"), [(c, i) for c, pages_ in sorted(BROKEN.items()) for i in range(len(pages_))]
)
def test_each_check_fails_a_deliberately_broken_page(check, i):
    assert CHECKS[check](tree(BROKEN[check][i])), BROKEN[check][i]


def test_every_check_has_a_broken_page():
    assert set(BROKEN) == set(CHECKS)
