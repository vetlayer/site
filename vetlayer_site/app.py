"""The FastAPI app: routes, error pages and middleware."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader
from starlette.exceptions import HTTPException

from vetlayer_site.content import load_posts, render_rules
from vetlayer_site.security import SECURITY_HEADERS, SecurityHeadersMiddleware
from vetlayer_site.settings import Settings

PACKAGE_DIR = Path(__file__).resolve().parent

ERROR_TITLES = {404: "Not found", 405: "Method not allowed", 500: "Something went wrong"}
ERROR_TEXT = {
    404: "There is no page here.",
    405: "That page does not accept this kind of request.",
    500: "The server hit an error. Nothing you entered was kept.",
}


def make_environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(PACKAGE_DIR / "templates"),
        autoescape=True,
        keep_trailing_newline=True,
    )


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(redirect_slashes=False, docs_url=None, redoc_url=None, openapi_url=None)
    env = make_environment()
    app.state.settings = settings
    app.state.env = env

    rules_html = render_rules((settings.content_dir / "rules.md").read_text(encoding="utf-8"))
    posts = load_posts(settings.content_dir / "posts")
    posts_by_slug = {post.slug: post for post in posts}

    def error_page(status: int, headers: dict[str, str] | None = None) -> HTMLResponse:
        html = env.get_template("error.html").render(
            status=status,
            title=ERROR_TITLES.get(status, "Error"),
            text=ERROR_TEXT.get(status, "The request could not be completed."),
        )
        return HTMLResponse(html, status_code=status, headers=headers)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        return error_page(exc.status_code, dict(exc.headers) if exc.headers else None)

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception) -> Response:
        # Starlette runs this handler outside user middleware, so add the headers here too.
        response = error_page(500)
        for name, value in SECURITY_HEADERS:
            response.headers[name.decode()] = value.decode()
        return response

    def page(template: str, **context: object) -> HTMLResponse:
        return HTMLResponse(env.get_template(template).render(**context))

    @app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        return page("index.html")

    @app.get("/rules", response_class=HTMLResponse)
    async def rules() -> HTMLResponse:
        return page("page.html", title="Design rules", heading=None, body=rules_html)

    @app.get("/posts", response_class=HTMLResponse)
    async def post_list() -> HTMLResponse:
        return page("posts.html", posts=posts)

    @app.get("/posts/{slug}", response_class=HTMLResponse)
    async def post_detail(slug: str) -> HTMLResponse:
        # Look the slug up in what was found at startup; never build a path from the request.
        post = posts_by_slug.get(slug)
        if post is None:
            raise HTTPException(status_code=404)
        return page(
            "page.html", title=post.title, heading=post.title, date=post.date, body=post.html
        )

    @app.api_route("/healthz", methods=["GET", "HEAD"], response_class=PlainTextResponse)
    async def healthz() -> str:
        return "ok"

    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    app.add_middleware(SecurityHeadersMiddleware)
    return app
