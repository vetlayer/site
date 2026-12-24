"""The deploy files agree with the app and with each other."""

import json
import re
import stat
import tomllib
from pathlib import Path

import pytest

from vetlayer_site.settings import DEFAULT_MAX_STORE_BYTES, Settings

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
    for name in (".git", ".venv", "tests", "data", "bootstrap", ".pytest_cache", ".claude"):
        assert name in lines
    assert ".vetlayer" in lines
    # patterns without **/ match only at the top level: nested copies need the prefix
    for name in ("**/.env", "**/.env.*", "**/*.db", "**/*.db-*", "**/__pycache__", "**/*.pyc"):
        assert name in lines, name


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
    assert env == {"VETLAYER_SITE_TRUST_FLY_CLIENT_IP": "1", "VETLAYER_SITE_BADGE_HOSTS": ""}
    with pytest.MonkeyPatch.context() as mp:
        for name, value in env.items():
            mp.setenv(name, value)
        assert Settings.from_env().trust_fly_client_ip is True
        assert Settings.from_env().badge_hosts == frozenset()


def test_deploy_md_says_how_to_enable_a_badge_and_that_caching_delays_it():
    text = _read("DEPLOY.md")
    assert "VETLAYER_SITE_BADGE_HOSTS" in text
    assert "an hour" in text and "fly.toml" in text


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
        "fly volumes create data --size 2 --region sjc --scheduled-snapshots=false",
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


def test_snapshots_are_off_when_the_volume_is_created_and_the_files_agree():
    guide = _read("DEPLOY.md")
    create = re.search(r"^fly volumes create .*$", guide, re.MULTILINE)
    assert create and "--scheduled-snapshots=false" in create.group(0)
    assert "fly volumes show <id>" in guide
    assert "fly volumes update <id> --scheduled-snapshots=false" in guide
    assert "checked against Fly's documentation" in guide and "not run" in guide
    # fly.toml applies only when `fly deploy` creates the volume: both files say so
    comment = _read("fly.toml")
    assert "only when `fly deploy` creates the volume" in comment
    assert "only when `fly deploy` creates the volume" in guide
    backups = guide[guide.index("Backups:") :]
    assert "--scheduled-snapshots=false" in backups


def test_the_guide_tells_the_reader_to_check_fly_toml_and_the_first_lint_answer():
    guide = _read("DEPLOY.md")
    assert "git diff fly.toml" in guide
    step = guide[guide.index("A lint from the form") :]
    assert "303" in step.split("\n")[0] or "303" in step[:600]
    assert "answers `200`" not in step


def test_the_memory_comment_says_each_check_under_attack():
    assert "275 MB for each check" in _read("fly.toml")


def test_deploy_md_has_the_pre_deploy_check_and_warns_a_bad_release_takes_the_site_down():
    text = _read("DEPLOY.md")
    command = (
        'VETLAYER_SITE_BADGE_HOSTS="shop.example" uv run python -c '
        '"from vetlayer_site.settings import Settings; print(Settings.from_env().badge_hosts)"'
    )
    assert command in text
    assert "frozenset({'shop.example'})" in text
    assert "take the live site down" in text and "not tested" in text
    assert "old release keeps" not in text


def test_the_command_in_deploy_md_prints_what_the_text_says(tmp_path):
    import subprocess
    import sys

    code = "from vetlayer_site.settings import Settings; print(Settings.from_env().badge_hosts)"
    good = subprocess.run(
        [sys.executable, "-I", "-c", code],
        env={"VETLAYER_SITE_BADGE_HOSTS": "shop.example", "PATH": ""},
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert good.returncode == 0 and good.stdout.strip() == "frozenset({'shop.example'})"
    bad = subprocess.run(
        [sys.executable, "-I", "-c", code],
        env={"VETLAYER_SITE_BADGE_HOSTS": "shop.example:8443", "PATH": ""},
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    assert bad.returncode == 1
    assert "ValueError: VETLAYER_SITE_BADGE_HOSTS: 'shop.example:8443' is not a bare host" in (
        bad.stderr
    )


DISK_SENTENCE = (
    "The disk must be at least three times the store cap (`VETLAYER_SITE_MAX_STORE_BYTES`, "
    "500 MiB by default) with room to spare, because deleting a full store was measured to "
    "need two to three times the cap for most sizes of report, and just over four times in the "
    "worst case, for the database and its journal together, so never raise the cap without the "
    "disk."
)


def test_the_disk_is_2_gb_in_fly_toml_and_in_the_create_command():
    assert _fly()["mounts"][0]["initial_size"] == "2gb"
    create = re.search(r"^fly volumes create data --size (\d+) ", _read("DEPLOY.md"), re.MULTILINE)
    assert create and create.group(1) == "2"
    assert _fly()["vm"][0]["memory"] == "1gb"  # memory is a different setting and stays


def test_the_disk_is_three_times_the_store_cap():
    size = _fly()["mounts"][0]["initial_size"]
    assert size.endswith("gb")
    disk = int(size[:-2]) * 1024**3
    cap = int(_fly().get("env", {}).get("VETLAYER_SITE_MAX_STORE_BYTES", DEFAULT_MAX_STORE_BYTES))
    # Deleting a full store needs the database and a journal of the same size. Measured: twice the
    # cap when every report is as large as allowed, 2.6 to 3 times for ordinary small reports,
    # 4.16 times when every report is about 2,000 bytes.
    assert disk >= 3 * cap, "raise the disk before the cap"
    create = re.search(r"--size (\d+) ", _read("DEPLOY.md"))
    assert create and int(create.group(1)) * 1024**3 == disk  # the two sizes agree


def test_deploy_md_says_the_disk_must_be_three_times_the_cap():
    assert DISK_SENTENCE in _read("DEPLOY.md")
