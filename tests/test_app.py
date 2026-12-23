import dataclasses
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vetlayer_site.settings import Settings

SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self'; "
        "font-src 'self'; script-src 'self'; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "x-frame-options": "DENY",
}


def assert_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        assert response.headers.get(name) == value, name


def test_settings_is_frozen_and_reads_the_environment(tmp_path, monkeypatch):
    settings = Settings(content_dir=tmp_path)
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.content_dir = Path("/elsewhere")  # type: ignore[misc]
    monkeypatch.setenv("VETLAYER_SITE_CONTENT_DIR", str(tmp_path))
    assert Settings.from_env().content_dir == tmp_path


def test_healthz_is_plain_text_ok(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.text == "ok"
    assert r.headers["content-type"].startswith("text/plain")
    assert_security_headers(r)


def test_stylesheet_is_served_from_the_package(client):
    r = client.get("/static/site.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")
    assert "prefers-color-scheme: dark" in r.text
    assert ":focus-visible" in r.text
    assert_security_headers(r)


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_generated_docs_are_off(client, path):
    r = client.get(path)
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]


def test_404_is_a_small_html_page_with_headers(client):
    r = client.get("/no-such-page?secret=hunter2")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Not found" in r.text
    assert "hunter2" not in r.text and "no-such-page" not in r.text
    assert_security_headers(r)


def test_missing_static_file_is_404_html(client):
    r = client.get("/static/nope.css")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert_security_headers(r)


def test_405_is_html_keeps_allow_and_has_headers(client):
    r = client.post("/healthz", content="header_value=hunter2")
    assert r.status_code == 405
    assert r.headers["content-type"].startswith("text/html")
    assert "allow" in r.headers
    assert "hunter2" not in r.text
    assert_security_headers(r)


def test_500_is_html_not_json_never_echoes_and_has_headers(app):
    def boom():
        raise RuntimeError("hunter2 leaked")

    app.add_api_route("/boom", boom)
    client = TestClient(app, raise_server_exceptions=False)
    r = client.get("/boom?token=hunter2")
    assert r.status_code == 500
    assert r.headers["content-type"].startswith("text/html")
    assert "hunter2" not in r.text and "boom" not in r.text
    assert_security_headers(r)


def test_security_headers_replace_a_handler_set_value(app):
    from fastapi.responses import PlainTextResponse

    def sloppy():
        return PlainTextResponse("x", headers={"X-Frame-Options": "SAMEORIGIN"})

    app.add_api_route("/sloppy", sloppy)
    r = TestClient(app).get("/sloppy")
    assert r.headers.get_list("x-frame-options") == ["DENY"]


def test_middleware_is_pure_asgi():
    from starlette.middleware.base import BaseHTTPMiddleware

    from vetlayer_site.security import SecurityHeadersMiddleware

    assert not issubclass(SecurityHeadersMiddleware, BaseHTTPMiddleware)


def test_app_has_no_generated_docs_urls(app):
    assert app.docs_url is None and app.redoc_url is None and app.openapi_url is None


@pytest.mark.parametrize("path", ["/rules/", "/posts/", "/healthz/"])
def test_trailing_slash_is_404_not_a_redirect(client, path):
    r = client.get(path, headers={"Host": "evil.example"}, follow_redirects=False)
    assert r.status_code == 404
    assert "location" not in r.headers
    assert "evil.example" not in r.text


@pytest.mark.parametrize("path", ["/", "/healthz"])
def test_head_answers_200(client, path):
    r = client.head(path)
    assert r.status_code == 200
    assert r.content == b""
    assert_security_headers(r)


def served_policy(client) -> dict[str, list[str]]:
    policy = client.get("/healthz").headers["content-security-policy"]
    directives = {}
    for part in policy.split(";"):
        name, *sources = part.split()
        assert name not in directives, name
        directives[name] = sources
    return directives


def test_policy_allows_only_the_sites_own_fonts_and_one_script_file(client):
    policy = served_policy(client)
    assert policy["font-src"] == ["'self'"]
    assert policy["script-src"] == ["'self'"]  # no inline, nonce, hash, host, scheme or eval
    assert policy["default-src"] == ["'none'"]
    assert set(policy) == {
        "default-src",
        "style-src",
        "img-src",
        "font-src",
        "script-src",
        "form-action",
        "base-uri",
        "frame-ancestors",
    }


def test_policy_names_no_host_or_scheme(client):
    for name, sources in served_policy(client).items():
        for source in sources:
            assert source in {"'self'", "'none'", "'unsafe-inline'"}, (name, source)
            assert "://" not in source and not source.endswith(":") and "*" not in source
    assert "'unsafe-inline'" not in served_policy(client)["script-src"]
    assert "'unsafe-eval'" not in str(served_policy(client))
