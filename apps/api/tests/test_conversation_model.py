"""A person chooses the model of a discussion among those the organisation allows (S63-92, ADR 0327).

`GET /me/conversations/models` lists what may be chosen (chat models that call tools, the catalogue and the
rules applied) with a label, a line and what each can do; `model` on `PATCH`, a message and the opening sets
it, `null` goes back to the assistant version's; a model the organisation or the rules do not allow is
`422 model_not_choosable`; the turn calls the gateway with it, the ledger books it and the journal says it.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import add_member
from .kits.assistant_rights import _as
from .kits.conversations import ME, _open, _record, _say
from .kits.house_assistant import ask_offline, reconcile  # noqa: F401
from .test_agent_sessions import Upstream, _agent, _ledger, upstream  # noqa: F401

MODELS = f"{ME}/models"
MEMBER = "member@northwind.dev"
ORG = "/api/v1/orgs/northwind"


async def _payloads(conversation_id: str, kind: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload)
            .where(AgentSessionEvent.session_id == conversation_id, AgentSessionEvent.type == kind)
            .order_by(AgentSessionEvent.seq)
        )
        return [dict(p or {}) for p in rows.scalars()]


async def test_the_choosable_models_have_a_label_a_line_and_what_they_can_do(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    listed = await client.get(MODELS, params={"org": "northwind"})
    assert listed.status_code == 200, listed.text
    body = listed.json()
    by_name = {m["name"]: m for m in body["items"]}
    assert sorted(by_name) == ["platform/cheap", "platform/standard", "platform/strong"], (
        "the embedding model calls no tool: a turn could not use it"
    )
    assert by_name["platform/strong"]["label"] == "Claude Opus 5", "a tier alias reads as the model it calls"
    assert [by_name[n]["profile"] for n in ("platform/cheap", "platform/standard", "platform/strong")] == [
        "fast",
        "balanced",
        "most_capable",
    ]
    assert by_name["platform/cheap"]["description"].startswith("Fast")
    assert body["default"] is None, "without a discussion, no assistant version names one"

    conversation = await _open("northwind", admin)
    with_one = (await client.get(MODELS, params={"conversation": conversation})).json()
    assert with_one["default"] == "platform/standard", "the version names no model: the standard profile"
    assert [m["name"] for m in with_one["items"] if m["default"]] == ["platform/standard"]


#: Shaped as the dev organisation's catalogue (`open` mode, upstream names changed): the product's own tier
#: aliases, two pairs of them on one upstream model each, and the `platform/claude-*` models.
DEV_LIKE = {
    "platform/aux": "openai/house-cheap",
    "platform/cheap": "openai/house-cheap",
    "platform/standard": "openai/house-standard",
    "platform/strong": "openai/house-standard",
    "platform/claude-haiku": "anthropic/claude-haiku-4-5",
    "platform/claude-sonnet": "anthropic/claude-sonnet-4-5",
    "platform/claude-opus": "anthropic/claude-opus-4-1",
}


@pytest.mark.parametrize("version_model", [None, "platform/strong"])
async def test_the_tier_aliases_read_as_their_model_once_each_and_the_side_job_one_is_left_out(
    client: AsyncClient, admin: str, upstream: Upstream, version_model: str | None
) -> None:
    """The product's tier aliases are not shown by the tier's word: `platform/aux` (the side jobs' tier, ADR
    0060 §5) is left out, two names on one upstream model are one choice (the version's default when it is
    one of them, so it is still marked), and an alias reads as the model it calls. Another name on the same
    model is still chosen by name."""
    from tranibor_core.domain import GatewayModel

    upstream.gateway.models = [
        GatewayModel(
            model_name=name,
            litellm_model=model,
            provider=model.split("/")[0],
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        )
        for name, model in DEV_LIKE.items()
    ]
    await _agent(client, **({"model": version_model} if version_model else {}))
    conversation = await _open("northwind", admin)
    body = (await client.get(MODELS, params={"conversation": conversation})).json()
    items = body["items"]
    labels = sorted(m["label"] for m in items)
    assert "Aux" not in labels and not {"Cheap", "Standard", "Strong"} & set(labels), labels
    assert "platform/aux" not in [m["name"] for m in items], "the side jobs' tier is not a chat"
    upstreams = [DEV_LIKE[m["name"]] for m in items]
    assert len(upstreams) == len(set(upstreams)), f"two choices call one model: {items}"
    default = version_model or "platform/standard"
    assert body["default"] == default
    assert [m["name"] for m in items if m["default"]] == [default], "the default's alias is the one kept"
    by_name = {m["name"]: m for m in items}
    assert by_name[default]["label"] == "House Standard"
    assert by_name["platform/cheap"]["label"] == "House Cheap"
    assert by_name["platform/claude-haiku"]["label"] == "Claude Haiku", "a model's own name reads as itself"
    assert len(items) == 5, labels
    other = "platform/standard" if default == "platform/strong" else "platform/strong"
    chosen = await client.patch(f"{ME}/{conversation}", json={"model": other})
    assert chosen.status_code == 200, "the name left out of the list for its twin is still allowed"


def test_a_label_names_the_providers_model_behind_a_chained_gateway() -> None:
    """S63-140: behind a second gateway the upstream is an alias; the operator states the model."""
    from tranibor_api.services.conversation_models import _alias_label, _Candidate, label_of

    def label(name: str, upstream: str, stated: str = "", display: str | None = None) -> str:
        facts = {"upstream_model": upstream, "provider_model": stated}
        return _alias_label(
            _Candidate(name, label_of(name, display), "anthropic", facts, "", [], named=bool(display))
        )

    assert label("platform/standard", "anthropic/house-claude-sonnet", "anthropic/claude-sonnet-5-5") == (
        "Claude Sonnet 5.5"
    )
    assert label("platform/claude-opus", "anthropic/house-claude-opus", "anthropic/claude-opus-5-5") == (
        "Claude Opus 5.5"
    )
    assert label("platform/cheap", "anthropic/h", "anthropic/claude-haiku-5-5", "Our model") == "Our model"
    assert label("platform/claude-opus", "anthropic/house-claude-opus") == "Claude Opus"


def test_two_names_on_one_model_keep_the_one_an_administrator_named() -> None:
    from tranibor_api.services.conversation_models import _Candidate, _one_per_upstream, label_of

    def candidate(name: str, named: bool = False) -> _Candidate:
        facts = {"upstream_model": "openai/gpt-5.2"}
        return _Candidate(name, name, "openai", facts, "", [], named=named)

    pair = [candidate("platform/a"), candidate("platform/b", named=True), candidate("platform/c")]
    assert [c.name for c in _one_per_upstream(pair, None)] == ["platform/b"]
    assert [c.name for c in _one_per_upstream(pair, "platform/c")] == ["platform/c"]
    assert [c.name for c in _one_per_upstream(pair[::2], None)] == ["platform/a"]
    assert label_of("anthropic/claude-haiku-4-5", None) == "Claude Haiku 4.5"


async def test_a_conversation_keeps_its_model_and_goes_back_to_the_versions(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    opened = (await client.get(f"{ME}/{conversation}")).json()
    assert (opened["model"], opened["resolved_model"]) == (None, "platform/standard")

    chosen = await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})
    assert chosen.status_code == 200, chosen.text
    assert (chosen.json()["model"], chosen.json()["resolved_model"]) == ("platform/strong", "platform/strong")
    assert (await _record(conversation)).model_choice == "platform/strong"
    untouched = await client.patch(f"{ME}/{conversation}", json={"pinned": True})
    assert untouched.json()["model"] == "platform/strong", "a field left out is untouched"

    back = await client.patch(f"{ME}/{conversation}", json={"model": None})
    assert (back.json()["model"], back.json()["resolved_model"]) == (None, "platform/standard")
    changes = await _payloads(conversation, "conversation.model")
    assert [(c["chosen"], c["model"]) for c in changes] == [
        ("platform/strong", "platform/strong"),
        (None, "platform/standard"),
    ]


async def test_the_turn_calls_the_chosen_model_and_the_ledger_books_it(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    upstream.model.say("One.").say("Two.").say("Three.")
    assert (await _say(client, conversation, "With the version's.")).status_code == 200
    answer = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "With the strong one.", "model": "platform/strong"}
    )
    assert answer.status_code == 200, answer.text
    assert (await _say(client, conversation, "Still the strong one.")).status_code == 200
    called = [body["model"] for _, body in upstream.model.requests if not (body.get("metadata") or {})]
    assert called == ["platform/standard", "platform/strong", "platform/strong"]
    booked = [row.model for row in await _ledger() if row.session_id == conversation]
    assert booked == ["platform/standard", "platform/strong", "platform/strong"]
    started = await _payloads(conversation, "turn.started")
    assert [s["model"] for s in started] == ["platform/standard", "platform/strong", "platform/strong"]


async def test_the_turns_effort_is_translated_for_the_chosen_model(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    """ADR 0327 §4: the version's `max` reaches the chosen model in that model's own terms. The version's
    Claude gets `high` (its highest common level); a chosen GPT-5.2 takes `xhigh`; a chosen model the gateway
    says does not reason gets no effort parameter at all, where the version's model would have had one."""
    from tranibor_core.domain import GatewayModel

    upstream.gateway.models = [
        *(m.model_copy(update={"supports_reasoning": True}) for m in upstream.gateway.models),
        GatewayModel(
            model_name="platform/thinker",
            litellm_model="openai/gpt-5.2",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="platform/plain",
            litellm_model="openai/gpt-4.1",
            provider="openai",
            supports_reasoning=False,
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
    ]
    await _agent(client, effort="max")
    conversation = await _open("northwind", admin)
    upstream.model.say("One.").say("Two.").say("Three.")
    assert (await _say(client, conversation, "With the version's.")).status_code == 200
    for chosen in ("platform/thinker", "platform/plain"):
        answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "Think.", "model": chosen})
        assert answer.status_code == 200, answer.text
    sent = [
        (body["model"], body.get("reasoning_effort"))
        for _, body in upstream.model.requests
        if not (body.get("metadata") or {})
    ]
    assert sent == [
        ("platform/standard", "high"),
        ("platform/thinker", "xhigh"),
        ("platform/plain", None),
    ], "each turn's effort is written for the model it calls, not for the version's"


