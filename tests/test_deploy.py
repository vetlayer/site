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
        "gray cloud",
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
    "The disk must be at least five times the store cap (`VETLAYER_SITE_MAX_STORE_BYTES`, "
    "300 MiB by default), because deleting a full store was measured to need two to three "
    "times the cap for most sizes of report, and up to 4.8 times in the worst case measured "
    "(about 1,440 MiB at this cap), for the database and its journal together, so never raise the cap without the "
    "disk."
)


def test_the_disk_is_2_gb_in_fly_toml_and_in_the_create_command():
    assert _fly()["mounts"][0]["initial_size"] == "2gb"
    create = re.search(r"^fly volumes create data --size (\d+) ", _read("DEPLOY.md"), re.MULTILINE)
    assert create and create.group(1) == "2"
    assert _fly()["vm"][0]["memory"] == "1gb"  # memory is a different setting and stays


def test_the_disk_is_five_times_the_store_cap():
    size = _fly()["mounts"][0]["initial_size"]
    assert size.endswith("gb")
    disk = int(size[:-2]) * 1024**3
    cap = int(_fly().get("env", {}).get("VETLAYER_SITE_MAX_STORE_BYTES", DEFAULT_MAX_STORE_BYTES))
    # Deleting a full store needs the database and a journal of the same size. Measured: twice the
    # cap when every report is as large as allowed, 2.6 to 3 times for ordinary small reports,
    # 4.16 times when every report is about 2,000 bytes; 4.8 times when every report is about
    # 300 bytes and every host name has 253 characters, which the cap does not count.
    assert disk >= 5 * cap, "raise the disk before the cap"
    create = re.search(r"--size (\d+) ", _read("DEPLOY.md"))
    assert create and int(create.group(1)) * 1024**3 == disk  # the two sizes agree


def test_the_two_default_caps_and_the_readme_agree():
    from vetlayer_site.storage import DEFAULT_MAX_BYTES

    assert DEFAULT_MAX_BYTES == DEFAULT_MAX_STORE_BYTES == 300 * 1024 * 1024
    row = f"| `VETLAYER_SITE_MAX_STORE_BYTES` | `{DEFAULT_MAX_STORE_BYTES}` (300 MiB) |"
    assert row in _read("README.md")


def test_deploy_md_says_the_disk_must_be_five_times_the_cap():
    assert DISK_SENTENCE in _read("DEPLOY.md")


# ---------------------------------------------------------------- the notes from the first deploy


def _section(title: str) -> str:
    """The text of the `## title` section of DEPLOY.md, up to the next `## ` heading."""
    guide = _read("DEPLOY.md")
    start = guide.index(f"\n## {title}") + 1
    end = guide.find("\n## ", start + 1)
    return guide[start : end if end != -1 else len(guide)]


def _step(number: int) -> str:
    guide = _read("DEPLOY.md")
    start = re.search(rf"^## {number}\. ", guide, re.MULTILINE).start()
    end = guide.find("\n## ", start + 1)
    return guide[start : end if end != -1 else len(guide)]


def test_the_status_paragraph_says_what_was_run_and_what_was_not():
    guide = _read("DEPLOY.md")
    status = guide[guide.index("Status of these instructions") : guide.index("\n## ")]
    assert "2026-12-24" in status and "13cab67" in status
    assert "https://vetlayer-site.fly.dev" in status
    assert "502" in status and "429" in status
    assert "steps 1 to 5 have been run and work as written" in status
    assert "Step 6 (domain) was run on 2026-12-25 and works as written" in status
    assert "The checks in step 7 passed at `vetlayer-site.fly.dev` and at `vetlayer.dev`" in status
    # not run yet, by name
    not_run = status[status.index("Not run yet") :]
    for part in ("step 8", "step 9", "Stopping the site"):
        assert part in not_run, part
    assert "step 6" not in not_run
    assert "Every `fly` command below is not tested" not in guide
    # the docker-only claim and the "checked against the documentation" claim stay true
    assert "checked against Fly's documentation" in status and "not run" in status


def test_step_2_says_launch_rewrites_fly_toml_and_adds_a_workflow_and_a_token():
    step = _step(2)
    # look before undoing, and a new app name survives the undo
    assert "```\ngit diff fly.toml\ngit checkout fly.toml\n```" in step and "comments" in step
    assert "If you changed `app`" in step and "make that change again" in step
    assert "rm .github/workflows/fly-deploy.yml" in step
    assert "fly tokens list -a vetlayer-site" in step
    assert "fly tokens revoke <id>" in step
    assert step.index("rm .github/workflows") < step.index("fly tokens list")
    assert step.index("fly tokens list") < step.index("fly tokens revoke")
    assert "revocation time" in step and "asks for no confirmation" in step
    assert "FLY_API_TOKEN" in step and "check whether" in step
    assert "Settings, Secrets and variables, Actions" in step
    # the option exists but was not tried: it is not in the command that was run
    assert "--no-github-workflow" in step and "not tried" in step
    command = "fly launch --copy-config --no-deploy --ha=false --name vetlayer-site --region sjc"
    assert command + "\n" in step  # the tested command, exactly
    assert "--no-github-workflow\n" not in step


def test_the_stop_command_names_the_app_everywhere():
    guide = _read("DEPLOY.md")
    assert "fly scale count 0 -a vetlayer-site" in _section("Stopping the site")
    for match in re.finditer(r"fly scale count 0(?! -a vetlayer-site)", guide):
        raise AssertionError(f"fly scale count 0 without the app name at {match.start()}")


