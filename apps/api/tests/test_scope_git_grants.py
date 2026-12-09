"""A run whose scope holds several repositories gets one git token per owner, and its network every member's
host (ADR 0275 §8, S58-10).

A scope of one is left as it was: `test_run_git_token.py`, `test_git_token_uses_the_claimed_installation.py`
and `test_run_on_a_secondary_repository.py` run unchanged.
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from httpx import AsyncClient

from .github_app_kit import add_organisation, claim_for
from .test_network_policy_api import _policy, _run

LEAD = "https://github.com/northwind/billing-api.git"
WEB = "https://github.com/northwind/billing-web.git"
TOOLS = "https://github.com/acme-tools/pricing-rules.git"
ELSEWHERE = "https://git.acme.example/finance/ledger.git"


def _member(name: str, url: str, access: str = "write") -> dict[str, Any]:
    return {
        "name": name,
        "path": name,
        "access": access,
        "url": url,
        "base_branch": "main",
        "work_branch": "work/acme-1",
    }


def _scope(*members: dict[str, Any]) -> dict[str, Any]:
    lead = {k: members[0][k] for k in ("url", "base_branch", "work_branch")}
    return {"delivery": {"repo": lead, "repositories": list(members)}}


@pytest.fixture
def minted(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """A GitHub App set up, and its token minting intercepted: what it was asked for is kept."""
    from tranibor_adapters.github import GitHubAppAuth, InstallationToken

    monkeypatch.setenv("TRANIBOR_GITHUB_APP_ID", "5242171")
    monkeypatch.setenv(
        "TRANIBOR_GITHUB_APP_PRIVATE_KEY", "-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----"
    )
    from tranibor_api.config import reset_settings_cache

    reset_settings_cache()
    asked: list[dict[str, Any]] = []

    async def mint(self: Any, client: Any, repos: list[str], **options: Any) -> InstallationToken:
        asked.append({"repos": repos, "pinned": self.pinned_installation, "account": self.pinned_account})
        asked[-1]["contents"] = (options.get("permissions") or {}).get("contents")
        owner = repos[0].split("/", 1)[0]
        suffix = "" if asked[-1]["contents"] == "write" else "_ro"
        return InstallationToken(
            token=f"ghs_{owner}{suffix}", expires_at=time.time() + 3600, repositories=tuple(repos)
        )

    monkeypatch.setattr(GitHubAppAuth, "token_for_repositories", mint)
    return asked


async def _northwind() -> str:
    """The project's organisation, beside a second one: nothing is discovered, only claims count."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    await add_organisation("globex")
    async with session_scope(orgs="*") as session:
        return str(
            (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
        )


async def test_a_scope_of_two_owners_gets_one_grant_per_owner_each_opening_its_repositories_only(
    client: AsyncClient, project: dict[str, Any], minted: list[dict[str, Any]]
) -> None:
    northwind = await _northwind()
    await claim_for(5, "northwind", northwind)
    await claim_for(77, "acme-tools", northwind)
    scope = _scope(
        _member("billing-api", LEAD),
        _member("pricing-rules", TOOLS, access="read"),
        _member("billing-web", WEB),
        _member("ledger", ELSEWHERE),
    )
    headers = await _run(project, "run-scope", stage_input=scope)
    reply = await client.post("/api/v1/internal/runs/run-scope/git-token", headers=headers)
    assert reply.status_code == 200, reply.text
    body = reply.json()
    grants = {g["owner"]: g for g in body["grants"]}
    assert set(grants) == {"northwind", "acme-tools"}, "one per GitHub owner; the other host gets none"
    assert grants["northwind"]["repositories"] == ["northwind/billing-api", "northwind/billing-web"]
    assert grants["acme-tools"]["repositories"] == ["acme-tools/pricing-rules"]
    assert (grants["northwind"]["token"], grants["acme-tools"]["token"]) == (
        "ghs_northwind",
        "ghs_acme-tools_ro",
    ), "a read member's token reads only"
    assert all(g["expires_at"] for g in grants.values())
    # The single fields are the lead member's owner's grant: a runner that reads one token still reads one.
    assert (body["token"], body["repository"]) == ("ghs_northwind", "northwind/billing-api")
    assert body["expires_at"] == grants["northwind"]["expires_at"]
    # Each token is minted through the installation THIS organisation claimed on its owner, and no other.
    assert minted == [
        {
            "repos": ["northwind/billing-api", "northwind/billing-web"],
            "pinned": 5,
            "account": "northwind",
            "contents": "write",
        },
        {"repos": ["acme-tools/pricing-rules"], "pinned": 77, "account": "acme-tools", "contents": "read"},
    ]


async def test_an_owner_with_a_written_and_a_read_member_gets_a_grant_for_each_never_one_that_writes_both(
    client: AsyncClient, project: dict[str, Any], minted: list[dict[str, Any]]
) -> None:
    northwind = await _northwind()
    await claim_for(5, "northwind", northwind)
    scope = _scope(_member("billing-api", LEAD), _member("billing-web", WEB, access="read"))
    headers = await _run(project, "run-mixed", stage_input=scope)
    reply = await client.post("/api/v1/internal/runs/run-mixed/git-token", headers=headers)
    assert reply.status_code == 200, reply.text
    grants = [(g["repositories"], g["token"]) for g in reply.json()["grants"]]
    assert grants == [
        (["northwind/billing-api"], "ghs_northwind"),
        (["northwind/billing-web"], "ghs_northwind_ro"),
    ]
    assert [m["contents"] for m in minted] == ["write", "read"]
    assert reply.json()["token"] == "ghs_northwind", "the lead's grant is the written one"


async def test_a_scope_holding_an_unclaimed_owner_is_refused_and_nothing_is_minted(
    client: AsyncClient, project: dict[str, Any], minted: list[dict[str, Any]]
) -> None:
    northwind = await _northwind()
    globex = await add_organisation("initech")
    await claim_for(5, "northwind", northwind)
    await claim_for(78, "acme-tools", globex)  # claimed, but by another organisation
    headers = await _run(
        project, "run-unclaimed", stage_input=_scope(_member("billing-api", LEAD), _member("rules", TOOLS))
    )
    reply = await client.post("/api/v1/internal/runs/run-unclaimed/git-token", headers=headers)
    assert reply.status_code == 409, reply.text
    problem = reply.json()
    assert (problem["code"], problem["owners"]) == ("owner_unclaimed", ["acme-tools"])
    assert minted == [], "not even the claimed owner's token: the scope is refused whole"


async def test_unclaimed_owners_names_what_prepare_stage_must_refuse_before_any_budget(
    project: dict[str, Any], minted: list[dict[str, Any]]
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import unclaimed_owners

    northwind = await _northwind()
    await claim_for(5, "northwind", northwind)
    async with session_scope(orgs="*") as session:
        assert await unclaimed_owners(session, northwind, [LEAD, TOOLS, ELSEWHERE]) == ["acme-tools"]
        assert await unclaimed_owners(session, northwind, [LEAD, WEB]) == []
        # A scope of one behaves as today (a token, or none, never a refusal); a host off GitHub has no App.
        assert await unclaimed_owners(session, northwind, [TOOLS]) == []
        assert await unclaimed_owners(session, northwind, [LEAD, ELSEWHERE]) == []
    await claim_for(77, "Acme-Tools", northwind)
    async with session_scope(orgs="*") as session:
        assert await unclaimed_owners(session, northwind, [LEAD, TOOLS]) == [], "an owner ignores case"


async def test_without_an_app_nothing_is_minted_nor_refused(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import unclaimed_owners

    monkeypatch.delenv("TRANIBOR_GITHUB_APP_ID", raising=False)
    reset_settings_cache()
    northwind = await _northwind()
    headers = await _run(
        project, "run-no-app", stage_input=_scope(_member("billing-api", LEAD), _member("rules", TOOLS))
    )
    body = (await client.post("/api/v1/internal/runs/run-no-app/git-token", headers=headers)).json()
    assert (body["token"], body["repository"]) == (None, "northwind/billing-api")
    assert "grants" not in body
    async with session_scope(orgs="*") as session:
        assert await unclaimed_owners(session, northwind, [LEAD, TOOLS]) == []


async def test_the_proxy_opens_every_member_s_host(client: AsyncClient, project: dict[str, Any]) -> None:
    await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(["pypi.org"])})
    scope = _scope(_member("billing-api", LEAD), _member("ledger", ELSEWHERE), _member("web", WEB))
    headers = await _run(project, "run-hosts", stage_input=scope)
    body = (await client.get("/api/v1/internal/runs/run-hosts/network", headers=headers)).json()
    assert body["implied"] == ["github.com", "git.acme.example"], "the union, each host once"
    assert body["allow"] == ["pypi.org"]
