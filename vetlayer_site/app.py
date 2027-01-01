"""The FastAPI app: routes, error pages and middleware."""

import asyncio
import contextlib
import json
import math
import mimetypes
import re
import sqlite3
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader
from starlette.exceptions import HTTPException
from vetlayer.render import Report, report_sections, to_markdown

from vetlayer_site import guards, lint_child
from vetlayer_site.badge import render_badge, render_not_enabled
from vetlayer_site.content import RulesError, load_posts, load_rules
from vetlayer_site.counts import (
    LINT_NO_REPORT,
    LINT_REPORT,
    Counts,
    names_itself_a_program,
)
from vetlayer_site.example import EXAMPLE_FILE, load_example, number_word
from vetlayer_site.forms import FormError, read_form
from vetlayer_site.guards import Refused, parse_badge_host, parse_target
from vetlayer_site.limiter import SlidingWindowLimiter, client_key
from vetlayer_site.runner import (
    BUSY,
    DEFAULT_COMMAND,
    REPORT_TOO_LARGE,
    RunError,
    RunSlots,
    run_lint,
)
from vetlayer_site.scorecard import RULES as SCORECARD_RULES
from vetlayer_site.scorecard import grouped, load_scorecard, percent
from vetlayer_site.security import SecurityHeadersMiddleware, with_security_headers
from vetlayer_site.settings import Settings
from vetlayer_site.storage import TTL_SECONDS, ReportTooLarge, Storage, StoredReport, valid_email

PACKAGE_DIR = Path(__file__).resolve().parent

# The one absolute base of every link a preview reads. A constant: never taken from a request.
SITE_URL = "https://vetlayer.dev"
PREVIEW_IMAGE = f"{SITE_URL}/static/preview.png"
PREVIEW_ALT = (
    "The VetLayer mark, two bars, red over yellow, and the name VetLayer on deep green, "
    "over the line “Agents can’t ask what you meant.”"
)
# No count of rules here: a run checks a part of the fourteen, and the report page says which.
HOME_DESCRIPTION = (
    "VetLayer checks an MCP server's tool list against published design rules. "
    "Paste a URL. No tool is called."
)
RULES_DESCRIPTION = (
    "Fourteen design rules for MCP servers: how a tool list should be written for an agent, "
    "and when the linter fires."
)
PRIVACY_DESCRIPTION = "Privacy on this site, and how to reach us."
POSTS_DESCRIPTION = "Posts from VetLayer about tools for agents."
SCORECARD_DESCRIPTION = (
    "Totals from one run over the public MCP registry: what {lists} tool lists look like to "
    "the linter. No server is named."
)
REPORT_TITLE = "A VetLayer lint report"
REPORT_DESCRIPTION = (
    "One MCP server's tool list, checked against published design rules. The link is unlisted."
)
# What the pages with nothing of their own to say (errors, thanks, could-not-lint) give a preview.
GENERIC_PREVIEW = {"og_title": "VetLayer", "meta_description": HOME_DESCRIPTION}

ERROR_TITLES = {404: "Not found", 405: "Method not allowed", 500: "Something went wrong"}
ERROR_TEXT = {
    404: "There is no page here.",
    405: "That page does not accept this kind of request.",
    500: "The server hit an error. Nothing you entered was kept.",
}


ALLOWED_HEADERS = ("Authorization", "X-API-Key")
MAX_HEADER_VALUE = 4096
UPDATES_WINDOWS = ((10.0, 1), (3600.0, 20))

HEADER_NAME_REFUSED = "Choose Authorization or X-API-Key, or no header."
HEADER_VALUE_NEEDED = "Enter the header value, or choose no header."
HEADER_VALUE_NO_NAME = "Choose which header the value belongs to, or clear the value."
HEADER_VALUE_BAD = (
    "The header value must be 1 to 4096 printable ASCII characters, with no line breaks."
)
RATE_LIMITED = "You can check one server a minute. Wait {seconds} seconds and try again."
UPDATES_LIMITED = "Please wait {seconds} seconds before sending another address."
EMAIL_BAD = "Enter an email address such as name@example.com."
UNEXPECTED = "The server hit an error. Nothing you entered was kept."
PRIVATE_HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "private, no-store"}
JSON_DOWNLOAD = {"Content-Disposition": 'attachment; filename="vetlayer-report.json"'}
# The rendered page, in UTF-8 bytes, may not pass this; checked before anything is stored.
MAX_PAGE_BYTES = 2 * 1024 * 1024


