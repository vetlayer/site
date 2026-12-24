"""Fail unless the pinned vetlayer commit is on the tool's `main` branch.

Reads `rev` of `[tool.uv.sources].vetlayer` from pyproject.toml, makes a bare, blobless clone of
the tool's `main` branch only, and asks git whether the commit is an ancestor of it. A commit
that is only on another branch, or that no one has, is not in that clone, and fails with a plain
message. The rev must be exactly 40 lower-case hex characters before it is used in a command.

    python scripts/check_pin.py [--pyproject pyproject.toml] [--repo URL]

The only network call is the clone, to the tool's public repository.
"""

import argparse
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

DEFAULT_REPO = "https://github.com/vetlayer/vetlayer"
FULL_SHA = re.compile(r"[0-9a-f]{40}")


def fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def read_rev(pyproject: Path) -> str:
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    return data["tool"]["uv"]["sources"]["vetlayer"]["rev"]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    parser.add_argument("--repo", default=DEFAULT_REPO)
    args = parser.parse_args(argv)

    try:
        rev = read_rev(args.pyproject)
    except (OSError, ValueError, KeyError, TypeError) as err:
        return fail(f"could not read the vetlayer rev from {args.pyproject}: {type(err).__name__}")
    if not isinstance(rev, str) or FULL_SHA.fullmatch(rev) is None:
        return fail("the vetlayer rev must be exactly 40 hex characters (a full commit hash)")

    with tempfile.TemporaryDirectory() as tmp:
        clone = Path(tmp) / "tool.git"
        cloned = subprocess.run(
            [
                "git", "clone", "--quiet", "--bare", "--filter=blob:none", "--single-branch",
                "--branch", "main", "--", str(args.repo), str(clone),
            ],
            capture_output=True,
            text=True,
        )  # fmt: skip
        if cloned.returncode != 0:
            return fail(f"could not clone the main branch of {args.repo}")
        # 0: an ancestor of main. 1: known, but not on main. 128: not a commit in this clone.
        asked = subprocess.run(
            ["git", "-C", str(clone), "merge-base", "--is-ancestor", rev, "main"],
            capture_output=True,
            text=True,
        )
    if asked.returncode == 0:
        print(f"ok: {rev} is on the main branch")
        return 0
    return fail(
        f"the pinned vetlayer commit {rev} is not on the main branch of {args.repo}. "
        "Pin a commit that has been merged."
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
