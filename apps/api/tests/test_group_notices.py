"""The members of a step's group are told in person (ADR 0246, amendment of 2026-12-24)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import utcnow

from .kits.human_actor import GROUP, _member, _waiting_ticket, _workflow
from .kits.personal_notices import NAMED, Recorder, _channels, _deliver, _rows, _tell

pytestmark = pytest.mark.asyncio

GROUP_STEP = f"{{type: human, group: {GROUP}}}"
ANN, BOB = "ann@northwind.dev", "bob@northwind.dev"


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import personal_notices

    yield
    personal_notices.set_channels(None)


async def _team(client: Any) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for organisation in (await session.execute(select(Organization))).scalars():
            organisation.settings = {**(organisation.settings or {}), "notice_connectors": NAMED}
    await _member(client, ANN, "contributor", [GROUP])
    await _member(client, BOB, "contributor", [GROUP])
    # In the group, without the right to decide; and with the right, outside the group.
    await _member(client, "vic@northwind.dev", "viewer", [GROUP])
    await _member(client, "out@northwind.dev", "contributor", [])


async def _addressees() -> dict[str, tuple[str, str]]:
    """Each queued row by its person's address: its kind and status."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    rows = await _rows()
    found: dict[str, tuple[str, str]] = {}
    async with session_scope(orgs="*") as session:
        for row in rows:
            user = await session.get(User, row.user_id)
            assert user is not None
            found[user.email] = (row.kind, row.status)
    return found


async def test_each_member_of_the_group_who_may_decide_is_told_once(
    client: Any, project: dict[str, Any]
) -> None:
    await _team(client)
    item_id, request_id = await _waiting_ticket(client, project["id"], _workflow(GROUP_STEP))
    assert await _tell(item_id, request_id) is True
    assert await _tell(item_id, request_id) is False
    assert await _addressees() == {ANN: ("human_step", "queued"), BOB: ("human_step", "queued")}
    slack = Recorder("sent")
    _channels(slack=slack)
    assert (await _deliver())["sent"] == 2
    assert sorted(m["to"] for m in slack.sent) == [ANN, BOB]


async def test_a_step_decided_before_the_pass_tells_nobody(client: Any, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    await _team(client)
    item_id, request_id = await _waiting_ticket(client, project["id"], _workflow(GROUP_STEP))
    await _tell(item_id, request_id)
    async with session_scope() as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.decided_at = utcnow()
    slack = Recorder("sent")
    _channels(slack=slack)
    assert (await _deliver())["moot"] == 2 and slack.sent == []


async def test_a_restricted_item_is_not_announced_to_a_member_who_may_not_read_it(
    client: Any, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _team(client)
    item_id, request_id = await _waiting_ticket(client, project["id"], _workflow(GROUP_STEP))
    await _tell(item_id, request_id)
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        item.restricted_knowledge = ["salaries"]
    slack = Recorder("sent")
    _channels(slack=slack)
    assert (await _deliver())["moot"] == 2 and slack.sent == []


async def test_a_named_person_is_asked_first_and_the_group_once_the_sla_passed(
    client: Any, project: dict[str, Any]
) -> None:
    await _team(client)
    actor = f"{{type: human, group: {GROUP}, user: {ANN}}}"
    item_id, request_id = await _waiting_ticket(client, project["id"], _workflow(actor))
    await _tell(item_id, request_id)
    assert set(await _addressees()) == {ANN}
    late_item, late_request = await _waiting_ticket(client, project["id"], _workflow(actor), overdue=True)
    await _tell(late_item, late_request)
    told = [(r.reference, r.kind) for r in await _rows() if r.reference == late_request]
    assert len(told) == 2  # the person, once, and the other member


@pytest.mark.parametrize("limit", ["1", "0"])
async def test_a_group_above_the_limit_is_not_told_one_by_one(
    client: Any, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    from tranibor_api.config import get_settings

    await _team(client)
    item_id, request_id = await _waiting_ticket(client, project["id"], _workflow(GROUP_STEP))
    monkeypatch.setenv("TRANIBOR_NOTICE_GROUP_LIMIT", limit)
    get_settings.cache_clear()
    try:
        assert await _tell(item_id, request_id) is False
        assert await _rows() == []
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