URL_SENTENCE = "Enter an address that starts with https:// and names a host."
# The refusals that read the same to a visitor: no scheme, no host, nothing typed.
URL_SENTENCES = {
    guards.URL_SCHEME: URL_SENTENCE,
    guards.URL_HOST: URL_SENTENCE,
    guards.URL_EMPTY: URL_SENTENCE,
}

# The command the landing page shows: uv fetches the package from PyPI and runs it.
LOCAL_COMMAND = "uvx vetlayer lint"
# What the "too large" page adds to it: a made-up address, never the visitor's.
LOCAL_COMMAND_TARGET = "--url https://mcp.example.com/mcp"
# The command a report page offers for CI: the same made-up address, and the stricter exit code.
CI_COMMAND = f"{LOCAL_COMMAND} {LOCAL_COMMAND_TARGET} --fail-on warning"
MONTHS = (
    "January February March April May June July August September October November December"
).split()


def written_date(day: date) -> str:
    """ "March 2, 2026": how every page writes a day in words."""
    return f"{MONTHS[day.month - 1]} {day.day}, {day.year}"


# The site's own wording for a server that answered 401 or 403 (see lint_child). Strict on
# purpose: RunError carries no status of the server, so the sentence is all there is to read.
_REFUSED_WORDING = re.compile(
    r"(?:The server URL|the server URL|https?://[A-Za-z0-9.\-\[\]:]{1,260})"
    r" refused the request \(HTTP (401|403)\)\. If you sent a header, check its name and "
    r"value; if not, choose a header and enter its value\."
)


def refused_with_status(sentence: str) -> int | None:
    """401 or 403 when `sentence` is exactly the site's wording for a server that refused the
    request with that status, otherwise None."""
    m = _REFUSED_WORDING.fullmatch(sentence)
    return int(m.group(1)) if m else None


_DECODE_ROUNDS = 3


def _decoded_forms(text: str) -> list[str] | None:
    """The text, then up to three rounds of percent-decoding, each form also with "+" read as a
    space. None if the text would still change after the third round."""
    forms = [text]
    current = text
    for _ in range(_DECODE_ROUNDS):
        current = unquote(current)
        forms.append(current)
    if unquote(current) != current:
        return None
    return forms + [f.replace("+", " ") for f in forms if "+" in f]


def echoable_url(text: str, header_value: str) -> str:
    """What may be written back into the address box, or "" for nothing.

    Blank when the text is longer than a URL may be or is not printable ASCII (checked first, so
    no unlimited work is done), when it needs more than three rounds of decoding, when any
    decoded form (see `_decoded_forms`) may hold a user name or password ("@"), or when the
    header value, or a run of its credential, occurs in any of them (the check that throws a
    report away: `lint_child.echoes_header_value`).
    """
    if len(text) > guards.MAX_URL_LENGTH:
        return ""
    if not all(" " <= c <= "~" for c in text):
        return ""
    forms = _decoded_forms(text)
    if forms is None or any("@" in f for f in forms):
        return ""
    if header_value.strip(" \t") and lint_child.echoes_header_value(forms, header_value):
        return ""
    return text


def shown_only_if_clean(words: str, header_value: str) -> str | None:
    """`words`, or None if it holds the header value or a run of its credential."""
    if header_value.strip(" \t") and lint_child.echoes_header_value([words], header_value):
        return None
    return words


