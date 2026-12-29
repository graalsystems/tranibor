"""A personal agent's owner reads who read it (S105-21, ADR 0348 §13).

Every read of a personal agent by someone other than its owner is in the audit log (`agent.read`, S105-17);
its owner reads those entries for their own agent: who, when, what, the version and the file. Nobody else
reads them through this route, and reading it is not itself a read of the agent. Every test here fails when
the owner check, the filter on the agent, the order or the bound is loosened.
"""

from __future__ import annotations

from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, create_agent

DEV = "dev@northwind.dev"
OTHER = "other@northwind.dev"


async def _personal(client: AsyncClient, *slugs: str) -> None:
    await add_member(client, DEV, "contributor")
    await add_member(client, OTHER, "contributor")
    await as_user(client, DEV)
    for slug in slugs:
        created = await create_agent(client, slug, scope="personal", description="What I keep to myself")
        assert created.status_code == 201, created.text


async def _reads(client: AsyncClient, slug: str = "helper") -> dict:
    await as_user(client, DEV)
    shown = await client.get(f"{ORG}/agents/{slug}/reads")
    assert shown.status_code == 200, shown.text
    return dict(shown.json())


async def test_the_owner_reads_who_read_their_agent_newest_first(client: AsyncClient, org: str) -> None:
    await _personal(client, "helper", "other-helper")
    await as_user(client, DEV)
    assert (await client.get(f"{ORG}/agents/helper/versions/1")).status_code == 200  # the owner: no trace
    assert (await _reads(client)) == {"items": [], "more": False}

    await as_user(client, ADMIN)
    assert (await client.get(f"{ORG}/agents/helper")).status_code == 200
    assert (await client.get(f"{ORG}/agents/helper/versions/1")).status_code == 200
    assert (await client.get(f"{ORG}/agents/other-helper/export")).status_code == 200

    shown = await _reads(client)
    assert [(r["reader"], r["read"], r["version"], r["path"]) for r in shown["items"]] == [
        (ADMIN, "version", 1, None),
        (ADMIN, "definition", 1, None),
    ], "newest first, and only this agent's reads"
    assert all(r["at"] for r in shown["items"]) and shown["more"] is False
    assert [r["read"] for r in (await _reads(client, "other-helper"))["items"]] == ["export"]


async def test_nobody_but_the_owner_reads_them_and_reading_them_writes_nothing(
    client: AsyncClient, org: str
) -> None:
    await _personal(client, "helper")
    await as_user(client, ADMIN)
    assert (await client.get(f"{ORG}/agents/helper")).status_code == 200
    refused = await client.get(f"{ORG}/agents/helper/reads")
    assert refused.status_code == 403, "an administrator reads the audit log, not this list"
    assert "owner" in refused.json()["detail"]

    await as_user(client, OTHER)
    assert (await client.get(f"{ORG}/agents/helper/reads")).status_code == 404, "never reveals the agent"

    before = len((await _reads(client))["items"])
    await _reads(client)
    assert len((await _reads(client))["items"]) == before == 1, "reading the list is not a read of the agent"


async def test_the_list_is_bounded_and_says_when_older_reads_exist(
    client: AsyncClient, org: str, monkeypatch
) -> None:
    from tranibor_api.services import agent_reads

    monkeypatch.setattr(agent_reads, "AGENT_READS_SHOWN", 2)
    await _personal(client, "helper")
    await as_user(client, ADMIN)
    for _ in range(2):
        assert (await client.get(f"{ORG}/agents/helper/versions/1")).status_code == 200
    assert (await _reads(client))["more"] is False
    await as_user(client, ADMIN)
    assert (await client.get(f"{ORG}/agents/helper")).status_code == 200
    shown = await _reads(client)
    assert len(shown["items"]) == 2 and shown["more"] is True
    assert shown["items"][0]["read"] == "definition", "the newest is kept"
