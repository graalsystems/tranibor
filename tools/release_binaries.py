#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""The release's native binaries: which there are, and which were already built for a commit (ADR 0377).

    python3 tools/release_binaries.py matrix --only tranibor-macos-arm64     # the build matrix of a selection
    python3 tools/release_binaries.py plan --commit <sha> --repository owner/name  # by hand: a report
    python3 tools/release_binaries.py plan --commit <sha> --out DIR                # the release: the files

`release-binaries.yml` builds and smoke-tests them. Dispatched by hand on the version commit, it does so
BEFORE the tag; `release.yml` then runs `plan`, takes what exists for exactly the tagged commit and builds
the rest. The planning is a job of its own on Linux: a macOS job cannot decide to skip itself before a macOS
runner has taken it, and that wait is what this avoids.

**What is reused**, all of it checked here on the API's answers, whatever the query asked for:

* a run of `release-binaries.yml` itself, started by `workflow_dispatch` (never a pull request, never the
  same steps called by another workflow), in this repository and from no fork, whose head is the commit;
* the target's own job in that run's latest attempt succeeded, so its smoke test passed: the other jobs of
  the run may have failed, or still be running;
* its artifact is not expired, belongs to that run and that commit, and the bytes received have the digest
  the API announces and hold the one file expected.

Anything else, an API that does not answer included, means "build it": without a build ahead, the release
does what it always did. Nothing here signs: the cosign signature is made by `release.yml` on the tag.

Standard library only: it runs before the workspace is installed.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKFLOW = "release-binaries.yml"
EVENT = "workflow_dispatch"
#: What `--only` says when nothing is left to build.
NOTHING = "none"
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
REPOSITORY = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")

#: `GET <path>` of the REST API, as bytes.
Fetch = Callable[[str], bytes]


class ApiError(Exception):
    """The API did not answer, or not with what it documents."""


@dataclasses.dataclass(frozen=True)
class Target:
    kind: str
    name: str
    runner: str
    #: Options of `tools/cli_binary/build.py` and `smoke.py`.
    build: str = ""
    smoke: str = ""

    @property
    def title(self) -> str:
        """The name of its job, which is how `plan` finds it in a run."""
        return f"{self.kind} binary ({self.name})"

    @property
    def artifact(self) -> str:
        return f"{self.kind}-{self.name}"


# Linux builds in the manylinux_2_28 image (glibc 2.28: RHEL 8, Debian 10, Ubuntu 18.10 on), and the smoke
# test runs it again in `debian:bookworm-slim`, which has no Python. GitHub's Intel Macs vary sixfold with the
# hour: their start-up time warns, it does not stop.
_LINUX = {"build": "--manylinux", "smoke": "--container debian:bookworm-slim"}
_INTEL_MAC = {"smoke": "--warm-start-advisory"}
#: The five of the CLI (S62-07) and the four of the runner (S89-26b: none for Windows, ADR 0262 section 10),
#: each on a runner of its own system and architecture: Nuitka does not cross-compile.
TARGETS = (
    Target("cli", "tranibor-linux-x86_64", "ubuntu-24.04", **_LINUX),
    Target("cli", "tranibor-linux-arm64", "ubuntu-24.04-arm", **_LINUX),
    Target("cli", "tranibor-macos-arm64", "macos-15"),
    Target("cli", "tranibor-macos-x86_64", "macos-15-intel", **_INTEL_MAC),
    Target("cli", "tranibor-windows-x86_64.exe", "windows-2022"),
    Target("outpost", "tranibor-outpost-linux-x86_64", "ubuntu-24.04", **_LINUX),
    Target("outpost", "tranibor-outpost-linux-arm64", "ubuntu-24.04-arm", **_LINUX),
    Target("outpost", "tranibor-outpost-macos-arm64", "macos-15"),
    Target("outpost", "tranibor-outpost-macos-x86_64", "macos-15-intel", **_INTEL_MAC),
)


def select(only: str) -> list[Target]:
    """`all`, `cli`, `outpost`, `none`, or names separated by spaces; anything else is refused."""
    words = only.split()
    if words == [NOTHING]:
        return []
    chosen: set[str] = set()
    for word in words:
        names = {t.name for t in TARGETS if word in ("all", t.kind, t.name)}
        if not names:
            raise ValueError(f"not a target: {word!r}")
        chosen |= names
    if not chosen:
        raise ValueError("no target named")
    return [target for target in TARGETS if target.name in chosen]


