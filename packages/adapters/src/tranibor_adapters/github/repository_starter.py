# SPDX-License-Identifier: Apache-2.0
"""GitHub's repository starter (ADR 0309 §8): a repository started from a template repository.

`POST /repos/{template_owner}/{template_repo}/generate`, under the template's owner, private unless told
otherwise, with no branch but the default one. The credential is a token of the GitHub App's installation
that the organisation claimed on that owner (ADR 0073), the one whose tokens the delivery's runs clone and
push with: narrowed to `STARTER_PERMISSIONS`, issued for this one start and revoked once it is done. Nothing
here logs or returns it.

Idempotence (ADR 0008). GitHub keeps no key, so the repository's name is the key: the platform derives it
once per proposal, and the template is fixed by the proposal too. A repository of that name under the
owner that was generated from the same template (`template_repository` of `GET /repos/{owner}/{name}`) IS
the one an earlier call started: it is answered, `created` false. One of that name that was not started
from this template is someone else's, and the start is refused. Two starts racing on the name end the same
way: the second's `generate` is refused as a name taken, and the repository is read again.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Final

import httpx
from tranibor_core.applications import RepositoryStartError, StartedRepository

from ..errors import ConfigurationError
from ..project_repository import github_repository
from .auth import GITHUB_API, STARTER_PERMISSIONS, GitHubAppAuth, InstallationToken

#: GitHub refuses a longer description.
DESCRIPTION_MAX: Final = 350
TIMEOUT_S: Final = 20.0
#: The problem codes a refusal carries to the API (`RepositoryStartError.code`).
NOT_PERMITTED: Final = "starter_not_permitted"
NAME_TAKEN: Final = "repository_name_taken"
STARTER_UNREADABLE: Final = "starter_unreadable"
FORGE_REFUSED: Final = "forge_refused"
FORGE_UNREACHABLE: Final = "forge_unreachable"


def _message(response: httpx.Response) -> str:
    """GitHub's own sentence for a refusal (its JSON `message`), short; never a header or a token."""
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    said = body.get("message") if isinstance(body, dict) else None
    errors = body.get("errors") if isinstance(body, dict) else None
    detail = "; ".join(str(e.get("message") or e) if isinstance(e, dict) else str(e) for e in errors or [])
    text = " ".join(part for part in (str(said or ""), detail) if part)
    return f"HTTP {response.status_code}: {text[:200]}" if text else f"HTTP {response.status_code}"


@dataclass
class GitHubRepositoryStarter:
    """`RepositoryStarter` on github.com, through one claimed installation of the App (`auth` is pinned)."""

    auth: GitHubAppAuth
    #: A repository started for an application is private: its delivery decides otherwise.
    private: bool = True
    api_url: str = GITHUB_API
    #: Injected by the tests (the scripted transport); a new client per start otherwise.
    client: httpx.AsyncClient | None = None

    @asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self.client is not None:
            yield self.client
            return
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            yield client

    async def start(self, *, starter: str, name: str, description: str, key: str) -> StartedRepository:
        """The repository `name` started from `starter` under the starter's owner; `key` (the proposal's)
        is carried by the name, which the platform fixed when it was proposed."""
        del key  # GitHub keeps no idempotency key: the name and the template are it (module docstring)
        template = github_repository(starter)
        if template is None:
            raise RepositoryStartError(
                f"the starter {starter} is not a github.com repository", code=STARTER_UNREADABLE
            )
        owner = template.split("/", 1)[0]
        try:
            async with self._client() as client:
                token = await self._token(client, owner)
                try:
                    return await self._start(client, token, template, owner, name, description)
                finally:
                    await self.auth.revoke(client, token)
        except httpx.HTTPError as error:
            raise RepositoryStartError(
                f"GitHub did not answer ({type(error).__name__})", code=FORGE_UNREACHABLE
            ) from error

    async def _token(self, client: httpx.AsyncClient, owner: str) -> InstallationToken:
        try:
            return await self.auth.token_for_account(client, owner, permissions=STARTER_PERMISSIONS)
        except ConfigurationError as error:
            raise RepositoryStartError(str(error), code=NOT_PERMITTED) from error
        except httpx.HTTPStatusError as error:
            if error.response.status_code in (403, 404, 422):
                raise RepositoryStartError(
                    f"the GitHub App's installation on `{owner}` may not start a repository: it needs the "
                    "repository permissions Administration (write) and Contents (read) "
                    f"({_message(error.response)})",
                    code=NOT_PERMITTED,
                ) from error
            raise RepositoryStartError(
                f"GitHub refused a token for `{owner}` ({_message(error.response)})", code=FORGE_REFUSED
            ) from error

    async def _start(
        self,
        client: httpx.AsyncClient,
        token: InstallationToken,
        template: str,
        owner: str,
        name: str,
        description: str,
    ) -> StartedRepository:
        headers = {
            "Authorization": f"Bearer {token.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if (found := await self._existing(client, headers, template, owner, name)) is not None:
            return found
        one_line = " ".join(description.split())
        body = {
            "owner": owner,
            "name": name,
            "description": one_line
            if len(one_line) <= DESCRIPTION_MAX
            else one_line[: DESCRIPTION_MAX - 1] + "…",
            "private": self.private,
            "include_all_branches": False,
        }
        response = await client.post(f"{self.api_url}/repos/{template}/generate", headers=headers, json=body)
        if response.status_code == 201:
            return StartedRepository(str(response.json()["html_url"]), created=True)
        if response.status_code == 422:
            # The name was taken meanwhile: by a start of the same proposal, or by someone else.
            if (found := await self._existing(client, headers, template, owner, name)) is not None:
                return found
            raise RepositoryStartError(
                f"GitHub refused to start `{owner}/{name}` from {template} ({_message(response)})",
                code=NAME_TAKEN,
            )
        if response.status_code == 404:
            raise RepositoryStartError(
                f"the starter {template} is not a template repository the GitHub App can read "
                f"({_message(response)})",
                code=STARTER_UNREADABLE,
            )
        if response.status_code == 403:
            raise RepositoryStartError(
                f"GitHub refused to create a repository on `{owner}` ({_message(response)}): the App needs "
                "Administration (write) there",
                code=NOT_PERMITTED,
            )
        raise RepositoryStartError(
            f"GitHub refused to start `{owner}/{name}` ({_message(response)})", code=FORGE_REFUSED
        )

    async def _existing(
        self, client: httpx.AsyncClient, headers: dict[str, str], template: str, owner: str, name: str
    ) -> StartedRepository | None:
        """The repository `owner/name` when it was started from `template`; `None` when there is none; a
        refusal when there is one of that name that was not."""
        response = await client.get(f"{self.api_url}/repos/{owner}/{name}", headers=headers)
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise RepositoryStartError(
                f"GitHub did not say whether `{owner}/{name}` exists ({_message(response)})",
                code=FORGE_REFUSED,
            )
        repository: dict[str, Any] = response.json()
        origin = (repository.get("template_repository") or {}).get("full_name")
        if isinstance(origin, str) and origin.lower() == template.lower():
            return StartedRepository(str(repository["html_url"]), created=False)
        raise RepositoryStartError(
            f"a repository `{owner}/{name}` already exists and was not started from the starter {template}: "
            "propose the application under another name",
            code=NAME_TAKEN,
        )


__all__ = [
    "DESCRIPTION_MAX",
    "FORGE_REFUSED",
    "FORGE_UNREACHABLE",
    "NAME_TAKEN",
    "NOT_PERMITTED",
    "STARTER_UNREADABLE",
    "GitHubRepositoryStarter",
]
