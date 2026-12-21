"""What the conversation tests share (S63-04): opening, reading and speaking in a conversation."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

ME = "/api/v1/me/conversations"


async def _open(org_slug: str, email: str, agent: str = "helper", **terms: Any) -> str:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.conversations import open_conversation

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org_slug))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        record = await open_conversation(
            session, Principal(user_id=user.id, email=email), organisation, agent, **terms
        )
        return record.id


async def seeded_personal_space(email: str, org_slug: str = "northwind") -> None:
    """The person's personal space as the personal posture's seed leaves it, made without opening a
    conversation (which would ask a gateway): `sandbox.llm_security_analyzer: false` (S89-18b),
    `sandbox.personal_runner` left to the posture's defaults. The schema's default masks secrets on the
    gateway's path, which a turn on a runner does not cross: a space that keeps it keeps its conversations
    off the runner (`services.conversation_placement`)."""
    from tranibor_api.db.models import Organization, PolicyDef, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import active_policy, policy_model
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org_slug))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        policy = policy_model(None)
        policy.sandbox.llm_security_analyzer = False
        # The policy the organisation's space policy derived into the space when it was made, if any (ADR 0348
        # §6), is the one this one follows.
        current = await active_policy(session, space.id)
        if current is not None:
            current.is_active = False
        session.add(
            PolicyDef(
                project_id=space.id,
                name=policy.metadata.name,
                version=(current.version if current else 0) + 1,
                yaml="",
                json_doc=policy.model_dump(mode="json", exclude_none=True),
                is_active=True,
            )
        )


async def _record(conversation_id: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        assert record is not None
        session.expunge(record)
        return record


async def _events(conversation_id: str) -> list[str]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.type)
            .where(AgentSessionEvent.session_id == conversation_id)
            .order_by(AgentSessionEvent.seq)
        )
        return list(rows.scalars())


async def _say(client: AsyncClient, conversation_id: str, text: str) -> Any:
    return await client.post(f"{ME}/{conversation_id}/messages", json={"input": text})


async def taint(conversation_id: str, reason: str = "restricted_passage") -> None:
    """The discussion has read restricted content (ADR 0238): what it proposes afterwards carries the mark."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import taint as mark

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        assert record is not None
        assert mark(record, reason) is True


async def proposed_events(conversation_id: str) -> list[dict[str, Any]]:
    """The payloads of the `action.proposed` journal rows, in order."""
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload)
            .where(
                AgentSessionEvent.session_id == conversation_id, AgentSessionEvent.type == "action.proposed"
            )
            .order_by(AgentSessionEvent.seq)
        )
        return [dict(p) for p in rows.scalars()]