@dataclass(frozen=True)
class FormState:
    """What the lint form shows: the address, one sentence under it and whether the header
    option is open (with the header chosen in it). Never a header value."""

    url: str = ""
    error: str | None = None
    bad_url: bool = False
    header_open: bool = False
    header_name: str = ""

    @classmethod
    def build(cls, *, header_open: bool = False, header_name: str = "", **rest) -> "FormState":
        chosen = ""
        if header_open:
            chosen = header_name if header_name in ALLOWED_HEADERS else ALLOWED_HEADERS[0]
        return cls(header_open=header_open, header_name=chosen, **rest)


def make_environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(PACKAGE_DIR / "templates"),
        autoescape=True,
        keep_trailing_newline=True,
    )


class StorageBusy(Exception):
    """The database could not be used (locked, or an error): a 503 for the visitor."""


STORAGE_BUSY = "The site could not reach its storage just now. Try again in a minute."


def header_from_form(name: str, value: str) -> tuple[str, str] | None:
    """The (name, value) to send, None for no header; Refused with a fixed sentence otherwise."""
    if name == "":
        if value != "":
            raise Refused(HEADER_VALUE_NO_NAME)
        return None
    if name not in ALLOWED_HEADERS:
        raise Refused(HEADER_NAME_REFUSED)
    value = value.strip(" \t")  # the CLI strips these before sending; so does every check here
    if value == "":
        raise Refused(HEADER_VALUE_NEEDED)
    if len(value) > MAX_HEADER_VALUE or not all(" " <= c <= "~" for c in value):
        raise Refused(HEADER_VALUE_BAD)
    return name, value


