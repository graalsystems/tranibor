# SPDX-License-Identifier: Apache-2.0
"""A discovery made as a person never deletes what its listing does not show (S63-132, ADR 0288, #3032).

A connector that answers a person only (`user_exchange`) is discovered, by hand, as the administrator who
clicks. A server may list per person (ADR 0285), so a less-privileged administrator's listing lacks tools
that others rely on: `apply_listing` used to delete them, with their policy and the projects' tightenings.
Each test names the link it holds and fails without it:

- a person-only connector keeps the operations its listing lacks, intact, and audits them;
- a connector with an identity of its own still deletes what the server stopped listing;
- drift on a listed operation still closes it, and a new tool is still born forbidden.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .agent_scopes_kit import as_user
from .kits.discussion_offers import ADMIN
from .kits.user_exchange import (  # noqa: F401
    AUDIENCE,
    ORG,
    _declare,
    _sign_in_sealed,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

NAME = "fournisseur"


async def _operations() -> dict[str, Any]:
    from tranibor_api.db.models import ConnectorOperation, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(ConnectorOperation)
            .join(OrgConnector, OrgConnector.id == ConnectorOperation.connector_id)
            .where(OrgConnector.name == NAME)
        )
        return {op.name: op for op in rows.scalars()}


async def _audits() -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(AuditLog).where(AuditLog.action == "org.connector.discover"))
        return [dict(row.payload or {}) for row in rows.scalars()]


async def _person_only(client: AsyncClient, source: Any, project: dict[str, Any] | None = None) -> None:
    """Discovered as the administrator, who sees all three tools; one is opened and tightened."""
    await as_user(client, ADMIN)
    await _sign_in_sealed()
    await _declare(client, modes=["user_exchange"])
    assert (
        await client.patch(f"{ORG}/connectors/{NAME}/operations/stock", json={"policy": "allowed"})
    ).is_success
    if project is not None:
        tightened = await client.put(
            f"/api/v1/projects/{project['id']}/operations/{NAME}/stock", json={"policy": "forbidden"}
        )
        assert tightened.status_code in {200, 201}, tightened.text


async def test_a_person_only_connector_keeps_what_the_listing_does_not_show(
    client: AsyncClient,
    org: str,
    project: dict[str, Any],
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    await _person_only(client, source, project)
    before = await _operations()
    assert set(before) == {"suivi_commande", "commander_poste", "stock"}

    source.listed_for = lambda _bearer: {"suivi_commande"}  # a less-privileged administrator
    answer = await client.post(f"{ORG}/connectors/{NAME}/discover")
    assert answer.status_code == 200, answer.text
    assert answer.json()["removed"] == [], "what the person does not see is not reported as removed"

    after = await _operations()
    assert set(after) == set(before), "no operation was deleted by one person's listing"
    assert after["stock"].policy == "allowed"
    listed = await client.get(f"/api/v1/projects/{project['id']}/operations")
    stock = [o for o in listed.json()["items"] if o["operation"] == "stock"]
    assert stock and stock[0]["project_policy"] == "forbidden", "the project's tightening is intact"
    kept = [d.get("not_listed_for_the_person") for d in await _audits() if d.get("not_listed_for_the_person")]
    assert [sorted(k) for k in kept] == [["commander_poste", "stock"]]


async def test_a_connector_with_its_own_identity_still_deletes_what_the_server_stopped_listing(
    client: AsyncClient, org: str, source: Any
) -> None:
    await as_user(client, ADMIN)
    body = {"name": NAME, "type": "mcp", "config": {"url": "https://fournisseur.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_SUPPLIER_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/{NAME}/discover")).status_code == 200
    assert len(await _operations()) == 3

    source.tools = [t for t in source.tools if t["name"] == "suivi_commande"]
    answer = await client.post(f"{ORG}/connectors/{NAME}/discover")
    assert answer.status_code == 200, answer.text
    assert sorted(answer.json()["removed"]) == ["commander_poste", "stock"]
    assert set(await _operations()) == {"suivi_commande"}


async def test_a_person_discovery_still_closes_a_drift_and_still_borns_a_new_tool_forbidden(
    client: AsyncClient, org: str, source: Any, idp: FakeIdentityProvider
) -> None:
    await _person_only(client, source)
    opened = await _operations()
    assert opened["stock"].policy == "allowed"

    source.tools = [
        {**t, "inputSchema": {"type": "object", "properties": {"depot": {"type": "string"}}}}
        if t["name"] == "stock"
        else t
        for t in source.tools
    ] + [{"name": "nouveau", "description": "new", "inputSchema": {"type": "object"}}]
    source.listed_for = lambda _bearer: {"stock", "nouveau"}
    answer = await client.post(f"{ORG}/connectors/{NAME}/discover")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["changed"] == ["stock"] and body["added"] == ["nouveau"] and body["removed"] == []

    after = await _operations()
    assert after["stock"].policy == "forbidden", "a drifted tool is closed"
    assert after["nouveau"].policy == "forbidden", "a new tool is born closed"
    assert {"suivi_commande", "commander_poste"} <= set(after), "the unlisted ones stay"


async def test_remove_unlisted_makes_a_person_discovery_delete_what_the_server_stopped_listing(
    client: AsyncClient, org: str, project: dict[str, Any], source: Any, idp: FakeIdentityProvider
) -> None:
    """ADR 0288 §4: the administrator says the listing is the server's whole list, and what it lacks goes."""
    await _person_only(client, source, project)
    source.tools = [t for t in source.tools if t["name"] == "suivi_commande"]  # gone from the server

    kept = await client.post(f"{ORG}/connectors/{NAME}/discover")
    assert kept.status_code == 200 and kept.json()["removed"] == [], "without the flag, nothing goes"
    assert set(await _operations()) == {"suivi_commande", "commander_poste", "stock"}

    answer = await client.post(f"{ORG}/connectors/{NAME}/discover", params={"remove_unlisted": "true"})
    assert answer.status_code == 200, answer.text
    assert sorted(answer.json()["removed"]) == ["commander_poste", "stock"]
    assert set(await _operations()) == {"suivi_commande"}
    listed = await client.get(f"/api/v1/projects/{project['id']}/operations")
    assert not [o for o in listed.json()["items"] if o["operation"] == "stock"], "its tightening went with it"
    asked = [d for d in await _audits() if d.get("removed_on_request")]
    assert len(asked) == 1 and sorted(asked[0]["removed"]) == ["commander_poste", "stock"]


async def test_remove_unlisted_is_refused_on_a_server_that_lists_per_person(
    client: AsyncClient, org: str, source: Any, idp: FakeIdentityProvider
) -> None:
    """One person's listing of a server that lists per person is not the server's list (ADR 0285)."""
    await _person_only(client, source)
    declared = await client.patch(
        f"{ORG}/connectors/{NAME}",
        json={"config": {"url": "https://fournisseur.test/mcp", "identity_modes": ["user_exchange"],
                         "token_exchange": {"audience": AUDIENCE}, "lists_per_person": True}},
    )  # fmt: skip
    assert declared.is_success, declared.text
    source.listed_for = lambda _bearer: {"suivi_commande"}

    answer = await client.post(f"{ORG}/connectors/{NAME}/discover", params={"remove_unlisted": "true"})
    assert answer.status_code == 422, answer.text
    assert "per person" in answer.text
    assert set(await _operations()) == {"suivi_commande", "commander_poste", "stock"}
