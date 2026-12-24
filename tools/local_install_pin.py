#!/usr/bin/env python3
"""Moves what `docker compose up` pulls by default to a release whose images exist (#3713).

    python3 tools/local_install_pin.py 0.4.0                  # rewrites the defaults
    python3 tools/local_install_pin.py 0.4.0 --pull-request   # and proposes it to main

`tools/bump_version.py` sets the repository's version before the tag, hours before the release publishes its
images: it leaves these defaults alone. The release workflow's last job runs this tool once the images are
pushed and signed. The platform's and the runner's defaults move together, so a local install never runs a
runner of another release than its API (#2086). A default never goes back, and a pre-release moves nothing.
It reads and writes text only: no package of the repository, no dependency.
"""

from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
RELEASE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
#: Each file's defaults, the version in group 2.
DEFAULTS = {
    "compose.yaml": (
        re.compile(r"(\$\{TRANIBOR_VERSION:-)([^}]+)(\})"),
        re.compile(r"(\$\{TRANIBOR_RUNNER_VERSION:-)([^}]+)(\})"),
    ),
    ".env.example": (re.compile(r"^(TRANIBOR_RUNNER_VERSION=)(.*)($)", re.M),),
}
BRANCH = "release/local-install"
AUTHOR = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def _number(version: str) -> tuple[int, ...] | None:
    match = RELEASE.match(version)
    return tuple(int(part) for part in match.groups()) if match else None


def move(version: str, root: pathlib.Path = ROOT) -> list[str]:
    """Raise every default below `version` to it; the files changed."""
    target = _number(version)
    if target is None:
        return []

    def raised(found: re.Match[str]) -> str:
        held = _number(found[2])
        newer = held is not None and held >= target
        return found[0] if newer else f"{found[1]}{version}{found[3]}"

    changed: list[str] = []
    for name, patterns in DEFAULTS.items():
        path = root / name
        before = after = path.read_text(encoding="utf-8")
        for pattern in patterns:
            after, found = pattern.subn(raised, after)
            if not found:
                raise SystemExit(f"{name}: no default matches {pattern.pattern!r}")
        if after != before:
            path.write_text(after, encoding="utf-8")
            changed.append(name)
    return changed


def _run(root: pathlib.Path, program: str, *args: str, check: bool = True) -> str:
    done = subprocess.run(  # noqa: S603 - git or gh; the arguments are this file's and a release number
        [shutil.which(program) or program, *args], cwd=root, check=check, capture_output=True, text=True
    )
    return done.stdout.strip()


def pull_request(version: str, changed: list[str], root: pathlib.Path = ROOT) -> None:
    """Propose the change to main: one branch, rewritten by each release, and one open pull request."""
    title = f"chore(release): the local install pulls {version}"
    body = (
        f"The images of {version} are published: `docker compose up` can pull them by default.\n\n"
        "Opened by the release workflow (`tools/local_install_pin.py`). A pull request opened with the "
        "workflow's own token starts no CI: close and reopen it to run the checks."
    )
    name, email = AUTHOR
    _run(root, "git", "checkout", "-B", BRANCH)
    _run(root, "git", "add", *changed)
    _run(root, "git", "-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-s", "-m", title)
    _run(root, "git", "push", "--force", "origin", BRANCH)
    state = _run(root, "gh", "pr", "view", BRANCH, "--json", "state", "--jq", ".state", check=False)
    if state == "OPEN":
        _run(root, "gh", "pr", "edit", BRANCH, "--title", title, "--body", body)
    else:
        _run(root, "gh", "pr", "create", "--head", BRANCH, "--base", "main", "--title", title, "--body", body)


def main(argv: list[str] | None = None, root: pathlib.Path = ROOT) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("version")
    parser.add_argument("--pull-request", action="store_true", help="commit on a branch and open the PR")
    args = parser.parse_args(argv)
    changed = move(args.version, root)
    if not changed:
        print(f"{args.version}: nothing to move (a pre-release, or the defaults are there already)")
        return 0
    print(f"{', '.join(changed)} → {args.version}")
    if args.pull_request:
        pull_request(args.version, changed, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
