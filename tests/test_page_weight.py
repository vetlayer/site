"""A budget for what a page costs: the bytes of every page, and of a first visit (the page, the
stylesheet, the script, the favicon and every font the stylesheet can load). The numbers are a
little above what was measured on the branch where this test was written (10 to 20 percent), so
that a page that grows by a fifth, or a file nobody meant to load, fails here and is looked at.

The app does not compress its answers (no GZip middleware, none in fly.toml), so the "gzip"
figures are what a compressing proxy would send, worked out with zlib at level 9. Fonts are woff2
already and are counted at their file size in both."""

import gzip
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from tests.all_pages import Served, build_all

STATIC = Path(__file__).resolve().parent.parent / "vetlayer_site" / "static"
FONTS = sorted(p.name for p in (STATIC / "fonts").glob("*.woff2"))
PREVIEW = "/static/preview.png"

# The files a page may load, and nothing else.
ALLOWED = {
    "/static/site.css",
    "/static/site.js",
    "/static/favicon.svg",
    *(f"/static/fonts/{name}" for name in FONTS),
}

# Per file, raw bytes (measured: js 4 549, favicon 275, each font 10 to 12.7 kB).
FILE_BUDGET = {
    "/static/site.css": 41_000,  # measured at the tip of launch/print (about 35 400) plus 15 percent
    "/static/site.js": 5_200,  # it does two small things; 15 percent
    "/static/favicon.svg": 320,  # the two bars on a square
}
FONT_BUDGET_EACH = 14_500  # the largest of the six is 12 732 bytes; 14 percent
MAX_FONT_FILES = {"next": 4, "mono": 2}
# Everything a first visit fetches besides the page: the three files and all six fonts.
FIRST_VISIT_RAW = (
    168_000  # the largest page, at the tip of launch/print (about 146 100); 15 percent
)
FIRST_VISIT_GZIP = 97_000  # the largest, at the same tip, is about 85 400; 14 percent

# Per page: (raw bytes of HTML, gzip bytes of HTML, why this much).
HTML_BUDGET = {
    "home": (13_500, 4_400, "the form, five sections and the fifteen rules; 15 percent"),
    "home-refused": (13_800, 4_500, "the home page and one error sentence"),
    "rules": (26_800, 4_900, "fifteen rules with their cards and the life of a tool; 15 percent"),
    "example": (40_500, 5_700, "the bike shop report: 9 tools, 26 findings, all closed rows"),
    "report-bikeshop": (
        41_000,
        5_900,
        "the same report, stored; the one stored report with a budget",
    ),
    "home-header-error": (13_700, 4_450, "the home page and a header-field error sentence"),
    "lint-429": (13_700, 4_450, "the home page and the one-run-a-minute sentence"),
    "email-429": (3_000, 1_150, "a short page"),
    "posts-empty": (2_900, 1_050, "a short page"),
    "503": (3_000, 1_150, "a short page"),
    "scorecard": (8_800, 2_950, "three tables of counts and four sentences; 15 percent"),
    "privacy": (4_500, 1_800, "four short sections of text; 15 percent"),
    "posts": (3_000, 1_100, "a short list"),
    "post": (2_850, 1_100, "the page around a short post; a long post adds its own text"),
    "post-long": (
        7_600,
        2_700,
        "a made-up post with headings, lists, code and a table; 15 percent",
    ),
    "report-clean": (10_800, 3_200, "a report with nothing found: the fourteen tiles"),
    "report-gone": (4_200, 1_600, "a short page and the form"),
    "could-not-lint": (4_200, 1_650, "a short page and the form"),
    "no-report": (4_400, 1_700, "a short page, a command and the form"),
    "thanks": (3_000, 1_150, "a short page"),
    "email-refused": (3_000, 1_150, "a short page"),
    "404": (3_000, 1_150, "a short page"),
    "405": (3_000, 1_150, "a short page"),
    "500": (3_000, 1_150, "a short page"),
}
# Pages with no budget of their own: a hostile report is made-up text of arbitrary length; the
# size of a stored report is limited by MAX_PAGE_BYTES (2 MiB), and the test of that is elsewhere.
UNBUDGETED = {"report-hostile"}


def gz(data: bytes) -> int:
    return len(gzip.compress(data, 9))


def file_bytes(path: str) -> bytes:
    return (STATIC / path.removeprefix("/static/")).read_bytes()


def first_visit(page_bytes: bytes) -> tuple[int, int]:
    """(raw, gzip) bytes of the page and the three files and the six fonts."""
    raw = len(page_bytes)
    zipped = gz(page_bytes)
    for path in ALLOWED:
        data = file_bytes(path)
        raw += len(data)
        zipped += len(data) if path.endswith(".woff2") else gz(data)
    return raw, zipped


# ---------------------------------------------------------------- what a page loads


