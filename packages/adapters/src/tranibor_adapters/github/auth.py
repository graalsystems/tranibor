# SPDX-License-Identifier: Apache-2.0
"""GitHub App authentication: App JWT, installation tokens, cache and minimal scope."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt

from ..errors import ConfigurationError

GITHUB_API = "https://api.github.com"
TOKEN_SAFETY_MARGIN_S = 60


#: GitHub's access levels, the narrowest first.
ACCESS_LEVELS = ("read", "write", "admin")


def _held(asked: str, granted: str | None) -> str | None:
    """The level to ask for when the installation holds `granted`: never above either; `None` without it."""
    if granted not in ACCESS_LEVELS or asked not in ACCESS_LEVELS:
        return None
    return min(asked, granted, key=ACCESS_LEVELS.index)


@dataclass(slots=True)
class InstallationToken:
    token: str
    expires_at: float
    repositories: tuple[str, ...] = ()

    @property
    def expired(self) -> bool:
        return time.time() > self.expires_at - TOKEN_SAFETY_MARGIN_S


@dataclass
class GitHubAppAuth:
    """One token per installation and per repository, short-lived (§2.4).

    The App never holds a "broad" token: `token_for()` asks for exactly the repository and the
    permissions needed, and the result is cached until it expires.
    """

    app_id: str
    private_key: str
    base_url: str = GITHUB_API
    #: The installation the platform claimed for the connector's organisation (ADR 0073). When set,
    #: it is used instead of discovering the installation from the repository, so a repository the
    #: organisation did not install the App on never gets a token. Injected server-side.
    pinned_installation: int | None = None
    #: The GitHub account (owner) of the pinned installation; a repository of another owner is refused.
    pinned_account: str | None = None
    _cache: dict[tuple[str, str], InstallationToken] = field(default_factory=dict)

    def app_jwt(self, ttl_s: int = 540) -> str:
        now = int(time.time())
        payload = {"iat": now - 60, "exp": now + ttl_s, "iss": self.app_id}
        return jwt.encode(payload, self.private_key, algorithm="RS256")

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.app_jwt()}", "Accept": "application/vnd.github+json"}

    async def _paginate(
        self, client: httpx.AsyncClient, url: str, headers: dict[str, str], key: str | None
    ) -> list[dict[str, Any]]:
        """Every item of a paginated GitHub list (`per_page=100`, until a short page)."""
        out: list[dict[str, Any]] = []
        page = 1
        while True:
            response = await client.get(url, headers=headers, params={"per_page": 100, "page": page})
            response.raise_for_status()
            body = response.json()
            items = body[key] if key else body
            out.extend(items)
            if len(items) < 100:
                return out
            page += 1

    async def app_info(self, client: httpx.AsyncClient) -> dict[str, Any]:
        """`GET /app`: the App's slug and name (never configured, so never stale)."""
        response = await client.get(f"{self.base_url}/app", headers=self._headers())
        response.raise_for_status()
        return dict(response.json())

    async def list_installations(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """`GET /app/installations` (App JWT), every page."""
        return await self._paginate(client, f"{self.base_url}/app/installations", self._headers(), None)

    async def installation_repositories(
        self, client: httpx.AsyncClient, installation_id: int
    ) -> list[dict[str, Any]]:
        """The repositories an installation can see: an installation token without a repository
        restriction, then `GET /installation/repositories`, every page."""
        response = await client.post(
            f"{self.base_url}/app/installations/{installation_id}/access_tokens",
            headers=self._headers(),
            json={"permissions": {"metadata": "read"}},
        )
        response.raise_for_status()
        headers = {
            "Authorization": f"Bearer {response.json()['token']}",
            "Accept": "application/vnd.github+json",
        }
        return await self._paginate(
            client, f"{self.base_url}/installation/repositories", headers, "repositories"
        )

    async def installation_id_for(self, client: httpx.AsyncClient, repo: str) -> int:
        owner, name = repo.split("/", 1)
        response = await client.get(
            f"{self.base_url}/repos/{owner}/{name}/installation",
            headers={"Authorization": f"Bearer {self.app_jwt()}", "Accept": "application/vnd.github+json"},
        )
        response.raise_for_status()
        return int(response.json()["id"])

    async def _granted_permissions(self, client: httpx.AsyncClient, installation_id: int) -> dict[str, str]:
        """What the account granted to the installation (`GET /app/installations/{id}`); empty when GitHub
        does not say, and the token then does without every optional permission."""
        try:
            response = await client.get(
                f"{self.base_url}/app/installations/{installation_id}", headers=self._headers()
            )
            response.raise_for_status()
            return {str(k): str(v) for k, v in (response.json().get("permissions") or {}).items()}
        except (httpx.HTTPError, ValueError):
            return {}

    async def token_for(
        self,
        client: httpx.AsyncClient,
        repo: str,
        *,
        installation_id: int | None = None,
        permissions: dict[str, str] | None = None,
        ttl_s: int = 3600,
    ) -> InstallationToken:
        """A token for ONE repository, `owner/name`."""
        return await self.token_for_repositories(
            client, [repo], installation_id=installation_id, permissions=permissions, ttl_s=ttl_s
        )

    async def token_for_repositories(
        self,
        client: httpx.AsyncClient,
        repos: list[str],
        *,
        installation_id: int | None = None,
        permissions: dict[str, str] | None = None,
        ttl_s: int = 3600,
    ) -> InstallationToken:
        """A token for the repositories `repos` (`owner/name`) of ONE owner, and no other (ADR 0275 §8).

        An installation token is one account's: repositories of two owners are refused, the caller asks
        for one token per owner. Its permissions hold for every repository it opens: GitHub has no token
        that writes to one of them and only reads another."""
        if not repos:
            raise ConfigurationError("an installation token opens at least one repository")
        owners = sorted({repo.split("/", 1)[0].lower() for repo in repos})
        if len(owners) > 1:
            raise ConfigurationError(
                f"one installation token opens one owner's repositories, not those of {', '.join(owners)}"
            )
        scope = ",".join(f"{k}={v}" for k, v in sorted((permissions or {}).items()))
        if installation_id is None and self.pinned_installation is not None:
            owner = repos[0].split("/", 1)[0]
            if self.pinned_account and owner.lower() != self.pinned_account.lower():
                raise ConfigurationError(
                    f"the GitHub installation of this connector belongs to `{self.pinned_account}`, "
                    f"not to `{owner}`: no token is issued for {', '.join(repos)}"
                )
            installation_id = self.pinned_installation
        cache_key = (",".join(repos), scope)
        cached = self._cache.get(cache_key)
        if cached is not None and not cached.expired:
            return cached
        if installation_id is None:
            installation_id = await self.installation_id_for(client, repos[0])
        body: dict[str, Any] = {"repositories": [repo.split("/", 1)[1] for repo in repos]}
        if permissions:
            body["permissions"] = permissions
        response = await client.post(
            f"{self.base_url}/app/installations/{installation_id}/access_tokens",
            headers={"Authorization": f"Bearer {self.app_jwt()}", "Accept": "application/vnd.github+json"},
            json=body,
        )
        optional = OPTIONAL_PERMISSIONS & set(body.get("permissions") or {})
        if response.status_code == 422 and optional:
            # An installation that was not granted an optional permission (an App created before
            # it was asked for) refuses the whole token: ask again without it (S59-10), and with
            # the optional ones it does hold.
            granted = await self._granted_permissions(client, installation_id)
            body["permissions"] = {
                name: level
                for name, asked in body["permissions"].items()
                if (level := _held(asked, granted.get(name)) if name in optional else asked)
            }
            response = await client.post(
                f"{self.base_url}/app/installations/{installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {self.app_jwt()}",
                    "Accept": "application/vnd.github+json",
                },
                json=body,
            )
        response.raise_for_status()
        payload = response.json()
        token = InstallationToken(
            token=payload["token"],
            expires_at=time.time() + ttl_s,
            repositories=tuple(repos),
        )
        self._cache[cache_key] = token
        return token

    async def token_for_account(
        self, client: httpx.AsyncClient, account: str, *, permissions: dict[str, str]
    ) -> InstallationToken:
        """A token of the pinned installation on `account` for an act on the account itself, never cached.

        Starting a repository from a template (ADR 0309 §8) creates a repository that does not exist yet, so
        no list of repositories can name it, and then reads it: the token is the installation's, narrowed to
        `permissions` only. It is issued through the installation the organisation claimed (ADR 0073) and no
        other, never by discovery; the caller revokes it once done (`revoke`)."""
        if self.pinned_installation is None:
            raise ConfigurationError(
                f"no GitHub installation was claimed on `{account}`: no token is issued for it"
            )
        if self.pinned_account and account.lower() != self.pinned_account.lower():
            raise ConfigurationError(
                f"the GitHub installation of this connector belongs to `{self.pinned_account}`, "
                f"not to `{account}`: no token is issued for it"
            )
        response = await client.post(
            f"{self.base_url}/app/installations/{self.pinned_installation}/access_tokens",
            headers=self._headers(),
            json={"permissions": permissions},
        )
        response.raise_for_status()
        return InstallationToken(token=response.json()["token"], expires_at=time.time() + 3600)

    async def revoke(self, client: httpx.AsyncClient, token: InstallationToken) -> None:
        """Ends an installation token before its hour (`DELETE /installation/token`). A failure is
        swallowed: the token expires on its own."""
        try:
            await client.delete(
                f"{self.base_url}/installation/token",
                headers={"Authorization": f"Bearer {token.token}", "Accept": "application/vnd.github+json"},
            )
        except httpx.HTTPError:
            return


