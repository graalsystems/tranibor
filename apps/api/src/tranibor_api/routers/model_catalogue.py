# SPDX-License-Identifier: Apache-2.0
"""The organisation's model catalogue (S39-07, ADR 0060).

What the gateway routes is the gateway's; which of it the organisation lets its agents use, for
which stage roles and usages, at which price, and which model backs each tier, is decided here —
whatever the gateway is. Reads are for every member; changes need `model:catalogue:manage`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.data_classes import ModelFacts, allowed_classes
from tranibor_core.data_classes import refusal as refusal_of
from tranibor_core.model_access import access_of
from tranibor_core.models import DECISION_MODE, PLATFORM_PROFILES, TIERS, is_decision_model

from ..audit import record
from ..db.models import ModelCatalogueRow, Organization, Project
from ..db.models.gateway import ModelRequestRow
from ..decision_session import require_person_to_open_a_model
from ..deps import Config, Db, Me, Pagination, require_platform_admin
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable
from ..keyset import matches, position_page
from ..logging import get_logger
from ..rbac import Permission
from ..schemas.definitions import (
    CacheMultipliers,
    EffectiveCacheMultipliers,
    ModelCatalogue,
    ModelCatalogueEntry,
    ModelCatalogueEntryCreate,
    ModelCatalogueGateway,
    ModelCataloguePatch,
    ModelCatalogueSettings,
    ModelCuratePreview,
    ModelCurationRefusal,
    ModelDataHandling,
    ModelGatewayFacts,
    ModelSyncRequest,
    ModelSyncResult,
    ModelTiers,
    PriceOverride,
    UsableModel,
    UsableModelPage,
)
from ..secret_store import SecretStoreUnavailable
from ..services import data_policy, model_grants, spaces
from ..services import model_catalogue as service
from ..services.agent_access import agent_in_org, project_in_org
from ..services.agent_governance import Action, decide, subject_of, usable_in_project
from ..services.agent_reach import access_resolver
from ..services.agents import AgentUnavailable, resolve_agent
from ..services.data_reach import Reach, reach_of
from ..services.definitions import project_config
from ..services.gateway import org_brings_its_gateway, org_gateway, org_gateway_and_type
from ..services.model_requests import project_data_reach, unusable_reason
from ..services.organisations import organisation_by_slug
from ..services.profile_changes import ProjectChange, tell_authors

log = get_logger("tranibor.model_catalogue")
router = APIRouter(tags=["models"])

EntryId = Annotated[str, Path(min_length=1, max_length=64)]


def _read(principal: Me, org: str) -> None:
    if not principal.can(Permission.PROJECT_READ, org):
        raise forbidden(f"reading the model catalogue of {org} requires being a member of it")


def _manage(principal: Me, org: str) -> None:
    if not principal.can(Permission.MODEL_CATALOGUE_MANAGE, org):
        raise forbidden(f"the model catalogue of {org} is decided by its administrator")


def _own_multipliers(row: ModelCatalogueRow) -> CacheMultipliers | None:
    own = (row.cache_read_multiplier, row.cache_write_5m_multiplier, row.cache_write_1h_multiplier)
    if all(value is None for value in own):
        return None
    return CacheMultipliers(read=own[0], write_5m=own[1], write_1h=own[2])


def _effective_multipliers(row: ModelCatalogueRow) -> EffectiveCacheMultipliers:
    resolved = service.cache_multipliers_of(row)
    return EffectiveCacheMultipliers(
        read=resolved.multipliers.read,
        write_5m=resolved.multipliers.write_5m,
        write_1h=resolved.multipliers.write_1h,
        source=resolved.source,
    )


def _set_multipliers(row: ModelCatalogueRow, own: CacheMultipliers | None) -> None:
    row.cache_read_multiplier = own.read if own else None
    row.cache_write_5m_multiplier = own.write_5m if own else None
    row.cache_write_1h_multiplier = own.write_1h if own else None


def _dto(
    row: ModelCatalogueRow, policy: dict[str, Any], granted_to: Sequence[str] = ()
) -> ModelCatalogueEntry:
    effective, set_by = service.effective_data_handling(row)
    facts = row.gateway_facts or {}
    override = (
        PriceOverride(input_per_1k=row.input_per_1k_override, output_per_1k=row.output_per_1k_override)
        if row.input_per_1k_override is not None and row.output_per_1k_override is not None
        else None
    )
    return ModelCatalogueEntry(
        id=row.id,
        model_name=row.model_name,
        display_name=row.display_name or row.model_name,
        source=row.source,
        enabled=row.enabled,
        granted_projects=list(granted_to),
        provider_name=row.provider_name,
        allowed_roles=list(row.allowed_roles or []),
        usages=list(row.usages or []),
        price_override=override,
        cache_multipliers=_own_multipliers(row),
        effective_cache_multipliers=_effective_multipliers(row),
        max_usd_per_minute=row.max_usd_per_minute,
        gateway=ModelGatewayFacts.model_validate(facts) if facts else None,
        tags=list(row.tags or []),
        data_handling_override=(
            ModelDataHandling.model_validate(row.data_handling_override)
            if row.data_handling_override
            else None
        ),
        data_handling=ModelDataHandling.model_validate(effective) if effective else None,
        data_handling_set_by=set_by,
        allowed_classes=service.allowed_classes_of(row, policy),
        last_seen_at=row.last_seen_at,
        missing_since=row.missing_since,
        notes=row.notes or "",
        updated_by=row.updated_by,
        updated_at=row.updated_at,
    )


async def _check_provider(session: AsyncSession, organisation: Organization, name: str) -> None:
    from ..services.model_providers import visible_provider

    if await visible_provider(session, organisation.id, name) is None:
        raise unprocessable(f"no provider named `{name}` is visible to this organisation")


async def _rows(session: AsyncSession, organisation: Organization) -> list[ModelCatalogueRow]:
    return list(
        (
            await session.execute(
                select(ModelCatalogueRow)
                .where(ModelCatalogueRow.org_id == organisation.id)
                .order_by(ModelCatalogueRow.model_name)
            )
        ).scalars()
    )


async def _row(session: AsyncSession, organisation: Organization, entry_id: str) -> ModelCatalogueRow:
    row = await session.get(ModelCatalogueRow, entry_id)
    if row is None or row.org_id != organisation.id:
        raise not_found("Model catalogue entry", entry_id)
    return row


async def _gateway_info(
    session: AsyncSession, organisation: Organization, principal: Me
) -> ModelCatalogueGateway:
    """The gateway behind the catalogue, where it is set and, to whoever may read it, its address
    (owner review of 2026-11-03: the page did not say the deployment's gateway is an environment
    setting, nor which one it is)."""
    kind, gateway = await org_gateway_and_type(session, organisation.id)
    source: Literal["organisation", "deployment"] = (
        "organisation" if await org_brings_its_gateway(session, organisation.id) else "deployment"
    )
    address = getattr(gateway, "base_url", None)
    shown = (
        isinstance(address, str)
        and address != ""
        and (source == "organisation" or await _platform_admin(session, principal))
    )
    return ModelCatalogueGateway(
        type=kind,
        capabilities=sorted(gateway.capabilities),
        source=source,
        base_url=address if shown else None,
    )


async def _platform_admin(session: AsyncSession, principal: Me) -> bool:
    try:
        await require_platform_admin(session, principal)
    except ApiError:
        return False
    return True


@router.get("/orgs/{org}/models", response_model=ModelCatalogue, operation_id="getModelCatalogue")
async def get_catalogue(org: str, session: Db, principal: Me) -> ModelCatalogue:
    _read(principal, org)
    organisation = await organisation_by_slug(session, org)
    settings = service.org_settings(organisation)
    policy = data_policy.load_policy(organisation)
    grants = await model_grants.grants_of(session, organisation.id)
    if not principal.can(Permission.MODEL_CATALOGUE_MANAGE, org):
        # A grant names a project: a member is told only of the projects they can read (ADR 0384).
        grants = {
            entry: [slug for slug in slugs if principal.can(Permission.PROJECT_READ, org, slug)]
            for entry, slugs in grants.items()
        }
    return ModelCatalogue(
        mode=settings["mode"],
        gateway=await _gateway_info(session, organisation, principal),
        tiers=ModelTiers.model_validate({t: settings["tiers"].get(t) for t in TIERS}),
        entries=[_dto(r, policy, grants.get(r.id, ())) for r in await _rows(session, organisation)],
    )


@router.put(
    "/orgs/{org}/models/settings",
    response_model=ModelCatalogueSettings,
    operation_id="putModelCatalogueSettings",
)
async def put_settings(
    org: str, body: ModelCatalogueSettings, session: Db, principal: Me, settings: Config
) -> ModelCatalogueSettings:
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    before = service.org_settings(organisation)
    if before["mode"] == "curated" and body.mode == "open":
        require_person_to_open_a_model(principal, settings)
    tiers = body.tiers.model_dump()
    rows = {r.model_name: r for r in await _rows(session, organisation)}
    for tier, name in tiers.items():
        if not name:
            continue
        row = rows.get(name)
        # A tier only points at an enabled entry, in either mode: a grant never makes a model a default
        # (ADR 0384). A name with no entry is refused in `curated` only.
        if (row is not None and not row.enabled) or (row is None and body.mode == "curated"):
            raise unprocessable(
                f"the tier `{tier}` names `{name}`, which is not an enabled model of the catalogue",
                [{"loc": ["tiers", tier], "msg": "model not enabled"}],
            )
    projects = (await session.execute(select(Project).where(Project.org_id == organisation.id))).scalars()
    changes = [ProjectChange(p, project_config(p), project_config(p)) for p in projects]
    old = await access_resolver(session, organisation.id)
    service.save_settings(organisation, mode=body.mode, tiers=tiers)
    new = await access_resolver(session, organisation.id)
    await tell_authors(session, principal, organisation.id, changes, old, new, organisation_wide=True)
    await record(
        session,
        principal,
        "models.catalogue.settings",
        org_id=organisation.id,
        target_type="organisation",
        target_id=organisation.id,
        mode_before=before["mode"],
        mode=body.mode,
        tiers=tiers,
    )
    return ModelCatalogueSettings(mode=body.mode, tiers=body.tiers)


@router.post("/orgs/{org}/models/sync", response_model=ModelSyncResult, operation_id="syncModelCatalogue")
async def sync_catalogue(
    org: str, session: Db, principal: Me, body: ModelSyncRequest | None = None
) -> ModelSyncResult:
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    provider = body.provider if body is not None else None
    key: str | None = None
    if provider is None:
        gateway = await org_gateway(session, organisation.id)
        if "list_models" not in gateway.capabilities:
            raise conflict("this gateway cannot list its models: add them by hand")
        source = "the gateway"
    else:
        from ..services.model_providers import build_gateway, open_key, provider_to_read

        row = await provider_to_read(session, organisation.id, provider)
        try:
            key = open_key(row)
        except SecretStoreUnavailable as refusal:
            raise conflict(str(refusal)) from refusal
        if key is None:  # status_of said a key is set: sealed and unreadable is the same as none
            raise conflict(f"the provider `{provider}` has no key: its models are not read")
        gateway = build_gateway(row, key)
        source = f"the provider `{provider}`"
    try:
        models = await gateway.list_models()
    except Exception as error:  # another service: say so, do not fail with a 500, never print a key
        from ..errors import upstream

        text = str(error)
        if key:
            text = text.replace(key, "[redacted]")
        raise upstream("gateway", f"{source} did not list its models: {text[:300]}") from error
    finally:
        close = getattr(gateway, "aclose", None) if provider is not None else None
        if close is not None:
            await close()
    result = await service.sync(session, organisation, models, principal.email, provider_name=provider)
    if result["conflicts"]:
        log.warning("model_sync_conflicts", provider=provider, models=result["conflicts"])
    if result["route_names"]:
        log.info("model_sync_route_names_ignored", count=result["route_names"])
    await record(
        session, principal, "models.catalogue.sync", org_id=organisation.id, target_type="organisation",
        target_id=organisation.id, **({"provider": provider} if provider else {}), **result,
    )  # fmt: skip
    return ModelSyncResult(
        added=result["added"], missing=result["missing"], seen=result["seen"], conflicts=result["conflicts"]
    )


#: How long an entry added by hand waits for the gateway's facts before it is added without them.
LISTED_FACTS_TIMEOUT_S = 10.0


async def _listed_facts(session: AsyncSession, org_id: str, model_name: str) -> dict[str, Any]:
    """What the gateway states of `model_name` when it lists it, its prices among them, read once as the
    entry is added: a model the gateway prices is usable at once rather than after a sync (S106-09: an
    unknown price is not a free one). `{}` when the gateway cannot list, does not answer in time or lists
    no such model (a wildcard route, a private deployment): the entry is then unpriced until a price is
    set, and the policy's sentence says so. A failure here never refuses the add."""
    import asyncio

    try:
        gateway = await org_gateway(session, org_id)
        if "list_models" not in gateway.capabilities:
            return {}
        models = await asyncio.wait_for(gateway.list_models(), timeout=LISTED_FACTS_TIMEOUT_S)
    except Exception as error:  # another service: the add goes on without its facts
        log.warning("model_add_facts_unread", model=model_name, error=type(error).__name__)
        return {}
    listed = next((m for m in models if m.model_name == model_name), None)
    return service.facts_of(listed) if listed is not None else {}