class Loads(HTMLParser):
    """Every address the page makes a browser fetch (not links to other pages, not meta tags)."""

    def __init__(self):
        super().__init__()
        self.loaded: list[str] = []
        self.inline_url: list[str] = []
        self._style = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        # A <link> with an itemprop and no rel is a statement (microdata), not a file to fetch.
        states = "itemprop" in a and "rel" not in a
        if tag == "link" and a.get("href") and not states:
            self.loaded.append(a["href"])
        if tag in {
            "script",
            "img",
            "source",
            "iframe",
            "embed",
            "video",
            "audio",
            "track",
            "input",
        }:
            if a.get("src"):
                self.loaded.append(a["src"])
        if tag == "img" and a.get("srcset"):
            self.loaded += [part.split()[0] for part in a["srcset"].split(",") if part.strip()]
        if tag == "object" and a.get("data"):
            self.loaded.append(a["data"])
        if tag == "video" and a.get("poster"):
            self.loaded.append(a["poster"])
        if tag in {"use", "image"}:
            href = a.get("href") or a.get("xlink:href") or ""
            if href and not href.startswith("#"):
                self.loaded.append(href)
        if "style" in a and "url(" in a["style"]:
            self.inline_url.append(a["style"])
        self._style = tag == "style"

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag == "style":
            self._style = False

    def handle_data(self, data):
        if self._style and "url(" in data:
            self.inline_url.append(data)


def test_only_a_link_that_states_and_does_not_load_is_left_out():
    url = "https://vetlayer.dev"
    assert loads(f'<link itemprop="url" href="{url}">').loaded == []
    for tag in (
        f'<link href="{url}">',
        f'<link rel="stylesheet" href="{url}">',
        f'<link rel="preload" itemprop="url" href="{url}">',
    ):
        assert loads(tag).loaded == [url], tag


def loads(html: str) -> Loads:
    p = Loads()
    p.feed(html)
    return p


def stray(html: str) -> list[str]:
    """What the page loads that is not in the list, or loads through inline CSS."""
    p = loads(html)
    return sorted({x for x in p.loaded if x not in ALLOWED}) + p.inline_url


def css_urls(css: str) -> list[str]:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [m.strip("'\" ") for m in re.findall(r"url\(([^)]*)\)", css)]


def over_budget(name: str, html: str) -> list[str]:
    raw_budget, gz_budget, _ = HTML_BUDGET[name]
    data = html.encode()
    out = []
    if len(data) > raw_budget:
        out.append(f"{name}: {len(data)} bytes of HTML, budget {raw_budget}")
    if gz(data) > gz_budget:
        out.append(f"{name}: {gz(data)} bytes gzipped, budget {gz_budget}")
    raw, zipped = first_visit(data)
    if raw > FIRST_VISIT_RAW:
        out.append(f"{name}: first visit {raw} bytes, budget {FIRST_VISIT_RAW}")
    if zipped > FIRST_VISIT_GZIP:
        out.append(f"{name}: first visit {zipped} bytes gzipped, budget {FIRST_VISIT_GZIP}")
    return out


@pytest.fixture(scope="module")
def pages(tmp_path_factory) -> dict[str, Served]:
    return build_all(tmp_path_factory.mktemp("pages"))


# ---------------------------------------------------------------- the real pages


def test_every_page_has_a_budget_or_a_reason_not_to(pages):
    assert set(pages) == set(HTML_BUDGET) | UNBUDGETED
    assert all(len(why) > 10 for _, _, why in HTML_BUDGET.values())


@pytest.mark.parametrize("name", sorted(HTML_BUDGET))
def test_a_page_stays_within_its_budget(pages, name):
    assert over_budget(name, pages[name].html) == []


@pytest.mark.parametrize("name", sorted(HTML_BUDGET))
def test_the_budget_is_not_loose(pages, name):
    """A budget more than 40 percent above the page is not a budget (the pages were measured at the tip
    of the last branch; a shorter page on an earlier branch must not fail)."""
    raw_budget, gz_budget, _ = HTML_BUDGET[name]
    data = pages[name].html.encode()
    assert raw_budget < len(data) * 1.4, (name, len(data))
    assert gz_budget < gz(data) * 1.4, (name, gz(data))


def test_the_files_stay_within_their_budgets():
    for path, budget in FILE_BUDGET.items():
        size = len(file_bytes(path))
        assert size <= budget, (path, size)
        assert budget < size * 1.3, (path, size)
    for name in FONTS:
        assert len(file_bytes(f"/static/fonts/{name}")) <= FONT_BUDGET_EACH, name


def test_the_budgets_add_up_to_the_first_visit_ceiling():
    assets = sum(FILE_BUDGET.values()) + FONT_BUDGET_EACH * 6
    biggest = max(raw for raw, _, _ in HTML_BUDGET.values())
    assert assets + biggest >= FIRST_VISIT_RAW * 0.95  # the ceiling is not roomier than its parts


