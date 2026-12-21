# SPDX-License-Identifier: Apache-2.0
"""S63-151: a discussion with Ask, as the core installs it, may spend what building a tool costs.

Found in production on 2026-12-21: Ask's manifest capped a discussion at 1 $ and a person's month at
10 $. A turn of Ask sends the model 200 000 to 440 000 tokens (some 65 000 of them tool definitions), so
a discussion that builds a tool (read, write the script, correct it, the next section) stopped after one
cut turn and one proposal, at 0.99 $. The manifest now carries the platform's own default for a
discussion, 5 $, and ten of them a month; an installation still lowers or raises either
(`policy_overrides.budget`).
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .kits.assistant_rights import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401


async def _ask_caps() -> dict[str, float]:
    """The caps in force on the organisation's installation of Ask: the manifest's, then its overrides."""
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import assistants
    from tranibor_api.services.assistant_access import caps_of

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(AssistantInstallation).where(AssistantInstallation.plugin == "ask"))
        ).scalar_one()
        return caps_of(await assistants.manifest(session, row), row)


async def test_a_discussion_with_ask_may_spend_the_platforms_default_and_a_month_ten_of_them(
    client: AsyncClient, org: str, plugins: Path
) -> None:
    from tranibor_api.services.conversations import DEFAULT_CONVERSATION_USD

    await _house(client)
    opened = await client.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    body: dict[str, Any] = opened.json()
    assert body["assistant"] == "ask"
    read = await client.get(f"{ME}/conversations/{body['id']}")
    assert read.json()["max_usd"] == DEFAULT_CONVERSATION_USD == 5.0, "a discussion holds several long turns"
    caps = await _ask_caps()
    assert caps["per_conversation_usd"] == 5.0
    assert caps["per_user_month_usd"] == 50.0, "ten such discussions a month"
    assert caps["per_installation_month_usd"] == 500.0, "the organisation's ceiling is unchanged"