@router.post(
    "/orgs/{org}/models",
    response_model=ModelCatalogueEntry,
    status_code=status.HTTP_201_CREATED,
    operation_id="addModelCatalogueEntry",
)
async def add_entry(
    org: str, body: ModelCatalogueEntryCreate, session: Db, principal: Me, settings: Config
) -> ModelCatalogueEntry:
    """A model added by hand: one the gateway routes but does not list (a wildcard route, a private
    deployment), or one it lists that the administrator adds before a sync. The gateway's facts are read
    for it at once, when it lists it (`_listed_facts`)."""
    _manage(principal, org)
    if body.enabled:
        require_person_to_open_a_model(principal, settings)
    organisation = await organisation_by_slug(session, org)
    if any(r.model_name == body.model_name for r in await _rows(session, organisation)):
        raise conflict(f"`{body.model_name}` is already in the catalogue")
    if body.provider_name is not None:
        await _check_provider(session, organisation, body.provider_name)
    facts = (
        await _listed_facts(session, organisation.id, body.model_name) if body.provider_name is None else {}
    )
    row = ModelCatalogueRow(
        org_id=organisation.id,
        model_name=body.model_name,
        display_name=body.display_name or body.model_name,
        source="manual",
        enabled=body.enabled,
        provider_name=body.provider_name,
        allowed_roles=list(body.allowed_roles),
        usages=list(body.usages),
        input_per_1k_override=body.price_override.input_per_1k if body.price_override else None,
        output_per_1k_override=body.price_override.output_per_1k if body.price_override else None,
        cache_read_multiplier=body.cache_multipliers.read if body.cache_multipliers else None,
        cache_write_5m_multiplier=body.cache_multipliers.write_5m if body.cache_multipliers else None,
        cache_write_1h_multiplier=body.cache_multipliers.write_1h if body.cache_multipliers else None,
        max_usd_per_minute=body.max_usd_per_minute,
        gateway_facts=facts,
        notes=body.notes,
        updated_by=principal.email,
    )
    session.add(row)
    await session.flush()
    await record(
        session, principal, "models.catalogue.add", org_id=organisation.id, target_type="model",
        target_id=row.id, model=row.model_name,
    )  # fmt: skip
    return _dto(row, data_policy.load_policy(organisation))