async def test_a_model_the_organisation_does_not_allow_is_refused_with_a_code(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    for name in ("platform/embed", "openai/not-served", "platform/nothing"):
        refused = await client.patch(f"{ME}/{conversation}", json={"model": name})
        assert refused.status_code == 422, (name, refused.text)
        assert refused.json()["code"] == "model_not_choosable"
    sent = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Hi.", "model": "platform/embed"}
    )
    assert sent.status_code == 422 and sent.json()["code"] == "model_not_choosable"
    assert upstream.model.requests == [], "refused before any model call"

    # The administrator disables a model in the catalogue: it leaves the list and is refused.
    synced = await client.post(f"{ORG}/models/sync")
    assert synced.status_code == 200, synced.text
    rows = (await client.get(f"{ORG}/models")).json()["entries"]
    strong = next(r for r in rows if r["model_name"] == "platform/strong")
    assert (await client.patch(f"{ORG}/models/{strong['id']}", json={"enabled": False})).status_code == 200
    names = [m["name"] for m in (await client.get(MODELS, params={"org": "northwind"})).json()["items"]]
    assert "platform/strong" not in names
    disabled = await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})
    assert disabled.status_code == 422 and disabled.json()["code"] == "model_not_choosable"
    assert (await _record(conversation)).model_choice is None


