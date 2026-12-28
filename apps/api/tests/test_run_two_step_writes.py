"""A run's two-step write is applied by the platform, never by the model's argument (ADR 0290, #3033).

A connector that declares `config.confirm_argument` (ADR 0284) serves a write that previews while the
argument is false and applies once it is true. A run's governed write used to send the model's arguments, so
against such a server an `allowed` or approved write did nothing while the action said `succeeded`. Each test
names the link it holds and fails without it:

- the model is not offered the argument, and a value it sends is dropped (never stored, never keyed);
- the effect that plays the action (policy-allowed or approved) sends it true, once, after the `action_key`;
- a run's read whose schema has it is called with it false;
- a connector without the declaration is untouched.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from .test_broker import ORG, _prepare

FLAG = {"type": "boolean", "description": "false previews, true applies"}
TOOLS: list[dict[str, Any]] = [
    {"name": "suivi_commande", "description": "where the order stands", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object", "properties": {"numero": {"type": "string"}, "confirm": FLAG},
                     "required": ["numero"]}},
    {"name": "commander_poste", "description": "orders a PC",
     "inputSchema": {"type": "object",
                     "properties": {"modele": {"type": "string"}, "confirm": FLAG,
                                    "action_key": {"type": "string"}},
                     "required": ["modele", "confirm"]}},
    {"name": "stock", "description": "the stock", "inputSchema": {"type": "object"},
     "annotations": {"readOnlyHint": True}},
]  # fmt: skip


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(o) for o in TOOLS], token="cle-fournisseur")
    server.ordered = []  # type: ignore[attr-defined]

    def place_order(arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments.get("confirm") is True:
            server.ordered.append(arguments)  # type: ignore[attr-defined]
            return {"status": "ordered"}
        return {"preview": "would order 1 x14"}

    server.gestures["commander_poste"] = place_order
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_CLE_FOURNISSEUR", "cle-fournisseur")
    yield server


async def _declare(name: str | None, *, platform: list[str] | None = None) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ConnectorOperation, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "fournisseur"))
        ).scalar_one()
        config = {k: v for k, v in row.config.items() if k != "confirm_argument"}
        row.config = {**config, "confirm_argument": name} if name else config
        if platform is not None:
            operation = (
                await session.execute(
                    select(ConnectorOperation).where(
                        ConnectorOperation.connector_id == row.id,
                        ConnectorOperation.name == "commander_poste",
                    )
                )
            ).scalar_one()
            operation.platform_arguments = platform


async def _play(action_id: str) -> dict[str, Any]:
    """What the `ActionWorkflow` does with the action's effect, here without Temporal."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        project = await session.get(Project, action.project_id)
        assert project is not None
        played: dict[str, Any] = await effect("connector.call")(
            EffectContext(session, action, project), dict(action.effects[0]["with"])
        )
        return played


async def _policy(client: AsyncClient, policy: str) -> None:
    patched = await client.patch(
        f"{ORG}/connectors/fournisseur/operations/commander_poste", json={"policy": policy}
    )
    assert patched.status_code == 200, patched.text


async def _stored(client: AsyncClient, project: dict[str, Any], action_id: str) -> dict[str, Any]:
    action = (await client.get(f"/api/v1/projects/{project['id']}/actions/{action_id}")).json()
    return dict(action["effects"][0]["with"]["arguments"])