def _attest(row: ModelCatalogueRow, body: ModelCataloguePatch) -> dict[str, Any] | None:
    """Apply the administrator's tags and attestation of the patch; the facts and tags before and after
    when something changed, else `None`. Checked before anything is written (422 naming the label or key)."""
    if body.clear_data_handling_override and body.data_handling_override is not None:
        raise unprocessable(
            "send either `data_handling_override` or `clear_data_handling_override`, not both",
            [
                {
                    "loc": ["body", "clear_data_handling_override"],
                    "msg": "conflicts with data_handling_override",
                }
            ],
        )
    tags = service.clean_tags(body.tags) if body.tags is not None else None
    override = (
        service.clean_handling(body.data_handling_override or {})
        if body.data_handling_override is not None
        else None
    )
    tags_before = list(row.tags or [])
    facts_before = dict(row.data_handling_override) if row.data_handling_override else None
    if tags is not None:
        row.tags = tags
    if body.clear_data_handling_override:
        row.data_handling_override = None
    elif body.data_handling_override is not None:
        row.data_handling_override = override
    tags_after = list(row.tags or [])
    facts_after = dict(row.data_handling_override) if row.data_handling_override else None
    if tags_after == tags_before and facts_after == facts_before:
        return None
    return {
        "facts_before": facts_before,
        "facts_after": facts_after,
        "tags_before": tags_before,
        "tags_after": tags_after,
    }


