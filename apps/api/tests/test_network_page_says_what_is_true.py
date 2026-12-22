# SPDX-License-Identifier: Apache-2.0
"""What the network pages say of a host, a request and a refusal is what the platform does.

Three gaps found by reading the pages critically (2026-12-22): a request widened by a second person
kept the first one's name, with no trace, and was approved as it stood; a refusal older than the
hundred most recent hosts was cut before the page filtered; a host that the organisation's own bounds
refuse was listed as allowed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient

from .egress_support import ORG, as_person, audit_actions


async def _ask(person: AsyncClient, **body: Any) -> dict[str, Any]:
    asked = await person.post(f"{ORG}/egress/requests", json={"host": "mcp.example.test", **body})
    assert asked.status_code == 201, asked.text
    return dict(asked.json())


async def test_widening_a_waiting_request_is_audited_with_who_widened_it(
    client: AsyncClient, admin: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, User
    from tranibor_api.db.session import session_scope

    async with as_person(client, "dev@northwind.dev", "contributor") as dev:
        first = await _ask(dev, used_by=["api"])
    async with as_person(client, "eve@northwind.dev", "contributor") as eve:
        again = await _ask(eve, used_by=["api"])
        assert again["id"] == first["id"] and await audit_actions() == ["egress.request.create"], (
            "asking for what already waits changes nothing: nothing to audit"
        )
        wider = await _ask(eve, used_by=["runners"], ports=[443, 22])
    assert (wider["id"], wider["used_by"], wider["ports"]) == (first["id"], ["api", "runners"], [22, 443])
    assert await audit_actions() == ["egress.request.create", "egress.request.widen"]
    async with session_scope() as session:
        row = (
            await session.execute(select(AuditLog).where(AuditLog.action == "egress.request.widen"))
        ).scalar_one()
        eve_id = (
            await session.execute(select(User.id).where(User.email == "eve@northwind.dev"))
        ).scalar_one()
    assert row.actor_id in (eve_id, "eve@northwind.dev"), row.actor_id
    assert row.payload["before"] == {"ports": [443], "used_by": ["api"]}
    assert row.payload["after"] == {"ports": [22, 443], "used_by": ["api", "runners"]}


async def test_an_approval_that_says_what_it_saw_is_refused_when_the_request_was_widened_since(
    client: AsyncClient, admin: str
) -> None:
    async with as_person(client, "dev@northwind.dev", "contributor") as dev:
        seen = await _ask(dev, used_by=["api"])
        await _ask(dev, used_by=["runners"])
    url = f"{ORG}/egress/requests/{seen['id']}/approve"
    stale = await client.post(url, json={"ports": seen["ports"], "used_by": seen["used_by"]})
    assert stale.status_code == 409, stale.text
    assert "runners" in stale.json()["detail"]
    fresh = await client.post(url, json={"ports": [443], "used_by": ["runners", "api"]})
    assert fresh.status_code == 200 and fresh.json()["status"] == "allowed", fresh.text


async def test_a_host_the_organisation_s_own_bounds_refuse_says_so(client: AsyncClient, admin: str) -> None:
    for host in ("mcp.example.test", "api.other.test"):
        assert (await client.post(f"{ORG}/egress/rules", json={"host": host})).status_code == 201
    before = (await client.get(f"{ORG}/egress")).json()["rules"]
    assert [r["refused_by_bounds"] for r in before] == [None, None]

    ceiling = {"network": {"deny_domains": ["example.test"]}}
    assert (await client.put(f"{ORG}/policy-ceiling", json={"ceiling": ceiling})).status_code == 200
    rules = {r["host"]: r for r in (await client.get(f"{ORG}/egress")).json()["rules"]}
    assert rules["mcp.example.test"]["status"] == "allowed"
    assert rules["mcp.example.test"]["refused_by_bounds"] == "denied:example.test"
    assert rules["api.other.test"]["refused_by_bounds"] is None


async def _decisions(project: dict[str, Any]) -> None:
    """A hundred and five hosts reached just now, one refused an hour ago."""
    from tranibor_api.db.models import NetworkDecision
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    now = utcnow()
    common = {"org_id": project["org_id"], "project_id": project["id"], "layer": "proxy", "port": 443}
    async with session_scope() as session:
        for n in range(105):
            session.add(
                NetworkDecision(
                    **common,
                    host=f"h{n}.example.test",
                    decision="allowed",
                    reason="allowed",
                    count=1,
                    first_at=now,
                    last_at=now,
                )
            )
        old = now - timedelta(hours=1)
        session.add(
            NetworkDecision(
                **common,
                host="evil.example",
                decision="denied",
                reason="not_allowed",
                count=1,
                first_at=old,
                last_at=old,
            )
        )


async def test_a_refusal_is_not_cut_by_the_hosts_reached_since(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
    await _decisions({**project, "org_id": org_id})

    everything = (await client.get(f"{ORG}/network-activity")).json()
    assert len(everything["rows"]) == 100 and everything["has_more"] is True, "the cut is said"
    refused = (await client.get(f"{ORG}/network-activity", params={"refused": "true"})).json()
    assert [r["host"] for r in refused["rows"]] == ["evil.example"] and refused["has_more"] is False
