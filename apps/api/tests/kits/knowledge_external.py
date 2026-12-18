"""What the tests of a base on an external knowledge index share (S93-03, ADR 0291): two people, three
documents with their audiences, the connector and the base that point at the fake index, and the two
helpers of the migration tests."""

from __future__ import annotations

import pathlib
from typing import Any

from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import text
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex

ORG = "/api/v1/orgs/northwind/knowledge"
API = pathlib.Path(__file__).resolve().parents[2]
ALICE, BOB = "alice@northwind.dev", "bob@northwind.dev"
PLAN = "# Migration plan\n\n## Rollout\n\nThe rollout of the zebra platform starts in March.\n"
SALARY = "# Salary bands\n\n## Grades\n\nThe zebra salary bands are listed per grade.\n"
PUBLIC = "# Handbook\n\n## Holidays\n\nThe zebra holidays are listed in the handbook.\n"
ALICE_ONLY = f"user:{ALICE}"


async def connector(name: str = "idx", **fields: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            OrgConnector(
                org_id=org.id,
                name=name,
                kind="knowledge-index",
                type="ecphoria",
                config={"base_url": "http://ecphoria.test:8432", "tenant": "kb", **fields},
                status="ok",
            )
        )


async def external(client: AsyncClient, slug: str = "wiki", **fields: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "slug": slug,
        "name": "Wiki",
        "serving_mode": "index",
        "index_backend": "external",
        "index_connector": "idx",
        "index_config": {"project": "kb"},
        **fields,
    }
    created = await client.post(ORG, json=body)
    assert created.status_code == 201, created.text
    return dict(created.json())


def stage(index: FakeKnowledgeIndex) -> None:
    index.put(
        "kb",
        "confluence/acme/ENG/1",
        PLAN,
        acl=[ALICE_ONLY],
        facets={
            "title": "Migration plan",
            "url": "https://acme.atlassian.net/wiki/1",
            "source": "confluence",
            "container": "ENG",
        },
    )
    index.put(
        "kb",
        "confluence/acme/HR/2",
        SALARY,
        acl=[f"user:{BOB}"],
        facets={"title": "Salary bands", "source": "confluence", "container": "HR"},
    )
    index.put(
        "kb",
        "sharepoint/s/d/3",
        PUBLIC,
        acl=None,
        facets={
            "title": "Handbook",
            "url": "https://acme.sharepoint.com/3",
            "source": "sharepoint",
            "container": "s",
        },
    )


def alembic_config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def insert_base(connection: Any, base_id: str, slug: str) -> None:
    connection.execute(
        text(
            "INSERT INTO knowledge_bases (id, org_id, slug, name, scope, projects, groups, serving_mode, "
            "status, eval_set, restricted, hidden_from_ask, kind, created_at, updated_at) VALUES "
            f"('{base_id}', 'o1', '{slug}', 'B', 'org', '[]', '[]', 'files', 'active', '[]', 0, 0, "
            "'standard', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )
