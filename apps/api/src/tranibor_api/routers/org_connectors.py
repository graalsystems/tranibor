# SPDX-License-Identifier: Apache-2.0
"""The organisation's connectors, and the policy of each operation (ADR 0034).

A directory, a fleet manager, an MCP server: the organisation's administrator declares them
once, named, and decides for each operation whether it is allowed, subject to approval
(a governed action, ADR 0035) or forbidden, and for which groups of projects.
A project can only TIGHTEN: an `approval` operation never becomes `allowed` below the
organisation's level, and only the administrator changes the groups (the second lock of ADR 0014).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Response, status
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.production import is_production
from tranibor_core.secrets import is_store_reference

from ..audit import record
from ..config import get_settings
from ..db.models import (
    ConnectorOperation,
    Organization,
    OrgConnector,
    OrgConnectorProject,
    ProjectOperationPolicy,
    User,
)
from ..deps import Db, Me, Pagination, ProjectCtx, is_instance_admin
from ..errors import conflict, forbidden, not_found, unprocessable, upstream
from ..keyset import keyset_page
from ..rbac import Permission
from ..schemas import (
    ConnectorDiscovery,
    ConnectorProfile,
    HeldDefinition,
    OperationDto,
    OperationPatch,
    OrgConnectorCreate,
    OrgConnectorDto,
    OrgConnectorPage,
    OrgConnectorUpdate,
    ProjectOperationDto,
    ProjectOperationPage,
    ProjectOperationPut,
    ProjectOrgConnectorDto,
    ProjectOrgConnectorPage,
    SecretValue,
)
from ..secret_store import secret_states
from ..services import connector_profiles, connector_view, data_classes, outpost_writes, plugin_servers
from ..services.argument_grants import refuse_condition, refuse_constraint
from ..services.ask_person_listing import declares as lists_per_person
from ..services.catalogue_rights import (
    ADMINISTRATORS,
    SELECTED_PROJECTS,
    CatalogueAction,
    connector_enabled_for,
    connector_named,
    connectors_enabling_of,
    decide,
    enabled_projects_of,
    exclusive_refusal,
    hidden_from,
    not_reserved,
    serves,
    visible_projects,
)
from ..services.connected_accounts import AccountNotConnected, consented_token
from ..services.connector_discovery import (
    apply_listing,
    changed_parts,
    not_answered,
    record_listing,
)
from ..services.connector_secrets import (
    SECRET_FIELD,
    drop_replaced_store_values,
    put_values,
    refs_with_values,
    require_store,
)
from ..services.connectors import (
    RANK,
    check_type_config,
    consent_env_reference,
    consent_secret_reference,
    declared_operation,
    human_floor,
    spec_to_declare,
    stricter,
    type_spec,
    verify_secrets,
)
from ..services.egress import egress_gate_for_connector, egress_scope
from ..services.identity_exchange import (
    SERVICE,
    USER_CONSENT,
    USER_EXCHANGE,
    Acting,
    IdentityUnavailable,
    exchanged_token,
    supports_identity,
)
from ..services.mcp_gateway import (
    OUTPOST_TYPE,
    RouteRefusal,
    check_declaration,
    connector_client,
    route_of,
    route_problem,
)
from ..services.mcp_gateway_identity import CallIdentity, identity_of_person
from ..services.org_connector_access import may_read, require_connector_admin, require_connector_manager
from ..services.org_connector_health import check_after_commit
from ..services.organisations import organisation_by_slug
from ..services.outpost_route import declared_outpost
from ..services.platform_network import (
    PlatformNetworkRefused,
    check_connector_declaration,
    enforce_connector_call,
    refusal_error,
)
from ..services.spaces import is_space

router = APIRouter(tags=["connectors"])

Name = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{1,62}$")]


async def _instance(session: AsyncSession, organisation: Organization, name: str) -> OrgConnector:
    instance = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == organisation.id, OrgConnector.name == name)
        )
    ).scalar_one_or_none()
    if instance is None:
        raise not_found("Connector", name)
    return instance


def _consent_secret(instance: OrgConnector) -> dict[str, str]:
    """The OAuth client secret of a connector whose `user_consent` names its own sealed one: it is in no
    `secret_refs` (the server never receives it), so whoever sets the connector up is told it is expected."""
    own = f"store:connector/{instance.name}/{CONSENT_SECRET_FIELD}"
    return {CONSENT_SECRET_FIELD: own} if consent_secret_reference(instance.config) == own else {}


async def _dto(
    session: AsyncSession,
    instance: OrgConnector,
    principal: Me,
    *,
    plugins: dict[str, str] | None = None,
    summary: bool = False,
) -> OrgConnectorDto:
    """The connector as the console reads it. `summary` leaves its operations out and counts them;
    `plugins` are the plugin descriptions already read for a page (`connector_view.plugin_descriptions`)."""
    operations = list(
        (
            await session.execute(
                select(ConnectorOperation)
                .where(ConnectorOperation.connector_id == instance.id)
                .order_by(ConnectorOperation.name)
            )
        ).scalars()
    )
    dto = OrgConnectorDto.model_validate(instance)
    dto.operation_count = len(operations)
    dto.operations = [] if summary else [operation_dto(o, instance) for o in operations]
    if plugins is None:
        plugins = await connector_view.plugin_descriptions(session, [instance])
    dto.description, dto.description_source = connector_view.description_of(instance, plugins)
    dto.title, dto.title_source = connector_view.title_of(instance)
    dto.website_url, dto.website_url_source = connector_view.website_of(instance)
    dto.version = connector_view.version_of(instance)
    dto.url = connector_view.url_of(instance)
    dto.auth_mode = connector_view.auth_mode_of(instance)
    dto.secrets = await secret_states(
        session, instance.org_id, {**_consent_secret(instance), **(instance.secret_refs or {})}
    )
    dto.server = plugin_servers.console_view(instance)
    dto.exclusive_project = instance.exclusive_project_id
    dto.profiles = [
        ConnectorProfile(profile=profile, problems=claim["problems"])
        for profile, claim in sorted((instance.profile_claims or {}).items())
    ]
    # Whether its members' spaces reach it (ADR 0348 §6): every space when it is on for all projects.
    dto.available_in_spaces = instance.availability != SELECTED_PROJECTS or bool(instance.available_in_spaces)
    organisation = await session.get(Organization, instance.org_id)
    if organisation is not None and instance.availability == SELECTED_PROJECTS:
        visible = await visible_projects(session, principal, organisation.id, organisation.slug)
        dto.enabled_projects = (await enabled_projects_of(session, [instance], visible, organisation.id)).get(
            instance.id, []
        )
    return dto


async def _audit_secrets(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    instance: OrgConnector,
    action: str,
    fields_versions: dict[str, int | None],
) -> None:
    """Who set or cleared which field, at which version — never the value."""
    for field, version in fields_versions.items():
        await record(
            session,
            principal,
            action,
            org_id=organisation.id,
            target_type="org_connector",
            target_id=instance.id,
            connector=instance.name,
            field=field,
            version=version,
        )


@router.get("/orgs/{org}/connectors", response_model=OrgConnectorPage, operation_id="listOrgConnectors")
async def list_org_connectors(
    org: str,
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str | None, Query(max_length=32)] = None,
    type_: Annotated[str | None, Query(alias="type", max_length=64)] = None,
    summary: bool = False,
) -> OrgConnectorPage:
    """The organisation's connectors by name, one page at a time (ADR 0206). `q` matches a part of the
    name; `kind` (`gateway`, `mcp`, `memory`…) and `type` keep one capability or one type. `summary`
    leaves each connector's operations out (`operation_count` still counts them): what a list needs."""
    if not may_read(principal, org):
        raise forbidden(f"the connectors of {org} are readable by its members only")
    organisation = await organisation_by_slug(session, org)
    query = select(OrgConnector).where(OrgConnector.org_id == organisation.id)
    if hidden := await hidden_from(session, principal, organisation.id, org):  # ADR 0393
        query = query.where(OrgConnector.id.not_in(hidden))
    if q and q.strip():
        query = query.where(OrgConnector.name.icontains(q.strip(), autoescape=True))
    if kind:
        query = query.where(OrgConnector.kind == kind)
    if type_:
        query = query.where(OrgConnector.type == type_)
    rows, meta = await keyset_page(
        session, query, sort=OrgConnector.name, tiebreak=OrgConnector.id, page=page, descending=False
    )
    plugins = await connector_view.plugin_descriptions(session, rows)
    items = [await _dto(session, instance, principal, plugins=plugins, summary=summary) for instance in rows]
    return OrgConnectorPage(items=items, meta=meta)


