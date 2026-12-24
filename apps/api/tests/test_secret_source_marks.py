# SPDX-License-Identifier: Apache-2.0
"""A read of a `secret` connector marks what read it (ADR 0373): the discussion, what it makes, and the work
item of a run; a connector of another class marks nothing."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.artifact_provenance import API, NOTE, _artifact, _open, _turn, _version, store  # noqa: F401
from .kits.ask_sources import SUPPLIER, _open_to_ask
from .kits.conversations import _record
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.user_exchange import _declare, _sign_in_sealed, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_broker import ORG, _prepare, supplier  # noqa: F401
from .test_knowledge_rights import _as
from .test_restricted_outputs import MEMBER, STRANGER, _marked, _reads

CALL = (f"{SUPPLIER}__suivi_commande", {"numero": "42"})


async def _classify(client: AsyncClient, data_class: str) -> None:
    done = await client.patch(f"{ORG}/connectors/{SUPPLIER}", json={"data_class": data_class})
    assert done.status_code == 200, done.text


@pytest.mark.parametrize(("data_class", "marked"), [("secret", True), ("internal", False)])
async def test_a_discussion_that_read_a_secret_source_marks_what_it_makes(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    data_class: str,
    marked: bool,
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _classify(client, data_class)
    await _sign_in_sealed()
    conversation = await _open(client)

    read, wrote = await _turn(client, upstream, conversation, CALL, ("write_artifact", NOTE))
    assert wrote.startswith("Wrote `Note`, version 1."), (read, wrote)

    record = await _record(conversation)
    assert (record.context or {}).get("tainted_restricted", False) is marked
    assert ((record.context or {}).get("restricted_bases_read") == [f"connector:{SUPPLIER}"]) is marked
    artifact = await _artifact(client, conversation)
    revision = await _version(client, artifact, 1)
    assert revision["restricted"] is marked
    (named,) = revision["provenance"]["sources"]
    assert (named["kind"], named["restricted"]) == ("connector", marked)


async def test_a_run_that_read_a_secret_source_marks_its_work_item(
    client: AsyncClient, project: dict[str, Any], supplier: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async def mark() -> list[str]:
        async with session_scope() as session:
            item = (await session.execute(select(WorkItem))).scalar_one()
            return list(item.restricted_knowledge or [])

    base, headers = await _prepare(client, project, ["*"])
    assert (await client.post(f"{base}/fournisseur__stock", headers=headers, json={})).status_code == 200
    assert await mark() == []

    await _classify(client, "secret")
    for _ in range(2):
        assert (await client.post(f"{base}/fournisseur__stock", headers=headers, json={})).status_code == 200
    assert await mark() == ["connector:fournisseur"]


async def test_the_mark_of_a_secret_source_closes_the_work_item_to_nobody_of_its_project(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _marked(client, project, marks=["connector:payroll"])
    async with _as(client, STRANGER, **MEMBER) as member:
        for url in _reads(item):
            assert (await member.get(url)).status_code == 200, url
        entry = (await member.get(f"/api/v1/work-items/{item['id']}")).json()
        assert entry["restricted_knowledge"] == ["connector:payroll"]
