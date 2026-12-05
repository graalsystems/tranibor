# SPDX-License-Identifier: Apache-2.0
"""The model providers declared in the console, at both levels (ADR 0258).

The platform's administrator declares platform providers, seen by every organisation; an organisation's
administrator declares its own. Several per level, a name unique across what an organisation sees. A key
is typed through its own route, sealed at once, and never given back (ADR 0058).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Response, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..db.models import ModelProviderRow, Organization
from ..db.session import in_platform_scope
from ..deps import Db, Me, Pagination, require_platform_admin
from ..errors import forbidden, not_found
from ..keyset import keyset_page
from ..rbac import Permission, Principal
from ..schemas.projects import SecretValue
from ..schemas.providers import (
    ModelProvider,
    ModelProviderCreate,
    ModelProviderPage,
    ModelProviderTest,
    ModelProviderUpdate,
)
from ..services import model_providers as service
from ..services.egress import Target, ensure_or_409
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["model-providers"])

ProviderName = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{1,39}$")]


async def _own(session: AsyncSession, org: Organization | None, name: str) -> ModelProviderRow:
    """The provider of THIS level named `name`: an organisation's write never reaches the platform's."""
    where = ModelProviderRow.org_id.is_(None) if org is None else ModelProviderRow.org_id == org.id
    row = (
        await session.execute(select(ModelProviderRow).where(where, ModelProviderRow.name == name))
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Provider", name)
    return row


async def _free_name(session: AsyncSession, org: Organization | None, name: str) -> None:
    """Unique across the levels an organisation sees; a platform name is unique across every organisation."""
    where = (
        ModelProviderRow.name == name
        if org is None
        else (ModelProviderRow.name == name)
        & or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == org.id)
    )
    if (await session.execute(select(ModelProviderRow.id).where(where))).first() is not None:
        raise service.provider_conflict(
            "provider_name_taken", f"a provider named `{name}` already exists at a level you see"
        )


async def _egress(
    session: AsyncSession, principal: Principal, org: Organization | None, row: ModelProviderRow
) -> None:
    """Declaring an address opens a way out (ADR 0066): an organisation's provider passes the egress gate."""
    host = row.egress_host
    if org is None or host is None:
        return
    await ensure_or_409(
        session,
        principal,
        org,
        [Target(host=host)],
        allow_egress=False,
        origin=f"model-provider:{row.name}",
        reason=f"the model provider `{row.name}`",
    )


async def _audit(
    session: AsyncSession, principal: Principal, org: Organization | None, action: str, row: ModelProviderRow
) -> None:
    """Who did what to which provider: never the key, nor its version's content."""
    await record(
        session,
        principal,
        f"model.provider.{action}",
        org_id=org.id if org else None,
        target_type="model_provider",
        target_id=row.id,
        provider=row.name,
        kind=row.kind,
        level=service.level_of(row),
    )


# ───────────────────────────── one implementation, mounted at both levels ─────────────────────────────


async def _list(session: AsyncSession, org: Organization | None, page: Pagination) -> ModelProviderPage:
    query = select(ModelProviderRow)
    if org is not None:
        query = query.where(or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == org.id))
    rows, meta = await keyset_page(
        session, query, sort=ModelProviderRow.name, tiebreak=ModelProviderRow.id, page=page, descending=False
    )
    # A platform provider's address is shown to a platform administrator only (the contract's rule).
    counts = await service.model_counts(session, [r.name for r in rows], org.id if org else None)
    return ModelProviderPage(
        items=[
            service.to_dto(
                r, show_address=(org is None or r.org_id is not None), model_count=counts.get(r.name, 0)
            )
            for r in rows
        ],
        meta=meta,
    )


async def _get(session: AsyncSession, org: Organization | None, name: str) -> ModelProvider:
    where = ModelProviderRow.name == name
    if org is not None:
        where = where & or_(ModelProviderRow.org_id.is_(None), ModelProviderRow.org_id == org.id)
    row = (await session.execute(select(ModelProviderRow).where(where))).scalar_one_or_none()
    if row is None:
        raise not_found("Provider", name)
    counts = await service.model_counts(session, [row.name], org.id if org else None)
    return service.to_dto(
        row, show_address=(org is None or row.org_id is not None), model_count=counts.get(row.name, 0)
    )