@router.post(
    "/orgs/{org}/connectors",
    response_model=OrgConnectorDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createOrgConnector",
)
async def create_org_connector(
    org: str, body: OrgConnectorCreate, session: Db, principal: Me
) -> OrgConnectorDto:
    """An instance is born with the operations its type declares, at their default policy:
    a read is allowed, a write is subject to approval."""
    from tranibor_adapters import connector_types

    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    kind = body.kind
    if kind is None:
        kinds = sorted({k for k, t, _ in connector_types() if t == body.type})
        if len(kinds) != 1:
            raise unprocessable(f"`{body.type}`: specify the capability (`kind`) among {kinds or 'none'}")
        kind = kinds[0]
    if kind == "gateway":
        await _check_org_gateway(session, organisation, body.type)
    return await declare_org_connector(
        session, principal, organisation, body.model_copy(update={"kind": kind})
    )


async def _check_org_gateway(session: AsyncSession, organisation: Organization, type_name: str) -> None:
    """An organisation brings at most ONE model gateway (S44-04), never the `direct` one in staging or prod.

    Its catalogue and its runs read the organisation's gateway (ADR 0060): two would leave the choice to
    the alphabetical order of their names. The `direct` gateway hands out the key it was given: no key
    per run, no hard cap, no measured cost — refused here as it is for a project (`putConnector`).
    """
    if type_name == "direct" and is_production(get_settings().env):
        raise unprocessable(
            "the `direct` gateway is refused in this environment: it measures no cost and "
            "enforces no cap. Use `litellm` or `openai-compatible`."
        )
    existing = (
        await session.execute(
            select(OrgConnector.name).where(
                OrgConnector.org_id == organisation.id, OrgConnector.kind == "gateway"
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise conflict(
            f"{organisation.slug} already brings its model gateway `{existing}`: "
            "remove it before declaring another"
        )


async def declare_org_connector(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    body: OrgConnectorCreate,
    *,
    catalogue_entry: str | None = None,
) -> OrgConnectorDto:
    """Declares a connector of the organisation with the operations its type declares.

    The one door: a connector written by hand and one installed from the MCP catalogue (ADR 0065)
    both pass through the same checks (secrets by reference only, a free name) and leave the same
    audit row; the latter also records which catalogue entry it came from. `body.kind` is resolved."""
    assert body.kind is not None
    name, kind, type_name = body.name, body.kind, body.type
    config, secret_refs = body.config, body.secret_refs
    spec = spec_to_declare(kind, type_name)
    check_type_config(kind, type_name, config, organisation=True)
    await check_declaration(session, organisation, kind, type_name)  # ADR 0105: mode `required`, no gateway
    prefix = f"connector/{name}"
    verify_secrets(
        spec,
        type_name,
        config,
        secret_refs,
        may_reference=not (secret_refs or consent_env_reference(config))
        or await is_instance_admin(session, principal),
        secret_values=body.secret_values,
        store_prefix=prefix,
    )
    store = require_store(body.secret_values)
    # ADR 0149 §1: a connector at an outpost is routed to an outpost of the same organisation, which
    # its row then references: it is how the platform's paths name the outpost before they touch its
    # rows, and why an outpost that still has connectors is not deleted.
    outpost = (
        await declared_outpost(session, organisation, config, name)
        if kind == "mcp" and type_name == OUTPOST_TYPE
        else None
    )
    await check_connector_declaration(session, organisation.id, body.config, body.name)
    await egress_gate_for_connector(
        session,
        principal,
        organisation,
        kind,
        body.type,
        body.config,
        body.name,
        body.allow_egress,
        origin=f"mcp-catalogue:{catalogue_entry}" if catalogue_entry else None,
    )
    already = (
        await session.execute(
            select(OrgConnector.id).where(OrgConnector.org_id == organisation.id, OrgConnector.name == name)
        )
    ).first()
    if already is not None:
        raise conflict(f"a connector `{name}` already exists in {organisation.slug}")
    instance = OrgConnector(
        org_id=organisation.id,
        name=name,
        kind=kind,
        type=type_name,
        config=config,
        secret_refs=refs_with_values(secret_refs, prefix, body.secret_values) or None,
        created_by=principal.email,
        catalogue_entry=catalogue_entry,
        availability=body.availability,
        description=(body.description or "").strip() or None,
        title=(body.title or "").strip() or None,
        website_url=body.website_url or None,
        outpost_id=outpost.id if outpost is not None else None,
    )
    session.add(instance)
    await session.flush()
    metas = await put_values(session, store, organisation.id, prefix, body.secret_values, principal.email)
    for operation in spec.operations:
        session.add(
            ConnectorOperation(
                org_id=organisation.id,
                connector_id=instance.id,
                name=operation.name,
                access=operation.access,
                policy=operation.default_policy,
                groups=[],
                input_schema=operation.input_schema,
                description=operation.description or None,
            )
        )
    await session.flush()
    audit: dict[str, Any] = {"name": name, "type": type_name}
    if catalogue_entry:
        audit["catalogue"] = catalogue_entry
    await record(
        session,
        principal,
        "org.connector.create",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        **audit,
    )
    await _audit_secrets(
        session,
        principal,
        organisation,
        instance,
        "connector.secret.set",
        {f: m.version for f, m in metas.items()},
    )
    check_after_commit(session, instance)
    return await _dto(session, instance, principal)


@router.get("/orgs/{org}/connectors/{name}", response_model=OrgConnectorDto, operation_id="getOrgConnector")
async def get_org_connector(org: str, name: Name, session: Db, principal: Me) -> OrgConnectorDto:
    if not may_read(principal, org):
        raise forbidden(f"the connectors of {org} are readable by its members only")
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    if instance.id in await hidden_from(session, principal, organisation.id, org):
        raise not_found("Connector", name)
    return await _dto(session, instance, principal)


def _keep_reserved(instance: OrgConnector, body: OrgConnectorUpdate) -> None:
    """A connector reserved to one project is opened to nobody else (ADR 0393)."""
    if instance.exclusive_project_id is not None and (
        body.availability == "all_projects" or body.available_in_spaces
    ):
        raise exclusive_refusal(instance.name)


@router.patch(
    "/orgs/{org}/connectors/{name}", response_model=OrgConnectorDto, operation_id="updateOrgConnector"
)
async def update_org_connector(
    org: str, name: Name, body: OrgConnectorUpdate, session: Db, principal: Me
) -> OrgConnectorDto:
    """Edit what an administrator declared: the configuration, and the secrets. `secret_refs` and
    `secret_values` merge into the connector's; a field given as a reference after being a stored
    value drops the stored value. The operations are not touched (their own route)."""
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    # ADR 0279: the groups the connector names configure it; what decides who may reach it (its
    # availability, these groups, the egress it opens) stays with the organisation's administrator.
    require_connector_manager(principal, org, instance.manager_groups)
    if not principal.can(Permission.TOOLS_GRANT, org) and (
        body.availability is not None
        or body.manager_groups is not None
        or body.user_groups is not None
        or body.available_in_spaces is not None
        or body.implements is not None
        or body.allow_egress
        or "data_class" in body.model_fields_set
    ):
        raise forbidden(
            f"who manages and who uses the connector `{name}`, where it is available, the hosts it opens, "
            f"the class of data it serves and the profiles it implements are decided by the administrator "
            f"of {org}"
        )
    _keep_reserved(instance, body)
    await _set_spaces(session, principal, organisation, instance, body.available_in_spaces)
    if "description" in body.model_fields_set:
        await _describe(session, principal, organisation, instance, body.description)
    if body.model_fields_set & {"title", "website_url"}:
        await _name(session, principal, organisation, instance, body)
    if "data_class" in body.model_fields_set:
        await data_classes.set_class(
            session, principal, instance, body.data_class, action="org.connector.data_class",
            org_id=organisation.id, target_type="org_connector", name=name,
        )  # fmt: skip
    if body.implements is not None:
        await connector_profiles.claim(session, instance, body.implements)
        await record(
            session,
            principal,
            "org.connector.profiles",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=instance.id,
            name=name,
            implements=sorted(instance.profile_claims),
        )
    if body.model_fields_set <= {
        "implements",
        "description",
        "title",
        "website_url",
        "manager_groups",
        "user_groups",
        "data_class",
        "available_in_spaces",
    }:
        # Only its words or who manages and uses it change: its configuration, its secrets and its state
        # are not touched, and a plugin's server is not rolled.
        await _set_groups(session, principal, organisation, instance, body)
        await session.flush()
        return await _dto(session, instance, principal)
    server = plugin_servers.spec_of_connector(instance)
    spec = server or type_spec(instance.kind, instance.type)
    prefix = f"connector/{name}"
    config = body.config if body.config is not None else dict(instance.config or {})
    if body.config is not None and server is None:
        check_type_config(instance.kind, instance.type, config, organisation=True)
    elif body.config is not None:
        # A plugin's server (ADR 0096): its own schema, and the hosts it would reach within the bounds;
        # never bound to its eval instance by an edit (#1372).
        plugin_servers.refuse_fake_binding(config)
        problems = plugin_servers.configuration_problems(instance.plugin_server or {}, config, partial=True)
        if problems:
            raise unprocessable(
                f"the configuration of the server `{name}` breaks its schema",
                [{"loc": ["body", "config"], "msg": p} for p in problems],
            )
        await plugin_servers.check_egress(session, instance, config)
    refs_in, values = dict(body.secret_refs or {}), dict(body.secret_values or {})
    # The connector keeps the references the body does not replace (a PATCH merges): moving one that
    # reads the deployment to another host is the operator's too, or the key follows the new URL.
    operator_refs = [
        r for f, r in (instance.secret_refs or {}).items() if f not in refs_in and f not in values
    ]
    deployment_held = any(not is_store_reference(r) for r in [*refs_in.values(), *operator_refs]) or bool(
        consent_env_reference(instance.config) or consent_env_reference(config)
    )
    may_reference = not deployment_held or await is_instance_admin(session, principal)
    if body.config is not None and not may_reference:
        raise unprocessable(
            "this connector reads a key the deployment holds (`env:`): only a platform administrator "
            "changes its configuration; type the organisation's own value to edit it yourself"
        )
    verify_secrets(
        spec,
        instance.type,
        config,
        refs_in,
        may_reference=may_reference,
        secret_values=values,
        store_prefix=prefix,
    )
    store = require_store(values)
    routed_to = instance.outpost_id
    if body.config is not None and instance.kind == "mcp" and instance.type == OUTPOST_TYPE:
        # An edit routes the connector to the outpost its new configuration names, under the rules of
        # its declaration (ADR 0149 §1).
        routed_to = (await declared_outpost(session, organisation, config, name)).id
    await check_connector_declaration(session, organisation.id, config, name)
    if body.config is not None and server is None:
        await egress_gate_for_connector(
            session, principal, organisation, instance.kind, instance.type, config, name, body.allow_egress
        )
    before = dict(instance.secret_refs or {})
    after = refs_with_values({**before, **refs_in}, prefix, values)
    metas = await put_values(session, store, organisation.id, prefix, values, principal.email)
    cleared = await drop_replaced_store_values(session, store, organisation.id, before, after)
    instance.config = config
    instance.outpost_id = routed_to
    instance.secret_refs = after or None
    instance.status = "unknown"
    if body.availability is not None and body.availability != instance.availability:
        decision = decide(principal, org, CatalogueAction.SET_AVAILABILITY)
        if not decision.allowed:  # pragma: no cover - the administrator check above already refused
            raise forbidden(decision.reason or "refused")
        previous, instance.availability = instance.availability, body.availability
        await record(
            session,
            principal,
            "org.connector.availability",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=instance.id,
            name=name,
            previous=previous,
            availability=body.availability,
        )
    await _set_groups(session, principal, organisation, instance, body)
    await session.flush()
    await record(
        session,
        principal,
        "org.connector.update",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        name=name,
        config_changed=body.config is not None,
    )
    await _audit_secrets(
        session,
        principal,
        organisation,
        instance,
        "connector.secret.set",
        {f: m.version for f, m in metas.items()},
    )
    await _audit_secrets(
        session, principal, organisation, instance, "connector.secret.clear", dict.fromkeys(cleared)
    )
    # A plugin's server reads its configuration from its Secret: the change rolls its pods.
    await plugin_servers.reconcile(session, instance)
    check_after_commit(session, instance)
    return await _dto(session, instance, principal)


async def _set_spaces(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    instance: OrgConnector,
    available: bool | None,
) -> None:
    """Make the connector available in the members' spaces, or not (ADR 0348 §6): what a member's discussions,
    tasks and automations reach of a `selected_projects` connector. Audited when it changes."""
    if available is None or available == bool(instance.available_in_spaces):
        return
    instance.available_in_spaces = available
    await record(
        session,
        principal,
        "org.connector.spaces",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        name=instance.name,
        available_in_spaces=available,
    )


def _lists_of(instance: OrgConnector) -> dict[str, list[str]]:
    return {
        "manager_groups": list(instance.manager_groups or []),
        "user_groups": list(instance.user_groups or []),
    }


def _slugs(groups: list[str]) -> list[str]:
    """The group slugs of a list, each once, in the order given."""
    return list(dict.fromkeys(groups))


async def _set_groups(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    instance: OrgConnector,
    body: OrgConnectorUpdate,
) -> None:
    """Set who manages and who uses the connector (ADR 0279); the caller is its administrator. Audited as
    `org.connector.groups` with what each list was and what it is, when one of them changed."""
    managers = _slugs(body.manager_groups) if body.manager_groups is not None else None
    users = _slugs(body.user_groups) if body.user_groups is not None else None
    before = {
        "manager_groups": list(instance.manager_groups or []),
        "user_groups": list(instance.user_groups or []),
    }
    if managers is not None:
        instance.manager_groups = managers
    if users is not None:
        instance.user_groups = users
    after = {
        "manager_groups": list(instance.manager_groups or []),
        "user_groups": list(instance.user_groups or []),
    }
    if before == after:
        return
    await record(
        session,
        principal,
        "org.connector.groups",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        name=instance.name,
        previous=before,
        **after,
    )


async def _name(
    session: AsyncSession,
    principal: Me,
    organisation: Organization,
    instance: OrgConnector,
    body: OrgConnectorUpdate,
) -> None:
    """Set the name people read and the link to the application (ADR 0292); an empty text clears either, and
    what the server announces shows. `name` never changes: tool names, URLs, accounts and audits hold it."""
    before = {"title": instance.title, "website_url": instance.website_url}
    if "title" in body.model_fields_set:
        instance.title = (body.title or "").strip() or None
    if "website_url" in body.model_fields_set:
        instance.website_url = body.website_url or None
    after = {"title": instance.title, "website_url": instance.website_url}
    if before == after:
        return
    await record(
        session,
        principal,
        "org.connector.rename",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        name=instance.name,
        previous=before,
        **after,
    )


async def _describe(
    session: AsyncSession, principal: Me, organisation: Organization, instance: OrgConnector, text: str | None
) -> None:
    """Set the connector's description (an empty text clears it, and the plugin's or the server's shows)."""
    previous, instance.description = instance.description, (text or "").strip() or None
    if previous != instance.description:
        await record(
            session,
            principal,
            "org.connector.describe",
            org_id=organisation.id,
            target_type="org_connector",
            target_id=instance.id,
            name=instance.name,
            cleared=instance.description is None,
        )


#: The OAuth client secret a `user_consent` connector names as its own sealed one (S63-08).
CONSENT_SECRET_FIELD = "oauth_client_secret"  # noqa: S105 - a field name, not a secret


@router.put(
    "/orgs/{org}/connectors/{name}/secrets/{field}",
    response_model=OrgConnectorDto,
    operation_id="setOrgConnectorSecret",
)
async def set_org_connector_secret(
    org: str,
    name: Name,
    field: Annotated[str, Path(pattern=SECRET_FIELD)],
    body: SecretValue,
    session: Db,
    principal: Me,
) -> OrgConnectorDto:
    """Type a secret once (or replace it): sealed, never returned. The response says it is set.

    `oauth_client_secret` is the OAuth client secret of a connector whose `user_consent` names its own
    sealed one (`store:connector/<name>/oauth_client_secret`): a plugin's server declares no secret field
    for it, and the catalogue install is not the only way to type it. It stays out of `secret_refs`: the
    platform reads it to redeem a person's consent, the server never receives it."""
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    require_connector_manager(principal, org, instance.manager_groups)
    if field in _consent_secret(instance):
        store = require_store({field: body.value})
        metas = await put_values(
            session, store, organisation.id, f"connector/{name}", {field: body.value}, principal.email
        )
        await session.flush()
        await _audit_secrets(
            session, principal, organisation, instance, "connector.secret.set", {field: metas[field].version}
        )
        return await _dto(session, instance, principal)
    verify_secrets(
        plugin_servers.spec_of_connector(instance) or type_spec(instance.kind, instance.type),
        instance.type,
        {},
        {},
        secret_values={field: body.value},
        store_prefix=f"connector/{name}",
    )
    store = require_store({field: body.value})
    prefix = f"connector/{name}"
    before = dict(instance.secret_refs or {})
    metas = await put_values(session, store, organisation.id, prefix, {field: body.value}, principal.email)
    instance.secret_refs = refs_with_values(before, prefix, {field: body.value})
    instance.status = "unknown"
    await session.flush()
    await _audit_secrets(
        session, principal, organisation, instance, "connector.secret.set", {field: metas[field].version}
    )
    await plugin_servers.reconcile(session, instance)
    check_after_commit(session, instance)
    return await _dto(session, instance, principal)


@router.delete(
    "/orgs/{org}/connectors/{name}/secrets/{field}",
    response_model=OrgConnectorDto,
    operation_id="clearOrgConnectorSecret",
)
async def clear_org_connector_secret(
    org: str,
    name: Name,
    field: Annotated[str, Path(pattern=SECRET_FIELD)],
    session: Db,
    principal: Me,
) -> OrgConnectorDto:
    """Remove a secret field's value or reference: the connector no longer holds it."""
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    require_connector_manager(principal, org, instance.manager_groups)
    before = dict(instance.secret_refs or {})
    if field in _consent_secret(instance):
        await require_store(None).delete(session, organisation.id, f"connector/{name}/{field}")
        await _audit_secrets(
            session, principal, organisation, instance, "connector.secret.clear", {field: None}
        )
        return await _dto(session, instance, principal)
    if field not in before:
        raise not_found("Secret", field)
    after = {f: r for f, r in before.items() if f != field}
    await drop_replaced_store_values(session, require_store(None), organisation.id, before, after)
    instance.secret_refs = after or None
    instance.status = "unknown"
    await session.flush()
    await _audit_secrets(session, principal, organisation, instance, "connector.secret.clear", {field: None})
    await plugin_servers.reconcile(session, instance)
    check_after_commit(session, instance)
    return await _dto(session, instance, principal)


@router.delete(
    "/orgs/{org}/connectors/{name}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteOrgConnector"
)
async def delete_org_connector(org: str, name: Name, session: Db, principal: Me) -> Response:
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    if instance.plugin_server is not None:
        raise conflict(
            f"`{name}` is the server of the plugin `{instance.plugin_server.get('plugin')}`: uninstall the "
            "plugin to remove it"
        )
    # Its sealed secrets go with it: a value nothing points to is a value nobody can see or remove.
    await drop_replaced_store_values(session, require_store(None), organisation.id, instance.secret_refs, {})
    await session.delete(instance)
    await record(
        session,
        principal,
        "org.connector.delete",
        org_id=organisation.id,
        target_type="org_connector",
        target_id=instance.id,
        name=name,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/orgs/{org}/connectors/{name}/operations/{operation}",
    response_model=OperationDto,
    operation_id="updateConnectorOperation",
)
async def update_operation(
    org: str, name: Name, operation: str, body: OperationPatch, session: Db, principal: Me
) -> OperationDto:
    """An operation's policy, groups and price, and what the organisation states of how it is
    delivered: the organisation's decision."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    op_row = (
        await session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
            )
        )
    ).scalar_one_or_none()
    if op_row is None:
        raise not_found("Operation", operation)
    _accept_definition(op_row, body, f"{name}/{operation}")
    if "access" in body.model_fields_set or "effects" in body.model_fields_set:
        _classify(instance, op_row, f"{name}/{operation}", body, principal)
    if body.policy in ("allowed", "after_person"):
        declared = declared_operation(instance, operation)
        if declared is not None and declared.human_approval:
            raise unprocessable(
                f"{name}/{operation} is approved by a person, always (its type declares it): "
                "`approval` or `forbidden` only"
            )
    # ADR 0149 §5-6, ADR 0101: a write through an outpost is delivered at most once and may end in
    # doubt, a guarantee that is not implied by silence. It is open only while its rule says that the
    # operation takes the platform's idempotency key, or that an in-doubt outcome is accepted for it.
    outpost_writes.state(
        instance,
        op_row,
        policy=body.policy,
        written={
            field: getattr(body, field)
            for field in outpost_writes.STATEMENTS
            if field in body.model_fields_set
        },
    )
    if "data_class" in body.model_fields_set:
        await data_classes.set_class(
            session, principal, op_row, body.data_class, action="org.connector.operation.data_class",
            org_id=organisation.id, target_type="connector_operation", connector=name, operation=operation,
        )  # fmt: skip
    if body.policy is not None:
        op_row.policy = body.policy
    if body.groups is not None:
        op_row.groups = sorted(set(body.groups))
    if "price_usd" in body.model_fields_set:
        op_row.price_usd = body.price_usd
    if "approver_group" in body.model_fields_set:
        if body.approver_group and op_row.access != "write":
            raise unprocessable(f"{name}/{operation} is a read: nobody approves it")
        op_row.approver_group = body.approver_group
    if "result_max_bytes" in body.model_fields_set:
        from ..config import get_settings

        ceiling = get_settings().broker_result_ceiling_bytes
        if body.result_max_bytes is not None and body.result_max_bytes > ceiling:
            raise unprocessable(
                f"{name}/{operation}: a result cap of {body.result_max_bytes} bytes is above the"
                f" platform's ceiling ({ceiling} bytes, TRANIBOR_BROKER_RESULT_CEILING_BYTES)"
            )
        op_row.result_max_bytes = body.result_max_bytes
    _bind_arguments(instance, op_row, body, f"{name}.{operation}")
    # What a claimed profile was compared with may have changed, and its floor binds the row again.
    await connector_profiles.reprove(session, instance)
    await record(
        session,
        principal,
        "org.connector.operation",
        org_id=organisation.id,
        target_type="connector_operation",
        target_id=op_row.id,
        connector=name,
        operation=operation,
        **body.model_dump(exclude_unset=True, exclude={"data_class"}),
    )
    return operation_dto(op_row, instance)


def _bind_arguments(
    instance: OrgConnector, op_row: ConnectorOperation, body: OperationPatch, where: str
) -> None:
    """What the organisation binds of a call's arguments (ADR 0128) and when a call needs a person (ADR 0250),
    each refused when it is written (ADR 0101); sent null clears it, absent leaves it."""
    if "arguments" in body.model_fields_set:
        if body.arguments is not None:
            refuse_constraint(op_row.name, op_row.input_schema, body.arguments, where)
        op_row.arguments = body.arguments
    if "approval_when" in body.model_fields_set:
        if body.approval_when is not None:
            policy = human_floor(instance, op_row.name, op_row.policy)
            refuse_condition(op_row.name, op_row.input_schema, body.approval_when, where, policy)
        op_row.approval_when = body.approval_when


async def _discovery_identity(
    organisation: Organization, principal: Me, instance: OrgConnector
) -> CallIdentity:
    return identity_of_person(organisation, principal.email, instance, "discovery")


async def _discovery_client(
    session: AsyncSession,
    organisation: Organization,
    principal: Me,
    instance: OrgConnector,
    via_gateway: bool,
) -> Any:
    """The client a discovery lists the tools with.

    A connector that declares `user_exchange` and not `service` has no credential of its own: its server
    answers a person only (ADR 0135). It is discovered as the administrator who asks, with a token the
    identity provider exchanged for them and the connector's audience, never with no token at all and
    never through a gateway. A connector that declares `user_consent` and not `service` (an OAuth MCP
    server installed for each person's sign-in, ADR 0261) is discovered with the administrator's own
    connected account: no account is a 422 that says where to connect it. Any other connector is
    discovered under its own identity, as ever."""
    if not supports_identity(instance, SERVICE) and supports_identity(instance, USER_CONSENT):
        if via_gateway:
            raise IdentityUnavailable("the `user_consent` identity does not go through an MCP gateway")
        try:
            token = await consented_token(session, instance, principal.user_id, organisation.id)
        except AccountNotConnected as missing:
            raise IdentityUnavailable(str(missing)) from missing
        return await plugin_servers.connector_client(session, instance, user_token=token)
    if supports_identity(instance, SERVICE) or not supports_identity(instance, USER_EXCHANGE):
        return await connector_client(
            session, instance, lambda: _discovery_identity(organisation, principal, instance)
        )
    if via_gateway:
        raise IdentityUnavailable("the `user_exchange` identity does not go through an MCP gateway")
    user = await session.get(User, principal.user_id)
    acting = Acting(
        USER_EXCHANGE,
        user_id=principal.user_id,
        subject=(user.oidc_sub if user is not None else None) or principal.user_id,
        org_id=organisation.id,
    )
    return await plugin_servers.connector_client(
        session, instance, bearer=await exchanged_token(session, instance, acting)
    )


@router.post(
    "/orgs/{org}/connectors/{name}/discover",
    response_model=ConnectorDiscovery,
    operation_id="discoverConnectorOperations",
)
async def discover_operations(
    org: str,
    name: Name,
    session: Db,
    principal: Me,
    remove_unlisted: Annotated[bool, Query()] = False,
) -> ConnectorDiscovery:
    """Ask the server for its tools and derive the diff from them (ADR 0034).

    A NEW tool is born closed (`forbidden`): a server does not add a capability behind the
    administrator's back. A tool whose input schema DRIFTS is closed again: an `order_workstation`
    that suddenly accepts a quantity is no longer the operation that was opened. A tool the
    server no longer offers disappears, along with what the projects tightened on it. A connector
    discovered as a person keeps what that person's listing does not show (ADR 0288), unless
    `remove_unlisted` says the listing is the server's whole list; refused on a connector whose server
    lists per person (ADR 0288 §4)."""
    import httpx
    from tranibor_adapters.mcp import McpError
    from tranibor_core import utcnow
    from tranibor_core.redaction import redact
    from tranibor_core.secrets import SecretNotFound

    organisation = await organisation_by_slug(session, org)
    instance = await _instance(session, organisation, name)
    require_connector_manager(principal, org, instance.manager_groups)
    if remove_unlisted and lists_per_person(instance):
        # One person's listing of a server that lists per person is not the server's list (ADR 0285, 0288 §4).
        raise unprocessable(
            f"`{name}` lists its tools per person: one person's listing cannot say which tools are gone"
        )
    # ADR 0105, ADR 0149 §7: the route is judged before anything leaves; a refusal is a 409 and never
    # marks the connector `error` (the connector is fine, its route is not).
    try:
        route = await route_of(session, instance)
    except RouteRefusal as refused:
        raise route_problem(refused) from refused
    try:
        await enforce_connector_call(session, instance, polite=False, host=route.host)
    except PlatformNetworkRefused as refused:
        raise refusal_error(refused) from refused
    try:
        # The client is made under the allowlist too: a person-only connector first renews that person's token
        # at the source's authorization server, and a call with no policy in context is refused.
        async with egress_scope(session, organisation, "api", f"org-connector:{name}"):
            client: Any = await _discovery_client(
                session, organisation, principal, instance, route.via_gateway
            )
            list_tools_fn = getattr(client, "list_tools", None)
            if list_tools_fn is None:
                raise unprocessable(
                    f"`{instance.type}` does not discover its operations: its type declares them"
                )
            tools = await list_tools_fn()
        told = connector_view.server_info_of(getattr(client, "server", None))
        initialized = getattr(client, "server", None)
    except IdentityUnavailable as unavailable:
        # No token of the administrator to discover a person-only connector with: it is the person's
        # sign-in that is missing, not the connector that is down, so it is not marked `error`.
        raise unprocessable(
            f"`{name}` answers a person only and is discovered as you: {unavailable}"
        ) from unavailable
    except RouteRefusal as refused:
        # A lost assertion key; an outpost that is offline, that refused or that did not answer in time:
        # refused, and the connector is not `error`.
        raise route_problem(refused) from refused
    except (McpError, SecretNotFound, httpx.HTTPError) as failure:
        waits = await not_answered(session, instance, utcnow(), failure)
        # The response is an error, and the request would be rolled back with it: the connector's
        # state, however, must stay: the screen says why it is down. Nothing follows this commit.
        await session.commit()
        if waits:
            raise conflict(f"`{name}`: {instance.last_error}") from failure
        raise upstream(instance.name, redact(str(failure))[:500]) from failure
    listing = await apply_listing(
        session, organisation, instance, tools, told, remove_unlisted=remove_unlisted, initialized=initialized
    )
    await record_listing(session, principal, organisation, instance, listing)
    return listing.diff


# ───────────────────────────── what a project sees of it, and tightens ─────────────────────────────


def _name_here(ctx: ProjectCtx) -> Any:
    """What this project calls a connector, in SQL (`catalogue_rights.name_in`)."""
    return case(
        (
            OrgConnector.exclusive_project_id == ctx.id,
            func.coalesce(OrgConnector.serves_as, OrgConnector.name),
        ),
        else_=OrgConnector.name,
    )


def _open_operations(ctx: ProjectCtx) -> Any:
    """The operations of the organisation whose connector is on for this project (a connector limited
    to `selected_projects` is on only where a row says so; a reserved one is its own project's, ADR 0393),
    with the name the project calls it by: the rows a project may see, before its groups are read."""
    on_here = select(OrgConnectorProject.connector_id).where(OrgConnectorProject.project_id == ctx.id)
    # A member's space: a restricted connector is on there when it is available in spaces (ADR 0348 §6).
    selected_on = (
        OrgConnector.available_in_spaces.is_(True) if is_space(ctx.project) else OrgConnector.id.in_(on_here)
    )
    reserved_here = OrgConnector.exclusive_project_id == ctx.id
    # The organisation's instance a reserved one answers in place of, under its name, is not listed.
    answered_for = select(func.coalesce(OrgConnector.serves_as, OrgConnector.name)).where(reserved_here)
    return (
        select(ConnectorOperation, _name_here(ctx))
        .join(OrgConnector, OrgConnector.id == ConnectorOperation.connector_id)
        .where(
            ConnectorOperation.org_id == ctx.project.org_id,
            or_(
                reserved_here,
                and_(
                    not_reserved(),
                    OrgConnector.name.not_in(answered_for),
                    or_(OrgConnector.availability != SELECTED_PROJECTS, selected_on),
                ),
            ),
        )
    )


def _in_project_groups(ctx: ProjectCtx, operation: ConnectorOperation) -> bool:
    """No group: every project; otherwise the operation's groups must intersect the project's own."""
    project_groups = {str(g) for g in ((ctx.project.config or {}).get("groups") or [])}
    return not operation.groups or bool(project_groups & set(operation.groups))


async def _operation_dtos(
    ctx: ProjectCtx, session: AsyncSession, rows: list[Any]
) -> list[ProjectOperationDto]:
    """The organisation's policy of each row, this project's own, and the effective one; the project's
    policies are read for these rows only."""
    tightened_rows = (
        (
            await session.execute(
                select(ProjectOperationPolicy).where(
                    ProjectOperationPolicy.project_id == ctx.id,
                    ProjectOperationPolicy.operation_id.in_([operation.id for operation, _ in rows]),
                )
            )
        )
        .scalars()
        .all()
        if rows
        else []
    )
    tightened = {p.operation_id: p.policy for p in tightened_rows}
    narrowed_by = {p.operation_id: p.arguments for p in tightened_rows}
    added_by = {p.operation_id: p.approval_when for p in tightened_rows}
    return [
        ProjectOperationDto(
            connector=org_connector,
            operation=operation.name,
            access=operation.access,
            org_policy=operation.policy,
            project_policy=tightened.get(operation.id),
            effective_policy=stricter(operation.policy, tightened.get(operation.id)),
            description=operation.description,
            org_arguments=operation.arguments,
            project_arguments=narrowed_by.get(operation.id),
            org_approval_when=operation.approval_when,
            project_approval_when=added_by.get(operation.id),
        )
        for operation, org_connector in rows
    ]


@router.get(
    "/projects/{id}/operations",
    response_model=ProjectOperationPage,
    operation_id="listProjectOperations",
)
async def list_project_operations(
    ctx: ProjectCtx,
    session: Db,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    connector: Annotated[str | None, Query(max_length=64)] = None,
) -> ProjectOperationPage:
    """The operations open to this project, by connector then operation, one page at a time (ADR 0206),
    with the organisation's policy, its own, and the effective one. `q` matches a part of the connector
    or the operation name; `connector` keeps one connector.

    The connector being on for the project is read in the query. The operation's groups (a JSON list
    that must intersect the project's) are read on the rows the query returns, a batch at a time
    (`keyset_page`'s `keep`), until the page is full: a page never holds a row the project may not see."""
    query = _open_operations(ctx)
    if connector:
        query = query.where(_name_here(ctx) == connector)
    if q and q.strip():
        needle = q.strip()
        query = query.where(
            or_(
                _name_here(ctx).icontains(needle, autoescape=True),
                ConnectorOperation.name.icontains(needle, autoescape=True),
            )
        )

    async def in_project_groups(batch: list[Any]) -> list[Any]:
        return [row for row in batch if _in_project_groups(ctx, row[0])]

    window, meta = await keyset_page(
        session,
        query,
        sort=_name_here(ctx),
        tiebreak=ConnectorOperation.name,
        page=page,
        descending=False,
        keep=in_project_groups,
    )
    return ProjectOperationPage(items=await _operation_dtos(ctx, session, window), meta=meta)


@router.put(
    "/projects/{id}/operations/{connector}/{operation}",
    response_model=ProjectOperationDto,
    operation_id="tightenProjectOperation",
)
async def tighten_operation(
    ctx: ProjectCtx, connector: Name, operation: str, body: ProjectOperationPut, session: Db
) -> ProjectOperationDto:
    """A project TIGHTENS an operation; it never widens it (422)."""
    ctx.require(Permission.CONNECTOR_WRITE)
    visible = [
        row
        for row in (
            await session.execute(
                _open_operations(ctx).where(
                    _name_here(ctx) == connector, ConnectorOperation.name == operation
                )
            )
        ).all()
        if _in_project_groups(ctx, row[0])
    ]
    if not visible:
        raise not_found("Operation", f"{connector}/{operation}")
    actuelle = (await _operation_dtos(ctx, session, visible))[0]
    if RANK[body.policy] < RANK[actuelle.org_policy]:
        raise unprocessable(
            f"{connector}/{operation} is `{actuelle.org_policy}` in the organisation: a project can "
            f"only narrow it, not move it to `{body.policy}`"
        )
    instance = await connector_named(session, ctx.project, connector)
    assert instance is not None  # `visible` found its operation under this name
    op_row = (
        await session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
            )
        )
    ).scalar_one()
    if body.arguments is not None:
        refuse_constraint(operation, op_row.input_schema, body.arguments, f"{connector}.{operation}")
    if body.approval_when is not None:
        policy = human_floor(instance, operation, stricter(op_row.policy, body.policy))
        refuse_condition(
            operation, op_row.input_schema, body.approval_when, f"{connector}.{operation}", policy
        )
    resserre = (
        await session.execute(
            select(ProjectOperationPolicy).where(
                ProjectOperationPolicy.project_id == ctx.id, ProjectOperationPolicy.operation_id == op_row.id
            )
        )
    ).scalar_one_or_none()
    if resserre is None:
        resserre = ProjectOperationPolicy(
            org_id=ctx.project.org_id, project_id=ctx.id, operation_id=op_row.id, policy=body.policy
        )
        session.add(resserre)
    resserre.policy = body.policy
    resserre.arguments = body.arguments
    resserre.approval_when = body.approval_when
    await session.flush()
    await record(
        session,
        ctx.principal,
        "project.operation.tighten",
        org_id=ctx.project.org_id,
        target_type="connector_operation",
        target_id=op_row.id,
        connector=connector,
        operation=operation,
        policy=body.policy,
        arguments=body.arguments,
        approval_when=body.approval_when,
    )
    return ProjectOperationDto(
        connector=connector,
        operation=operation,
        access=op_row.access,
        org_policy=op_row.policy,
        project_policy=body.policy,
        effective_policy=stricter(op_row.policy, body.policy),
        description=op_row.description,
        org_arguments=op_row.arguments,
        project_arguments=body.arguments,
        org_approval_when=op_row.approval_when,
        project_approval_when=body.approval_when,
    )


@router.delete(
    "/projects/{id}/operations/{connector}/{operation}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="relaxProjectOperation",
)
async def relax_operation(ctx: ProjectCtx, connector: Name, operation: str, session: Db) -> Response:
    """Remove what the project tightened: the operation goes back to the organisation's policy."""
    ctx.require(Permission.CONNECTOR_WRITE)
    instance = await connector_named(session, ctx.project, connector)
    op_rows = (
        await session.execute(
            select(ProjectOperationPolicy)
            .join(ConnectorOperation, ConnectorOperation.id == ProjectOperationPolicy.operation_id)
            .where(
                ProjectOperationPolicy.project_id == ctx.id,
                ConnectorOperation.connector_id == (instance.id if instance else None),
                ConnectorOperation.name == operation,
            )
        )
    ).scalars()
    for op_row in op_rows:
        await session.delete(op_row)
        # What was removed, as `project.operation.tighten` had written it: a loosened rule is the change an
        # auditor looks for first. Nothing tightened, nothing written.
        await record(
            session,
            ctx.principal,
            "project.operation.relax",
            org_id=ctx.project.org_id,
            target_type="connector_operation",
            target_id=op_row.operation_id,
            connector=connector,
            operation=operation,
            policy=op_row.policy,
            arguments=op_row.arguments,
            approval_when=op_row.approval_when,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ───────────────────── enabling an organisation connector for a project (ADR 0074) ─────────────────────


def _on_for_all(connector: str, org: str) -> str:
    return f"`{connector}` is on for every project of {org}: its administrator restricts it first"


async def _owners_may_not(session: AsyncSession, ctx: ProjectCtx) -> str | None:
    """Why this caller may not turn a connector ON: the organisation keeps that to its administrators
    (`connectors_enabling`, ADR 0393) and they are not one."""
    if ctx.principal.can(Permission.TOOLS_GRANT, ctx.org_slug):
        return None
    organisation = await session.get(Organization, ctx.project.org_id)
    if connectors_enabling_of(organisation.settings if organisation else None) != ADMINISTRATORS:
        return None
    return f"only an administrator of {ctx.org_slug} turns connectors on for its projects"


async def _project_dto(
    session: AsyncSession, ctx: ProjectCtx, connector: OrgConnector
) -> ProjectOrgConnectorDto:
    decision = decide(ctx.principal, ctx.org_slug, CatalogueAction.ENABLE, project_slug=ctx.slug)
    reserved = connector.exclusive_project_id is not None
    toggle = decision.allowed and connector.availability == SELECTED_PROJECTS and not reserved
    reason = decision.reason
    if decision.allowed and not toggle:
        reason = (
            f"`{connector.name}` is reserved to this project"
            if reserved
            else _on_for_all(connector.name, ctx.org_slug)
        )
    if toggle and (refusal := await _owners_may_not(session, ctx)):
        toggle, reason = False, refusal
    return ProjectOrgConnectorDto(
        name=connector.name,
        kind=connector.kind,
        type=connector.type,
        availability=connector.availability,
        enabled=await connector_enabled_for(session, connector, ctx.project),
        can_toggle=toggle,
        cannot_reason=None if toggle else reason,
    )


@router.get(
    "/projects/{id}/org-connectors",
    response_model=ProjectOrgConnectorPage,
    operation_id="listProjectOrgConnectors",
)
async def list_project_org_connectors(
    ctx: ProjectCtx,
    session: Db,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str | None, Query(max_length=32)] = None,
) -> ProjectOrgConnectorPage:
    """The organisation's connectors by name, one page at a time (ADR 0206), and whether each is on for
    this project. Its members can read it. `q` matches a part of the name; `kind` keeps one capability."""
    query = select(OrgConnector).where(
        OrgConnector.org_id == ctx.project.org_id,
        or_(not_reserved(), OrgConnector.exclusive_project_id == ctx.id),  # ADR 0393
    )
    if q and q.strip():
        query = query.where(OrgConnector.name.icontains(q.strip(), autoescape=True))
    if kind:
        query = query.where(OrgConnector.kind == kind)
    rows, meta = await keyset_page(
        session, query, sort=OrgConnector.name, tiebreak=OrgConnector.id, page=page, descending=False
    )
    return ProjectOrgConnectorPage(items=[await _project_dto(session, ctx, row) for row in rows], meta=meta)


async def _selected(ctx: ProjectCtx, session: Db, connector: str) -> OrgConnector:
    decision = decide(ctx.principal, ctx.org_slug, CatalogueAction.ENABLE, project_slug=ctx.slug)
    if not decision.allowed:
        raise forbidden(decision.reason or "refused")
    row = (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == ctx.project.org_id, OrgConnector.name == connector
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise not_found("Connector", connector)
    if not serves(row, ctx.project):  # to anyone, an administrator included (ADR 0393)
        raise exclusive_refusal(connector)
    if row.availability != SELECTED_PROJECTS:
        raise conflict(_on_for_all(connector, ctx.org_slug))
    if is_space(ctx.project):
        # ADR 0348 §6: a row for a member's space is read by nothing; the organisation's flag decides.
        raise conflict(
            f"a member's space reaches `{connector}` when the administrator of {ctx.org_slug} makes it "
            "available in spaces (`available_in_spaces`), not by turning it on for one space"
        )
    return row


@router.put(
    "/projects/{id}/org-connectors/{connector}/enablement",
    response_model=ProjectOrgConnectorDto,
    operation_id="enableOrgConnector",
)
async def enable_org_connector(ctx: ProjectCtx, connector: Name, session: Db) -> ProjectOrgConnectorDto:
    """Turn an organisation connector on for this project (idempotent). Its owner or an administrator."""
    row = await _selected(ctx, session, connector)
    if refusal := await _owners_may_not(session, ctx):
        raise forbidden(refusal)
    if not await connector_enabled_for(session, row, ctx.project):
        session.add(
            OrgConnectorProject(
                org_id=ctx.project.org_id,
                connector_id=row.id,
                project_id=ctx.id,
                enabled_by=ctx.principal.email,
            )
        )
        await session.flush()
        await record(
            session,
            ctx.principal,
            "org.connector.enable",
            org_id=ctx.project.org_id,
            target_type="org_connector",
            target_id=row.id,
            connector=connector,
            project=ctx.slug,
        )
    return await _project_dto(session, ctx, row)


@router.delete(
    "/projects/{id}/org-connectors/{connector}/enablement",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="disableOrgConnector",
)
async def disable_org_connector(ctx: ProjectCtx, connector: Name, session: Db) -> Response:
    """Turn it off for this project; turning off one that was not on is a no-op."""
    row = await _selected(ctx, session, connector)
    existing = (
        await session.execute(
            select(OrgConnectorProject).where(
                OrgConnectorProject.connector_id == row.id, OrgConnectorProject.project_id == ctx.id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        await session.delete(existing)
        await record(
            session,
            ctx.principal,
            "org.connector.disable",
            org_id=ctx.project.org_id,
            target_type="org_connector",
            target_id=row.id,
            connector=connector,
            project=ctx.slug,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def operation_dto(operation: ConnectorOperation, instance: OrgConnector | None = None) -> OperationDto:
    """An operation as the organisation reads it, with the definition its server changed to and how it differs
    from the one in force (ADR 0254 §3). `instance`, its connector: a plugin server's operation says the
    `timeout_s` it declares (#2501)."""
    from tranibor_core.argument_grants import properties_named

    dto = OperationDto.model_validate(operation)
    if instance is not None and instance.plugin_server is not None:
        declared = (instance.plugin_server.get("operations") or {}).get(operation.name) or {}
        dto.timeout_s = declared.get("timeout_s") if isinstance(declared.get("timeout_s"), int) else None
    held = operation.pending_definition
    if held is None:
        dto.pending_definition = None
        return dto
    definition: dict[str, Any] = held["definition"]
    changed = changed_parts(operation)
    declared = set((definition.get("inputSchema") or {}).get("properties") or {})
    orphaned = sorted(properties_named(operation.arguments) - declared) if operation.arguments else []
    dto.pending_definition = HeldDefinition(
        definition_digest=held["definition_digest"],
        definition=definition,
        access=held["access"],
        effects=list(held.get("effects") or []),
        changed=changed,
        orphaned_arguments=orphaned,
    )
    return dto


def _accept_definition(operation: ConnectorOperation, body: OperationPatch, where: str) -> None:
    """A person accepts the definition its server changed the tool to by naming its digest, and must to
    reopen the operation (ADR 0254 §3): reopening without it, or naming another, is a 409 that says which is
    held. An argument constraint that names an argument the new schema no longer declares is refused (422)
    until it is changed, in this same request or before. The held definition then comes into force: the
    schema the broker checks, the description the model reads, and the access and effects the server
    suggests, unless a person set them."""
    from tranibor_adapters.mcp import schema_digest

    held = operation.pending_definition
    if held is None:
        if body.definition_digest not in (None, operation.definition_digest):
            raise conflict(f"{where}: `{body.definition_digest}` is not the definition in force")
        return
    if body.definition_digest is None and body.policy in (None, "forbidden"):
        return  # neither reopened nor accepted: the operation stays closed, the definition held
    if body.definition_digest != held.get("definition_digest"):
        raise conflict(
            f"{where}: its server changed the tool; reopening it accepts the held definition"
            f" `{held.get('definition_digest')}` by naming it in `definition_digest`",
            extra={"code": "definition_held", "definition_digest": held.get("definition_digest")},
        )
    definition = held["definition"]
    constraint = body.arguments if "arguments" in body.model_fields_set else operation.arguments
    if constraint is not None:
        refuse_constraint(operation.name, definition["inputSchema"], constraint, where.replace("/", "."))
    operation.input_schema = definition["inputSchema"]
    operation.schema_digest = schema_digest(definition["inputSchema"])
    operation.description = definition["description"] or operation.description
    if not operation.access_set_by_person:
        operation.access, operation.effects = str(held["access"]), list(held.get("effects") or [])
    operation.definition_digest, operation.definition = held["definition_digest"], definition
    operation.pending_definition = None


#: The effects only a write may have (ADR 0253 §1): a read removes nothing and reaches nobody.
WRITE_ONLY_EFFECTS = frozenset({"destructive", "external"})
#: How fresh the authentication must be to turn a write into a read, which opens it to sessions and
#: conversations (ADR 0253 §2), in minutes: the default of an approval's step-up.
READ_STEP_UP_MINUTES = 10


def _classify(
    instance: OrgConnector, op_row: ConnectorOperation, where: str, body: Any, principal: Any
) -> None:
    """The organisation sets an operation's access and effects (ADR 0253 §2), each level only adding: a
    plugin's or a type's declaration is a floor it never lowers. Turning a write into a read asks for a fresh
    authentication. Once set, a discovery never overwrites them."""
    from ..freshness import require_fresh_authentication

    declared = declared_operation(instance, op_row.name)
    access = body.access if body.access is not None else op_row.access
    effects = set(body.effects if "effects" in body.model_fields_set and body.effects is not None else [])
    if "effects" not in body.model_fields_set:
        effects = set(op_row.effects or [])
    if declared is not None:
        if declared.access == "write" and access == "read":
            raise unprocessable(
                f"{where} is declared a write by its plugin or its type: it cannot become a read"
            )
        missing = set(declared.effects) - effects
        if missing:
            raise unprocessable(f"{where} declares {sorted(missing)}: a declared effect is not removed")
    if access == "read" and effects & WRITE_ONLY_EFFECTS:
        raise unprocessable(f"{where}: {sorted(effects & WRITE_ONLY_EFFECTS)} only a write may have")
    if op_row.access == "write" and access == "read":
        require_fresh_authentication(principal, READ_STEP_UP_MINUTES, gesture="turning a write into a read")
    op_row.access, op_row.effects, op_row.access_set_by_person = access, sorted(effects), True