async def _check_opening(
    session: AsyncSession, row: ModelCatalogueRow, body: ModelCataloguePatch, principal: Me, settings: Config
) -> None:
    """A patch that makes the model usable where it is not takes a person; the state already held does not."""
    if (body.enabled and not row.enabled) or await model_grants.adds(
        session, row, body.granted_projects or ()
    ):
        require_person_to_open_a_model(principal, settings)


async def _replace_grants(
    session: AsyncSession, row: ModelCatalogueRow, slugs: list[str] | None, principal: Me
) -> None:
    """The grants a patch names, if any (`None` is no change); each one added or removed is audited."""
    if slugs is not None:
        await model_grants.replace(session, row, slugs, principal)


@router.patch(
    "/orgs/{org}/models/{entry_id}",
    response_model=ModelCatalogueEntry,
    operation_id="updateModelCatalogueEntry",
)
async def update_entry(
    org: str, entry_id: EntryId, body: ModelCataloguePatch, session: Db, principal: Me, settings: Config
) -> ModelCatalogueEntry:
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    row = await _row(session, organisation, entry_id)
    await _check_opening(session, row, body, principal, settings)
    changes = body.model_dump(
        exclude_unset=True,
        exclude={
            "clear_price_override",
            "clear_max_usd_per_minute",
            "clear_cache_multipliers",
            "clear_provider_name",
            "clear_data_handling_override",
        },
    )
    attested = _attest(row, body)
    await _replace_grants(session, row, body.granted_projects, principal)
    if body.display_name is not None:
        row.display_name = body.display_name
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.allowed_roles is not None:
        row.allowed_roles = list(body.allowed_roles)
    if body.usages is not None:
        row.usages = list(body.usages)
    if body.notes is not None:
        row.notes = body.notes
    if body.clear_provider_name:
        row.provider_name = None
    elif body.provider_name is not None:
        await _check_provider(session, organisation, body.provider_name)
        row.provider_name = body.provider_name
    if body.clear_price_override:
        row.input_per_1k_override = row.output_per_1k_override = None
    elif body.price_override is not None:
        row.input_per_1k_override = body.price_override.input_per_1k
        row.output_per_1k_override = body.price_override.output_per_1k
    if body.clear_cache_multipliers:
        _set_multipliers(row, None)
    elif body.cache_multipliers is not None:
        _set_multipliers(row, body.cache_multipliers)
    if body.clear_max_usd_per_minute:
        row.max_usd_per_minute = None
    elif body.max_usd_per_minute is not None:
        row.max_usd_per_minute = body.max_usd_per_minute
    row.updated_by = principal.email
    row.updated_at = utcnow()
    await session.flush()
    await record(
        session, principal, "models.catalogue.update", org_id=organisation.id, target_type="model",
        target_id=row.id, model=row.model_name, changes=sorted(changes),
    )  # fmt: skip
    if attested is not None:
        await record(
            session, principal, "model.catalogue.attested", org_id=organisation.id, target_type="model",
            target_id=row.id, model=row.model_name, by=principal.email, **attested,
        )  # fmt: skip
    grants = await model_grants.grants_of(session, organisation.id)
    return _dto(row, data_policy.load_policy(organisation), grants.get(row.id, ()))