def test_stopping_the_site_says_how_to_come_back_and_what_not_to_do():
    text = _section("Stopping the site")
    assert "```\nfly deploy --ha=false\n```" in text
    assert "one volume" in text.lower() and "`data`" in text
    # the way back is not `fly scale count 1`: that only clones a machine, and there is none
    assert "not `fly scale count 1`" in text
    assert "```\nfly scale count 1" not in text
    assert "clone" in text
    assert "keeps the volume" in text and "volume is still billed" in text
    # one machine again, and no volume deleted by mistake
    assert "```\nfly status\nfly volumes list\n```" in text
    assert "exactly ONE machine" in text and "delete neither" in text
    # a stopped machine starts again on a visit; destroying the app destroys the volume
    assert "fly machine stop" in text and "auto_start_machines" in text
    assert "a visit can start it again" in text
    assert "fly apps destroy vetlayer-site" in text and "cannot be undone" in text
    assert "not documented" in text  # the dashboard, and which volume the deploy takes
    assert "fly apps suspend" not in text


def test_fly_toml_leaves_auto_start_at_its_default_which_the_guide_relies_on():
    assert "auto_start_machines" not in _fly()["http_service"]


def test_step_7_links_to_the_stopping_section_instead_of_repeating_it():
    step = _step(7)
    assert "Take the site down at once with `fly scale count 0`" not in step
    assert "Stopping the site" in step and "#stopping-the-site" in step


def test_launch_day_names_the_domain_commands_and_says_www_is_a_redirect_at_cloudflare():
    text = _section("Launch day")
    for part in (
        "fly certs add vetlayer.dev",
        "fly certs check vetlayer.dev",
        "A and AAAA",
        '"DNS only" (the gray cloud, not the orange one)',
        "from the repository",
        "#6-domain-and-certificate",
        "laptop",
    ):
        assert part in text, part
    assert "Done on 2026-12-25" in text
    assert "`www.vetlayer.dev` is a redirect to `vetlayer.dev`, set at Cloudflare" in text
    assert "not set up" not in text
    step = _step(6)
    assert "Run on 2026-12-25" in step and "redirect" in step
    for name in ("`www.vetlayer.dev`", "`vetlayer.app`", "`vetlayer.io`"):
        assert name in step, name


def test_every_link_inside_the_guide_goes_to_a_heading():
    guide = _read("DEPLOY.md")
    slugs = {
        re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        for heading in re.findall(r"^#+ (.+)$", guide, re.MULTILINE)
    }
    targets = re.findall(r"\]\(#([^)]+)\)", guide)
    assert targets
    for target in targets:
        assert target in slugs, target


def test_the_sections_for_a_phone_come_before_step_1_and_after_the_status():
    guide = _read("DEPLOY.md")
    order = [
        guide.index("Status of these instructions"),
        guide.index("\n## Launch day"),
        guide.index("\n## Stopping the site"),
        guide.index("\n## After a deploy"),
        guide.index("\n## 1. "),
    ]
    assert order == sorted(order)


def test_no_ai_model_and_no_secret_in_deploy_md():
    guide = _read("DEPLOY.md").lower()
    for word in ("claude", "anthropic", "gpt", "openai", "gemini", "llama"):
        assert word not in guide, word
    assert not re.search(r"fo1_[a-z0-9_-]{10,}|fm2_[a-z0-9_-]{10,}", guide)


# ---------------------------------------------------------------- "After a deploy" is what the site answers

ADDRESS = re.compile(
    r"^- (https://vetlayer\.dev(/[^\s#]*)(#\S+)?)\n  (\d{3})\. (.*)$", re.MULTILINE
)


@pytest.fixture
def real_site(data_dir):
    from fastapi.testclient import TestClient

    from vetlayer_site.app import create_app

    app = create_app(Settings(content_dir=ROOT / "content", data_dir=data_dir))
    return TestClient(app, follow_redirects=False)


def test_after_a_deploy_lists_the_addresses_and_the_site_answers_each_as_written(real_site):
    import html

    text = _section("After a deploy")
    found = ADDRESS.findall(text)
    assert len(found) == text.count("\n- ")  # no entry is skipped for its layout
    paths = [path for _, path, _, _, _ in found]
    for expected in (
        "/healthz",
        "/",
        "/rules",
        "/example",
        "/static/site.css",
        "/static/preview.png",
    ):
        assert expected in paths, expected
    assert any(p.startswith("/lint/") for p in paths)  # the "gone" page
    for _, path, fragment, status, description in found:
        response = real_site.get(path)
        assert response.status_code == int(status), path
        body = html.unescape(response.text) if "text" in response.headers["content-type"] else ""
        for phrase in re.findall(r"`([^`]+)`", description):
            assert phrase == body if path == "/healthz" else phrase in body, (path, phrase)
        if fragment:
            assert f'id="{fragment[1:]}"' in body, fragment
    assert any(fragment == "#r9" for _, _, fragment, _, _ in found)


def test_after_a_deploy_says_what_works_on_a_phone_and_what_domain_to_use():
    text = _section("After a deploy")
    assert "Everything in this list works on a phone" in text and "Step 7 needs the laptop" in text
    # the first deploy is older than one of the files, and the site has no robots.txt
    assert "`13cab67`" in text and "`preview.png`" in text and "robots.txt" not in text
    assert "https://vetlayer-site.fly.dev" in text and "answers too" in text
    assert "until step 6" not in text
