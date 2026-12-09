"""GitHub facts for a catalogue: stars, licence, archived (ADR 0065).

One GraphQL query per batch of repositories, through the recording client of `_recording`, so a
replayed run reads the same answers the maintainer recorded. The token (`GITHUB_TOKEN`) is only
needed with `--record`; it is an `Authorization` header, which no recording stores.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

GRAPHQL_URL = "https://api.github.com/graphql"
REST_URL = "https://api.github.com/repos"
BATCH = 80
_REPO_URL = re.compile(r"^https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")


class GitHubUnreadableError(RuntimeError):
    """GitHub refused to say whether a repository exists: the run stops rather than drop an entry."""


@dataclass(frozen=True)
class RepoFacts:
    """What the catalogue keeps from a repository."""

    full_name: str
    stars: int
    archived: bool
    licence: str | None  # an SPDX id, `None` when GitHub detects none (or `NOASSERTION`)


def parse_repo(value: str) -> tuple[str, str] | None:
    """`owner/name` or a github.com URL → (owner, name); anything else → `None`."""
    candidate = value.strip()
    match = _REPO_URL.match(candidate)
    if match:
        return match.group(1), match.group(2)
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", candidate):
        owner, _, name = candidate.partition("/")
        return owner, name
    return None


def _query(repos: list[tuple[str, str]]) -> str:
    parts = [
        f"r{i}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) "
        "{ nameWithOwner stargazerCount isArchived licenseInfo { spdxId } }"
        for i, (owner, name) in enumerate(repos)
    ]
    return "query {\n  " + "\n  ".join(parts) + "\n}"


def _facts_of(node: dict[str, Any]) -> RepoFacts:
    spdx = (node.get("licenseInfo") or {}).get("spdxId")
    return RepoFacts(
        full_name=node["nameWithOwner"],
        stars=int(node["stargazerCount"]),
        archived=bool(node["isArchived"]),
        licence=None if spdx in (None, "NOASSERTION") else spdx,
    )


def _public_facts(client: httpx.Client, owner: str, name: str) -> RepoFacts | None:
    """The repository read without the token, as anyone reads a public repository.

    An organisation with an IP allow list refuses a token from an address it does not list (the
    hosted runners' among them) with `FORBIDDEN`, though the repository is public. Read again
    without the `Authorization` header, it answers. The recording is keyed without headers, so the
    replay finds this exchange like any other.
    """
    request = client.build_request("GET", f"{REST_URL}/{owner}/{name}")
    request.headers.pop("Authorization", None)
    response = client.send(request)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise GitHubUnreadableError(
            f"GitHub answered {response.status_code} for {owner}/{name}, with and without the token: "
            "nothing is dropped on an answer that says nothing; record again later"
        )
    body: dict[str, Any] = response.json()
    return _facts_of(
        {
            "nameWithOwner": body["full_name"],
            "stargazerCount": body["stargazers_count"],
            "isArchived": body["archived"],
            "licenseInfo": {"spdxId": (body.get("license") or {}).get("spdx_id")},
        }
    )


def fetch_repo_facts(
    client: httpx.Client,
    repos: list[str],
    *,
    refused: Callable[[list[str], str], None] | None = None,
) -> dict[str, RepoFacts | None]:
    """Facts for each `owner/name`, `None` for a repository GitHub does not know (renamed away, deleted).

    Only GitHub's `NOT_FOUND` makes a repository unknown. Any other error on one repository
    (`FORBIDDEN` from an organisation's IP allow list, say) is read again without the token, and
    raises `GitHubUnreadableError` if that fails too: a refusal is not an absence, and an entry
    dropped on it would leave the catalogue for nothing.

    With `refused` (a best-effort reader: discovery), a batch or a repository GitHub does not
    answer is handed to it with the reason and left out of the result, and the other batches are
    still read: one refused batch does not cost the thousands read around it.

    The batches are sorted so the request bodies, hence the recordings, are stable.
    """
    parsed = sorted({p for r in repos if (p := parse_repo(r))})
    result: dict[str, RepoFacts | None] = {}
    for start in range(0, len(parsed), BATCH):
        batch = parsed[start : start + BATCH]
        try:
            response = client.post(GRAPHQL_URL, json={"query": _query(batch)})
            response.raise_for_status()
        except httpx.HTTPError as error:
            if refused is None:
                raise
            refused([f"{owner}/{name}" for owner, name in batch], _reason(error))
            continue
        payload: dict[str, Any] = response.json()
        data = payload.get("data") or {}
        errors = {
            str(error["path"][0]): str(error.get("type", ""))
            for error in payload.get("errors") or []
            if error.get("path")
        }
        for i, (owner, name) in enumerate(batch):
            node = data.get(f"r{i}")
            key = f"{owner}/{name}"
            if node:
                result[key] = _facts_of(node)
            elif errors.get(f"r{i}", "NOT_FOUND") == "NOT_FOUND":
                result[key] = None
            elif refused is None:
                result[key] = _public_facts(client, owner, name)
            else:
                try:
                    result[key] = _public_facts(client, owner, name)
                except (httpx.HTTPError, GitHubUnreadableError) as error:
                    refused([key], _reason(error))
    return result


def _reason(error: Exception) -> str:
    """What GitHub said, short enough for a log line (a 403's body names the limit it hit)."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"{error.response.status_code} {error.response.text[:200]}"
    return str(error)[:200]