async def test_the_decision_model_is_neither_listed_nor_chosen_and_a_discussion_pinned_to_it_still_reads(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    """ADR 0121: the platform's decision model answers a workflow's decision steps; it holds no conversation.
    It is left out even when the gateway lists it as a chat model that calls tools (an OpenAI-compatible
    route); a chat model an administrator also enables for `decide` stays choosable; a discussion that chose
    the decision model before still reads, and its next turn is refused before any call."""
    from tranibor_api.db.models import AgentSessionRecord, ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import GatewayModel

    upstream.gateway.models = [
        *upstream.gateway.models,
        GatewayModel(
            model_name="platform/decide",
            litellm_model="openai/house-decide",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="acme/judge",
            litellm_model="openai/house-judge",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
        GatewayModel(
            model_name="acme/decider",
            litellm_model="openai/house-decider",
            provider="openai",
            input_cost_per_1k=0.001,
            output_cost_per_1k=0.002,
        ),
    ]
    await _agent(client)
    conversation = await _open("northwind", admin)

    async def names() -> list[str]:
        return [
            m["name"]
            for m in (await client.get(MODELS, params={"conversation": conversation})).json()["items"]
        ]

    assert "platform/decide" not in await names(), "the platform's decision alias"
    assert {"acme/judge", "acme/decider"} <= set(await names())
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=org_id,
                model_name="acme/judge",
                usages=["agent", "decide"],
                gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
            )
        )
        session.add(
            ModelCatalogueRow(
                org_id=org_id,
                model_name="acme/decider",
                usages=["decide"],
                gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
            )
        )
    listed = set(await names())
    assert "acme/judge" in listed, "a chat model also enabled for `decide` stays choosable"
    assert not {"platform/decide", "acme/decider"} & listed, "an entry enabled for `decide` alone"
    assert (await client.patch(f"{ME}/{conversation}", json={"model": "acme/judge"})).status_code == 200
    for name in ("platform/decide", "acme/decider"):
        refused = await client.patch(f"{ME}/{conversation}", json={"model": name})
        assert refused.status_code == 422 and refused.json()["code"] == "model_not_choosable", refused.text

    # Chosen before this change: the discussion still reads, its next turn says to choose another.
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.model_choice = record.model = "platform/decide"
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200 and read.json()["model"] == "platform/decide", read.text
    turn = await _say(client, conversation, "Still there?")
    assert turn.status_code == 422 and turn.json()["code"] == "model_not_choosable", turn.text
    assert "decision model" in turn.text
    assert upstream.model.requests == [], "refused before any model call"
    back = await client.patch(f"{ME}/{conversation}", json={"model": None})
    assert back.status_code == 200 and back.json()["resolved_model"] == "platform/standard"


