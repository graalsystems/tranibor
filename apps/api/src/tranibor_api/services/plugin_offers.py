# SPDX-License-Identifier: Apache-2.0
"""What the deployment's plugin sources offer, read once for every caller (ADR 0093, S100-12)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import status

from ..errors import ApiError
from .plugin_sources import SourceError, list_sources, plugins_config
from .plugin_supply import SourcesSupply


@dataclass(frozen=True, slots=True)
class PluginOffer:
    """One plugin, whatever the sources that offer it."""

    name: str
    description: str | None
    #: a version this core runs exists
    admissible: bool


async def every_source() -> list[dict[str, Any]]:
    """Every source as `PluginSource`: its trust and what its index offers, or why it cannot be read."""
    try:
        config = plugins_config()
    except SourceError as exc:
        raise ApiError(
            status.HTTP_500_INTERNAL_SERVER_ERROR, "The plugins configuration is invalid", exc.message
        ) from exc
    supply = SourcesSupply()
    return await list_sources(config, remote=lambda source: supply.source_index(source.name))


async def offered_plugins() -> dict[str, PluginOffer]:
    """The plugins the sources offer, by name. A source that cannot be read offers nothing."""
    offers: dict[str, PluginOffer] = {}
    for source in await every_source():
        for entry in source["plugins"]:
            known = offers.get(entry["name"])
            offers[entry["name"]] = PluginOffer(
                name=entry["name"],
                description=(known.description if known else None) or entry.get("description"),
                admissible=any(v["admissible"] for v in entry["versions"])
                or bool(known and known.admissible),
            )
    return offers
