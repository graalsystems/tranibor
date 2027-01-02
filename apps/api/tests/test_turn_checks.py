# SPDX-License-Identifier: Apache-2.0
"""S63-188, ADR 0406: a usage rule an extension declares speaks before the model, and the person may go on.

Each test sends a real message through the route of a discussion, with the model behind the gateway recorded:
what the rule stops never reaches it, and what the person confirms does, once, from their own session.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api import turn_checks
from tranibor_api.extensions import reset
from tranibor_api.turn_checks import TurnMessage, TurnVerdict, declare_turn_check

from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_rights import (
    AUDIENCE,
    ME,
    Upstream,
    _as,
    _member,
    _open,
    _ready,
    _record,
    upstream,  # noqa: F401
)

SAYS = "This assistant is for work questions."


class Rule:
    """A check that answers what the test sets, and records what it was asked and told."""

    def __init__(self, name: str = "rule") -> None:
        self.outcome: Any = "pass"
        self.asked: list[TurnMessage] = []
        self.went_on: list[tuple[str, str, int, str | None]] = []
        self.waits = 0.0
        self.fails = False
        self.name = name
        declare_turn_check(name, self.check, went_on=self.told)

    async def check(self, message: TurnMessage) -> TurnVerdict | None:
        self.asked.append(message)
        if self.fails:
            raise RuntimeError("the classifier is down")
        await asyncio.sleep(self.waits)
        return TurnVerdict(self.outcome, self.name, 3, SAYS)

    def told(self, org_id: str, rule: str, version: int, reason: str | None) -> None:
        self.went_on.append((org_id, rule, version, reason))


@pytest.fixture
def rule() -> Iterator[Rule]:
    reset()
    yield Rule()
    reset()


@pytest.fixture
async def reader(client: AsyncClient, org: str, app: Any, offline: Path) -> AsyncClient:
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    return await _as(app, "reader@northwind.dev")


async def _say(person: AsyncClient, conversation: str, text: str = "Hello", **more: Any) -> Any:
    return await person.post(f"{ME}/conversations/{conversation}/messages", json={"input": text, **more})


def _asked_of_the_model(upstream: Upstream) -> int:
    return len(upstream.model.requests)


async def test_a_message_that_passes_is_answered_and_the_rule_read_the_persons_words(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    conversation = await _open(reader)
    answer = await _say(reader, conversation, "What moved today?")
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "completed" and answer.json()["usage_notice"] is None
    (message,) = rule.asked
    record = await _record(conversation)
    assert message.org == "northwind"
    assert (message.text, message.conversation_id, message.user_id, message.org_id) == (
        "What moved today?",
        conversation,
        record.user_id,
        record.org_id,
    )


async def test_inform_answers_and_says_the_rule_beside(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    rule.outcome = "inform"
    answer = await _say(reader, await _open(reader))
    assert answer.status_code == 200, answer.text
    assert answer.json()["usage_notice"] == {"rule": "rule", "version": 3, "says": SAYS}
    assert _asked_of_the_model(upstream) == 1


async def test_stop_refuses_before_the_model_and_gives_nothing_to_go_on_with(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    rule.outcome = "stop"
    conversation = await _open(reader)
    refused = await _say(reader, conversation)
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "usage_stopped"
    assert refused.json()["usage"] == {"rule": "rule", "version": 3, "says": SAYS}
    assert upstream.model.requests == []
    assert (await _record(conversation)).turn_lease_until is None


async def test_confirm_waits_for_the_person_who_goes_on_once_with_a_reason(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    rule.outcome = "confirm"
    conversation = await _open(reader)
    refused = await _say(reader, conversation)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "usage_confirm" and refused.json()["usage"]["says"] == SAYS
    assert upstream.model.requests == [] and rule.went_on == []

    ack = refused.json()["usage"]["ack"]
    answer = await _say(reader, conversation, usage_ack={"ack": ack, "reason": "for_work"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "completed"
    assert _asked_of_the_model(upstream) == 1
    assert len(rule.asked) == 1, "the same message is not judged, nor paid, twice"
    assert [told[1:] for told in rule.went_on] == [("rule", 3, "for_work")]


async def test_the_acknowledgement_is_for_this_message_this_discussion_and_ten_minutes(
    reader: AsyncClient, rule: Rule, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    rule.outcome = "confirm"
    conversation, other = await _open(reader), await _open(reader)
    ack = {"ack": (await _say(reader, conversation)).json()["usage"]["ack"]}
    assert (await _say(reader, conversation, "Something else", usage_ack=ack)).status_code == 409
    assert (await _say(reader, other, usage_ack=ack)).status_code == 409
    assert (await _say(reader, conversation, usage_ack={"ack": ack["ack"][:-2] + "xx"})).status_code == 409
    monkeypatch.setattr(turn_checks, "ACK_TTL_S", -1)
    late = {"ack": (await _say(reader, conversation)).json()["usage"]["ack"]}
    assert (await _say(reader, conversation, usage_ack=late)).status_code == 409
    assert upstream.model.requests == [] and rule.went_on == []


async def test_an_acknowledgement_is_for_the_person_it_was_given_to() -> None:
    reset()
    try:
        rule = Rule()
        rule.outcome = "confirm"
        mine = TurnMessage("o", "o", "me", "c", "helper", None, "Hello")
        theirs = TurnMessage("o", "o", "them", "c", "helper", None, "Hello")
        with pytest.raises(turn_checks.ApiError) as refused:
            await turn_checks.check_turn(mine)
        ack = refused.value.extra["usage"]["ack"]
        with pytest.raises(turn_checks.ApiError):
            await turn_checks.check_turn(theirs, ack=ack)
        assert await turn_checks.check_turn(mine, ack=ack) is None
    finally:
        reset()


async def test_a_token_is_told_and_cannot_go_on_for_the_person(
    reader: AsyncClient, app: Any, rule: Rule, upstream: Upstream
) -> None:
    from httpx import ASGITransport

    rule.outcome = "confirm"
    conversation = await _open(reader)
    created = await reader.post(f"{ME}/tokens", json={"name": "script", "scopes": ["*"]})
    assert created.status_code == 201, created.text
    bearer = {"Authorization": f"Bearer {created.json()['token']}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=bearer
    ) as script:
        told = await _say(script, conversation)
        assert told.status_code == 409 and told.json()["code"] == "usage_confirm", told.text
        assert f"/ask/{conversation}" in told.json()["detail"], "it says where the person confirms"
        refused = await _say(script, conversation, usage_ack={"ack": told.json()["usage"]["ack"]})
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "decision_requires_session"
    assert upstream.model.requests == [] and rule.went_on == []


async def test_a_streamed_turn_carries_the_rule_in_its_error_and_the_notice_in_its_answer(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    def data(text: str, name: str) -> dict[str, Any]:
        """The data of the last event called `name`."""
        lines = text.splitlines()
        at = max(i for i, line in enumerate(lines) if line == f"event: {name}")
        return dict(json.loads(next(x for x in lines[at:] if x.startswith("data:"))[5:]))

    rule.outcome = "confirm"
    conversation = await _open(reader)
    for detach in (False, True):
        sent = await _say(reader, conversation, stream=True, detach=detach)
        error = data(sent.text, "error")
        assert (error["status"], error["code"]) == (409, "usage_confirm")
        assert error["usage"]["says"] == SAYS
    answered = await _say(reader, conversation, stream=True, usage_ack={"ack": error["usage"]["ack"]})
    assert "response.completed" in answered.text and "usage_confirm" not in answered.text
    rule.outcome = "inform"
    noticed = await _say(reader, conversation, stream=True)
    assert data(noticed.text, "response.completed")["usage_notice"]["says"] == SAYS


async def test_a_check_that_is_late_or_down_stops_nobody(
    reader: AsyncClient, rule: Rule, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    rule.outcome = "stop"
    rule.fails = True
    conversation = await _open(reader)
    assert (await _say(reader, conversation)).status_code == 200
    rule.fails, rule.waits = False, 30
    monkeypatch.setattr(turn_checks, "DEADLINE_S", 0.05)
    before = time.monotonic()
    assert (await _say(reader, conversation)).status_code == 200
    assert time.monotonic() - before < 15
    assert _asked_of_the_model(upstream) == 2


async def test_the_strictest_of_several_rules_wins(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    other = Rule("other")
    rule.outcome, other.outcome = "inform", "confirm"
    refused = await _say(reader, await _open(reader))
    assert refused.status_code == 409 and refused.json()["usage"]["rule"] == "other"
    rule.outcome = "stop"
    assert (await _say(reader, await _open(reader))).json()["usage"]["rule"] == "rule"


async def test_nothing_about_the_person_is_written_when_a_rule_speaks(
    reader: AsyncClient, rule: Rule, upstream: Upstream
) -> None:
    from sqlalchemy import func, select
    from tranibor_api.db.models import AuditLog, CostLedger
    from tranibor_api.db.session import session_scope

    async def rows() -> list[int]:
        async with session_scope(orgs="*") as session:
            return [
                int((await session.execute(select(func.count()).select_from(model))).scalar_one())
                for model in (AuditLog, CostLedger)
            ]

    rule.outcome = "confirm"
    conversation = await _open(reader)
    before = await rows()
    assert (await _say(reader, conversation)).status_code == 409
    assert await rows() == before
    read = (await reader.get(f"{ME}/conversations/{conversation}")).json()
    assert read["messages"] == [] and SAYS not in json.dumps(read)


def test_a_verdict_says_its_rule_in_words() -> None:
    assert TurnVerdict("pass").rule == ""
    with pytest.raises(ValueError, match="names its rule"):
        TurnVerdict("stop", "rule")
    with pytest.raises(ValueError, match="unknown outcome"):
        TurnVerdict("warn", "rule", 1, SAYS)  # type: ignore[arg-type]
