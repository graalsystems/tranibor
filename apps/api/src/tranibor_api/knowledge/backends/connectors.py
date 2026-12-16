# SPDX-License-Identifier: Apache-2.0
"""The adapter of an external base's `knowledge-index` connector (ADR 0291).

Built from the organisation's connector with its secrets resolved at the moment of the call, and kept for the
life of the process under a digest of that resolved configuration: the adapter holds a circuit breaker and a
connection pool, which a rebuild per call would lose, and an administrator who edits the connector or rotates
its secret gets a new adapter at the next call (the old one is closed). `close_adapters` ends them with the
API."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.knowledge_index import KnowledgeIndexAdapter
from tranibor_adapters.registry import build

from ...db.models import OrgConnector
from ...logging import get_logger
from ...secret_store import resolved_configuration
from .base import CONNECTOR_KIND, IndexMisconfiguredError

logger = get_logger("tranibor.knowledge.backends.connectors")

#: connector id -> (digest of its resolved configuration, the adapter built from it)
_ADAPTERS: dict[str, tuple[str, KnowledgeIndexAdapter]] = {}
_LOCK = asyncio.Lock()


def _digest(config: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()


async def connector_of(session: AsyncSession, org_id: str, slug: str, name: str | None) -> OrgConnector:
    """The organisation's `knowledge-index` connector a base names, or why it cannot be used."""
    if not name:
        raise IndexMisconfiguredError(
            slug, f"the knowledge base `{slug}` names no `knowledge-index` connector"
        )
    connector = (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == org_id, OrgConnector.name == name, OrgConnector.kind == CONNECTOR_KIND
            )
        )
    ).scalar_one_or_none()
    if connector is None:
        raise IndexMisconfiguredError(
            slug, f"the `{CONNECTOR_KIND}` connector `{name}` of the knowledge base `{slug}` does not exist"
        )
    return connector


async def adapter_of(session: AsyncSession, base: Any) -> KnowledgeIndexAdapter:
    """The adapter for an external base's connector, shared by every base that names it."""
    connector = await connector_of(session, base.org_id, base.slug, base.index_connector)
    try:
        resolved = await resolved_configuration(
            session,
            base.org_id,
            connector.kind,
            connector.type,
            connector.config,
            connector.secret_refs,
        )
        digest = _digest(resolved)
        async with _LOCK:
            held = _ADAPTERS.get(connector.id)
            if held is not None and held[0] == digest:
                return held[1]
            adapter: KnowledgeIndexAdapter = build(connector.kind, connector.type, resolved)
            _ADAPTERS[connector.id] = (digest, adapter)
    except IndexMisconfiguredError:
        raise
    except Exception as error:
        # A connector whose configuration cannot be resolved or built (a missing secret, no `base_url`).
        raise IndexMisconfiguredError(
            base.slug, f"the connector `{connector.name}` cannot be used: {type(error).__name__}: {error}"
        ) from error
    if held is not None and held[1] is not adapter:
        await _close(held[1])
    return adapter


async def _close(adapter: KnowledgeIndexAdapter) -> None:
    try:
        await adapter.aclose()
    except Exception:
        logger.warning("knowledge.index.close_failed", exc_info=True)


async def close_adapters() -> None:
    """Closes every adapter built so far (the API is stopping), and forgets them."""
    async with _LOCK:
        held = list(_ADAPTERS.values())
        _ADAPTERS.clear()
    for _, adapter in held:
        await _close(adapter)
