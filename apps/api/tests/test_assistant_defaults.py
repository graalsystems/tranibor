# SPDX-License-Identifier: Apache-2.0
"""The organisation names which assistant answers a discussion, by scope (S63-34, ADR 0230 section 4)."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import as_user
from .kits.assistant_install import (
    MARKET,
    NEWS,
    _bind,
    _connector,
    _install,
    _member,
    _plugin,
    offline,  # noqa: F401
)
from .kits.assistant_rights import ME, _as

ORG = "/api/v1/orgs/northwind"
AUDIENCE = "investors"
PERSON = "probe@northwind.dev"


async def _installed(client: AsyncClient) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    assert (await _install(client, audience_groups=[AUDIENCE])).status_code == 201
    await _bind(client, "news", "news-feed")
    await _bind(client, "market_data", "markets")
    await as_user(client, "admin@northwind.dev")


async def test_the_default_assistant_is_kept_per_scope_and_marks_the_list(
    client: AsyncClient, org: str, app: Any, offline: Path
) -> None:
    await _installed(client)
    assert (await client.get(f"{ORG}/assistant-defaults")).json() == {
        "organisation": None,
        "project": None,
        "work_item": None,
    }
    slug = (await client.get(f"{ORG}/assistants")).json()["items"][0]["slug"]
    saved = await client.put(f"{ORG}/assistant-defaults", json={"project": slug, "work_item": slug})
    assert saved.status_code == 200, saved.text
    assert saved.json() == {"organisation": None, "project": slug, "work_item": slug}

    await _member(client, PERSON, [AUDIENCE])
    person = await _as(app, PERSON)
    (mine,) = (await person.get(f"{ME}/assistants")).json()["items"]
    assert mine["default_for"] == ["project", "work_item"]


async def test_an_assistant_that_is_not_installed_is_refused_and_nothing_changes(
    client: AsyncClient, org: str, offline: Path
) -> None:
    await _installed(client)
    refused = await client.put(f"{ORG}/assistant-defaults", json={"project": "ghost"})
    assert refused.status_code == 422, refused.text
    assert (await client.get(f"{ORG}/assistant-defaults")).json()["project"] is None


async def test_only_the_administrator_sets_the_defaults(
    client: AsyncClient, org: str, app: Any, offline: Path
) -> None:
    await _installed(client)
    await _member(client, PERSON, [AUDIENCE])
    person = await _as(app, PERSON)
    assert (await person.get(f"{ORG}/assistant-defaults")).status_code == 200
    assert (await person.put(f"{ORG}/assistant-defaults", json={})).status_code == 403
