# SPDX-License-Identifier: Apache-2.0
"""What the platform adds to a project's tracker connector when it builds the adapter.

Two tracker types are built from more than what the project stores, and the addition is never typed, never
stored and never answered by the API:

- `plugin`: where the plugin's server answers, its token and the audit hook (`plugin_tracker.py`, S43-07);
- `tracker-profile` (ADR 0378): the organisation's egress policy and network bounds, for the address a
  person typed, and the `User-Agent` every platform client sends (ADR 0070).

One door for every caller that builds a tracker (the API, the connector test, a webhook, the workers), so
that none of them can build one without its guard."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.tracker.tracker_profile import TYPE as TRACKER_PROFILE
from tranibor_core.egress import current_scope

from ..db.models import Organization
from . import platform_network
from .egress import load_policy
from .plugin_tracker import pin_plugin_tracker


async def pin_tracker(
    session: AsyncSession,
    org_id: str,
    kind: str,
    type_: str,
    config: dict[str, Any],
    family: str = "api",
) -> dict[str, Any]:
    """`config` as the adapter of a project's tracker is built with; any other connector's as is.

    `family` is the pods the adapter will call from; a caller already under an egress scope (an action's
    effect, in the workers) keeps that scope's."""
    if (kind, type_) != ("tracker", TRACKER_PROFILE):
        return await pin_plugin_tracker(session, org_id, kind, type_, config)
    organisation = await session.get(Organization, org_id)
    scope = current_scope()
    return {
        **config,
        # Without an organisation there is no policy, and the guard refuses the call in `enforce`.
        "egress_policy": await load_policy(session, organisation) if organisation is not None else None,
        "egress_family": scope.family if scope is not None else family,
        "user_agent": await platform_network.user_agent(session, org_id),
    }


__all__ = ["pin_tracker"]
