"""Repository hygiene: agent settings, workflow pins and the vetlayer pin."""

import re
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


def agent_settings_dir() -> Path:
    """`bootstrap/claude` until the maintainer moves it, then `.claude`."""
    bootstrap = ROOT / "bootstrap" / "claude"
    return bootstrap if bootstrap.exists() else ROOT / ".claude"


def test_agent_settings_and_agents_exist():
    base = agent_settings_dir()
    assert (base / "settings.json").is_file()
    assert sorted(p.name for p in (base / "agents").glob("*.md")) == [
        "implementer.md",
        "planner.md",
        "reviewer.md",
    ]


def test_dot_claude_is_not_tracked_before_the_maintainer_moves_it():
    if not (ROOT / "bootstrap" / "claude").exists():
        pytest.skip("bootstrap/claude has been moved to .claude by the maintainer")
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    tracked = subprocess.run(
        ["git", "ls-files", ".claude"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    assert tracked.strip() == ""


def test_workflow_actions_are_pinned_to_shas():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, flags=re.MULTILINE)
    assert uses, "the workflow uses no actions, so this test checks nothing"
    for ref in uses:
        _, _, rev = ref.partition("@")
        assert FULL_SHA.match(rev), f"{ref} is not pinned to a full commit SHA"


def test_workflow_has_secrets_and_test_jobs():
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert re.search(r"^  secrets:", text, flags=re.MULTILINE)
    assert re.search(r"^  test:", text, flags=re.MULTILINE)


def test_a_test_run_that_hangs_ends_in_fifteen_minutes():
    # A normal run takes about two minutes; without this GitHub stops a hung one after six hours.
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    job = re.search(r"^  test:\n(.*?)(?=^  \w+:|\Z)", text, flags=re.MULTILINE | re.DOTALL).group(1)
    assert re.findall(r"^    timeout-minutes: (\d+)$", job, flags=re.MULTILINE) == ["15"]


def test_vetlayer_rev_is_a_full_commit_and_matches_the_lock():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    rev = pyproject["tool"]["uv"]["sources"]["vetlayer"]["rev"]
    assert FULL_SHA.match(rev), "the vetlayer rev must be a full 40-character commit"
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    package = next(p for p in lock["package"] if p["name"] == "vetlayer")
    assert package["source"]["git"].endswith(f"#{rev}")
    assert f"rev={rev}" in package["source"]["git"]


def test_python_multipart_is_not_a_direct_dependency():
    # It may arrive through the vetlayer dependency tree; this site declares no form parsing.
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    declared = pyproject["project"]["dependencies"] + pyproject["dependency-groups"]["dev"]
    assert not any("multipart" in d.lower() for d in declared)


def test_readme_documents_the_settings_the_data_and_the_run_command():
    readme = (ROOT / "README.md").read_text()
    assert "not built yet" not in readme
    assert "--no-access-log" in readme
    for name in (
        "VETLAYER_SITE_CONTENT_DIR",
        "VETLAYER_SITE_DATA_DIR",
        "VETLAYER_SITE_MAX_CONCURRENT",
        "VETLAYER_SITE_MAX_STORE_BYTES",
        "VETLAYER_SITE_TRUST_FLY_CLIENT_IP",
        "VETLAYER_SITE_BADGE_HOSTS",
    ):
        assert name in readme, name
    assert "up to 7 days" in readme and "no IP" in readme.replace("**", "")
    assert "at the latest" in readme and "the time" in readme
    assert "except an email address they choose to give" in readme
    assert "kept for 7 days" not in readme


def test_readme_says_what_the_header_echo_check_does_not_catch():
    readme = (ROOT / "README.md").read_text()
    assert "cannot catch a server that already has the value" in readme
    assert "any run of 12 characters of its credential" in readme
    assert "characters inserted between the key's characters" in readme
    assert "a decoded `Basic` value" in readme
    assert "4 to 7 characters is matched only whole" in readme
    assert "contains part of the header value" in readme


def test_readme_describes_the_opt_in_badge_and_makes_no_claim_that_is_no_longer_true():
    readme = (ROOT / "README.md").read_text()
    for needle in (
        "opt-in",
        "`VetLayer: not enabled`",
        "`VetLayer: not linted`",
        "never counts",
        "no command yet that stores a scanner or an owner report",
        "up to an hour",
        "`visitor`, `scanner` or `owner`",
    ):
        assert needle in readme, needle
    assert "anyone can change what its badge shows" not in readme
    assert "tells anyone who asks for a host" not in readme
    assert "shows to anyone who asks" not in readme


def test_readme_says_the_size_cap_deletes_visitor_reports_first():
    readme = (ROOT / "README.md").read_text()
    assert readme.count("visitor reports first, oldest first") == 1
    assert "visitor reports are deleted first, oldest first" in readme


def test_the_docs_say_where_an_address_can_come_from():
    for name in ("README.md", "DEPLOY.md"):
        text = (ROOT / name).read_text()
        assert "a report page" in text and "the homepage" in text, name
        assert "the host column is empty" in text, name


def test_readme_says_the_report_form_also_sends_the_reports_id():
    form = (ROOT / "vetlayer_site" / "templates" / "_mail.html").read_text()
    assert 'name="report"' in form
    readme = (ROOT / "README.md").read_text()
    assert "Nothing else is sent" not in readme
    assert "also sends the report's id" in readme


def test_readme_says_the_output_limit_usually_comes_before_the_report_cap():
    from vetlayer_site.runner import MAX_OUTPUT
    from vetlayer_site.storage import MAX_REPORT_BYTES

    readme = (ROOT / "README.md").read_text()
    assert f"capped at {MAX_REPORT_BYTES // 1024} KiB compressed" in readme
    assert MAX_OUTPUT == 1024 * 1024
    assert "the 1 MiB limit on a check's output (above) is usually reached first" in readme


def test_readme_describes_the_three_caps_and_the_one_sentence_for_them():
    from vetlayer_site.app import MAX_PAGE_BYTES
    from vetlayer_site.lint_child import REPORT_TOO_LARGE, TOO_LARGE_ANSWER, TOO_MANY_TOOLS

    readme = (ROOT / "README.md").read_text()
    assert MAX_PAGE_BYTES == 2 * 1024 * 1024
    assert "`MAX_PAGE_BYTES` (2 MiB of UTF-8 bytes" in readme
    assert f"\u201c{REPORT_TOO_LARGE}\u201d" in readme
    assert f"\u201c{TOO_LARGE_ANSWER}\u201d" in readme
    assert f"\u201c{TOO_MANY_TOOLS}\u201d" in readme
    assert "Three limits can leave" in readme
    # the linter's limit is on what it reads from a server; a saved list (--file) has none
    assert "stops at 2000 tools when it reads from a live server" in readme
    assert "All three have one answer" in readme
    for needle in ("2000 tools", "No report for {host}", "502", "nothing is stored"):
        assert needle in readme, needle


# ---------------------------------------------------------------- how the name is written


def test_the_name_is_written_one_way_in_every_tracked_file():
    """VetLayer, wherever a person reads it; lowercase where a machine does. The two places left
    out are the maintainer's own (`.claude/` and CLAUDE.md)."""
    old = "Vet" + "layer"  # in two parts, so that this file does not hold it
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    files = [f for f in listed.split("\0") if f]
    assert "README.md" in files and "vetlayer_site/app.py" in files  # the list is the real one
    found = [
        name
        for name in files
        if not name.startswith(".claude/")
        and name != "CLAUDE.md"
        and (ROOT / name).is_file()
        and (old in name or old.encode() in (ROOT / name).read_bytes())
    ]
    assert found == []
