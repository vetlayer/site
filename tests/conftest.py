import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vetlayer_site.app import create_app
from vetlayer_site.settings import Settings

REAL_CONTENT = Path(__file__).resolve().parent.parent / "content"
SITE_SCRIPT = '<script src="/static/site.js" defer></script>'


def without_site_script(html: str) -> str:
    """The page with the site's one script tag taken out: what is left must hold no script."""
    return html.replace(SITE_SCRIPT, "")


@pytest.fixture(autouse=True)
def _work_in_a_temp_dir(tmp_path, monkeypatch):
    """Nothing a test does may create ./data or any other file in the repository."""
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def content_dir(tmp_path: Path) -> Path:
    """A content folder with the real rules page and no posts."""
    root = tmp_path / "content"
    (root / "posts").mkdir(parents=True)
    shutil.copy(REAL_CONTENT / "rules.md", root / "rules.md")
    return root


def write_post(content_dir: Path, slug: str, title: str, date: str, body: str = "Body.\n") -> None:
    text = f"---\ntitle: {title}\ndate: {date}\n---\n{body}"
    (content_dir / "posts" / f"{slug}.md").write_text(text)


@pytest.fixture
def app(content_dir: Path, data_dir: Path):
    return create_app(Settings(content_dir=content_dir, data_dir=data_dir))


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app, raise_server_exceptions=False)
