# SPDX-License-Identifier: Apache-2.0
"""What an administrator may declare for an external base (ADR 0291), checked when it is saved."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import OrgConnector
from ...errors import unprocessable
from .base import CONNECTOR_KIND, EXTERNAL


async def check_external(
    session: AsyncSession,
    org_id: str,
    *,
    index_backend: str,
    serving_mode: str,
    index_connector: str | None,
    index_config: dict[str, Any] | None,
) -> None:
    """Raises 422 unless the declaration is coherent.

    An `external` base is served by its index: `serving_mode` stays `index`, `index_connector` names an
    existing `knowledge-index` connector of the organisation, and `index_config.project` says where its
    documents are. A built-in base carries none of the three."""
    if index_backend != EXTERNAL:
        if index_connector is not None or index_config is not None:
            raise unprocessable("`index_connector` and `index_config` belong to an external knowledge base")
        return
    if serving_mode != "index":
        raise unprocessable("an external knowledge base is served as `index`: it has no files to mount")
    if not index_connector:
        raise unprocessable("an external knowledge base names the `knowledge-index` connector of its index")
    if not (index_config or {}).get("project"):
        raise unprocessable("an external knowledge base names the index's project in `index_config.project`")
    exists = (
        await session.execute(
            select(OrgConnector.id).where(
                OrgConnector.org_id == org_id,
                OrgConnector.name == index_connector,
                OrgConnector.kind == CONNECTOR_KIND,
            )
        )
    ).first()
    if exists is None:
        raise unprocessable(
            f"unknown `{CONNECTOR_KIND}` connector `{index_connector}` in this organisation: "
            "declare it under Connectors first"
        )


def config_dict(config: Any) -> dict[str, Any] | None:
    """The stored form of an `index_config` the API validated: its fields, lists sorted and unique."""
    if config is None:
        return None
    raw = config.model_dump() if hasattr(config, "model_dump") else dict(config)
    return {
        "project": raw["project"].strip(),
        "sources": sorted(set(raw.get("sources") or [])),
        "containers": sorted(set(raw.get("containers") or [])),
        "everyone_principal": (raw.get("everyone_principal") or "").strip() or None,
    }


__all__ = ["check_external", "config_dict"]