async def _create(
    session: AsyncSession, principal: Principal, org: Organization | None, body: ModelProviderCreate
) -> ModelProvider:
    service.refuse_direct(body.kind)
    base_url = service.check_declaration(body.kind, body.base_url)
    await _free_name(session, org, body.name)
    row = ModelProviderRow(
        org_id=org.id if org else None,
        name=body.name,
        kind=body.kind,
        display_name=body.display_name,
        base_url=base_url,
        enabled=body.enabled,
        egress_host=service.host_of(body.kind, base_url),
        capabilities=[],
        test_status="untested",
        key_version=0,
        created_by=principal.email,
    )
    await _egress(session, principal, org, row)
    session.add(row)
    await session.flush()
    await _audit(session, principal, org, "create", row)
    return service.to_dto(row)


async def _update(
    session: AsyncSession,
    principal: Principal,
    org: Organization | None,
    name: str,
    body: ModelProviderUpdate,
) -> ModelProvider:
    row = await _own(session, org, name)
    if body.base_url is not None and body.base_url != row.base_url:
        row.base_url = service.check_declaration(row.kind, body.base_url)
        row.egress_host = service.host_of(row.kind, row.base_url)
        row.test_status, row.last_error = "untested", None
        await _egress(session, principal, org, row)
    if body.display_name is not None:
        row.display_name = body.display_name
    if body.enabled is not None:
        row.enabled = body.enabled
    await session.flush()
    await _audit(session, principal, org, "update", row)
    return service.to_dto(row)


async def _delete(
    session: AsyncSession, principal: Principal, org: Organization | None, name: str
) -> Response:
    row = await _own(session, org, name)
    if entries := await service.entries_using(session, row.name, org.id if org else None):
        raise service.provider_conflict(
            "provider_in_use",
            f"{len(entries)} catalogue entries are served by `{row.name}`: move them first",
            entries=entries,
        )
    await _audit(session, principal, org, "delete", row)
    await session.delete(row)
    await session.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _set_key(
    session: AsyncSession, principal: Principal, org: Organization | None, name: str, body: SecretValue
) -> ModelProvider:
    row = await _own(session, org, name)
    service.set_key(row, body.value, principal.email)
    await session.flush()
    await _audit(session, principal, org, "key.set", row)
    return service.to_dto(row)


async def _clear_key(
    session: AsyncSession, principal: Principal, org: Organization | None, name: str
) -> ModelProvider:
    row = await _own(session, org, name)
    service.clear_key(row)
    await session.flush()
    await _audit(session, principal, org, "key.clear", row)
    return service.to_dto(row)


async def _test(
    session: AsyncSession, principal: Principal, org: Organization | None, name: str
) -> ModelProviderTest:
    row = await _own(session, org, name)
    result = await service.run_test(row)
    await session.flush()
    await _audit(session, principal, org, "test", row)
    return result


# ───────────────────────────────────────── the organisation's ─────────────────────────────────────────


def _read(principal: Principal, org: str) -> None:
    if not principal.can(Permission.PROJECT_READ, org):
        raise forbidden(f"the providers of {org} are readable by its members only")


@router.get("/orgs/{org}/providers", response_model=ModelProviderPage, operation_id="listOrgModelProviders")
async def list_org_providers(org: str, session: Db, principal: Me, page: Pagination) -> ModelProviderPage:
    """The providers the organisation sees: its own and the platform's, by name."""
    _read(principal, org)
    return await _list(session, await organisation_by_slug(session, org), page)


@router.post(
    "/orgs/{org}/providers",
    response_model=ModelProvider,
    status_code=status.HTTP_201_CREATED,
    operation_id="createOrgModelProvider",
)
async def create_org_provider(
    org: str, body: ModelProviderCreate, session: Db, principal: Me
) -> ModelProvider:
    require_connector_admin(principal, org)
    return await _create(session, principal, await organisation_by_slug(session, org), body)


@router.get("/orgs/{org}/providers/{name}", response_model=ModelProvider, operation_id="getOrgModelProvider")
async def get_org_provider(org: str, name: ProviderName, session: Db, principal: Me) -> ModelProvider:
    _read(principal, org)
    return await _get(session, await organisation_by_slug(session, org), name)


