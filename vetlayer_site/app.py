"""The FastAPI app: routes, error pages and middleware."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader
from starlette.exceptions import HTTPException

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
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    env = make_environment()
    app.state.settings = settings
    app.state.env = env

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

    @app.get("/healthz", response_class=PlainTextResponse)
    async def healthz() -> str:
        return "ok"

    app.mount("/static", StaticFiles(directory=PACKAGE_DIR / "static"), name="static")
    app.add_middleware(SecurityHeadersMiddleware)
    return app
