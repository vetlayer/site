"""The CI check that the pinned vetlayer commit is on the tool's main branch.

The script is run for real against a made-up local git repository: a commit on main passes;
a commit only on another branch, an unknown commit and a malformed rev fail with a plain message.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_pin.py"
GIT_ENV = {
    **os.environ,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_SYSTEM": os.devnull,
}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", *args], cwd=cwd, env=GIT_ENV, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@pytest.fixture(scope="module")
def tool_repo(tmp_path_factory) -> dict[str, object]:
    """A made-up tool repository: two commits on main, one more on a side branch."""
    path = tmp_path_factory.mktemp("tool")
    git(path, "init", "-q", "-b", "main")
    (path / "a.txt").write_text("a")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "one")
    first = git(path, "rev-parse", "HEAD")
    (path / "b.txt").write_text("b")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "two")
    on_main = git(path, "rev-parse", "HEAD")
    git(path, "checkout", "-q", "-b", "side")
    (path / "c.txt").write_text("c")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "side")
    on_side = git(path, "rev-parse", "HEAD")
    git(path, "checkout", "-q", "main")
    return {"path": path, "first": first, "on_main": on_main, "on_side": on_side}


def pyproject_with(tmp_path: Path, rev: str) -> Path:
    file = tmp_path / "pyproject.toml"
    file.write_text(
        "[project]\nname = 'x'\n\n[tool.uv.sources]\n"
        f'vetlayer = {{ git = "https://example.invalid/vetlayer", rev = "{rev}" }}\n'
    )
    return file


def run_check(pyproject: Path, repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--pyproject", str(pyproject), "--repo", str(repo)],
        env=GIT_ENV,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_a_commit_on_main_passes(tool_repo, tmp_path):
    for rev in (tool_repo["first"], tool_repo["on_main"]):
        done = run_check(pyproject_with(tmp_path, str(rev)), tool_repo["path"])
        assert done.returncode == 0, done.stdout + done.stderr


def test_a_commit_only_on_another_branch_fails_with_a_plain_message(tool_repo, tmp_path):
    done = run_check(pyproject_with(tmp_path, str(tool_repo["on_side"])), tool_repo["path"])
    assert done.returncode == 1
    assert "is not on the main branch" in done.stdout + done.stderr


def test_an_unknown_commit_fails_with_a_plain_message(tool_repo, tmp_path):
    done = run_check(
        pyproject_with(tmp_path, "0123456789abcdef0123456789abcdef01234567"), tool_repo["path"]
    )
    assert done.returncode == 1
    assert "is not on the main branch" in done.stdout + done.stderr
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize(
    "rev",
    [
        "main",
        "06cf3a4",
        "",
        "--upload-pack=touch /tmp/x",
        "06CF3A4311AFEF7FF51BDADEA5A1074B30D1DE79",
        "06cf3a4311afef7ff51bdadea5a1074b30d1de79\n",
        "06cf3a4311afef7ff51bdadea5a1074b30d1de79x",
        "g6cf3a4311afef7ff51bdadea5a1074b30d1de79",
    ],
)
def test_a_malformed_rev_fails_before_any_git_command(rev, tool_repo, tmp_path):
    # An unusable repository: if git were started, this would fail in a different way.
    done = run_check(pyproject_with(tmp_path, rev.replace("\n", "\\n")), tmp_path / "no-such-repo")
    assert done.returncode == 1
    assert "40 hex" in done.stdout + done.stderr


def test_a_missing_or_wrong_pyproject_fails_plainly(tool_repo, tmp_path):
    done = run_check(tmp_path / "missing.toml", tool_repo["path"])
    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    (tmp_path / "empty.toml").write_text("[project]\nname = 'x'\n")
    done = run_check(tmp_path / "empty.toml", tool_repo["path"])
    assert done.returncode == 1
    assert "Traceback" not in done.stderr


def test_a_repository_that_cannot_be_cloned_fails_plainly(tool_repo, tmp_path):
    done = run_check(pyproject_with(tmp_path, str(tool_repo["on_main"])), tmp_path / "no-such-repo")
    assert done.returncode == 1
    assert "Traceback" not in done.stderr


def test_the_workflow_runs_it_in_a_job_of_its_own_and_formats_in_the_test_job():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "\n  pin:\n" in text
    assert "scripts/check_pin.py" in text
    assert "https://github.com/vetlayer/vetlayer" in (SCRIPT.read_text())
    assert "uv run ruff format --check" in text