def create_app(
    settings: Settings,
    *,
    lint_command: Sequence[str] = DEFAULT_COMMAND,
    run_timeout_s: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    purge_interval_s: float = 3600.0,
    counts_interval_s: float = 60.0,
    db_timeout_s: float = 2.0,
    example_file: Path = EXAMPLE_FILE,
) -> FastAPI:
    # Some systems have no entry for woff2; StaticFiles reads the system table.
    mimetypes.add_type("font/woff2", ".woff2")
    storage = Storage(
        settings.data_dir / "site.db",
        clock=wall_clock,
        max_bytes=settings.max_store_bytes,
        timeout_s=db_timeout_s,
    )

    counts = Counts(storage.add_counts, wall_clock)

    def count_open(request: Request, what: str) -> None:
        if request.method == "GET" and not names_itself_a_program(
            request.headers.get("user-agent")
        ):
            counts.add(what)

    # /healthz has threads of its own: report requests waiting on a locked database must not
    # keep the health check from running.
    health_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="healthz")

    async def db(fn, *args):
        """A storage call in a worker thread, so a locked database never blocks the event loop."""
        failed = False
        try:
            return await asyncio.to_thread(fn, *args)
        except sqlite3.Error:
            failed = True
        if failed:
            raise StorageBusy

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async def purge_forever() -> None:
            while True:
                await asyncio.sleep(purge_interval_s)
                with contextlib.suppress(sqlite3.Error):  # a locked round is tried again next time
                    await asyncio.to_thread(storage.purge)

        async def write_counts_forever() -> None:
            while True:
                await asyncio.sleep(counts_interval_s)
                await asyncio.to_thread(counts.flush)

        tasks = [asyncio.create_task(purge_forever()), asyncio.create_task(write_counts_forever())]
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await asyncio.to_thread(counts.flush)
            health_pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(
        redirect_slashes=False,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    env = make_environment()
    env.globals["number_word"] = number_word
    env.globals["percent"] = percent
    env.filters["grouped"] = grouped
    env.filters["written_date"] = written_date
    env.globals.update(
        site_url=SITE_URL,
        preview_image=PREVIEW_IMAGE,
        preview_alt=PREVIEW_ALT,
        home_description=HOME_DESCRIPTION,
    )
    app.state.settings = settings
    app.state.env = env
    app.state.storage = storage
    app.state.counts = counts
    app.state.health_pool = health_pool
    app.state.slots = RunSlots(settings.max_concurrent)
    app.state.lint_limiter = SlidingWindowLimiter(clock=clock)
    app.state.updates_limiter = SlidingWindowLimiter(UPDATES_WINDOWS, clock=clock)

    example = load_example(example_file)
    rules_page = load_rules((settings.content_dir / "rules.md").read_text(encoding="utf-8"))
    for group in rules_page.groups:
        for rule in group.rules:
            if rule.checked_from == "a tool list" and rule.id not in example.results:
                raise RulesError(
                    f"{rule.id} is checked from a tool list, but the linter does not run it"
                )
    on_page = {rule.id for group in rules_page.groups for rule in group.rules}
    for rule_id in example.results:
        if rule_id not in on_page:
            raise RulesError(f"{rule_id} is run by the linter, but missing from the rules page")
    scorecard = load_scorecard()
    posts = load_posts(settings.content_dir / "posts")
    posts_by_slug = {post.slug: post for post in posts}

    def error_page(
        status: int, headers: dict[str, str] | None = None, text: str | None = None
    ) -> HTMLResponse:
        html = env.get_template("error.html").render(
            status=status,
            title=ERROR_TITLES.get(status, "Error"),
            text=text or ERROR_TEXT.get(status, "The request could not be completed."),
            **GENERIC_PREVIEW,
        )
        return HTMLResponse(html, status_code=status, headers=headers)

    def retry_page(status: int, template: str, wait: float) -> HTMLResponse:
        seconds = max(1, math.ceil(wait))
        return error_page(status, {"Retry-After": str(seconds)}, template.format(seconds=seconds))

    def landing(
        status: int = 200, headers: dict[str, str] | None = None, **state: object
    ) -> HTMLResponse:
        html = env.get_template("index.html").render(
            current="lint",
            form=FormState.build(**state),
            example=example,
            page=rules_page,
            local_command=LOCAL_COMMAND,
            run=scorecard.totals,
            **(
                {"og_path": "/", "meta_description": HOME_DESCRIPTION}
                if status == 200
                else GENERIC_PREVIEW
            ),
        )
        return HTMLResponse(html, status_code=status, headers=headers)

    def could_not_lint(
        host: str, sentence: str, status: int, *, too_large: bool = False, **state: object
    ) -> HTMLResponse:
        html = env.get_template("could_not_lint.html").render(
            host=host,
            sentence=sentence,
            too_large=too_large,
            command=f"{LOCAL_COMMAND} {LOCAL_COMMAND_TARGET}",
            form=FormState.build(**state),
            **GENERIC_PREVIEW,
        )
        return HTMLResponse(html, status_code=status)

    def no_report(host: str, headers: dict[str, str] | None = None, **state: object):
        """The one answer for a report this page cannot show: nothing stored, 502."""
        response = could_not_lint(host, REPORT_TOO_LARGE, 502, too_large=True, **state)
        response.headers.update(headers or {})
        return response

    def plural_tools(n: int) -> str:
        return f"{n} tool" if n == 1 else f"{n} tools"

    def build_page(
        report: Report,
        *,
        title: str,
        meta: str,
        actions: list[tuple[str, str]],
        description: str,
        og_title: str,
        og_path: str | None = None,
        current: str | None = None,
        report_id: str | None = None,
        expires: str | None = None,
    ) -> bytes:
        """The report page as UTF-8 bytes. CPU work: stored pages run it in a worker thread."""
        sections = report_sections(
            report, meta=meta, actions=actions, rules_url="/rules", ci_command=CI_COMMAND
        )
        html = env.get_template("report.html").render(
            sections=sections,
            title=title,
            meta_description=description,
            og_title=og_title,
            og_path=og_path,
            current=current,
            report_id=report_id,
            expires=expires,
        )
        return html.encode("utf-8")

    def render_page(report: Report, host: str, report_id: str, created: int) -> bytes | None:
        """A stored report's page, or None when it passes MAX_PAGE_BYTES (UTF-8 bytes of the
        whole page). Runs in a worker thread, never on the event loop."""
        made = datetime.fromtimestamp(created, UTC)
        expires = datetime.fromtimestamp(created + TTL_SECONDS, UTC).strftime("%Y-%m-%d %H:%M UTC")
        meta = (
            f"{plural_tools(report.summary.tools)} read on {written_date(made)}. "
            "Unlisted link, kept for up to 7 days."
        )
        page = build_page(
            report,
            title=f"{host}: VetLayer lint report",
            meta=meta,
            actions=[
                ("Download JSON", f"/lint/{report_id}/report.json"),
                ("Copy as Markdown", f"/lint/{report_id}/report.md"),
            ],
            description=REPORT_DESCRIPTION,
            og_title=REPORT_TITLE,
            report_id=report_id,
            expires=expires,
        )
        return None if len(page) > MAX_PAGE_BYTES else page

    def report_gone() -> HTMLResponse:
        html = env.get_template("report_gone.html").render(form=FormState(), **GENERIC_PREVIEW)
        return HTMLResponse(html, status_code=404)

    def peer_key(request: Request) -> str:
        peer = request.client.host if request.client else None
        # Exactly one Fly-Client-IP value, or none: with several, the first could be the
        # visitor's own, so they all share the "unknown" key.
        values = request.headers.getlist("fly-client-ip")
        fly = values[0] if len(values) == 1 else None
        return client_key(peer, fly, settings.trust_fly_client_ip)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        # A report link that leads nowhere (unknown, malformed, expired, unreadable) says one
        # thing for all of them. Every other 404 is the plain page.
        if (
            exc.status_code == 404
            and request.method in {"GET", "HEAD"}
            and request.url.path.startswith("/lint/")
        ):
            return report_gone()
        return error_page(exc.status_code, dict(exc.headers) if exc.headers else None)

    @app.exception_handler(StorageBusy)
    async def storage_busy(request: Request, exc: StorageBusy) -> Response:
        return retry_page(503, STORAGE_BUSY, 5)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception) -> Response:
        # Starlette runs this handler outside user middleware, so add the headers here too.
        response = error_page(500)
        for name, value in with_security_headers([], request.url.path):
            response.headers[name.decode()] = value.decode()
        return response

    def page(template: str, **context: object) -> HTMLResponse:
        return HTMLResponse(env.get_template(template).render(**context))

    @app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        response = landing()
        count_open(request, "/")
        return response

    @app.get("/rules", response_class=HTMLResponse)
    async def rules() -> HTMLResponse:
        return page(
            "rules.html",
            page=rules_page,
            results=example.results,
            has_write_up="design-rules" in posts_by_slug,
            current="rules",
            og_path="/rules",
            meta_description=RULES_DESCRIPTION,
        )

    @app.get("/scorecard", response_class=HTMLResponse)
    async def scorecard_page() -> HTMLResponse:
        # Linked from the home page and a post, and from no menu yet.
        return page(
            "scorecard.html",
            card=scorecard,
            n=scorecard.totals,
            month=MONTHS[scorecard.date.month - 1],
            rules=SCORECARD_RULES,
            titles={rule.id: rule.title for group in rules_page.groups for rule in group.rules},
            meta_description=SCORECARD_DESCRIPTION.format(
                lists=grouped(scorecard.totals["answered.servers"])
            ),
        )

    @app.get("/privacy", response_class=HTMLResponse)
    async def privacy() -> HTMLResponse:
        return page("privacy.html", og_path="/privacy", meta_description=PRIVACY_DESCRIPTION)

    @app.get("/posts", response_class=HTMLResponse)
    async def post_list() -> HTMLResponse:
        return page("posts.html", posts=posts, og_path="/posts", meta_description=POSTS_DESCRIPTION)

    @app.get("/posts/{slug}", response_class=HTMLResponse)
    async def post_detail(slug: str, request: Request) -> HTMLResponse:
        # Look the slug up in what was found at startup; never build a path from the request.
        post = posts_by_slug.get(slug)
        if post is None:
            raise HTTPException(status_code=404)
        response = page(
            "page.html",
            title=post.title,
            heading=post.title,
            date=post.date,
            body=post.html,
            meta_description=post.description or HOME_DESCRIPTION,
        )
        count_open(request, f"/posts/{post.slug}")
        return response

    @app.api_route("/healthz", methods=["GET", "HEAD"], response_class=PlainTextResponse)
    async def healthz() -> Response:
        if not await asyncio.get_running_loop().run_in_executor(health_pool, storage.ping):
            return PlainTextResponse("unavailable", status_code=503)
        return PlainTextResponse("ok")

    @app.get("/lint")
    async def lint_get() -> Response:
        return Response(status_code=303, headers={"Location": "/"})

    @app.post("/lint")
    async def lint_post(request: Request) -> Response:
        request.state.run = None  # what to count: set once a run has started
        try:
            return await handle_lint(request)
        except StorageBusy:
            return retry_page(503, STORAGE_BUSY, 5)
        except Exception:  # nothing it said is shown or kept: it may hold the header value
            return error_page(500, text=UNEXPECTED)
        finally:
            if request.state.run is not None:
                counts.add(request.state.run)

    async def handle_lint(request: Request) -> Response:
        try:
            form = await read_form(request)
        except FormError as err:
            return error_page(err.status, text=err.detail)
        typed = form.get("url", "")
        name = form.get("header_name", "")
        secret = form.get("header_value", "")
        try:
            target = parse_target(typed)
        except Refused as refused:
            sentence = URL_SENTENCES.get(str(refused), str(refused))
            return landing(
                400,
                error=sentence,
                bad_url=True,
                url=echoable_url(typed, secret),
            )
        kept = echoable_url(target.url, secret)
        try:
            header = header_from_form(name, secret)
        except Refused as refused:
            sentence = str(refused)
            return landing(400, error=sentence, url=kept, header_open=True, header_name=name)
        if not app.state.slots.try_acquire():
            return retry_page(503, BUSY, 10)
        try:
            wait = app.state.lint_limiter.check(peer_key(request))
            if wait > 0:
                seconds = max(1, math.ceil(wait))
                return landing(
                    429,
                    {"Retry-After": str(seconds)},
                    error=RATE_LIMITED.format(seconds=seconds),
                    url=kept,
                )
            request.state.run = LINT_NO_REPORT
            try:
                report = await run_lint(
                    target, header, command=lint_command, timeout_s=run_timeout_s
                )
            except RunError as err:
                if err.status == 400:  # the address was refused before anything was contacted
                    request.state.run = None
                host = shown_only_if_clean(target.host, secret) or "that server"
                sentence = shown_only_if_clean(err.sentence, secret) or lint_child.COULD_NOT_RUN
                if sentence == REPORT_TOO_LARGE:
                    return no_report(host, url=kept, header_name=name)
                return could_not_lint(
                    host,
                    sentence,
                    err.status,
                    url=kept,
                    header_open=refused_with_status(err.sentence) is not None,
                    header_name=name,
                )
        finally:
            app.state.slots.release()
        host = shown_only_if_clean(target.host, secret) or "that server"
        # The page is built (and its size checked) before anything is stored; the id and the
        # time are placeholders of the real length, so the size is the page's to within bytes.
        now = int(wall_clock())
        placeholder = "A" * 22
        page = await asyncio.to_thread(render_page, report, target.host, placeholder, now)
        if page is None:
            return no_report(host, url=kept, header_name=name)
        try:
            report_id = await db(
                storage.put, target.host, report.summary.critical, report.model_dump_json()
            )
        except ReportTooLarge:
            return no_report(host, url=kept, header_name=name)
        request.state.run = LINT_REPORT
        return Response(
            status_code=303, headers={**PRIVATE_HEADERS, "Location": f"/lint/{report_id}"}
        )

    example_json = json.dumps(example.report.model_dump(), separators=(",", ":"))
    example_markdown = to_markdown(example.report)
    example_page = build_page(
        example.report,
        title=f"{example.server}: VetLayer lint report",
        meta=(
            f"{plural_tools(example.tools)}, from a saved list. "
            "A made-up server, written to break the rules."
        ),
        actions=[
            ("Download JSON", "/example/report.json"),
            ("Copy as Markdown", "/example/report.md"),
        ],
        description=(
            f"The lint report of a made-up bike shop server with {number_word(example.tools)} "
            "tools, written to break the rules."
        ),
        og_title=f"{example.server}: VetLayer lint report",
        og_path="/example",
        current="example",
    )

    @app.get("/example")
    async def example_report() -> Response:
        # Rendered at startup from the saved bike shop list: no database, no run, no request data.
        return HTMLResponse(example_page)

    @app.get("/example/report.json")
    async def example_report_json() -> Response:
        return Response(example_json, media_type="application/json", headers=JSON_DOWNLOAD)

    @app.get("/example/report.md")
    async def example_report_markdown() -> Response:
        return Response(example_markdown, media_type="text/plain; charset=utf-8")

    async def stored_report(report_id: str) -> tuple[StoredReport, Report]:
        """The stored report and its model; the report-gone 404 for an unknown, malformed,
        expired or unreadable one (an unreadable one is deleted)."""
        stored = await db(storage.get, report_id)
        if stored is None:
            raise HTTPException(status_code=404)
        try:
            report = Report.model_validate_json(stored.report_json)
        except ValueError:
            report = None
        if report is None:  # stored by an older pin and no longer valid: gone, not an error
            await db(storage.delete, stored.id)
            raise HTTPException(status_code=404)
        return stored, report

    @app.get("/lint/{report_id}")
    async def lint_report(report_id: str) -> Response:
        stored, report = await stored_report(report_id)
        page = await asyncio.to_thread(render_page, report, stored.host, stored.id, stored.created)
        if page is None:  # stored under an older limit: kept, but not shown
            return no_report(stored.host, PRIVATE_HEADERS)
        return HTMLResponse(page, headers=PRIVATE_HEADERS)

    @app.get("/lint/{report_id}/report.json")
    async def lint_report_json(report_id: str) -> Response:
        _, report = await stored_report(report_id)
        body = await asyncio.to_thread(
            lambda: json.dumps(report.model_dump(), separators=(",", ":"))
        )
        return Response(
            body, media_type="application/json", headers={**PRIVATE_HEADERS, **JSON_DOWNLOAD}
        )

    @app.get("/lint/{report_id}/report.md")
    async def lint_report_markdown(report_id: str) -> Response:
        _, report = await stored_report(report_id)
        body = await asyncio.to_thread(to_markdown, report)
        return Response(body, media_type="text/plain; charset=utf-8", headers=PRIVATE_HEADERS)

    @app.api_route("/badge/{name}", methods=["GET", "HEAD"])
    async def badge(name: str) -> Response:
        # Only a bare host and ".svg": the lookup never resolves or connects to it, and nothing
        # from the request is put in the picture.
        if not name.endswith(".svg"):
            raise HTTPException(status_code=404)
        try:
            host = parse_badge_host(name[: -len(".svg")])
        except Refused:
            raise HTTPException(status_code=404) from None
        if host not in settings.badge_hosts:
            # Badges are opt-in. No database query here: it reveals nothing about the host and
            # works while the database is locked.
            svg = render_not_enabled()
        else:
            svg = render_badge(await db(storage.latest_critical, host))
        return Response(
            svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"}
        )

    @app.post("/updates")
    async def updates(request: Request) -> Response:
        try:
            form = await read_form(request)
        except FormError as err:
            return error_page(err.status, text=err.detail)
        email = form.get("email", "")
        if not valid_email(email):
            return error_page(400, text=EMAIL_BAD)
        # Only a request with no `report` field at all is the homepage form. A field that is
        # there but empty, malformed, unknown or expired is a report form and stays a 404.
        host = ""
        if "report" in form:
            stored = await db(storage.get, form["report"])
            if stored is None:
                raise HTTPException(status_code=404)
            host = stored.host  # the host is the report's, never the form's
        wait = app.state.updates_limiter.check(peer_key(request))
        if wait > 0:
            return retry_page(429, UPDATES_LIMITED, wait)
        await db(storage.add_update, email, host)
        return page("thanks.html", **GENERIC_PREVIEW)

    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    app.add_middleware(SecurityHeadersMiddleware)
    return app
