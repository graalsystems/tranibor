"""The installation, its knowledge bases and the tool results a conversation test reads."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

POLICY = "# Refund policy\n\n## Delay\n\nA customer is refunded within 14 days of the return.\n"
AUDIENCE = "coaches"
SECRET = "# Salary grid\n\n## Bands\n\nThe confidential salary bands are listed per grade.\n"


async def _bases() -> dict[str, Any]:
    """An installation with a base of its own, and a base of the organisation outside it."""
    from tranibor_api.db.models import (
        AssistantInstallation,
        KnowledgeBase,
        KnowledgeDocument,
        Organization,
        User,
    )
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    ids: dict[str, Any] = {}
    async with session_scope(orgs="*") as session:
        # `assistant:use` is the membership AND a group of the installation's audience (S63-15)
        admin = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        admin.groups = [AUDIENCE]
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        installation = AssistantInstallation(
            org_id=org.id, slug="coach", plugin="p", plugin_version="1", manifest_digest="sha256:0",
            assistant_name="coach", audience_groups=[AUDIENCE],
        )  # fmt: skip
        session.add(installation)
        await session.flush()
        ids["installation"] = installation.id
        for slug, link, text in (
            ("coach-policies", installation.id, POLICY),
            ("hr-secrets", None, SECRET),
        ):
            base = KnowledgeBase(
                org_id=org.id, slug=slug, name=slug, scope="org", serving_mode="index", installation_id=link
            )
            session.add(base)
            await session.flush()
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=f"{slug}.md", title=slug.upper(),
                mime="text/markdown", size_bytes=1, digest=f"sha256:{slug}", markdown=text, status="ready",
                source_version="v7",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            ids[slug] = document.id
    for slug in ("coach-policies", "hr-secrets"):
        assert await index_document("northwind", ids[slug]) > 0
    return ids


def _tool_results(upstream: Any) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [m["content"] for m in last["messages"] if m["role"] == "tool"]


async def _lines(conversation: str) -> dict[str, Any]:
    from tranibor_api.db.models import AgentSessionRecord, AssistantRead, CostLedger, Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ledger = (
            await session.execute(select(CostLedger).where(CostLedger.session_id == conversation))
        ).scalars()
        events = (await session.execute(select(Event).where(Event.subject == conversation))).scalars()
        reads = (
            await session.execute(select(AssistantRead).where(AssistantRead.conversation_id == conversation))
        ).scalars()
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        return {
            "ledger": [(r.kind, r.provider, r.model, r.installation_id, r.user_id) for r in ledger],
            "events": [(e.type, e.payload.get("tool"), e.payload.get("status_code")) for e in events],
            "reads": [(r.need, r.operation, r.subject_type, r.subject_key) for r in reads],
            "tool_calls": record.tool_calls,
            "installation": record.installation_id,
            "user": record.user_id,
        }
