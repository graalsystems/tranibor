#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Refuses a release whose commit has no complete, successful run of the full CI (ADR 0375).

    python3 tools/release_gate.py check v1.2.3 --repository owner/name
    python3 tools/release_gate.py note release-notes.md   # reads RELEASE_EMERGENCY and RELEASE_CI_STATE

`release.yml` runs `check` before it builds anything. It only reads (`gh api`, `GH_TOKEN`), so it can
be run by hand against any tag.

**Complete** means all of this, on the tag's exact commit:

* a run of `ci.yml` of a FULL event (`schedule`, `workflow_dispatch`, `merge_group`): a push to `main`
  runs only the jobs its paths call for, so it says nothing about the others;
* completed with the conclusion `success`;
* its `ci-ok` job succeeded, and every job succeeded, or was skipped and is one of `SKIPPABLE`.

A run that is cancelled, still in progress or absent does not count, whatever its finished jobs say.

**The emergency path**: an annotated tag whose message holds a line

    Release-Without-Full-CI: <why this cannot wait for the CI>

is released whatever the CI says, and the release page carries that line and the state of the CI.
That page is public: the reason of a security fix stays neutral (docs/releasing.md).

Standard library only: it runs before the workspace is installed.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from typing import Any

#: The events on which `ci.yml` runs every job (its `changes.outputs.full`).
FULL_EVENTS = ("schedule", "workflow_dispatch", "merge_group")
CI_WORKFLOW = "ci.yml"
GATE_JOB = "ci-ok"
#: The jobs a full run may skip: `images` follows its paths (the release builds, scans and signs its own),
#: the others are switched on by a repository variable. `tests/ci/test_release_gate_job.py` holds this list
#: to `ci.yml`: a new job that a full run can skip turns it red.
SKIPPABLE = frozenset({"images", "personal-install", "desktop-e2e-linux", "desktop-e2e-windows"})
MARKER = re.compile(r"^Release-Without-Full-CI:[ \t]*(.*)$", re.MULTILINE)
#: A reason shorter than this is not one.
MIN_REASON = 15
MAX_REASON = 500

#: `GET <path>` of the REST API, decoded.
Fetch = Callable[[str], Any]


class RefusedError(Exception):
    """The release must not go out; the message says why and what to do."""


@dataclasses.dataclass(frozen=True)
class Tag:
    commit: str
    #: The message of an annotated tag, '' for a lightweight one (which cannot carry the marker).
    message: str


@dataclasses.dataclass(frozen=True)
class CiState:
    complete: bool
    summary: str


@dataclasses.dataclass(frozen=True)
class Verdict:
    ci: CiState
    #: The written reason when the release goes out by the emergency path, '' otherwise.
    emergency: str


def gh_fetch(path: str) -> Any:
    gh = shutil.which("gh") or "gh"
    done = subprocess.run(  # noqa: S603 - a fixed program; the path is built here
        [gh, "api", path], capture_output=True, text=True, check=False, encoding="utf-8"
    )
    if done.returncode != 0:
        raise RefusedError(f"cannot read {path}: {done.stderr.strip() or done.stdout.strip()}")
    return json.loads(done.stdout)


def read_tag(fetch: Fetch, repository: str, tag: str) -> Tag:
    # Through the API, not git: the checkout of a tag push leaves a lightweight local tag, message lost.
    target = fetch(f"repos/{repository}/git/ref/tags/{tag}")["object"]
    if target["type"] == "commit":
        return Tag(commit=target["sha"], message="")
    annotated = fetch(f"repos/{repository}/git/tags/{target['sha']}")
    return Tag(commit=annotated["object"]["sha"], message=annotated.get("message", ""))