async def test_a_chosen_model_disabled_since_refuses_the_next_turn_before_any_call(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await client.patch(f"{ME}/{conversation}", json={"model": "platform/cheap"})).status_code == 200
    assert (await client.post(f"{ORG}/models/sync")).status_code == 200
    rows = (await client.get(f"{ORG}/models")).json()["entries"]
    cheap = next(r for r in rows if r["model_name"] == "platform/cheap")
    assert (await client.patch(f"{ORG}/models/{cheap['id']}", json={"enabled": False})).status_code == 200
    refused = await _say(client, conversation, "Still there?")
    assert refused.status_code == 422 and refused.json()["code"] == "model_not_choosable", refused.text
    assert upstream.model.requests == [] and upstream.gateway.keys == {}, "no key, no call"
    back = await client.patch(f"{ME}/{conversation}", json={"model": None})
    assert back.json()["resolved_model"] == "platform/standard"
    upstream.model.say("Yes.")
    assert (await _say(client, conversation, "Now?")).status_code == 200


async def test_a_gateway_that_does_not_answer_does_not_refuse_a_chosen_model(
    client: AsyncClient, admin: str, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In `open` mode a model the gateway serves needs no catalogue row. If the gateway's listing fails at the
    turn, that says nothing of what the organisation allows: the turn is not refused `model_not_choosable`
    (the per-turn check reads only the catalogue's policy and the rules, never the gateway)."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})).status_code == 200
    assert (await client.get(f"{ORG}/models")).json()["entries"] == [], "no catalogue row: open mode"

    listings: list[str] = []

    async def hiccup() -> list[Any]:
        listings.append("asked")
        raise RuntimeError("the gateway did not answer")

    monkeypatch.setattr(upstream.gateway, "list_models", hiccup)
    upstream.model.say("Here.")
    answered = await _say(client, conversation, "Still the strong one?")
    assert answered.status_code == 200, answered.text
    assert answered.json()["model"] == "platform/strong"
    assert listings == [], "the turn's check does not ask the gateway"


async def test_the_turns_model_check_runs_before_the_installations_lock(
    client: AsyncClient,
    admin: str,
    org: str,
    ask_offline: Path,
    upstream: Upstream,
    app: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The house assistant is one installation per organisation: its lock is waited on by every member's turn.
    The chosen model is judged before it is taken, and nothing in that check asks the gateway."""
    from tranibor_api.services import budgets, conversations

    await reconcile()
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    opened = await person.post(ME, json={"model": "platform/cheap"})
    assert opened.status_code == 201, opened.text
    conversation = opened.json()["id"]
    assert (await _record(conversation)).installation_id is not None, "the house assistant's installation"

    order: list[str] = []
    check, lock, listing = (
        conversations.still_choosable,
        budgets.lock_budget_scopes,
        upstream.gateway.list_models,
    )

    async def checked(*args: Any, **kwargs: Any) -> None:
        order.append("check")
        await check(*args, **kwargs)

    async def locked(*args: Any, **kwargs: Any) -> None:
        order.append("lock")
        await lock(*args, **kwargs)

    async def listed() -> list[Any]:
        order.append("list")
        return await listing()

    monkeypatch.setattr(conversations, "still_choosable", checked)
    monkeypatch.setattr(conversations, "lock_budget_scopes", locked)
    monkeypatch.setattr(upstream.gateway, "list_models", listed)
    upstream.model.say("Hi.")
    answered = await person.post(f"{ME}/{conversation}/messages", json={"input": "Hello."})
    assert answered.status_code == 200, answered.text
    assert "check" in order and "lock" in order, order
    assert order.index("check") < order.index("lock"), order
    assert "list" not in order[order.index("check") : order.index("lock")], order


async def test_the_images_are_judged_against_the_model_chosen_with_the_message(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream
) -> None:
    """A message that chooses a model and carries an image (S63-93): the image goes when the chosen model
    reads images, whatever the version's does; when it does not, the message is refused
    and the choice is not kept."""
    from .kits.discussion_images import image, upload, vision

    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await _record(conversation)).model == "platform/standard"
    await vision("platform/standard", reads=False)
    await vision("platform/strong", reads=True)
    await vision("platform/cheap", reads=False)
    (shot,) = (await upload(client, conversation, "shot.png", image("PNG"))).json()["items"]

    refused = await client.post(
        f"{ME}/{conversation}/messages",
        json={"input": "Look", "files": [shot["id"]], "model": "platform/cheap"},
    )
    assert refused.status_code == 422 and refused.json()["code"] == "model_without_vision", refused.text
    assert (await _record(conversation)).model_choice is None, "a refused message keeps no choice"
    assert upstream.model.requests == []

    upstream.model.say("A red square.")
    seen = await client.post(
        f"{ME}/{conversation}/messages",
        json={"input": "Look", "files": [shot["id"]], "model": "platform/strong"},
    )
    assert seen.status_code == 200, seen.text
    assert (await _record(conversation)).model_choice == "platform/strong"
    (_, body) = upstream.model.requests[-1]
    assert body["model"] == "platform/strong"


async def test_a_model_the_versions_rules_forbid_is_neither_listed_nor_chosen(
    client: AsyncClient, admin: str, upstream: Upstream
) -> None:
    await _agent(client, permissions={"deny": ["model(platform/strong)"]})
    conversation = await _open("northwind", admin)
    listed = (await client.get(MODELS, params={"conversation": conversation})).json()["items"]
    assert "platform/strong" not in [m["name"] for m in listed]
    refused = await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})
    assert refused.status_code == 422 and refused.json()["code"] == "model_not_choosable"
    assert "permission rules" in refused.json()["detail"]
    allowed = await client.patch(f"{ME}/{conversation}", json={"model": "platform/cheap"})
    assert allowed.status_code == 200 and allowed.json()["model"] == "platform/cheap"


async def test_another_persons_discussion_lists_nothing(
    client: AsyncClient, admin: str, upstream: Upstream, app: Any
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    assert (await person.get(MODELS, params={"conversation": conversation})).status_code == 404
    assert (await person.get(MODELS, params={"org": "elsewhere"})).status_code == 404


async def test_a_discussion_opens_with_a_chosen_model(
    client: AsyncClient, admin: str, org: str, ask_offline: Path, upstream: Upstream, app: Any
) -> None:
    await reconcile()
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    opened = await person.post(ME, json={"model": "platform/cheap"})
    assert opened.status_code == 201, opened.text
    assert (opened.json()["model"], opened.json()["resolved_model"]) == ("platform/cheap", "platform/cheap")
    refused = await person.post(ME, json={"model": "platform/embed"})
    assert refused.status_code == 422 and refused.json()["code"] == "model_not_choosable"
    # Refused before anything is kept: the home sends the model with the opening, leaving no empty discussion.
    mine = (await person.get(ME)).json()["items"]
    assert [c["id"] for c in mine] == [opened.json()["id"]], "the refused opening left no discussion"


async def test_a_reused_discussion_goes_back_to_the_versions_model_on_null_and_keeps_it_when_absent(
    client: AsyncClient, admin: str, org: str, ask_offline: Path, upstream: Upstream, app: Any
) -> None:
    """`model: null` on an opening that reuses the latest open discussion resets its choice, as `PATCH` and a
    message do; a `model` left out leaves the choice as it is."""
    await reconcile()
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    opened = await person.post(ME, json={"model": "platform/cheap"})
    assert opened.status_code == 201, opened.text
    kept = await person.post(ME, json={"reuse": "latest_open"})
    assert kept.status_code == 200, kept.text
    assert (kept.json()["id"], kept.json()["model"]) == (opened.json()["id"], "platform/cheap")
    back = await person.post(ME, json={"reuse": "latest_open", "model": None})
    assert back.status_code == 200, back.text
    assert back.json()["id"] == opened.json()["id"]
    assert (back.json()["model"], back.json()["resolved_model"]) == (None, "platform/standard")
    assert (await _record(opened.json()["id"])).model_choice is None


async def test_without_a_discussion_the_default_is_the_house_assistants(
    client: AsyncClient, admin: str, org: str, ask_offline: Path, upstream: Upstream, app: Any
) -> None:
    """S63-167: what the assistant Ask opens would call in the person's space."""
    await reconcile()
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    body = (await person.get(MODELS, params={"org": "northwind"})).json()
    assert body["default"] == "platform/standard"
    assert [m["name"] for m in body["items"] if m["default"]] == ["platform/standard"]
    opened = await person.post(ME, json={})
    assert opened.status_code == 201, opened.text
    assert opened.json()["resolved_model"] == body["default"], "the same as the discussion it opens"
    again = (await person.get(MODELS, params={"org": "northwind"})).json()
    assert again["default"] == "platform/standard", "and the same once the person has a discussion"


async def test_the_default_is_never_a_model_the_organisation_does_not_allow(
    client: AsyncClient, admin: str, org: str, ask_offline: Path, upstream: Upstream
) -> None:
    await reconcile()
    before = (await client.get(MODELS, params={"org": "northwind"})).json()
    assert before["default"] == "platform/standard"
    denied = await client.put(
        f"{ORG}/policy-ceiling", json={"ceiling": {"permissions": {"deny": ["model(platform/standard)"]}}}
    )
    assert denied.status_code == 200, denied.text
    after = (await client.get(MODELS, params={"org": "northwind"})).json()
    assert after["default"] is None
    assert not [m for m in after["items"] if m["default"]]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("gemini/gemini-2.5-pro", "most_capable"),
        ("gemini/gemini-2.5-flash", "fast"),
        ("gemini/gemini-2.0-flash-lite", "fast"),
        ("openai/gpt-4.1-mini", "fast"),
        ("openai/o4-mini", "fast"),
        ("openai/gpt-5-pro-mini", "most_capable"),
        ("anthropic/claude-opus-4", "most_capable"),
        ("anthropic/claude-3-5-haiku", "fast"),
        ("anthropic/claude-sonnet-4-5", "balanced"),
        ("mistral/mistral-large-latest", "most_capable"),
        ("openai/gpt-4o", None),
        ("gemini/gemini-exp", None),
    ],
)
def test_a_models_profile_is_guessed_from_whole_words_of_its_name(name: str, expected: str | None) -> None:
    """With no tier, the line under a model is guessed from whole words of its name: `mini` inside `gemini`
    must not call Gemini 2.5 Pro fast and cheap, and a `pro` that is also a `mini` is the more capable one."""
    from tranibor_api.services.conversation_models import profile_of

    assert profile_of(name, []) == expected