def test_at_most_four_next_and_two_mono_font_files():
    next_files = [n for n in FONTS if n.startswith("atkinson-hyperlegible-next-")]
    mono_files = [n for n in FONTS if n.startswith("atkinson-hyperlegible-mono-")]
    assert len(next_files) <= MAX_FONT_FILES["next"]
    assert len(mono_files) <= MAX_FONT_FILES["mono"]
    assert len(next_files) + len(mono_files) == len(FONTS)


def test_the_stylesheet_loads_only_the_fonts_and_nothing_else():
    css = (STATIC / "site.css").read_text()
    urls = css_urls(css)
    assert sorted(urls) == sorted(f"/static/fonts/{n}" for n in FONTS)
    code = re.sub(r"/\*.*?\*/", "", css, flags=re.S)  # a comment may name an address
    assert "@import" not in code
    assert not re.search(r"https?:|//", code)


def test_the_script_names_no_file_to_load():
    js = (STATIC / "site.js").read_text()
    assert "preview.png" not in js and "/static/" not in js
    assert not re.search(r"\b(fetch|XMLHttpRequest|import|Image)\b\s*\(", js)


@pytest.mark.parametrize("name", sorted(HTML_BUDGET) + sorted(UNBUDGETED))
def test_no_page_loads_a_file_that_is_not_in_the_list(pages, name):
    assert stray(pages[name].html) == []
    assert PREVIEW not in loads(pages[name].html).loaded


def test_every_page_loads_the_stylesheet_the_script_and_the_favicon(pages):
    for name, page in pages.items():
        assert sorted(loads(page.html).loaded) == [
            "/static/favicon.svg",
            "/static/site.css",
            "/static/site.js",
        ], name


def test_the_files_the_pages_may_load_are_served(client):
    for path in sorted(ALLOWED):
        r = client.get(path)
        assert r.status_code == 200, path
        assert len(r.content) == len(file_bytes(path)), path


def test_the_preview_picture_is_only_named_by_the_meta_tags(pages):
    for name, page in pages.items():
        assert PREVIEW not in loads(page.html).loaded, name
        for line in page.html.splitlines():
            if PREVIEW in line or "preview.png" in line:
                assert 'property="og:image"' in line, (name, line)


# ---------------------------------------------------------------- each check sees a broken page

GOOD = (
    '<html><head><link rel="icon" href="/static/favicon.svg">'
    '<link rel="stylesheet" href="/static/site.css"><script src="/static/site.js" defer></script>'
    '<meta property="og:image" content="https://vetlayer.dev/static/preview.png"></head>'
    "<body>x</body></html>"
)


def test_the_good_page_is_clean():
    assert stray(GOOD) == []


@pytest.mark.parametrize(
    "broken",
    [
        GOOD.replace("<body>", f'<body><img src="{PREVIEW}" alt="">'),
        GOOD.replace("<body>", f'<body><link rel="preload" href="{PREVIEW}">'),
        GOOD.replace("<body>", '<body><img src="/static/other.png" alt="">'),
        GOOD.replace("<body>", '<body><script src="https://cdn.example/x.js"></script>'),
        GOOD.replace("<body>", '<body><link rel="stylesheet" href="/static/extra.css">'),
        GOOD.replace("<body>", "<body><style>a { background: url(/static/x.png) }</style>"),
        GOOD.replace("<body>", '<body><p style="background:url(/x.png)">'),
        GOOD.replace("<body>", '<body><img srcset="/a.png 1x, /b.png 2x" alt="">'),
        GOOD.replace("<body>", '<body><svg><use href="/static/sprite.svg#a"/></svg>'),
        GOOD.replace("<body>", '<body><iframe src="/elsewhere"></iframe>'),
    ],
)
def test_a_stray_load_is_seen(broken):
    assert stray(broken) != []


def test_a_page_that_grows_a_fifth_is_over_its_budget(pages):
    for name in ("home", "example", "404", "report-bikeshop"):
        fat = pages[name].html + "<!--" + "x" * int(len(pages[name].html) * 0.2) + "-->"
        assert over_budget(name, fat), name


def test_a_page_with_random_padding_is_over_the_gzip_budget_too(pages):
    import random

    rng = random.Random(1)
    junk = "".join(rng.choice("abcdefghij") for _ in range(6000))
    assert any("gzipped" in p for p in over_budget("404", pages["404"].html + junk))


def test_a_seventh_font_or_a_bigger_stylesheet_is_seen():
    names = [*FONTS, "atkinson-hyperlegible-next-latin-300-normal.woff2"]
    assert len([n for n in names if n.startswith("atkinson-hyperlegible-next-")]) > 4
    assert len(file_bytes("/static/site.css")) + 9000 > FILE_BUDGET["/static/site.css"], (
        "9 kB more css would break the css budget"
    )
    assert css_urls('a { background: url("/static/x.png"); }') == ["/static/x.png"]
