# SPDX-License-Identifier: Apache-2.0
"""A proposal nobody confirmed in time (S102-30).

Found in production on 2026-12-27: a card kept its Confirm button past the 24 hours, the click answered
"action <id> is expired", and the only way on was to ask the assistant for the same thing again. An expired
proposal now reads `expired`, waits for nobody, and its person proposes it again without a model call,
unless a later proposal took its place or what it showed may have changed.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_core import utcnow
from tranibor_core.domain import aware

from .agent_scopes_kit import add_member, as_user
from .kits.conversations import _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .kits.user_exchange import idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_actions import ARGUMENTS, ME, WRITE, _propose, _ready, _set_action, _writes

pytestmark = pytest.mark.usefixtures("synthetic_installation")


async def _items(client: AsyncClient, conversation: str) -> list[dict[str, Any]]:
    return list((await client.get(f"{ME}/{conversation}/actions")).json()["items"])


async def _late(action_id: str, **fields: Any) -> None:
    await _set_action(action_id, created_at=utcnow() - timedelta(hours=25), **fields)


async def _taint(conversation: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import TAINTED_RESTRICTED

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.context = {**(record.context or {}), TAINTED_RESTRICTED: True}


async def test_a_late_proposal_reads_expired_and_waits_for_nobody(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))

    async def waiting() -> tuple[int, list[str], list[str]]:
        pending = (await client.get("/api/v1/me/pending")).json()["items"]
        shown = (await client.get(ME, params={"needs_ok": "true"})).json()["items"]
        row = next(c for c in (await client.get(ME)).json()["items"] if c["id"] == conversation)
        return row["pending_proposals"], [p["id"] for p in pending], [c["id"] for c in shown]

    (live,) = await _items(client, conversation)
    assert live["status"] == "proposed" and live["renewal"] is None
    until, since = (aware(datetime.fromisoformat(live[k])) for k in ("expires_at", "created_at"))
    assert until is not None and since is not None and until - since == timedelta(hours=24)
    count, pending, shown = await waiting()
    assert count == 1 and shown == [conversation] and len(pending) == 1

    await _late(action_id)
    (late,) = await _items(client, conversation)
    assert late["status"] == "expired" and late["renewal"] == "available", "before anyone tried to confirm it"
    assert await waiting() == (0, [], [])


async def test_an_expired_proposal_is_proposed_again_once_and_confirmed(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, AuditLog
    from tranibor_api.db.session import session_scope

    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))
    url = f"{ME}/{conversation}/actions"
    early = await client.post(f"{url}/{action_id}/propose-again")
    assert early.status_code == 409 and early.json()["code"] == "action_proposed", "it can still be confirmed"

    await _late(action_id)
    refused = await client.post(f"{url}/{action_id}/confirm")
    assert refused.status_code == 409 and refused.json()["code"] == "action_expired"
    assert [a["renewal"] for a in await _items(client, conversation)] == ["available"], "kept once stored"

    asked = len(upstream.model.requests)
    renewed = await client.post(f"{url}/{action_id}/propose-again")
    assert renewed.status_code == 200, renewed.text
    new = renewed.json()
    assert new["id"] != action_id and new["status"] == "proposed" and new["arguments"] == ARGUMENTS
    assert len(upstream.model.requests) == asked, "no model is called"
    assert _writes(source) == [], "proposing again executes nothing"
    twice = await client.post(f"{url}/{action_id}/propose-again")
    assert twice.status_code == 409 and twice.json()["code"] == "action_replaced"
    old, kept = await _items(client, conversation)
    assert old["status"] == "replaced" and old["result"] == {"replaced_by": new["id"]}
    assert old["renewal"] is None and kept["id"] == new["id"]

    done = await client.post(f"{url}/{new['id']}/confirm")
    assert done.status_code == 200 and done.json()["status"] == "executed", done.text
    assert len(_writes(source)) == 1
    async with session_scope(orgs="*") as session:
        audits = (
            await session.execute(
                select(AuditLog.target_id).where(AuditLog.action == "assistant.action.propose_again")
            )
        ).scalars()
        assert list(audits) == [new["id"]]
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        said = [str(m.get("content") or "") for m in record.messages or []]
        assert any(action_id in text and new["id"] in text for text in said), "the next turn knows it"


async def test_another_person_cannot_propose_it_again(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))
    await _late(action_id)
    await add_member(client, "other@northwind.dev", "org_admin")
    await as_user(client, "other@northwind.dev")
    assert (await client.post(f"{ME}/{conversation}/actions/{action_id}/propose-again")).status_code == 404


async def test_what_it_showed_may_have_changed_so_only_the_assistant_proposes_it(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))
    url = f"{ME}/{conversation}/actions/{action_id}"
    await _late(action_id, diff={"price": {"before": 1, "after": 2}})
    assert [a["renewal"] for a in await _items(client, conversation)] == ["ask_again"]
    refused = await client.post(f"{url}/propose-again")
    assert refused.status_code == 409 and refused.json()["code"] == "action_ask_again"

    await _set_action(action_id, diff=None)
    await _taint(conversation)
    assert [a["renewal"] for a in await _items(client, conversation)] == ["ask_again"], (
        "the discussion read restricted content since"
    )
    dismissed = await client.post(f"{url}/refuse", json={"reason": "Expired"})
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "refused"


async def test_a_dismissal_works_once_the_expiry_is_stored(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))
    await _late(action_id, status="expired")
    dismissed = await client.post(f"{ME}/{conversation}/actions/{action_id}/refuse")
    assert dismissed.status_code == 200 and dismissed.json()["status"] == "refused"


async def test_the_same_call_made_later_takes_the_place_of_the_expired_one(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    conversation, action_id = await _propose(client, admin, upstream, await _ready(client))
    await _late(action_id)
    upstream.model.call(WRITE, ARGUMENTS).say("I proposed it again.")
    assert (await _say(client, conversation, "Propose it again.")).status_code == 200
    old, new = await _items(client, conversation)
    assert (old["status"], old["renewal"], new["status"]) == ("expired", None, "proposed")
    refused = await client.post(f"{ME}/{conversation}/actions/{action_id}/propose-again")
    assert refused.status_code == 409 and refused.json()["code"] == "action_superseded"


async def test_a_source_write_asked_again_after_the_expiry_is_a_new_proposal() -> None:
    """`_same_proposal` answered the expired card, which the person could no longer confirm."""
    from tranibor_api.services.conversation_actions import _same_proposal

    def row(hours: int, status: str = "proposed") -> Any:
        return SimpleNamespace(
            status=status, created_at=utcnow() - timedelta(hours=hours), arguments={"title": "x"}
        )

    async def found(*rows: Any) -> Any:
        async def execute(_: Any) -> Any:
            return SimpleNamespace(scalars=lambda: list(rows))

        entry: Any = SimpleNamespace(need="s", tool=SimpleNamespace(operation=SimpleNamespace(name="o")))
        session: Any = SimpleNamespace(execute=execute)
        return await _same_proposal(session, SimpleNamespace(id="c"), entry, {"title": "x"})  # type: ignore[arg-type]

    live, done = row(1), row(30, "executed")
    assert await found(row(25)) is None
    assert await found(row(25), live) is live
    assert await found(done) is done, "a call already executed is still the same action"