def matrix(targets: list[Target]) -> list[dict[str, str]]:
    """The rows of `strategy.matrix.include`. GitHub refuses an empty matrix, and a job skipped by an `if`
    would skip every job after it: with nothing to build, one row on Linux does nothing and succeeds."""
    if not targets:
        return [
            {
                "title": "nothing left to build",
                "kind": NOTHING,
                "name": "",
                "runner": "ubuntu-24.04",
                "build": "",
                "smoke": "",
            }
        ]
    return [{"title": t.title, **dataclasses.asdict(t)} for t in targets]


def tree_version(root: pathlib.Path = ROOT) -> str:
    """The version both programs of this checkout print."""
    found = set()
    for package in ("cli", "outpost"):
        text = (root / "packages" / package / "pyproject.toml").read_text(encoding="utf-8")
        line = re.search(r'^version = "([0-9A-Za-z.+-]+)"$', text, re.M)
        if line is None:
            raise ValueError(f"packages/{package}/pyproject.toml has no version")
        found.add(line.group(1))
    if len(found) != 1:
        raise ValueError(f"the two programs have different versions: {sorted(found)}")
    return found.pop()


def expected_version(tag: str, root: pathlib.Path = ROOT) -> str:
    """The version each binary must print: the tree's, which a tag, when there is one, must name."""
    version = tree_version(root)
    if tag and tag.removeprefix("v") != version:
        raise ValueError(f"the tag {tag!r} is not the version of this commit, {version}")
    return version


# --- what was built ahead ---


