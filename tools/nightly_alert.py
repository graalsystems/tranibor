#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""One issue for a red nightly: opened or updated while it is red, closed when it is green again.

    NEEDS='<toJSON(needs)>' python3 tools/nightly_alert.py --repository owner/name --run-url <url>

The nightly's last job runs it on `main`, after a whole night (`schedule`, or a dispatch of every job). The
issue names the jobs that failed and the date of the first bad night, read from the scheduled runs' own
history. A comment is added only when the set of failing jobs changes, so that a new breakage notifies and
the same red does not. Standard library only; it writes through `gh` (`GH_TOKEN`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

LABELS = ["nightly", "needs-triage"]
#: The titles this tool owns. `nightly failed — <date>` is what the job wrote before: it is taken over.
#: Other workflows share the label (`single-node proof failed`, ...): their issues are not touched.
TITLES = ("nightly is red", "nightly failed")
FIRST_BAD = re.compile(r"<!-- first-bad: (\d{4}-\d{2}-\d{2}) -->")
JOBS = re.compile(r"<!-- jobs: ([^>]*) -->")
GREEN = ("success", "skipped")

#: `(method, path, body) -> decoded answer` of the REST API.
Api = Callable[[str, str, "dict[str, Any] | None"], Any]


def gh_api(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    gh = shutil.which("gh") or "gh"
    command = [gh, "api", "--method", method, path]
    if body is not None:
        command += ["--input", "-"]
    done = subprocess.run(  # noqa: S603 - a fixed program; the path is built here, the body goes on stdin
        command,
        input=json.dumps(body) if body is not None else None,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
    )
    return json.loads(done.stdout) if done.stdout.strip() else None


def failing_jobs(needs: dict[str, Any]) -> list[str]:
    return sorted(name for name, job in needs.items() if job.get("result") not in GREEN)


def first_bad_night(api: Api, repository: str, today: str) -> str:
    """The date of the oldest scheduled run of the current unbroken series of red nights."""
    answer = api(
        "GET",
        f"repos/{repository}/actions/workflows/nightly.yml/runs"
        "?branch=main&event=schedule&status=completed&per_page=100",
        None,
    )
    first = today
    for run in answer["workflow_runs"]:
        if run["conclusion"] == "success":
            break
        if run["conclusion"] != "cancelled":
            first = run["created_at"][:10]
    return first


def open_issues(api: Api, repository: str) -> list[dict[str, Any]]:
    """The nightly's own open issues, the oldest first."""
    listed = api("GET", f"repos/{repository}/issues?state=open&labels=nightly&per_page=100", None)
    ours = [i for i in listed if "pull_request" not in i and str(i["title"]).startswith(TITLES)]
    return sorted(ours, key=lambda issue: int(issue["number"]))


def report(api: Api, repository: str, needs: dict[str, Any], run_url: str, today: str) -> str:
    failed = failing_jobs(needs)
    issues = open_issues(api, repository)
    base = f"repos/{repository}/issues"
    if not failed:
        for issue in issues:
            api("POST", f"{base}/{issue['number']}/comments", {"body": f"Green again: {run_url}"})
            api("PATCH", f"{base}/{issue['number']}", {"state": "closed", "state_reason": "completed"})
        return f"green; closed {len(issues)} issue(s)"

    previous = str(issues[0].get("body") or "") if issues else ""
    known = FIRST_BAD.search(previous)
    first = known.group(1) if known else first_bad_night(api, repository, today)
    title = f"nightly is red since {first}"
    body = (
        f"<!-- first-bad: {first} -->\n<!-- jobs: {','.join(failed)} -->\n"
        f"The nightly has been red since **{first}**.\n\n"
        f"Failing jobs on {today}:\n"
        + "".join(f"- `{name}`\n" for name in failed)
        + f"\nLast run: {run_url}\n"
        "\nThis description is rewritten each night; the issue closes itself on the first green one.\n"
    )
    if not issues:
        created = api("POST", base, {"title": title, "body": body, "labels": LABELS})
        return f"red since {first}; opened #{created['number']}"
    number = issues[0]["number"]
    api("PATCH", f"{base}/{number}", {"title": title, "body": body})
    before = JOBS.search(previous)
    if before is None or before.group(1) != ",".join(failed):
        said = f"Failing jobs are now: {', '.join(failed)}. {run_url}"
        api("POST", f"{base}/{number}/comments", {"body": said})
    for other in issues[1:]:
        api("POST", f"{base}/{other['number']}/comments", {"body": f"Followed in #{number}."})
        api("PATCH", f"{base}/{other['number']}", {"state": "closed", "state_reason": "not_planned"})
    return f"red since {first}; updated #{number}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--repository", required=True)
    parser.add_argument("--run-url", required=True)
    args = parser.parse_args(argv)
    needs = json.loads(os.environ["NEEDS"])
    today = datetime.now(UTC).date().isoformat()
    print(report(gh_api, args.repository, needs, args.run_url, today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
