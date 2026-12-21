# SPDX-License-Identifier: Apache-2.0
"""The daily refresh of the model catalogues (ADR 0350 §7, S106-08): fresh prices and lists, nothing opens.

For each organisation the refresh replays the sync an administrator already did once: the deployment's
gateway when the organisation holds rows of it, and each declared provider the organisation holds rows of.
A provider nobody synced is not pulled in (discovering its models stays a human gesture). `sync` creates the
models of a declared provider disabled and never touches what an administrator decided on a row (`enabled`,
tags, price and data-handling overrides), so a refresh enables nothing of a provider.

One failure never stops the others: it is recorded in its item, without any key.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import GatewayModel
from tranibor_core.provider_routes import route_prefixes

from ..audit import record
from ..db.models import ModelCatalogueRow, ModelProviderRow, Organization
from ..logging import get_logger
from ..secret_store import SecretStoreUnavailable
from . import model_catalogue as catalogue
from .gateway import deployment_gateway, org_gateway
from .model_providers import build_gateway, open_key, served_prefixes_of, served_through_of, status_of

log = get_logger("tranibor.model_refresh")

#: The audit action of one (organisation, provider) refresh; the actor is the system.
ACTION = "models.catalogue.refresh"
UNHEALTHY = {"disabled", "no_key", "error"}


@dataclass
class _Listing:
    models: list[GatewayModel] | None = None
    error: str | None = None


def _clean(error: BaseException, key: str | None) -> str:
    text = str(error) or type(error).__name__
    if key:
        text = text.replace(key, "[redacted]")
    return text[:300]


async def _list_provider(row: ModelProviderRow, served: dict[str, str]) -> _Listing:
    """What a provider lists, with its own key; the error carries no key."""
    key: str | None = None
    try:
        key = open_key(row)
        if key is None:
            return _Listing(error=f"the provider `{row.name}` has no key: its models are not read")
        gateway = build_gateway(row, key)
    except SecretStoreUnavailable as refusal:
        return _Listing(error=_clean(refusal, key))
    try:
        if row.org_id is None:
            await _reread_served_through(row, served)
        return _Listing(models=list(await gateway.list_models()))
    except Exception as error:
        return _Listing(error=f"the provider `{row.name}` did not list its models: {_clean(error, key)}")
    finally:
        close = getattr(gateway, "aclose", None)
        if close is not None:
            with contextlib.suppress(Exception):
                await close()


async def _reread_served_through(row: ModelProviderRow, served: dict[str, str]) -> None:
    """Re-evaluate, once per run, whether the deployment's gateway serves a platform provider. An unreachable
    gateway leaves what was stored: a blip does not flip it."""
    if not route_prefixes(row.kind):
        return
    gateway = deployment_gateway()
    try:
        names = [m.model_name for m in await gateway.list_models()]
    except Exception:
        return
    finally:
        close = getattr(gateway, "aclose", None)
        if close is not None:
            with contextlib.suppress(Exception):
                await close()
    now = served_through_of(row, names)
    served[row.name] = now
    prefixes = served_prefixes_of(row, names)
    if row.served_through != now:
        row.served_through = now
    if row.served_prefixes != prefixes:
        row.served_prefixes = prefixes


async def refresh_catalogues(
    session: AsyncSession, *, on_item: Callable[[dict[str, Any]], None] | None = None
) -> list[dict[str, Any]]:
    """Refresh every organisation's catalogue; one item per (organisation, source), never raises on one."""
    items: list[dict[str, Any]] = []

    def add(item: dict[str, Any]) -> None:
        items.append(item)
        if on_item is not None:
            on_item(item)

    organisations = list((await session.execute(select(Organization).order_by(Organization.slug))).scalars())
    listings: dict[str, _Listing] = {}  # by provider row id: listed once per run
    served: dict[str, str] = {}
    for organisation in organisations:
        held = list(
            (
                await session.execute(
                    select(ModelCatalogueRow.provider_name).where(ModelCatalogueRow.org_id == organisation.id)
                )
            ).scalars()
        )
        slug = organisation.slug
        if any(name is None for name in held):
            add(await _refresh_gateway(session, organisation))
        names = {name for name in held if name is not None}
        if not names:
            continue
        providers = (
            (
                await session.execute(
                    select(ModelProviderRow)
                    .where(
                        ModelProviderRow.name.in_(names),
                        or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == organisation.id),
                    )
                    .order_by(ModelProviderRow.name)
                )
            )
            .scalars()
            .all()
        )
        for provider in providers:
            who = {"organisation": slug, "provider": provider.name}
            state = status_of(provider)
            if state in UNHEALTHY:
                add({**who, "skipped": f"the provider is {state}"})
                continue
            if provider.id not in listings:
                listings[provider.id] = await _list_provider(provider, served)
            listing = listings[provider.id]
            if listing.models is None:
                log.warning("model_refresh_failed", **who, error=listing.error)
                add({**who, "error": listing.error})
                continue
            add(await _sync_one(session, organisation, listing.models, provider.name))
    return items


async def _refresh_gateway(session: AsyncSession, organisation: Organization) -> dict[str, Any]:
    who: dict[str, Any] = {"organisation": organisation.slug, "provider": None}
    try:
        gateway = await org_gateway(session, organisation.id)
        if "list_models" not in gateway.capabilities:
            return {**who, "skipped": "the gateway cannot list its models"}
        models = list(await gateway.list_models())
    except Exception as error:
        log.warning("model_refresh_failed", **who, error=_clean(error, None))
        return {**who, "error": f"the gateway did not list its models: {_clean(error, None)}"}
    return await _sync_one(session, organisation, models, None)


async def _sync_one(
    session: AsyncSession, organisation: Organization, models: list[GatewayModel], provider: str | None
) -> dict[str, Any]:
    who: dict[str, Any] = {"organisation": organisation.slug, "provider": provider}
    try:
        async with session.begin_nested():  # one failed write leaves the others alone
            result = await catalogue.sync(
                session, organisation, models, "system", provider_name=provider, enable_new=False
            )
            await record(
                session,
                None,
                ACTION,
                org_id=organisation.id,
                target_type="organisation",
                target_id=organisation.id,
                **({"provider": provider} if provider else {}),
                **result,
            )
    except Exception as error:
        log.warning("model_refresh_failed", **who, error=_clean(error, None))
        return {**who, "error": _clean(error, None)}
    return {**who, **result}
