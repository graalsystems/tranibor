"""The outbox of personal notices, and channels that keep what they were sent (ADR 0246)."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

LEA = "lea@northwind.example"
#: The organisation's connectors of these tests, in its order; `set_channels` stands in for them by name.
NAMED = ["teams", "slack", "email"]


class Recorder:
    """A channel that answers what it is told to, and keeps what it was sent."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers) or ["sent"]
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        if answer == "sent":
            self.sent.append({"to": who.user.email, **payload})
        return str(answer)


def _channels(**named: Recorder) -> None:
    from tranibor_api.services import personal_notices

    personal_notices.set_channels(
        {name: named.get(name) or Recorder("not_reachable") for name in ("web_push", *NAMED)}
    )


async def _scene(app: Any, org: str) -> tuple[str, str]:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        organisation.settings = {**(organisation.settings or {}), "notice_connectors": NAMED}
        user = User(email=LEA, display_name="Lea")
        session.add(user)
        await session.flush()
        session.add(Membership(org_id=organisation.id, user_id=user.id, role="member"))
        return organisation.id, user.id


def _payload(**refs: str) -> dict[str, Any]:
    return {
        "kind": "human_step",
        "title": "A step is waiting for you",
        "line": "billing-api · K-1",
        "url": "https://console.example/p/billing-api/items/1",
        "refs": refs,
    }


async def _queue(org_id: str, user_id: str, reference: str = "r1", **refs: str) -> bool:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        return await personal_notices.queue(
            session,
            org_id=org_id,
            user_id=user_id,
            kind="human_step",
            reference=reference,
            payload=_payload(**refs),
        )


async def _deliver(**kwargs: Any) -> dict[str, int]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        return await personal_notices.deliver_due(session, **kwargs)


async def _rows() -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(PersonalNotice).order_by(PersonalNotice.reference))).scalars()
        )


async def _tell(item_id: str, request_id: str) -> bool:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        row = await session.get(HumanRequest, request_id)
        item = await session.get(WorkItem, item_id)
        assert row is not None and item is not None
        return await personal_notices.tell_the_step(session, item=item, row=row)
