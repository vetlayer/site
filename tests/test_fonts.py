"""The site serves its own fonts: files, licenses, content type and the @font-face rules."""

import mimetypes
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.test_app import assert_security_headers
from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

STATIC = Path(__file__).resolve().parent.parent / "vetlayer_site" / "static"
NEXT = [f"atkinson-hyperlegible-next-latin-{w}-normal.woff2" for w in (400, 500, 700, 800)]
MONO = [f"atkinson-hyperlegible-mono-latin-{w}-normal.woff2" for w in (400, 600)]
LICENSES = ["atkinson-hyperlegible-next-LICENSE.txt", "atkinson-hyperlegible-mono-LICENSE.txt"]


@pytest.mark.parametrize("name", NEXT + MONO)
def test_font_files_are_served_with_a_font_type(client, name):
    r = client.get(f"/static/fonts/{name}")
    assert r.status_code == 200
    assert r.headers["content-type"] == "font/woff2"
    assert r.content[:4] == b"wOF2"
    assert_security_headers(r)


def test_woff2_type_does_not_depend_on_the_system_mime_table(content_dir, data_dir, monkeypatch):
    monkeypatch.delitem(mimetypes.types_map, ".woff2", raising=False)
    client = TestClient(create_app(Settings(content_dir=content_dir, data_dir=data_dir)))
    r = client.get(f"/static/fonts/{NEXT[0]}")
    assert r.headers["content-type"] == "font/woff2"


@pytest.mark.parametrize("name", LICENSES)
def test_each_font_license_is_beside_the_files(client, name):
    r = client.get(f"/static/fonts/{name}")
    assert r.status_code == 200
    assert "SIL OPEN FONT LICENSE Version 1.1" in r.text


def test_notice_names_the_fonts_and_their_license():
    notice = (STATIC.parent.parent / "NOTICE").read_text()
    assert "Atkinson Hyperlegible Next" in notice
    assert "Atkinson Hyperlegible Mono" in notice
    assert "SIL Open Font License" in notice


def test_font_face_rules_cover_exactly_the_shipped_weights():
    css = (STATIC / "site.css").read_text()
    faces = re.findall(r"@font-face\s*{([^}]*)}", css)
    seen = set()
    for body in faces:
        family = re.search(r"font-family:\s*\"([^\"]+)\"", body).group(1)
        weight = re.search(r"font-weight:\s*(\d+)", body).group(1)
        assert "font-display: swap" in body
        seen.add((family, weight))
    assert seen == {("Atkinson Hyperlegible Next", w) for w in "400 500 700 800".split()} | {
        ("Atkinson Hyperlegible Mono", w) for w in "400 600".split()
    }


def test_every_url_in_the_stylesheet_is_a_served_file(client):
    css = client.get("/static/site.css").text
    urls = re.findall(r"url\(\s*['\"]?([^)'\"]+)['\"]?\s*\)", css)
    assert len(urls) >= 6
    for url in urls:
        assert url.startswith("/static/"), url
        assert client.get(url).status_code == 200, url