DEFAULT_PERMISSIONS = {
    "contents": "write",
    "issues": "write",
    "pull_requests": "write",
    "checks": "write",
    "metadata": "read",
    # A CI that reports commit statuses (Tekton, Jenkins) is read through them (S59-09, S59-10).
    "statuses": "read",
    # The `github-actions` CI: dispatch a workflow, rerun failed jobs, read runs and logs (S13-10).
    "actions": "write",
}

#: Permissions a token asks for when the installation has them, and does without otherwise: an App
#: set up before they were asked for keeps working, minus what they read.
OPTIONAL_PERMISSIONS = frozenset({"statuses", "actions"})

#: What the GitHub App must be granted for the adapters to work (ADR 0067). The setup procedure of
#: the GitHub connectors renders this list and a test compares them, so a call the adapters start
#: making cannot go without the procedure learning of it. `DEFAULT_PERMISSIONS` (what a token asks
#: for) must stay inside it. `organization_projects` is the organisation's Projects v2 (GraphQL).
APP_PERMISSIONS = {
    "contents": "write",
    "issues": "write",
    "pull_requests": "write",
    "checks": "write",
    "metadata": "read",
    "organization_projects": "write",
    "statuses": "read",
    "actions": "write",
}

#: The webhook events the platform parses (`tracker/github_events.py`).
APP_EVENTS = (
    "issues",
    "issue_comment",
    "projects_v2_item",
    "pull_request",
    "pull_request_review",
    "check_suite",
    "check_run",
    "workflow_run",
)

RUNNER_PERMISSIONS = {"contents": "write", "metadata": "read"}

#: What starting a repository from a template asks of the installation (ADR 0309 §8): create a repository
#: (`administration: write`) from a template it reads (`contents: read`). Not in `APP_PERMISSIONS`: an
#: administrator grants it to the App only where Ask's applications are started; without it the starter
#: refuses with a sentence that names it.
STARTER_PERMISSIONS = {"administration": "write", "contents": "read", "metadata": "read"}