@router.delete(
    "/orgs/{org}/models/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteModelCatalogueEntry",
)
async def delete_entry(org: str, entry_id: EntryId, session: Db, principal: Me, settings: Config) -> Response:
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    row = await _row(session, organisation, entry_id)
    if row.source != "manual":
        raise conflict("an entry the gateway lists cannot be deleted: disable it instead")
    if not row.enabled:
        # What closes the model goes with its entry: in `open` mode a model with no entry is usable.
        require_person_to_open_a_model(principal, settings)
    await session.delete(row)
    await record(
        session, principal, "models.catalogue.delete", org_id=organisation.id, target_type="model",
        target_id=entry_id, model=row.model_name,
    )  # fmt: skip
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/orgs/{org}/models/curate-preview",
    response_model=ModelCuratePreview,
    operation_id="previewModelCuration",
)
async def curate_preview(org: str, session: Db, principal: Me) -> ModelCuratePreview:
    """What switching to `curated` would refuse today, before anybody does it."""
    _manage(principal, org)
    organisation = await organisation_by_slug(session, org)
    refused = await service.preview_curation(session, organisation)
    return ModelCuratePreview(refused=[ModelCurationRefusal.model_validate(r) for r in refused])


def _runs_an_agent(name: str, row: ModelCatalogueRow | None, facts: ModelGatewayFacts | None) -> bool:
    """A decision model (ADR 0121) answers typed questions and an embedding model returns vectors: neither
    holds a conversation, so neither is offered to an agent, whatever usages its catalogue entry carries.
    The catalogue (`GET /orgs/{org}/models`) still lists both, and a workflow's decision step still names
    the decision model."""
    mode = facts.mode if facts is not None else None
    if mode == "embedding":
        return False
    return not is_decision_model(name, usages=(row.usages or ()) if row is not None else (), mode=mode)


