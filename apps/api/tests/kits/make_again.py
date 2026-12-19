# SPDX-License-Identifier: Apache-2.0
"""What the tests of an artifact made again share (S97-11, S102-06, S102-08): an artifact a make wrote once,
a schedule's pass, and the rights its owner loses and gets back. The data is invented."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from openpyxl import Workbook

from .discussion_offers import _house
from .make_jobs import PAGE, _conversation, _deliver, _job, _makes, _revisions, _started, _with_a_file

API = "/api/v1"
DAILY = "0 7 * * *"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _next_workbook() -> bytes:
    """The same invented bakery, a month later: one more region."""
    book = Workbook()
    sheet = book.active
    assert sheet is not None
    for row in (("region", "product", "amount"), ("North", "Bread", 140), ("East", "Bread", 30)):
        sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


NEXT_WORKBOOK = _next_workbook()
PAGE_2 = PAGE.replace(b"120", b"140")


async def _made_once(client: AsyncClient) -> tuple[str, str, str]:
    """A make of the discussion's workbook, delivered and checked: (discussion, file, the artifact's id)."""
    await _house(client)
    conversation = await _conversation(client)
    file_id = await _with_a_file(client, conversation)
    item = await _started(client, conversation)
    await _job(item.id, {"totals.html": ("html", PAGE), "totals.csv": ("csv", b"region,amount\nNorth,120\n")})
    await _deliver()
    await _deliver()
    page = (await _revisions(conversation))["totals.html"]
    assert page.version == 1 and page.recipe is not None
    return conversation, file_id, str(page.head_id)


async def _again(client: AsyncClient, artifact: str) -> Any:
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    assert made.status_code == 201, made.text
    (item,) = [i for i in await _makes() if i.id == made.json()["work_item_id"]]
    return item


async def _schedule(artifact: str) -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import schedule_of

    async with session_scope(orgs="*") as session:
        found = await schedule_of(session, artifact)
        assert found is not None
        session.expunge(found)
        return found


async def _pass(now: datetime) -> dict[str, str]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import run_due

    async with session_scope(orgs="*") as session:
        return await run_due(session, now)


async def _drop_file_grants() -> list[dict[str, Any]]:
    """The person no longer reads their base of discussion files: its grants go, kept to be given back."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    columns = ("org_id", "knowledge_base_id", "subject_type", "subject", "role", "created_by")
    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(KnowledgeGrant))).scalars())
        kept = [{c: getattr(row, c) for c in columns} for row in rows]
        for row in rows:
            await session.delete(row)
        return kept


async def _give_back(grants: list[dict[str, Any]]) -> None:
    from tranibor_api.db.models import KnowledgeGrant
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add_all(KnowledgeGrant(**grant) for grant in grants)


def _next_seven() -> datetime:
    """A minute after the next 07:00 UTC: the window a daily schedule set now runs first."""
    from tranibor_core.cron import next_fire

    return next_fire(DAILY, datetime.now(UTC), "UTC") + timedelta(minutes=1)
