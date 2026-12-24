# SPDX-License-Identifier: Apache-2.0
"""A read of a connector whose data class is `secret` marks what read it (ADR 0373).

The class is the effective one of ADR 0351 §3: the administrator's, else the one the connector's plugin
declares, else the organisation's default. The mark is the restricted mark the platform already has and no
other: a discussion is tainted (ADR 0238 §5), a run's work item gets an entry in its mark (ADR 0114), and
what either makes afterwards follows their rules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.restricted import mark, source_mark

from ..db.models import AgentSessionRecord, Organization, WorkItem
from . import data_classes
from .conversation_web import SECRET_SOURCE, SECRET_SOURCE_READS, taint

if TYPE_CHECKING:
    from .broker import BrokerTool

SECRET = "secret"  # noqa: S105 - a data class


async def is_secret(session: AsyncSession, tool: BrokerTool) -> bool:
    """Whether what this operation returns is `secret` data."""
    organisation = await session.get(Organization, tool.connector.org_id)
    default = data_classes.default_class(organisation.settings if organisation is not None else None)
    return data_classes.operation_class(tool.operation, tool.connector, default)[0] == SECRET


async def mark_discussion(session: AsyncSession, record: AgentSessionRecord, tool: BrokerTool) -> None:
    """Called for a read that answered, before its call is booked: the two are committed together."""
    if tool.is_write or not await is_secret(session, tool):
        return
    from .broker import SEPARATOR
    from .connector_view import title_of

    taint(record, SECRET_SOURCE, [source_mark(tool.connector.name)])
    # What a revision's provenance names the source by: the need or the connector, or its title.
    prefix, _, operation = tool.name.partition(SEPARATOR)
    names = {prefix, tool.connector.name, title_of(tool.connector)[0]}
    read = [sorted(names), operation or tool.operation.name]
    context = record.context or {}
    if read not in (reads := list(context.get(SECRET_SOURCE_READS) or [])):
        record.context = {**context, SECRET_SOURCE_READS: [*reads, read]}


async def mark_work_item(session: AsyncSession, item: WorkItem, tool: BrokerTool | None, code: int) -> None:
    """Called for a run's call: after a connector's read that answered, its work item carries the mark."""
    if tool is None or code != 200 or tool.is_write or not await is_secret(session, tool):
        return
    # Read again under a lock: calls of one run made at once each add their own entry.
    await session.refresh(item, ["restricted_knowledge"], with_for_update=True)
    mark(item, [source_mark(tool.connector.name)])