async def _context_reach(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    project_slug: str | None,
    agent_slug: str | None,
    *,
    compute: bool = True,
) -> tuple[Project | None, Reach | None]:
    """The caller's context: its project, and the data class it reaches (`project`, and `agent` within it),
    computed once; both None when no context was asked. A project the caller cannot read, or an agent they
    cannot see, is a 404.
    With `compute=False` (a policy that is `off`) the context is still checked, and nothing is reached.
    With no agent, what the project's pinned agents reach counts too (`project_data_reach`), as a request is
    judged."""
    if project_slug is None:
        if agent_slug is not None:
            raise unprocessable(
                "`agent` is read within a `project`: name the project too",
                [{"loc": ["query", "agent"], "msg": "needs `project`"}],
            )
        return None, None
    project = await project_in_org(session, organisation, project_slug)
    if not principal.can(Permission.PROJECT_READ, organisation.slug, project.slug):
        raise not_found("Project", f"{organisation.slug}/{project_slug}")
    if agent_slug is None:
        if not compute:
            return project, None
        return project, await project_data_reach(session, organisation, project)
    agent = await agent_in_org(session, organisation, agent_slug)
    subject = await subject_of(session, agent)
    if (
        not decide(principal, organisation.slug, subject, Action.SEE).allowed
        or usable_in_project(agent.scope, agent.project_id, agent.slug, project.id) is not None
    ):
        raise not_found("Agent", f"{organisation.slug}/{agent_slug}")
    if not compute:
        return project, None
    try:
        resolved = await resolve_agent(session, organisation.id, project.id, agent.slug)
    except AgentUnavailable as refusal:
        raise unprocessable(str(refusal), [{"loc": ["query", "agent"], "msg": str(refusal)}]) from refusal
    reach = await reach_of(
        session, organisation, project, agent, version=resolved.version, spec=resolved.spec
    )
    return project, reach


async def _waiting(session: AsyncSession, project: Project) -> dict[str, str]:
    """`entry id → the request waiting for it` in `project` (ADR 0384): at most one of each."""
    rows = await session.execute(
        select(ModelRequestRow.entry_id, ModelRequestRow.id).where(
            ModelRequestRow.org_id == project.org_id,
            ModelRequestRow.project_id == project.id,
            ModelRequestRow.status == "pending",
        )
    )
    return dict(rows.tuples().all())