def _paginated(fetch: Fetch, path: str, key: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    separator = "&" if "?" in path else "?"
    for page in range(1, 11):
        answer = fetch(f"{path}{separator}per_page=100&page={page}")
        items += answer[key]
        if len(answer[key]) < 100 or len(items) >= answer.get("total_count", 0):
            break
    return items


def job_problems(jobs: list[dict[str, Any]]) -> list[str]:
    """What keeps a successful run from being complete."""
    problems = []
    gate_seen = False
    for job in jobs:
        name, conclusion = str(job["name"]), job.get("conclusion")
        base = name.split(" (", maxsplit=1)[0]
        if base == GATE_JOB and conclusion == "success":
            gate_seen = True
        if conclusion == "success" or (conclusion == "skipped" and base in SKIPPABLE):
            continue
        problems.append(f"{name}: {conclusion or job.get('status')}")
    if not gate_seen:
        problems.append(f"no successful `{GATE_JOB}` job")
    return problems


def ci_state(fetch: Fetch, repository: str, commit: str) -> CiState:
    runs = _paginated(
        fetch, f"repos/{repository}/actions/workflows/{CI_WORKFLOW}/runs?head_sha={commit}", "workflow_runs"
    )
    full = sorted(
        (r for r in runs if r["event"] in FULL_EVENTS and r["head_sha"] == commit),
        key=lambda r: r["created_at"],
        reverse=True,
    )
    if not full:
        targeted = f" ({len(runs)} targeted run(s), which do not count)" if runs else ""
        return CiState(False, f"no full run of {CI_WORKFLOW} on {commit}{targeted}")
    refused: list[str] = []
    for run in full:
        label = f"run {run['id']} ({run['event']})"
        if run["status"] != "completed":
            refused.append(f"{label} is {run['status']}")
            continue
        jobs = _paginated(fetch, f"repos/{repository}/actions/runs/{run['id']}/jobs?filter=latest", "jobs")
        if run["conclusion"] == "success":
            problems = job_problems(jobs)
            if not problems:
                return CiState(True, f"{label} is complete and green on {commit}")
        else:
            problems = [p for p in job_problems(jobs) if not p.startswith("no successful")]
        detail = f": {'; '.join(problems[:8])}" if problems else ""
        if run["conclusion"] == "cancelled":
            detail += f" (nothing failed for sure: `gh run rerun {run['id']} --failed` starts it again)"
        refused.append(f"{label} ended {run['conclusion']}{detail}")
    return CiState(False, f"no complete successful full run on {commit} - " + " | ".join(refused[:3]))


def emergency_reason(message: str) -> str:
    """The marker's reason, '' without a marker; a marker without a real reason is refused."""
    found = MARKER.search(message)
    if found is None:
        return ""
    reason = " ".join(found.group(1).split())[:MAX_REASON]
    if len(reason) < MIN_REASON:
        raise RefusedError(
            f"`Release-Without-Full-CI:` needs a written reason on the same line ({MIN_REASON} "
            f"characters at least), got {reason!r}"
        )
    return reason


def check(fetch: Fetch, repository: str, tag: str, expected_commit: str = "") -> Verdict:
    found = read_tag(fetch, repository, tag)
    if expected_commit and found.commit != expected_commit:
        raise RefusedError(
            f"{tag} now names {found.commit}, this run was started for {expected_commit}: the tag moved"
        )
    state = ci_state(fetch, repository, found.commit)
    if state.complete:
        return Verdict(state, "")
    reason = emergency_reason(found.message)
    if reason:
        return Verdict(state, reason)
    raise RefusedError(
        f"{tag} is not released: {state.summary}.\n"
        "Run the full CI on this commit and wait for it to end green:\n"
        f"    git push origin {found.commit}:refs/heads/release/{tag.removeprefix('v')}\n"
        f"    gh workflow run {CI_WORKFLOW} --ref release/{tag.removeprefix('v')}\n"
        "then re-run the failed jobs of this release (`gh run rerun <id> --failed`).\n"
        "A fix that cannot wait: docs/releasing.md, 'Releasing without a green CI'."
    )


def note(reason: str, state: str) -> str:
    return (
        "> [!WARNING]\n"
        "> **Released without a complete green CI.**\n"
        f"> Reason: {reason.replace('@', '(at)')}\n"
        f"> State of the CI at publication: {state.replace('@', '(at)')}\n\n"
    )


def _one_line(text: str) -> str:
    return " ".join(text.split())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check", help="may this tag be released?")
    checking.add_argument("tag")
    checking.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    checking.add_argument("--commit", default="", help="refuse if the tag names another commit")
    noting = commands.add_parser("note", help="put the emergency notice at the top of the release notes")
    noting.add_argument("file", type=pathlib.Path)
    args = parser.parse_args(argv)

    if args.command == "note":
        reason = os.environ.get("RELEASE_EMERGENCY", "")
        if reason:
            notice = note(reason, os.environ.get("RELEASE_CI_STATE", "unknown"))
            args.file.write_text(notice + args.file.read_text(encoding="utf-8"), encoding="utf-8")
        return 0

    if not args.repository:
        parser.error("--repository (or GITHUB_REPOSITORY) is required")
    try:
        verdict = check(gh_fetch, args.repository, args.tag, args.commit)
    except RefusedError as refused:
        print(f"::error::{str(refused).splitlines()[0]}")
        print(refused, file=sys.stderr)
        return 1
    if verdict.emergency:
        print(f"::warning::released without a complete green CI: {verdict.emergency}")
    print(verdict.ci.summary)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as out:
            out.write(f"emergency={_one_line(verdict.emergency)}\n")
            out.write(f"ci_state={_one_line(verdict.ci.summary)}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
