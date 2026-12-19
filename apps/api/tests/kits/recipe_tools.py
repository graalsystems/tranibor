# SPDX-License-Identifier: Apache-2.0
"""What the tests of a recipe's tools, its writes and its form share (S102-02, S102-04, S102-05, S102-07): the
invented supplier's read a recipe calls, the house assistant ready to call it as the person, the make it
proposes with tools and the person confirms, and a form with a table whose columns take their values from the
supplier's operations."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .ask_sources import SUPPLIER, _open_to_ask
from .automations import automations_turned
from .conversations import ME
from .discussion_offers import _house
from .make_jobs import MAKE_REF, QUESTION, SCRIPT, _conversation, _makes, _read_in_discussion
from .task_inputs import _actions, _call
from .user_exchange import _declare, _sign_in_sealed

#: The internal routes a recipe's run calls its tools on, with its run token.
INTERNAL = "/api/v1/internal/runs"

#: The supplier's read a recipe names, as a discussion and a run call it.
READ = f"{SUPPLIER}__suivi_commande"
#: The tools a recipe names by default: that read.
RECIPE_TOOLS: list[dict[str, Any]] = [{"connector": SUPPLIER, "operations": ["suivi_commande"]}]
#: A form (ADR 0334 §5): a date, and a table whose `kind` column takes its values from the supplier's `stock`
#: read and whose `other` column names its `commander_poste` write (refused where values are asked for).
PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "since": {"type": "string", "format": "date", "title": "From"},
        "mapping": {
            "type": "array",
            "title": "Category to kind",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "maxLength": 100},
                    "kind": {"type": "string", "options_from": {"connector": SUPPLIER, "operation": "stock"}},
                    "other": {
                        "type": "string",
                        "options_from": {"connector": SUPPLIER, "operation": "commander_poste"},
                    },
                },
                "required": ["category", "kind"],
            },
        },
    },
    "required": ["since"],
}
VALUES: dict[str, Any] = {"since": "2026-12-01", "mapping": [{"category": "fuel", "kind": "travel"}]}
NEXT: dict[str, Any] = {
    "since": "2026-12-08",
    "mapping": [{"category": "fuel", "kind": "travel"}, {"category": "meals", "kind": "food"}],
}


async def _ready(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> str:
    """The house assistant, the supplier opened to Ask and called as the person, a discussion, in an
    organisation whose administrator turned `automations` on (S102-10)."""
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "job_images", {"make": MAKE_REF})
    await _house(client)
    await automations_turned("on")
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    return await _conversation(client)


async def _confirmed(client: AsyncClient, conversation: str, tools: Any) -> Any:
    """The assistant read the supplier in the discussion and proposes a make with `tools`; the person confirms
    its card."""
    await _read_in_discussion(conversation, READ)
    told = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": tools}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    return await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")


#: What the bridge sends with each call: the script's digest as the client computed it. The API keeps its own.
CLAIMED = {"X-Tranibor-Tool-Origin": "script", "X-Tranibor-Script": "5c" * 32}


async def _recipe_run(
    client: AsyncClient,
    conversation: str,
    *,
    initiated_by: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> tuple[str, dict[str, str]]:
    """The confirmed make naming `tools` (the supplier's read by default), its job step in the `make` image,
    and its run's token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    confirmed = await _confirmed(client, conversation, RECIPE_TOOLS if tools is None else tools)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await _makes()
    run_id = f"run-recipe-{item.id[-12:]}"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=row.id,
                project_id=row.project_id,
                stage_role="make",
                status="running",
                backend="job",
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        if initiated_by is not None:
            row.initiated_by = initiated_by
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}