def gh_fetch(path: str, attempts: int = 3, pause_s: float = 3.0) -> bytes:
    gh = shutil.which("gh") or "gh"
    error = ""
    for attempt in range(attempts):
        if attempt:
            time.sleep(pause_s * attempt)
        try:
            done = subprocess.run(  # noqa: S603 - a fixed program; the path is built here
                [gh, "api", path], capture_output=True, check=False, timeout=300
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = str(exc)
            continue
        if done.returncode == 0:
            return done.stdout
        error = done.stderr.decode("utf-8", "replace")
    raise ApiError(f"cannot read {path}: {' '.join(error.split())[:300]}")


def _pages(fetch: Fetch, path: str, key: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    separator = "&" if "?" in path else "?"
    for page in range(1, 11):
        try:
            answer = json.loads(fetch(f"{path}{separator}per_page=100&page={page}"))
            found = list(answer[key])
        except (ValueError, KeyError, TypeError) as exc:
            raise ApiError(f"unexpected answer for {path}: {exc!r}") from exc
        items += found
        if len(found) < 100:
            break
    return items


@dataclasses.dataclass(frozen=True)
class Built:
    """A target's artifact, built ahead for the commit."""

    target: Target
    run: int
    artifact: int
    digest: str


def _built_ahead(run: dict[str, Any], repository: str, commit: str) -> bool:
    return (
        run["event"] == EVENT
        and run["head_sha"] == commit
        and str(run["path"]).split("@", maxsplit=1)[0] == f".github/workflows/{WORKFLOW}"
        and run["repository"]["full_name"].lower() == repository.lower()
        # Null once the fork a run came from is deleted.
        and (run.get("head_repository") or {}).get("full_name", "").lower() == repository.lower()
    )


def _usable(artifact: dict[str, Any], run: dict[str, Any]) -> bool:
    origin = artifact.get("workflow_run") or {}
    return (
        artifact["expired"] is False
        and DIGEST.fullmatch(str(artifact.get("digest"))) is not None
        and origin.get("id") == run["id"]
        and origin.get("head_sha") == run["head_sha"]
        and origin.get("repository_id") == run["repository"]["id"]
        and origin.get("head_repository_id") == run["repository"]["id"]
    )


def find(fetch: Fetch, repository: str, commit: str) -> tuple[dict[str, Built], list[str]]:
    """What was built ahead for `commit`, by name, the newest run first; and why the rest was not taken."""
    base = f"repos/{repository}/actions"
    found: dict[str, Built] = {}
    notes: list[str] = []
    try:
        query = f"{base}/workflows/{WORKFLOW}/runs?event={EVENT}&head_sha={commit}"
        runs = [run for run in _pages(fetch, query, "workflow_runs") if _built_ahead(run, repository, commit)]
        for run in sorted(runs, key=lambda each: int(each["id"]), reverse=True):
            jobs = {
                job["name"]: job
                for job in _pages(fetch, f"{base}/runs/{run['id']}/jobs?filter=latest", "jobs")
            }
            artifacts = _pages(fetch, f"{base}/runs/{run['id']}/artifacts", "artifacts")
            for target in TARGETS:
                job = jobs.get(target.title)
                if job is None or target.name in found:
                    continue
                if job["status"] != "completed" or job["conclusion"] != "success":
                    state = job["conclusion"] if job["status"] == "completed" else job["status"]
                    notes.append(f"{target.name}: {state} in run {run['id']}")
                    continue
                usable = [a for a in artifacts if a["name"] == target.artifact and _usable(a, run)]
                if not usable:
                    notes.append(f"{target.name}: built in run {run['id']}, its artifact is gone")
                    continue
                newest = max(usable, key=lambda each: int(each["id"]))
                found[target.name] = Built(target, int(run["id"]), int(newest["id"]), str(newest["digest"]))
    except ApiError as exc:
        notes.append(str(exc))
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        notes.append(f"the API's answer is not the one expected: {exc!r}")
    return found, [note for note in notes if note.split(":", maxsplit=1)[0] not in found]


def fetch_file(fetch: Fetch, repository: str, built: Built, out: pathlib.Path) -> pathlib.Path:
    """The binary, at `<out>/<kind>/<name>`, or `ApiError`."""
    archive = fetch(f"repos/{repository}/actions/artifacts/{built.artifact}/zip")
    digest = f"sha256:{hashlib.sha256(archive).hexdigest()}"
    if digest != built.digest:
        raise ApiError(f"artifact {built.artifact} has the digest {digest}, not {built.digest}")
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as opened:
            if opened.namelist() != [built.target.name]:
                raise ApiError(f"artifact {built.artifact} holds {opened.namelist()}")
            content = opened.read(built.target.name)
    except zipfile.BadZipFile as exc:
        raise ApiError(f"artifact {built.artifact} is not an archive: {exc}") from exc
    path = out / built.target.kind / built.target.name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def plan(
    fetch: Fetch, repository: str, commit: str, out: pathlib.Path | None
) -> tuple[dict[str, Built], list[str]]:
    """What the release takes; with `out`, only what was really fetched and checked."""
    found, notes = find(fetch, repository, commit)
    if out is None:
        return found, notes
    taken = {}
    for name, built in found.items():
        try:
            fetch_file(fetch, repository, built, out)
        except ApiError as exc:
            notes.append(f"{name}: {exc}")
        else:
            taken[name] = built
    return taken, notes


def _output(**values: str) -> None:
    """To the step's outputs in a workflow, and in the log."""
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    print(lines, end="")
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as out:
            out.write(lines)


def main(argv: list[str] | None = None, fetch: Fetch = gh_fetch) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    building = commands.add_parser("matrix", help="the build matrix of a selection, and the version expected")
    building.add_argument("--only", required=True, help="all, cli, outpost, none, or names")
    building.add_argument("--tag", default="", help="refuse if the commit is not this version")
    planning = commands.add_parser("plan", help="what was built ahead for a commit, and what is missing")
    planning.add_argument("--commit", required=True)
    planning.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    planning.add_argument("--out", type=pathlib.Path, help="fetch the files there, <out>/<kind>/<name>")
    args = parser.parse_args(argv)

    if args.command == "matrix":
        try:
            rows, version = matrix(select(args.only)), expected_version(args.tag)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        _output(include=json.dumps(rows), version=version)
        return 0

    if not SHA.fullmatch(args.commit):
        parser.error("--commit takes a full commit SHA")
    if not REPOSITORY.fullmatch(args.repository):
        parser.error("--repository (or GITHUB_REPOSITORY) takes owner/name")
    taken, notes = plan(fetch, args.repository, args.commit, args.out)
    for built in taken.values():
        print(
            f"{built.target.name}: built ahead in run {built.run}, artifact {built.artifact}, {built.digest}"
        )
    for note in notes:
        print(f"::warning::{note}" if os.environ.get("GITHUB_ACTIONS") else note)
    missing = [target.name for target in TARGETS if target.name not in taken]
    _output(missing=" ".join(missing) or NOTHING)
    return 0


if __name__ == "__main__":
    sys.exit(main())
