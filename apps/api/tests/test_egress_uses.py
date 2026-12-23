# SPDX-License-Identifier: Apache-2.0
"""What names an opened host today, and the hosts nothing names any more."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from httpx import AsyncClient

from .egress_support import ORG, as_person


async def _organisation_id() -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return str(
            (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
        )


async def _add(*rows: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for row in rows:
            session.add(row)
            await session.flush()


async def _open(client: AsyncClient, host: str, origin: str, **extra: Any) -> None:
    body = {"host": host, "origin": origin, "used_by": ["api", "workers"], **extra}
    created = await client.post(f"{ORG}/egress/rules", json=body)
    assert created.status_code == 201, created.text


async def _rules(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {r["host"]: r for r in (await client.get(f"{ORG}/egress")).json()["rules"]}


async def test_a_host_says_what_names_it_and_a_connector_that_moved_leaves_it_unused(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeSource, OrgConnector

    org_id = await _organisation_id()
    base = KnowledgeBase(id=str(uuid4()), org_id=org_id, slug="handbook", name="Handbook")
    await _add(
        OrgConnector(
            org_id=org_id, name="crm", kind="mcp", type="mcp", config={"url": "https://new.example.test/mcp"}
        ),
        base,
        KnowledgeSource(
            org_id=org_id,
            knowledge_base_id=base.id,
            kind="web",
            name="The site",
            config={"url": "https://docs.example.test/a"},
        ),
    )
    await _open(client, "old.example.test", "org-connector:crm")
    # Opened by hand, and used by the connector all the same: the origin is not what is read.
    await _open(client, "new.example.test", "manual")
    await _open(client, "*.example.org", "manual")
    await _open(client, "docs.example.test", "knowledge-source:The site")

    rules = await _rules(client)
    assert rules["new.example.test"]["uses"] == [{"kind": "connector", "name": "crm", "ref": "crm"}]
    assert rules["docs.example.test"]["uses"] == [
        {"kind": "knowledge_source", "name": "The site", "ref": "handbook"}
    ]
    assert rules["old.example.test"]["uses"] == [] and rules["old.example.test"]["unused"] is True
    assert rules["*.example.org"]["unused"] is False, "opened by hand: nothing found proves nothing"
    assert not rules["new.example.test"]["unused"] and not rules["docs.example.test"]["unused"]

    async with as_person(client, "dev@northwind.dev", "contributor") as dev:
        read = await _rules(dev)
    assert all(r["uses"] == [] and r["unused"] is False for r in read.values()), "for whoever decides only"


async def test_a_port_the_connector_does_not_call_is_not_a_use(client: AsyncClient, admin: str) -> None:
    from tranibor_api.db.models import OrgConnector

    org_id = await _organisation_id()
    config = {"url": "http://tools.example.test:8080/mcp"}
    await _add(OrgConnector(org_id=org_id, name="tools", kind="mcp", type="mcp", config=config))
    await _open(client, "tools.example.test", "org-connector:tools", ports=[443])
    assert (await _rules(client))["tools.example.test"]["unused"] is True


async def test_a_person_s_own_base_keeps_a_host_in_use_and_is_not_named(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import KnowledgeBase, KnowledgeSource
    from tranibor_api.services.personal_spaces import PERSONAL_PREFIX

    org_id = await _organisation_id()
    base = KnowledgeBase(
        id=str(uuid4()), org_id=org_id, slug="mine", name="Mine", owner_project=f"{PERSONAL_PREFIX}ada"
    )
    config = {"url": "https://diary.example.test"}
    await _add(
        base,
        KnowledgeSource(org_id=org_id, knowledge_base_id=base.id, kind="web", name="Diary", config=config),
    )
    await _open(client, "diary.example.test", "knowledge-source:Diary")
    rule = (await _rules(client))["diary.example.test"]
    assert rule["uses"] == [] and rule["unused"] is False


async def test_what_cannot_be_told_is_never_said_unused(client: AsyncClient, admin: str) -> None:
    """A host the agents may call, one a project's own connector calls, then, once a connector's type is
    not installed any more, every host: the list must not advise closing something that serves."""
    from tranibor_api.db.models import Connector, OrgConnector, Project

    org_id = await _organisation_id()
    config = {"url": "https://shared.example.test/mcp"}
    project = Project(id=str(uuid4()), org_id=org_id, slug="billing", name="Billing")
    await _add(project, Connector(project_id=project.id, kind="mcp", type="mcp", config=config))
    await _open(client, "agents.example.test", "org-connector:gone", used_by=["api", "runners"])
    await _open(client, "shared.example.test", "org-connector:gone")
    await _open(client, "gone.example.test", "org-connector:gone")
    unused = {host for host, rule in (await _rules(client)).items() if rule["unused"]}
    assert unused == {"gone.example.test"}

    await _add(OrgConnector(org_id=org_id, name="old", kind="mcp", type="uninstalled", config={}))
    assert not any(rule["unused"] for rule in (await _rules(client)).values())


async def test_the_only_known_use_is_told_apart_from_a_shared_one(client: AsyncClient, admin: str) -> None:
    """What the console offers to close with the connector: never a host something else calls."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeSource, OrgConnector
    from tranibor_api.services.personal_spaces import PERSONAL_PREFIX

    org_id = await _organisation_id()
    base = KnowledgeBase(
        id=str(uuid4()), org_id=org_id, slug="mine", name="Mine", owner_project=f"{PERSONAL_PREFIX}ada"
    )
    for name, host in (
        ("crm", "crm.example.test"),
        ("wiki", "wiki.example.test"),
        ("hand", "hand.example.test"),
    ):
        config = {"url": f"https://{host}/mcp"}
        await _add(OrgConnector(org_id=org_id, name=name, kind="mcp", type="mcp", config=config))
        await _open(client, host, "manual" if name == "hand" else f"org-connector:{name}")
    config = {"url": "https://wiki.example.test"}
    await _add(
        base, KnowledgeSource(org_id=org_id, knowledge_base_id=base.id, kind="web", name="W", config=config)
    )
    assert {h for h, r in (await _rules(client)).items() if r["sole_use"]} == {"crm.example.test"}
