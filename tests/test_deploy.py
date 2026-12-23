"""The deploy files agree with the app and with each other."""

import json
import re
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _final_stage(dockerfile: str) -> str:
    return re.split(r"^FROM ", dockerfile, flags=re.MULTILINE)[-1]


def test_the_dockerfile_command_runs_one_worker_and_logs_no_visitor():
    command = re.search(r"^CMD (\[.*\])$", _final_stage(_read("Dockerfile")), re.MULTILINE)
    assert command, "the final stage has a CMD"
    words = json.loads(command.group(1))
    assert words[0] == "uvicorn" and "vetlayer_site.main:app" in words
    for flag in ("--no-access-log", "--no-server-header", "--no-proxy-headers"):
        assert flag in words
    assert "--workers" not in " ".join(words)  # the rate limiter is in memory: one process
    assert words[words.index("--port") + 1] == "8080"


def test_the_final_image_has_no_git_uv_or_build_tools():
    dockerfile = _read("Dockerfile")
    stages = re.split(r"^FROM ", dockerfile, flags=re.MULTILINE)
    assert len(stages) == 3  # text before the first FROM, builder, final
    builder, final = stages[1], stages[2]
    assert "git" in builder and "uv sync --frozen --no-dev --no-editable" in builder
    assert "ghcr.io/astral-sh/uv:0.11.7" in builder
    assert "apt-get" not in final and "ghcr.io" not in final  # nothing installed, no uv copied
    assert not re.search(r"\b(git|uv|gcc|make)\b", final)
    assert "python:3.12" in builder and "python:3.12" in final


def test_the_dockerfile_sets_the_site_directories_and_python_flags():
    final = _final_stage(_read("Dockerfile"))
    assert "VETLAYER_SITE_DATA_DIR=/data" in final
    assert "VETLAYER_SITE_CONTENT_DIR=/app/content" in final
    assert "COPY content /app/content" in final
    assert "PYTHONUNBUFFERED=1" in final and "PYTHONDONTWRITEBYTECODE=1" in final
    assert "UV_COMPILE_BYTECODE=1" in _read("Dockerfile")  # compiled at build


def test_the_entrypoint_owns_the_data_folder_then_drops_root_for_good():
    script = _read("entrypoint.sh")
    assert script.startswith("#!/bin/sh")
    assert "chown -R 10001:10001" in script
    drop = script.splitlines()[-1]
    assert drop.startswith("exec setpriv ")
    for part in ("--reuid=10001", "--regid=10001", "--clear-groups", "--no-new-privs", '"$@"'):
        assert part in drop
    assert script.index("chown") < script.index("exec setpriv")  # root work first, then drop
    assert 'ENTRYPOINT ["/entrypoint.sh"]' in _final_stage(_read("Dockerfile"))
    assert (ROOT / "entrypoint.sh").stat().st_mode & stat.S_IXUSR  # runnable once copied
    assert "useradd --uid 10001" in _final_stage(_read("Dockerfile"))


def test_dockerignore_keeps_out_data_history_and_caches():
    lines = set(_read(".dockerignore").split())
    for name in (".git", ".venv", "tests", "data", "bootstrap", "*.db", ".pytest_cache"):
        assert name in lines