async def test_the_agent_is_not_offered_the_argument_and_the_model_value_is_dropped(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    base, headers = await _prepare(client, project, ["*"])
    await _policy(client, "allowed")
    await _declare("confirm")

    tools = {o["name"]: o for o in (await client.get(base, headers=headers)).json()["tools"]}
    order = tools["fournisseur__commander_poste"]["inputSchema"]
    assert "confirm" not in order["properties"] and "confirm" not in order["required"]
    assert order["required"] == ["modele"] and "action_key" in order["properties"]
    assert "confirm" not in tools["fournisseur__suivi_commande"]["inputSchema"]["properties"]

    sent = await client.post(
        f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x14", "confirm": True}
    )
    assert sent.json()["status_code"] == 202, sent.text
    assert supplier.calls == [], "nothing reaches the server from the request"
    assert await _stored(client, project, sent.json()["result"]["action"]) == {"modele": "x14"}
    # the same call with and without the model's flag is one action: the key never saw it
    bare = await client.post(f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x14"})
    assert bare.json()["result"]["action"] == sent.json()["result"]["action"]
    # and a proposal under approval holds none either
    await _policy(client, "approval")
    asked = await client.post(
        f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x15", "confirm": True}
    )
    assert asked.json()["result"]["status"] == "pending_approval", asked.text
    assert await _stored(client, project, asked.json()["result"]["action"]) == {"modele": "x15"}


async def test_an_allowed_write_is_called_once_with_the_argument_true(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    base, headers = await _prepare(client, project, ["*"])
    await _policy(client, "allowed")
    await _declare("confirm")
    first = await client.post(
        f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x14", "confirm": False}
    )
    action_id = first.json()["result"]["action"]

    await _play(action_id)

    assert supplier.calls == [("commander_poste", {"modele": "x14", "confirm": True})], "one call, true"
    assert supplier.ordered == [{"modele": "x14", "confirm": True}], "and the server applied it"


async def test_an_approved_write_is_called_once_with_the_argument_true_and_the_same_action_key(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    base, headers = await _prepare(client, project, ["*"])  # `commander_poste` is under approval
    await _declare(None, platform=["action_key"])
    proposed = await client.post(
        f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x14", "confirm": False}
    )  # undeclared, the schema requires it: it is the model's own
    assert proposed.json()["result"]["status"] == "pending_approval"
    action_id = proposed.json()["result"]["action"]
    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        action.status = "approved"  # a person approved it
        action.decisions = [{"by": "ops@northwind.dev", "decision": "approve"}]
        effects = [dict(e) for e in action.effects]
        effects[0] = {**effects[0], "with": {**effects[0]["with"], "arguments": {"modele": "x14"}}}
        action.effects = effects  # what the action holds once the declaration drops the flag

    # the key of an action over the arguments the model gave: what it was before the declaration existed
    key = hashlib.sha256(
        f"{action_id}:commander_poste:{json.dumps({'modele': 'x14'}, sort_keys=True)}".encode()
    ).hexdigest()[:24]

    await _declare("confirm")
    supplier.calls.clear()
    await _play(action_id)
    assert len(supplier.calls) == 1, "once"
    (_, after) = supplier.calls[0]
    assert after["confirm"] is True and supplier.ordered == [after], "applied"
    assert after["action_key"] == key, "the key is computed without the argument"

    # a value a stored action carries under the name is the model's: dropped, and the key still the same
    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        effects = [dict(e) for e in action.effects]
        effects[0] = {
            **effects[0],
            "with": {**effects[0]["with"], "arguments": {"modele": "x14", "confirm": False}},
        }
        action.effects = effects
    supplier.calls.clear()
    await _play(action_id)
    ((_, stored),) = supplier.calls
    assert stored["confirm"] is True and stored["action_key"] == key


async def test_a_run_read_that_has_the_argument_is_called_with_it_false(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    base, headers = await _prepare(client, project, ["*"])
    await _declare("confirm")

    read = await client.post(
        f"{base}/fournisseur__suivi_commande", headers=headers, json={"numero": "7", "confirm": True}
    )
    assert read.json()["status_code"] == 200, read.text
    assert supplier.calls == [("suivi_commande", {"numero": "7", "confirm": False})]


async def test_a_connector_without_the_declaration_is_unchanged(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    base, headers = await _prepare(client, project, ["*"])
    await _policy(client, "allowed")
    tools = {o["name"]: o for o in (await client.get(base, headers=headers)).json()["tools"]}
    assert "confirm" in tools["fournisseur__commander_poste"]["inputSchema"]["properties"]

    await client.post(
        f"{base}/fournisseur__suivi_commande", headers=headers, json={"numero": "7", "confirm": True}
    )
    assert supplier.calls == [("suivi_commande", {"numero": "7", "confirm": True})], "the model's own"
    first = await client.post(
        f"{base}/fournisseur__commander_poste", headers=headers, json={"modele": "x14", "confirm": True}
    )
    supplier.calls.clear()
    await _play(first.json()["result"]["action"])
    assert supplier.calls == [("commander_poste", {"modele": "x14", "confirm": True})]