@router.patch(
    "/orgs/{org}/providers/{name}", response_model=ModelProvider, operation_id="updateOrgModelProvider"
)
async def update_org_provider(
    org: str, name: ProviderName, body: ModelProviderUpdate, session: Db, principal: Me
) -> ModelProvider:
    require_connector_admin(principal, org)
    return await _update(session, principal, await organisation_by_slug(session, org), name, body)


@router.delete(
    "/orgs/{org}/providers/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteOrgModelProvider",
)
async def delete_org_provider(org: str, name: ProviderName, session: Db, principal: Me) -> Response:
    require_connector_admin(principal, org)
    return await _delete(session, principal, await organisation_by_slug(session, org), name)


@router.put(
    "/orgs/{org}/providers/{name}/key", response_model=ModelProvider, operation_id="setOrgModelProviderKey"
)
async def set_org_provider_key(
    org: str, name: ProviderName, body: SecretValue, session: Db, principal: Me
) -> ModelProvider:
    require_connector_admin(principal, org)
    return await _set_key(session, principal, await organisation_by_slug(session, org), name, body)


@router.delete(
    "/orgs/{org}/providers/{name}/key", response_model=ModelProvider, operation_id="clearOrgModelProviderKey"
)
async def clear_org_provider_key(org: str, name: ProviderName, session: Db, principal: Me) -> ModelProvider:
    require_connector_admin(principal, org)
    return await _clear_key(session, principal, await organisation_by_slug(session, org), name)


@router.post(
    "/orgs/{org}/providers/{name}/test", response_model=ModelProviderTest, operation_id="testOrgModelProvider"
)
async def test_org_provider(org: str, name: ProviderName, session: Db, principal: Me) -> ModelProviderTest:
    require_connector_admin(principal, org)
    return await _test(session, principal, await organisation_by_slug(session, org), name)


# ───────────────────────────────────────── the platform's ─────────────────────────────────────────────
# Under the platform scope: the rows have no organisation, and a platform name is checked against all.


@router.get(
    "/platform/providers", response_model=ModelProviderPage, operation_id="listPlatformModelProviders"
)
async def list_platform_providers(session: Db, principal: Me, page: Pagination) -> ModelProviderPage:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _list(session, None, page)


@router.post(
    "/platform/providers",
    response_model=ModelProvider,
    status_code=status.HTTP_201_CREATED,
    operation_id="createPlatformModelProvider",
)
async def create_platform_provider(body: ModelProviderCreate, session: Db, principal: Me) -> ModelProvider:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _create(session, principal, None, body)


@router.get(
    "/platform/providers/{name}", response_model=ModelProvider, operation_id="getPlatformModelProvider"
)
async def get_platform_provider(name: ProviderName, session: Db, principal: Me) -> ModelProvider:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _get(session, None, name)


@router.patch(
    "/platform/providers/{name}", response_model=ModelProvider, operation_id="updatePlatformModelProvider"
)
async def update_platform_provider(
    name: ProviderName, body: ModelProviderUpdate, session: Db, principal: Me
) -> ModelProvider:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _update(session, principal, None, name, body)


@router.delete(
    "/platform/providers/{name}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deletePlatformModelProvider",
)
async def delete_platform_provider(name: ProviderName, session: Db, principal: Me) -> Response:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _delete(session, principal, None, name)


@router.put(
    "/platform/providers/{name}/key",
    response_model=ModelProvider,
    operation_id="setPlatformModelProviderKey",
)
async def set_platform_provider_key(
    name: ProviderName, body: SecretValue, session: Db, principal: Me
) -> ModelProvider:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _set_key(session, principal, None, name, body)


@router.delete(
    "/platform/providers/{name}/key",
    response_model=ModelProvider,
    operation_id="clearPlatformModelProviderKey",
)
async def clear_platform_provider_key(name: ProviderName, session: Db, principal: Me) -> ModelProvider:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _clear_key(session, principal, None, name)


@router.post(
    "/platform/providers/{name}/test",
    response_model=ModelProviderTest,
    operation_id="testPlatformModelProvider",
)
async def test_platform_provider(name: ProviderName, session: Db, principal: Me) -> ModelProviderTest:
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        return await _test(session, principal, None, name)