@router.get("/orgs/{org}/models/usable", response_model=UsableModelPage, operation_id="listUsableModels")
async def usable_models(  # noqa: PLR0913 - the route's own inputs
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    role: Annotated[str | None, Query()] = None,
    usage: Annotated[str, Query(pattern="^(agent|embed|distill|eval|ocr|rerank|any)$")] = "agent",
    project: Annotated[str | None, Query(max_length=100)] = None,
    agent: Annotated[str | None, Query(max_length=100)] = None,
    include: Annotated[Literal["usable", "all"], Query()] = "usable",
) -> UsableModelPage:
    """The models an agent may be given: what the catalogue enables for this role and usage, plus,
    in `open` mode, what the gateway lists that the catalogue does not mention. For the usage `agent`,
    less the decision and embedding models, which hold no conversation. The usage `any` lists every
    enabled, priced model the role may use, whatever its usages, each carrying them.

    Each item says what the model is (its facts, the data classes the organisation's rules admit it for)
    and, with a `project` (and an `agent`) and a policy in `report` or `enforce` mode, whether those rules
    admit it for the data that context reaches: a read, never a decision, so no security event is
    recorded. With the policy `off` (the default) nothing is said about it.

    `include=all` (ADR 0384) lists every catalogue entry the role may use, whatever its usages and whether or
    not the context may use it, each with its `availability`; `include=usable` keeps to what may be used,
    grants to the project included. With a `project` and no `agent`, in both lists, the data reached is the
    highest of the project's floor and what its pinned agents reach (`project_data_reach`), as a request
    reads it. `requestable` is true only for a caller who may ask: one who may start a run in the project.

    By name, one page at a time (ADR 0206). The list merges catalogue rows with the gateway's live list
    and is cut by the organisation's policy: none of that is one SQL table, so it is built whole, then
    filtered on `q` (name, display name or provider) and cut by position."""
    _read(principal, org)
    organisation = await organisation_by_slug(session, org)
    rules = data_policy.load_policy(organisation)
    # A policy that is `off` changes nothing a member sees: no reach is computed, nothing is said about
    # `allowed` (S106-26).
    context, reach = await _context_reach(
        session,
        principal,
        organisation,
        project,
        agent,
        compute=rules["mode"] != "off",
    )
    settings = service.org_settings(organisation)
    slug = context.slug if context is not None else None
    policy = await service.load_policy(session, organisation.id, project=slug)
    grantable = context is None or spaces.capabilities(context).project_grants
    may_ask = slug is not None and principal.can(Permission.ITEM_CONTROL, org, slug)
    waiting = await _waiting(session, context) if context is not None else {}
    rows = {r.model_name: r for r in await _rows(session, organisation)}
    live: dict[str, ModelGatewayFacts] = {}
    if settings["mode"] == "open":
        try:
            gateway = await org_gateway(session, organisation.id)
            for m in await gateway.list_models():
                live[m.model_name] = ModelGatewayFacts(
                    provider=m.provider,
                    upstream_model=m.litellm_model,
                    provider_model=m.provider_model,
                    input_cost_per_1k=m.input_cost_per_1k,
                    output_cost_per_1k=m.output_cost_per_1k,
                    cached_input_cost_per_1k=m.cached_input_cost_per_1k,
                    max_input_tokens=m.max_input_tokens,
                    supports_tool_calling=m.supports_tool_calling,
                    supports_vision=m.supports_vision,
                    supports_reasoning=m.supports_reasoning,
                    mode=m.mode,
                    free=m.free,
                )
        except Exception:  # the catalogue alone still answers
            live = {}
    tiers = settings["tiers"]
    out: list[UsableModel] = []
    for name in sorted(set(rows) | set(live)):
        row = rows.get(name)
        facts = (
            ModelGatewayFacts.model_validate(row.gateway_facts)
            if row and row.gateway_facts
            else live.get(name)
        )
        usages = (
            list(row.usages or ())
            if row is not None
            else ["decide" if facts is not None and facts.mode == DECISION_MODE else "agent"]
        )
        # `include=all` keeps every entry, whatever its usages (a synced one that is not enabled often has
        # none): only a role it does not allow leaves it out. `any`: the usage check is for the entry's own
        # usages, whichever they are.
        if include == "all" and row is not None:
            if role is not None and row.allowed_roles and role not in row.allowed_roles:
                continue
        elif usage == "any":
            if not usages or policy.check(name, None, role=role, usage=usages[0]) is not None:
                continue
        elif policy.check(name, None, role=role, usage=usage) is not None:
            continue
        if include == "usable" and usage == "agent" and not _runs_an_agent(name, row, facts):
            continue
        entry = _dto(row, rules) if row else None
        price = service.price_from(
            row,
            {
                "input_cost_per_1k": facts.input_cost_per_1k,
                "output_cost_per_1k": facts.output_cost_per_1k,
                "free": facts.free,
            }
            if facts is not None
            else None,
        )
        # An unknown price is not a free price: the entry stays in the administrator's list (S106-09), and in
        # `include=all` it is `unavailable`. A model with no row and no price is no entry: left out.
        if not price.usable and (include == "usable" or row is None):
            continue
        # A model with no row has no facts the rules can read: every one is unknown (ADR 0324).
        model_facts = service.model_facts(row) if row is not None else ModelFacts(model_name=name)
        allowed: bool | None = None
        refusal: str | None = None
        if reach is not None:
            refusal = refusal_of(model_facts, reach.data_class, reach.raised_by, rules["rules"])
            allowed = refusal is None
        unusable = None
        if row is not None:
            gone = row.missing_since is not None
            unusable = unusable_reason(name, policy.entries[name], project=slug, missing=gone)
        access = access_of(
            name,
            enabled=row is None or row.enabled,
            granted_projects=policy.entries[name].granted_projects if row is not None else (),
            project=slug,
            grantable=grantable,
            unusable=unusable,
            data_refusal=refusal,
            enforced=rules["mode"] == "enforce",
        )
        out.append(
            UsableModel(
                model_name=name,
                display_name=(entry.display_name if entry else name),
                provider=facts.provider if facts else "",
                provider_name=entry.provider_name if entry else None,
                upstream_model=(facts.upstream_model or None) if facts else None,
                provider_model=(facts.provider_model or None) if facts else None,
                input_cost_per_1k=price.input_per_1k,
                output_cost_per_1k=price.output_per_1k,
                priced_by=price.priced_by,
                tiers=[
                    t
                    for t in TIERS
                    if (
                        tiers.get(t)
                        or (PLATFORM_PROFILES[t].litellm_model if t in PLATFORM_PROFILES else None)
                    )
                    == name
                ],
                vendor=facts.vendor if facts else None,
                description=facts.description if facts else None,
                input_modalities=facts.input_modalities if facts else [],
                output_modalities=facts.output_modalities if facts else [],
                max_input_tokens=facts.max_input_tokens if facts else None,
                max_output_tokens=facts.max_output_tokens if facts else None,
                supports_tool_calling=facts.supports_tool_calling if facts else True,
                supports_vision=facts.supports_vision if facts else False,
                supports_reasoning=facts.supports_reasoning if facts else None,
                free=price.free,
                data_handling=entry.data_handling if entry else None,
                tags=entry.tags if entry else [],
                allowed_classes=(
                    entry.allowed_classes if entry else list(allowed_classes(model_facts, rules["rules"]))
                ),
                cached_input_cost_per_1k=facts.cached_input_cost_per_1k if facts else None,
                usages=usages if usage == "any" else None,
                allowed=allowed,
                refusal=refusal,
                availability=access.availability.value,
                availability_reason=access.reason,
                requestable=access.requestable and may_ask,
                pending_request_id=waiting.get(row.id) if row is not None else None,
                granted=access.granted,
            )
        )
    kept = [m for m in out if matches(q, m.model_name, m.display_name, m.provider)]
    items, meta = position_page(kept, page)
    return UsableModelPage(items=items, meta=meta)
