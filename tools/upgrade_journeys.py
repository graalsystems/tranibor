#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Four real journeys against a deployed instance, after an upgrade (ADR 0375).

    export TRANIBOR_TOKEN=...   # a personal API token of scope `*`
    python3 tools/upgrade_journeys.py --url https://console.example.org --project org:project

1. **sign-in**: the sign-in page answers, a way to sign in is offered, the token names a person;
2. **ask**: a new discussion answers one short question, then is erased;
3. **artifact**: one of the person's artifacts (or one shared with them) opens and has content;
4. **work item**: a new item of the test project is started, leaves its first state, and is stopped.

It WRITES: one discussion (erased) and one work item (stopped, it stays), and it spends what one question
and the start of one stage cost. Give it a project kept for this. It does not exercise the identity
provider's own sign-in page: sign in once in a browser for that.

Standard library only. Exit code 0 when every journey held, 1 otherwise; a journey that was not run says so.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.error
from collections.abc import Callable
from typing import Any

# A sibling script, not a package: found on the path because this file is run from `tools/`.
from local_install_check import Console  # type: ignore[import-not-found]

QUESTION = "Answer with the single word: ready."
TITLE = "Upgrade journey: check that a work item moves"


class JourneyError(Exception):
    """What the journey expected and did not get."""


def expect(client: Console, method: str, path: str, *statuses: int, body: Any = None) -> Any:
    status, payload = client.request(method, path, body)
    if status not in statuses:
        raise JourneyError(f"{method} {path} answered {status}: {str(payload)[:300]}")
    return payload


def sign_in(client: Console, args: argparse.Namespace) -> str:
    expect(client, "GET", "/login", 200)
    if not expect(client, "GET", "/api/v1/auth/methods", 200).get("methods"):
        raise JourneyError("the sign-in page has no way to sign in")
    me = expect(client, "GET", "/api/v1/me", 200)
    if not args.org:
        args.org = next((each["org"] for each in me["memberships"]), "")
    if not args.org:
        raise JourneyError(f"{me['email']} belongs to no organisation")
    return f"{me['email']} in {args.org}"


def ask(client: Console, args: argparse.Namespace) -> str:
    opened = expect(client, "POST", "/api/v1/me/conversations", 200, 201, body={"org": args.org})
    path = f"/api/v1/me/conversations/{opened['id']}"
    try:
        answer = expect(client, "POST", f"{path}/messages", 200, body={"input": QUESTION, "stream": False})
        if answer.get("status") != "completed" or not str(answer.get("output_text", "")).strip():
            raise JourneyError(f"no answer: {answer.get('status')} {answer.get('error')}")
        return f"answered {str(answer['output_text']).strip()[:60]!r}"
    finally:
        client.request("DELETE", path)


def artifact(client: Console, args: argparse.Namespace) -> str:
    wanted = args.artifact
    if not wanted:
        for listing in ("/api/v1/me/artifacts", "/api/v1/me/artifacts/shared"):
            items = expect(client, "GET", listing, 200)["items"]
            found = [each["id"] for each in items if each.get("version") or each.get("published_version")]
            if found:
                wanted = found[0]
                break
    if not wanted:
        raise JourneyError("no artifact to open: make one in a discussion, or pass --artifact")
    head = expect(client, "GET", f"/api/v1/artifacts/{wanted}", 200)
    version = head.get("version") if head.get("access") == "owner" else head.get("published_version")
    content = expect(client, "GET", f"/api/v1/artifacts/{wanted}/versions/{version}/content", 200)
    if content in (None, "", {}):
        raise JourneyError(f"artifact {wanted} version {version} is empty")
    return f"{wanted} version {version}"


def work_item(client: Console, args: argparse.Namespace) -> str:
    created = expect(
        client,
        "POST",
        f"/api/v1/projects/{args.project}/work-items",
        201,
        body={"title": TITLE, "body": "Made by tools/upgrade_journeys.py. Nothing to do.", "start": False},
    )
    path = f"/api/v1/work-items/{created['id']}"
    first = created["state"]
    expect(client, "POST", f"{path}/actions", 202, body={"action": "mark_agent_ready"})
    try:
        deadline = time.monotonic() + args.timeout
        while True:
            item = expect(client, "GET", path, 200)
            if item["state"] != first:
                return f"{item['tracker_key']}: {first} -> {item['state']}"
            if time.monotonic() > deadline:
                raise JourneyError(
                    f"{item['tracker_key']} is still {first} after {args.timeout:.0f} s "
                    f"(workflow: {item.get('workflow_status')}, failure: {item.get('failure')})"
                )
            time.sleep(args.interval)
    finally:
        client.request("POST", f"{path}/actions", {"action": "stop", "reason": "upgrade journey done"})


#: What a journey can meet that is its failure, not the command's.
BROKEN = (JourneyError, urllib.error.URLError, TimeoutError, KeyError, TypeError, AttributeError)

JOURNEYS: list[tuple[str, Callable[[Console, argparse.Namespace], str]]] = [
    ("sign-in", sign_in),
    ("ask", ask),
    ("artifact", artifact),
    ("work item", work_item),
]


def run(client: Console, args: argparse.Namespace) -> int:
    failed = 0
    for name, journey in JOURNEYS:
        if name == "work item" and not args.project:
            print(f"SKIP  {name}: no --project given (NOT CHECKED)")
            failed += 1
            continue
        try:
            print(f"ok    {name}: {journey(client, args)}", flush=True)
        except BROKEN as error:
            print(f"FAIL  {name}: {type(error).__name__}: {error}", flush=True)
            failed += 1
    return 1 if failed else 0


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--url", required=True, help="the console's address")
    parser.add_argument("--project", default="", help="org:project kept for these journeys")
    parser.add_argument("--org", default="", help="the organisation (default: the person's first)")
    parser.add_argument("--artifact", default="", help="the artifact to open (default: the first found)")
    parser.add_argument("--timeout", type=float, default=180, help="seconds for the work item to move")
    parser.add_argument("--interval", type=float, default=3, help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    token = os.environ.get("TRANIBOR_TOKEN", "")
    if not token:
        print("error: set TRANIBOR_TOKEN to a personal API token of scope `*`", file=sys.stderr)
        return 2
    if not args.url.startswith(("https://", "http://localhost", "http://127.0.0.1")):
        print("error: --url must be https (the token travels in it)", file=sys.stderr)
        return 2
    client = Console(args.url)
    client.opener.addheaders = [("Authorization", f"Bearer {token}")]
    return run(client, args)


if __name__ == "__main__":
    sys.exit(main())
