"""The deploy files agree with the app and with each other."""

import json
import re
import stat
import tomllib
from pathlib import Path

import pytest

from vetlayer_site.settings import Settings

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


def _fly() -> dict:
    return tomllib.loads(_read("fly.toml"))


def test_fly_toml_matches_the_dockerfile_and_the_settings():
    fly = _fly()
    final = _final_stage(_read("Dockerfile"))
    service = fly["http_service"]
    assert service["internal_port"] == 8080  # the port uvicorn is started on
    assert '"--port", "8080"' in final
    check = service["checks"][0]
    assert check["path"] == "/healthz" and check["method"] == "GET"
    assert fly["mounts"][0]["destination"] == "/data"  # VETLAYER_SITE_DATA_DIR in the image
    assert "VETLAYER_SITE_DATA_DIR=/data" in final
    assert fly["mounts"][0]["scheduled_snapshots"] is False
    # the variable name the app reads, and the value it accepts
    env = fly["env"]
    assert env == {"VETLAYER_SITE_TRUST_FLY_CLIENT_IP": "1"}
    with pytest.MonkeyPatch.context() as mp:
        for name, value in env.items():
            mp.setenv(name, value)
        assert Settings.from_env().trust_fly_client_ip is True


def test_fly_toml_runs_exactly_one_machine_that_never_stops():
    service = _fly()["http_service"]
    assert service["auto_stop_machines"] == "off"  # a string, as Fly's newer config expects
    assert service["min_machines_running"] == 1
    assert service["force_https"] is True
    assert len(_fly()["mounts"]) == 1  # one volume belongs to one machine


def test_deploy_guide_names_every_command_and_the_one_machine_rule():
    guide = _read("DEPLOY.md")
    for command in (
        "fly auth login",
        "fly launch --copy-config --no-deploy --ha=false --name vetlayer-site --region sjc",
        "fly volumes create data --size 1 --region sjc",
        "fly secrets set",
        "fly deploy --ha=false",
        "fly scale count 1",
        "fly status",
        "fly certs add vetlayer.dev",
        "fly certs check vetlayer.dev",
        "fly scale count 0",
        "fly releases",
        "fly logs",
        "fly ssh console",
        "/healthz",
        "/rules#r9",
        "Fly-Client-IP",
        "429",
        "grey cloud",
        "not tested",
    ):
        assert command in guide, command
    assert guide.count("fly deploy --ha=false") >= 2  # first deploy and update
    assert re.search(r"app = \"vetlayer-site\"", _read("fly.toml"))  # the name the guide uses
