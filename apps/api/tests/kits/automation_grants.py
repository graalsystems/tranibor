# SPDX-License-Identifier: Apache-2.0
"""Helpers shared by the tests of the grants to members' automations (S102-09) and of what a scheduled run may
read (S108-02): a connector that answers under its own identity only, its grant, and a recipe's run that names
it. The connector and the data are invented."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core import utcnow

from .recipe_tools import _ready, _recipe_run
from .user_exchange import EMAIL

ORG = "/api/v1/orgs/northwind"
GRANTS = f"{ORG}/automation-grants"
LEDGER = "ledger"
READ = f"{LEDGER}__suivi_commande"
TOOLS = [{"connector": LEDGER, "operations": ["suivi_commande"]}]
#: One order only: the grant's argument constraint (ADR 0128), on the argument the fake supplier declares.
ONE_ORDER = {"properties": {"numero": {"const": "42"}}, "required": ["numero"]}


async def _ledger(client: AsyncClient) -> None:
    """A connector that answers under its own identity only (one organisation key), discovered: Ask never
    offers it."""
    body = {"name": LEDGER, "type": "mcp",
            "config": {"url": "https://ledger.test/mcp", "identity_modes": ["service"]},
            "secret_refs": {"token": "env:CONNECTOR_TEST_SUPPLIER_KEY"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    assert (await client.post(f"{ORG}/connectors/{LEDGER}/discover")).status_code == 200


def _body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "connector": LEDGER,
        "operations": [{"name": "suivi_commande", "arguments": ONE_ORDER}],
        "members": [EMAIL],
        "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
        "reason": "the weekly reconciliation",
    }
    return {**body, **changes}


async def _granted(client: AsyncClient, **changes: Any) -> dict[str, Any]:
    made = await client.post(GRANTS, json=_body(**changes))
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _granted_run(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, *, initiated_by: str | None = None
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The ledger granted to the person's automations (one order), and a recipe's run that names it."""
    conversation = await _ready(client, monkeypatch)
    await _ledger(client)
    grant = await _granted(client)
    run_id, auth = await _recipe_run(client, conversation, initiated_by=initiated_by, tools=TOOLS)
    return run_id, auth, grant
