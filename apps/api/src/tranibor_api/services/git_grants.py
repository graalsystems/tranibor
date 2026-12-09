# SPDX-License-Identifier: Apache-2.0
"""The git credentials of a run whose scope holds several repositories (ADR 0275 §8).

A scope of one is untouched: `POST /internal/runs/{id}/git-token` mints one installation token for its one
repository, as before (S22-07). A scope of several gets ONE installation token per GitHub owner, opening
that owner's repositories of the scope and no other, with the runner's permissions (`contents: write`),
and one more, `contents: read`, for its read-only members.

- **Every owner must be claimed** by the run's organisation (ADR 0073): an installation it claimed on that
  account, not suspended. On a single-organisation instance one sync claims a freshly installed App first,
  as `installation_for_owner` does for a connector. An unclaimed owner refuses the whole scope: the
  orchestrator asks `unclaimed_owners` at `prepare_stage`, before any budget is spent, and the token
  endpoint refuses it again (409 `owner_unclaimed`) for a run prepared before the check.
- **A read-only member** (`access: read`) gets its own grant, minted `contents: read`: GitHub has no token
  that writes to one repository and only reads another, so an owner with members of both kinds gets two
  grants. The runner never pushes a read-only member (ADR 0275 §4); the credential holds it too, so a token
  that leaks from the workspace cannot write where the project said read.
- **Without an App** nothing is minted, for one member or ten: the run clones without a credential, as a
  scope of one does. A forge reached through a connector's own token (GitLab's Maintainer token, ADR 0275
  "Out of scope") is ONE token for every repository of its host, whatever the scope.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from datetime import UTC, datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from ..errors import ApiError, conflict
from ..schemas.tickets import GitGrant, GitToken
from . import github_app_credentials
from .github_app import get_github_app, installation_for_owner

#: The problem code of a scope that names a GitHub owner its organisation did not claim.
OWNER_UNCLAIMED = "owner_unclaimed"

_GITHUB_URL = re.compile(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?/?")


def github_repository(url: str) -> str | None:
    """`owner/name` of an https GitHub URL, `None` otherwise (a repository elsewhere has no App)."""
    found = _GITHUB_URL.fullmatch(url.strip())
    return f"{found.group(1)}/{found.group(2)}" if found else None


def repositories_by_owner(urls: Iterable[str]) -> dict[str, list[str]]:
    """`{owner: [owner/name, ...]}` of the GitHub repositories among `urls`, in their order. GitHub's
    accounts ignore case: an owner is one key, spelt as it was first written."""
    grouped: dict[str, list[str]] = {}
    spelt: dict[str, str] = {}
    for url in urls:
        repository = github_repository(url)
        if repository is None:
            continue
        owner = spelt.setdefault(repository.split("/", 1)[0].lower(), repository.split("/", 1)[0])
        if repository not in (names := grouped.setdefault(owner, [])):
            names.append(repository)
    return grouped


async def _installations(session: AsyncSession, org_id: str, owners: Iterable[str]) -> dict[str, int | None]:
    """The installation `org_id` claimed on each owner, `None` where it claimed none (ADR 0073)."""
    port = get_github_app()
    found: dict[str, int | None] = {}
    for owner in owners:
        row = await installation_for_owner(session, org_id, owner, port)
        found[owner] = row.id if row is not None else None
    return found


async def unclaimed_owners(session: AsyncSession, org_id: str, urls: Iterable[str]) -> list[str]:
    """The GitHub owners of a scope of several repositories that `org_id` has not claimed: the
    orchestrator refuses such a scope at `prepare_stage`, before any budget (ADR 0275 §8).

    Empty for a scope of one (it behaves as today: a token, or none), without an App (nothing is minted,
    so nothing to refuse) and for repositories off GitHub."""
    urls = list(urls)
    if len(urls) < 2:
        return []
    owners = repositories_by_owner(urls)
    if not owners or await github_app_credentials.refresh(session) is None:
        return []
    return [
        owner for owner, claimed in (await _installations(session, org_id, owners)).items() if not claimed
    ]


def owners_unclaimed(owners: list[str]) -> ApiError:
    """409 `owner_unclaimed`: the scope names a GitHub owner the organisation did not claim."""
    detail = (
        f"the GitHub App is not installed for this organisation on {', '.join(f'`{o}`' for o in owners)}: "
        "no token is minted for a scope that holds one of its repositories (ADR 0275 §8)"
    )
    return conflict(detail, extra={"code": OWNER_UNCLAIMED, "owners": owners})


#: A read-only member's grant: it clones, it never pushes.
READ_PERMISSIONS = {"contents": "read", "metadata": "read"}


async def scope_git_token(
    session: AsyncSession,
    org_id: str,
    urls: list[str],
    lead: str | None,
    read_only: Collection[str] = (),
) -> GitToken:
    """The git token of a run whose scope holds the repositories `urls` (several), `lead` being its lead
    member's `owner/name` and `read_only` the URLs of its `access: read` members: one grant per owner and
    access, and the lead's grant in the single fields."""
    from tranibor_adapters.github import RUNNER_PERMISSIONS, GitHubAppAuth

    app = await github_app_credentials.refresh(session)
    owners = repositories_by_owner(urls)
    if app is None or not owners:
        return GitToken(token=None, repository=lead)
    claimed = await _installations(session, org_id, owners)
    if missing := [owner for owner, installation in claimed.items() if installation is None]:
        raise owners_unclaimed(missing)
    read = {name.lower() for url in read_only if (name := github_repository(url)) is not None}
    grants: list[GitGrant] = []
    async with httpx.AsyncClient(timeout=20) as client:
        for owner, repositories in owners.items():
            auth = GitHubAppAuth(
                app_id=app.app_id,
                private_key=app.private_key,
                pinned_installation=claimed[owner],
                pinned_account=owner,
            )
            # Clone and push its branches: `contents: write`, nothing else; the platform opens the PRs. A
            # read-only member clones only: `contents: read`, in a grant of its own.
            written = [r for r in repositories if r.lower() not in read]
            only_read = [r for r in repositories if r.lower() in read]
            for names, permissions in ((written, RUNNER_PERMISSIONS), (only_read, READ_PERMISSIONS)):
                if not names:
                    continue
                minted = await auth.token_for_repositories(client, names, permissions=permissions, ttl_s=3600)
                grants.append(
                    GitGrant(
                        owner=owner,
                        repositories=names,
                        token=minted.token,
                        expires_at=datetime.fromtimestamp(minted.expires_at, tz=UTC),
                    )
                )
    led = next((g for g in grants if lead is not None and lead in g.repositories), None)
    return GitToken(
        token=led.token if led else None,
        expires_at=led.expires_at if led else None,
        repository=lead,
        grants=grants,
    )


__all__ = [
    "OWNER_UNCLAIMED",
    "READ_PERMISSIONS",
    "github_repository",
    "owners_unclaimed",
    "repositories_by_owner",
    "scope_git_token",
    "unclaimed_owners",
]
