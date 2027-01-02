# SPDX-License-Identifier: Apache-2.0
"""Projects: creation, configuration, provisioning (SSE), suspension."""

from __future__ import annotations

from typing import Annotated, Any, Final

from fastapi import APIRouter, Path, Query, Request, status
from sqlalchemy import func, or_, select
from tranibor_contracts import EventType, Role, wire
from tranibor_core import utcnow
from tranibor_core.agent_completeness import ORG_SETTING as COMPLETE_AGENTS_SETTING
from tranibor_core.agent_completeness import org_requires_complete
from tranibor_core.app_settings import (
    APP_PAGES_SETTING,
    APPS_TRANSCRIPTION_MODEL_SETTING,
    app_pages_of,
    apps_transcription_model_of,
)
from tranibor_core.artifact_pages import ORG_SETTING as ARTIFACT_PAGES_SETTING
from tranibor_core.artifact_pages import artifact_pages_of
from tranibor_core.artifact_records_setting import ORG_SETTING as ARTIFACT_RECORDS_SETTING
from tranibor_core.artifact_records_setting import records_enabled_of
from tranibor_core.artifact_sharing import ORG_SETTING as ARTIFACT_SHARING_SETTING
from tranibor_core.artifact_sharing import artifact_sharing_of
from tranibor_core.automations_setting import ORG_SETTING as AUTOMATIONS_SETTING
from tranibor_core.automations_setting import automations_of
from tranibor_core.code_sessions_setting import BUDGET_SETTING as CODE_SESSION_BUDGET_SETTING
from tranibor_core.code_sessions_setting import MAX_HOURS_SETTING as CODE_SESSION_HOURS_SETTING
from tranibor_core.code_sessions_setting import ORG_SETTING as CODE_SESSIONS_SETTING
from tranibor_core.code_sessions_setting import (
    code_session_budget_usd_of,
    code_session_max_hours_of,
    code_sessions_of,
)
from tranibor_core.data_classes import DATA_CLASSES
from tranibor_core.mcp_writes_setting import ORG_SETTING as MCP_WRITES_SETTING
from tranibor_core.mcp_writes_setting import mcp_writes_per_day_of
from tranibor_core.memory_scope import MEMORY_KEY_SETTING, memory_key
from tranibor_core.plugins.app_personal import SETTING as PERSONAL_APPS_SETTING
from tranibor_core.plugins.app_personal import personal_apps_of
from tranibor_core.project_creation import ORG_SETTING as PROJECT_CREATION_SETTING
from tranibor_core.project_creation import project_creation_of
from tranibor_core.project_subscriptions_switch import ORG_SETTING as PROJECT_SUBSCRIPTIONS_SETTING
from tranibor_core.project_subscriptions_switch import org_project_subscriptions
from tranibor_core.start_workflows import ORG_SETTING as START_WORKFLOWS_SETTING
from tranibor_core.start_workflows import start_workflows_of
from tranibor_core.temporal_connection import organisation_scope
from tranibor_core.tool_scripts_switch import ORG_SETTING as TOOL_SCRIPTS_SETTING
from tranibor_core.tool_scripts_switch import org_tool_scripts

from ..audit import record
from ..db.models import Membership, Organization, OrgSlugAlias, Project, User
from ..db.org_aliases import aliases_by_org, aliases_of, holder_of_slug, keep_old_slug, release
from ..db.session import ALL_ORGS, limit_to_organisations, release_connection
from ..deps import Db, Me, Pagination, ProjectCtx, SpaceCapableProjectCtx, require_platform_admin
from ..display_currency import CURRENCY_SETTING, ISO_4217, LEDGER_CURRENCIES, RATE_DATE_SETTING, RATE_SETTING
from ..display_currency import read as read_display_currency
from ..edition import is_enterprise
from ..errors import conflict, forbidden, not_found, unprocessable
from ..freshness import require_fresh_authentication
from ..keyset import keyset_page
from ..rbac import Permission
from ..schemas import (
    OrgCreate,
    OrgDto,
    OrgPage,
    OrgUpdate,
    ProjectCreate,
    ProjectDto,
    ProjectEraseRequest,
    ProjectErasure,
    ProjectPage,
    ProjectUpdate,
    ProvisionRequest,
    ProvisionStatus,
    ProvisionStep,
)
from ..services import first_pass_merge_rates, notice_routes, persist_event, project_dto
from ..services.catalogue_rights import CONNECTORS_ENABLING_SETTING, connectors_enabling_of
from ..services.connector_discovery import ORG_SETTING
from ..services.default_responsible import refuse_tech_lead, rule_of
from ..services.organisations import organisation_by_slug
from ..services.project_creation import create_project_as
from ..services.project_erasure import erase_project
from ..services.projects import config_revision
from ..services.spaces import ensure_for_membership, listed
from ..services.work_item_dependencies import detach_from_other_projects
from ..sse import EventStream
from ..temporal import (
    former_provisioning_id,
    get_temporal,
    provisioning_id,
    workflow_of_project,
)

router = APIRouter(tags=["projects"])


@router.get("/orgs", response_model=OrgPage, operation_id="listOrgs")
async def list_orgs(
    session: Db,
    principal: Me,
    page: Pagination,
    q: Annotated[str | None, Query(max_length=200)] = None,
    slug: Annotated[str | None, Query(max_length=64)] = None,
) -> OrgPage:
    """The caller's organisations, by slug, one page at a time (ADR 0206), with their role.

    `q` matches a substring of the slug, the name or a former slug (what the console's switcher types);
    `slug` keeps the one organisation that has that slug, current or former (what a client holding a
    remembered slug asks, to read that organisation's currency or settings whatever page it is on).
    """
    slugs = set(principal.org_roles) | {key.split("/", 1)[0] for key in principal.project_roles}
    query = select(Organization).where(Organization.slug.in_(slugs))
    if slug:
        former = select(OrgSlugAlias.org_id).where(OrgSlugAlias.alias == slug)
        query = query.where(or_(Organization.slug == slug, Organization.id.in_(former)))
    if q and q.strip():
        needle = q.strip()
        former = select(OrgSlugAlias.org_id).where(OrgSlugAlias.alias.icontains(needle, autoescape=True))
        query = query.where(
            or_(
                Organization.slug.icontains(needle, autoescape=True),
                Organization.name.icontains(needle, autoescape=True),
                Organization.id.in_(former),
            )
        )
    rows, meta = await keyset_page(
        session, query, sort=Organization.slug, tiebreak=Organization.id, page=page, descending=False
    )
    aliases = await aliases_by_org(session, [o.id for o in rows])
    return OrgPage(
        items=[
            OrgDto(
                slug=o.slug,
                name=o.name,
                role=principal.org_roles.get(o.slug),
                **_display_fields(o),
                aliases=aliases[o.id],
                tool_scripts=org_tool_scripts(o.settings),
                complete_agents="required" if org_requires_complete(o.settings) else None,
                start_workflows=start_workflows_of(o.settings),
            )
            for o in rows
        ],
        meta=meta,
    )


@router.post("/orgs", response_model=OrgDto, status_code=status.HTTP_201_CREATED, operation_id="createOrg")
async def create_org(body: OrgCreate, session: Db, principal: Me) -> OrgDto:
    """Create an organisation; the caller becomes its administrator.

    Reserved to whoever already administers an organisation. The very first one comes from the bootstrap
    (`TRANIBOR_BOOTSTRAP_ORG`): before 2026-09-24, no route, no command and
    no screen could create one. The default plugins and the house assistant are installed after the
    answer, in the background (`services/org_setup.py`).
    """
    # Creating an organisation is an INSTANCE gesture: it takes administering the instance, not one
    # organisation among others.
    await require_platform_admin(session, principal)
    # Creating an organisation is an INSTANCE gesture, and the right has just been established: the
    # rest of the request sees the instance. Bounded to the caller's existing organisations, the session saw
    # neither the real count of organisations, nor a slug already taken elsewhere (duplicate → 500), and
    # the trace of the new organisation was refused by the RLS of `audit_log` (500 in 0.10.0).
    await limit_to_organisations(session, ALL_ORGS)
    if not is_enterprise():
        # The community edition is single-organisation (ADR 0024). This is not an arbitrary
        # cap: multi-tenancy is not finished here — thirteen tables remain outside RLS —
        # and an installation with a single organisation is exposed to none of those leaks,
        # because there is nothing to cross. The enterprise edition unlocks it AND finishes it.
        already = (await session.execute(select(func.count()).select_from(Organization))).scalar_one()
        if already:
            raise conflict(
                "the community edition holds a single organisation. Several organisations, and the "
                "isolation between them, are the enterprise edition (docs/adr/0024-two-editions.md)."
            )
    if await holder_of_slug(session, body.slug) is not None:  # a current slug, or a former one (ADR 0090)
        raise conflict(f"organisation `{body.slug}` already exists")
    if any(
        memory_key(other) == body.slug for other in (await session.execute(select(Organization))).scalars()
    ):
        raise conflict(f"organisation `{body.slug}` already exists")  # a renamed organisation's memory key
    org = Organization(slug=body.slug, name=body.name)
    session.add(org)
    await session.flush()
    session.add(Membership(user_id=principal.user_id, org_id=org.id, role=str(Role.ORG_ADMIN)))
    await session.flush()
    # Its creator's space comes with the membership, in the same transaction (ADR 0348 §3).
    creator = await session.get(User, principal.user_id) if principal.user_id else None
    if creator is not None:
        await ensure_for_membership(session, org, creator)
    await record(
        session, principal, "org.create", org_id=org.id, target_type="org", target_id=org.id, slug=body.slug
    )
    # The deployment's default plugins (ADR 0093 §5) and the house assistant (ADR 0236): a new organisation
    # gets them as the others did at start-up, AFTER this answer (OR-1204-18). Installed here, twenty-five
    # plugins held the request for three minutes with nothing on screen.
    from ..services import org_setup

    org_setup.schedule(session, org.id)
    return OrgDto(slug=org.slug, name=org.name, role=Role.ORG_ADMIN, **_display_fields(org))


#: Where an organisation keeps its console's language (ADR 0241), in `organizations.settings`.
LANGUAGE_SETTING = "language"
DISCOVERY_SETTING = ORG_SETTING


def moneta(organisation: Organization) -> str:
    """The organisation's currency (S29-03, ADR 0214): its `currency` setting, EUR when it has none."""
    return read_display_currency(organisation.settings).code


def _display_fields(organisation: Organization) -> dict[str, Any]:
    """The organisation's display currency and, for a non-ledger one, the rate it declared (ADR 0214)."""
    display = read_display_currency(organisation.settings)
    language = (organisation.settings or {}).get(LANGUAGE_SETTING)
    return {
        "currency": display.code,
        "fx_rate": display.rate,
        "fx_rate_set_on": display.set_on,
        "language": language if language in ("en", "fr") else None,
        "connector_discovery_interval_s": (organisation.settings or {}).get(DISCOVERY_SETTING),
        "project_subscriptions": org_project_subscriptions(organisation.settings),
        "artifacts_sharing": artifact_sharing_of(organisation.settings),
        "artifacts_pages": artifact_pages_of(organisation.settings),
        "app_pages": app_pages_of(organisation.settings),
        "apps_transcription_model": apps_transcription_model_of(organisation.settings),
        "artifacts_records": "on" if records_enabled_of(organisation.settings) else "off",
        "automations": automations_of(organisation.settings),
        "code_sessions": code_sessions_of(organisation.settings),
        "code_session_budget_usd": code_session_budget_usd_of(organisation.settings),
        "code_session_max_hours": code_session_max_hours_of(organisation.settings),
        "project_creation": project_creation_of(organisation.settings),
        "personal_apps": personal_apps_of(organisation.settings),
        "connectors_enabling": connectors_enabling_of(organisation.settings),
        "mcp_writes_per_day": mcp_writes_per_day_of(organisation.settings),
    }


def _display_currency_change(settings: dict[str, Any] | None, body: OrgUpdate) -> dict[str, Any]:
    """The settings keys a currency change sets, or a 422 saying why it cannot be made (ADR 0214).

    Nothing in the request: no key. A code must be an ISO 4217 one. EUR and USD come from the ledger and
    take no rate; any other code needs the rate the organisation declares, in the same request, since
    spend is measured in USD and there is no default: a rate declared for another currency is never
    carried over. Declaring a rate stamps its date; the same code with no new rate keeps both."""
    if body.currency is None and body.fx_rate is None:
        return {}
    current = read_display_currency(settings)
    code = body.currency or current.code
    if code not in ISO_4217:
        raise unprocessable(f"`{code}` is not an ISO 4217 currency code")
    rate, set_on = body.fx_rate, utcnow().date().isoformat()
    if code in LEDGER_CURRENCIES:
        if rate is not None:
            raise unprocessable(f"{code} is read from the ledger and takes no declared rate")
        return {CURRENCY_SETTING: code, RATE_SETTING: None, RATE_DATE_SETTING: None}
    if rate is None and code == current.code:
        rate, set_on = current.rate, current.set_on.isoformat() if current.set_on else set_on
    if rate is None:
        raise unprocessable(
            f"{code} needs `fx_rate`, the units of {code} per 1 USD the organisation declares: "
            "spend is measured in USD and there is no default rate"
        )
    return {CURRENCY_SETTING: code, RATE_SETTING: rate, RATE_DATE_SETTING: set_on}


def _audited(organisation: Organization) -> dict[str, Any]:
    """What `org.update` records before and after the change."""
    return {
        "slug": organisation.slug,
        "name": organisation.name,
        "currency": moneta(organisation),
        "fx_rate": read_display_currency(organisation.settings).rate,
        "tool_scripts": org_tool_scripts(organisation.settings),
        "complete_agents": "required" if org_requires_complete(organisation.settings) else None,
        "start_workflows": start_workflows_of(organisation.settings),
        "language": (organisation.settings or {}).get(LANGUAGE_SETTING),
        "connector_discovery_interval_s": (organisation.settings or {}).get(DISCOVERY_SETTING),
        "project_subscriptions": org_project_subscriptions(organisation.settings),
        "artifacts_sharing": artifact_sharing_of(organisation.settings),
        "artifacts_pages": artifact_pages_of(organisation.settings),
        "app_pages": app_pages_of(organisation.settings),
        "apps_transcription_model": apps_transcription_model_of(organisation.settings),
        "artifacts_records": "on" if records_enabled_of(organisation.settings) else "off",
        "automations": automations_of(organisation.settings),
        "code_sessions": code_sessions_of(organisation.settings),
        "code_session_budget_usd": code_session_budget_usd_of(organisation.settings),
        "code_session_max_hours": code_session_max_hours_of(organisation.settings),
        "project_creation": project_creation_of(organisation.settings),
        "personal_apps": personal_apps_of(organisation.settings),
        "connectors_enabling": connectors_enabling_of(organisation.settings),
        "mcp_writes_per_day": mcp_writes_per_day_of(organisation.settings),
    }


#: The switches of an organisation that its org_admin alone changes, with the sentence of the refusal.
_ADMIN_SWITCHES: Final = {
    "tool_scripts": "the tool scripts of {org} are switched by its org_admin",
    "complete_agents": "whether {org} requires complete agents is its org_admin's choice",
    "start_workflows": "who may start a workflow from a discussion in {org} is its org_admin's choice",
    "project_creation": "who creates a project in {org} is its org_admin's choice",
    "mcp_writes_per_day": "how much an assistant writes a day in {org} is its org_admin's choice",
    "personal_apps": "whether the members of {org} install apps with their own account is its org_admin's "
    "choice",
    "connectors_enabling": "who turns connectors on in {org} is its org_admin's choice",
    "connector_discovery_interval_s": "how often the connectors of {org} are discovered is its org_admin's "
    "choice",
    "project_subscriptions": "whether a person's own subscription serves {org}'s projects is its org_admin's "
    "choice",
    "artifacts_sharing": "what the members of {org} share of their artifacts is its org_admin's choice",
    "artifacts_pages": "whether a page a model wrote runs in {org} is its org_admin's choice",
    "app_pages": "whether the pages of apps open in {org} is its org_admin's choice",
    "apps_transcription_model": "which model writes down what is said in the apps of {org} is its "
    "org_admin's choice",
    "artifacts_records": "whether a page reaches its records in {org} is its org_admin's choice",
    "automations": "whether the recipes of {org}'s members may call tools is its org_admin's choice",
    **dict.fromkeys(
        ("code_sessions", "code_session_budget_usd", "code_session_max_hours"),
        "whether {org}'s people may open code sessions, and their limits, is its org_admin's choice",
    ),
}


def _refuse_admin_switches(org: str, body: OrgUpdate) -> None:
    """The organisation's switches are its org_admin's alone, like its policy ceiling: tool scripts
    (S57-05b), complete agents (S60-05, ADR 0127), who starts workflows from a discussion (S63-60), what
    its members share of their artifacts (S95-05, ADR 0295 §10), whether pages run (S95-15, ADR 0301),
    whether they reach their records (S97-09e, ADR 0314 §6) and whether a recipe may name tools (S102-10,
    ADR 0334 §8)."""
    for field, refusal in _ADMIN_SWITCHES.items():
        if field in body.model_fields_set:
            raise forbidden(refusal.format(org=org))


@router.patch("/orgs/{org}", response_model=OrgDto, operation_id="updateOrg")
async def update_org(org: str, body: OrgUpdate, session: Db, principal: Me) -> OrgDto:
    """Renames an organisation. Its NAME, its administrator changes. Its SLUG, only the platform
    administrator: it is in every console URL, every MCP door address (`/mcp/projects/<org>:<project>`),
    every qualified id (`<org>:<project>`) and the IdP's group names (`tranibor:<org>:<group>`), so
    changing it is an instance gesture.

    Global memories (S40-11) follow: their tenant is `org:<memory key>`, and the key is the slug the
    organisation had when its slug first changed (`settings["memory_key"]`, set once, never
    overwritten), so a rename never orphans them.

    Projects, memberships, tokens and everything that depends on them follow: they hold the
    organisation by its id, not its slug (ADR 0090). Addresses already copied elsewhere and IdP groups
    that name the old slug keep working: the old slug becomes an ALIAS of the organisation
    (`Org.aliases`), resolved by URLs (`/orgs/<alias>/…`, `/a2a/orgs/<alias>`), MCP addresses and
    qualified ids (`resolve_project`), the IdP group mapping, the bootstrap and the payloads waiting in
    a workflow (`session_scope`). A slug that is taken, or an alias of ANOTHER organisation, is refused
    (409); the platform administrator releases an alias with `DELETE /orgs/{org}/aliases/{alias}`.

    `tool_scripts` (S57-05b, ADR 0122 §6) switches tool scripts on (`enabled`) or off (`disabled`) for
    every run of the organisation, or back to the deployment's default (`null`); its administrator only.
    The ceiling and each project's policy still decide past it, and the deployment's brake wins over it.
    """
    is_admin = principal.org_roles.get(org) == Role.ORG_ADMIN
    # Whether the organisation's runs may be offered tool scripts (S57-05b) is its administrator's
    # choice alone, like its policy ceiling: a platform administrator who is not one is refused, before
    # anything else of the request is applied.
    if not is_admin:
        _refuse_admin_switches(org, body)
    if not is_admin:
        # A platform administrator (granted by an edition plugin) renames an organisation they are
        # not a member of. The instance right is checked BEFORE the lookup: under PostgreSQL RLS, a
        # lookup bounded to the caller's organisations would not see the row (404).
        await require_platform_admin(session, principal)
        await limit_to_organisations(session, ALL_ORGS)
    organisation = await organisation_by_slug(session, org)
    org_before = _audited(organisation)
    display_change = _display_currency_change(organisation.settings, body)  # refused before anything changes
    if body.slug is not None and body.slug != organisation.slug:
        await require_platform_admin(session, principal)
        # The RLS compares SLUGS (`slug = ANY(choregos_current_orgs())`): bounded to the old one, the
        # transaction would no longer see the row it renames, and the update would be refused. The
        # instance right has just been established: the rest of the request sees the instance.
        await limit_to_organisations(session, ALL_ORGS)
        # A slug is unique across current slugs AND aliases: another organisation's old address is
        # not free (ADR 0090). An organisation may take back one of its own former slugs.
        holder = await holder_of_slug(session, body.slug)
        if holder is not None and holder != organisation.id:
            raise conflict(f"`{body.slug}` is already taken, or is a former slug of another organisation")
        # A slug another organisation keeps as its memory key is not free either: two organisations
        # would share one memory tenant.
        for other in (await session.execute(select(Organization))).scalars():
            if other.id != organisation.id and memory_key(other) == body.slug:
                raise conflict(f"organisation `{body.slug}` already exists")
        # The first rename pins the memory key to the old slug; a later rename keeps the first.
        if not (organisation.settings or {}).get(MEMORY_KEY_SETTING):
            organisation.settings = {
                **(organisation.settings or {}),
                MEMORY_KEY_SETTING: organisation.slug,
            }
        former_slug = organisation.slug
        organisation.slug = body.slug
        await session.flush()
        # The old slug stays an address of the organisation (ADR 0090), and the copy of the slug the
        # project configuration holds (`ProjectConfig.org`) is rewritten with it.
        await keep_old_slug(session, organisation, former_slug, principal.email)
        for project_row in (
            await session.execute(select(Project).where(Project.org_id == organisation.id))
        ).scalars():
            if (project_row.config or {}).get("org") == former_slug:
                project_row.config = {**project_row.config, "org": body.slug}
    if body.name is not None:
        organisation.name = body.name
    organisation.settings = {**(organisation.settings or {}), **display_change}
    # `null` takes the organisation back to no choice: the key is removed, so the orchestrator reads none
    # (`tranibor_core.tool_scripts_switch`), and nor does publication (`tranibor_core.agent_completeness`).
    for field, key in (
        ("tool_scripts", TOOL_SCRIPTS_SETTING),
        ("complete_agents", COMPLETE_AGENTS_SETTING),
        ("start_workflows", START_WORKFLOWS_SETTING),
        ("project_creation", PROJECT_CREATION_SETTING),
        ("personal_apps", PERSONAL_APPS_SETTING),
        ("connectors_enabling", CONNECTORS_ENABLING_SETTING),
        ("mcp_writes_per_day", MCP_WRITES_SETTING),
        ("language", LANGUAGE_SETTING),
        ("connector_discovery_interval_s", DISCOVERY_SETTING),
        ("project_subscriptions", PROJECT_SUBSCRIPTIONS_SETTING),
        ("artifacts_sharing", ARTIFACT_SHARING_SETTING),
        ("artifacts_pages", ARTIFACT_PAGES_SETTING),
        ("app_pages", APP_PAGES_SETTING),
        ("apps_transcription_model", APPS_TRANSCRIPTION_MODEL_SETTING),
        ("artifacts_records", ARTIFACT_RECORDS_SETTING),
        ("automations", AUTOMATIONS_SETTING),
        ("code_sessions", CODE_SESSIONS_SETTING),
        ("code_session_budget_usd", CODE_SESSION_BUDGET_SETTING),
        ("code_session_max_hours", CODE_SESSION_HOURS_SETTING),
    ):
        if field in body.model_fields_set:
            settings = {k: v for k, v in (organisation.settings or {}).items() if k != key}
            if (choice := getattr(body, field)) is not None:
                settings[key] = choice
            organisation.settings = settings
    await session.flush()
    org_after = _audited(organisation)
    await record(
        session,
        principal,
        "org.update",
        org_id=organisation.id,
        target_type="org",
        target_id=organisation.id,
        before=org_before,
        after=org_after,
    )
    return OrgDto(
        slug=organisation.slug,
        name=organisation.name,
        role=Role.ORG_ADMIN if is_admin else None,  # a non-member platform admin has no role here
        **_display_fields(organisation),
        aliases=await aliases_of(session, organisation.id),
        tool_scripts=org_tool_scripts(organisation.settings),
        complete_agents="required" if org_requires_complete(organisation.settings) else None,
        start_workflows=start_workflows_of(organisation.settings),
    )


@router.delete(
    "/orgs/{org}/aliases/{alias}", status_code=status.HTTP_204_NO_CONTENT, operation_id="releaseOrgAlias"
)
async def release_org_alias(org: str, alias: str, session: Db, principal: Me) -> None:
    """Free a former slug of the organisation, so another organisation may take it (ADR 0090).

    The platform administrator's gesture, like the rename: it is the one that breaks the old addresses
    and the IdP group names that still name the alias.
    """
    await require_platform_admin(session, principal)
    await limit_to_organisations(session, ALL_ORGS)
    organisation = await organisation_by_slug(session, org)
    if not await release(session, organisation.id, alias):
        raise not_found("Alias", alias)
    await record(
        session, principal, "org.alias.release", org_id=organisation.id, target_type="org",
        target_id=organisation.id, alias=alias,
    )  # fmt: skip


@router.get("/orgs/{org}/projects", response_model=ProjectPage, operation_id="listProjects")
async def list_projects(org: str, session: Db, principal: Me, page: Pagination) -> ProjectPage:
    organization = await organisation_by_slug(session, org)
    query = select(Project).where(Project.org_id == organization.id, listed())
    if not principal.can(Permission.PROJECT_READ, org):
        # No right at the organisation: only the projects where a role of their own grants the read.
        # `project_roles` is keyed `org/slug`, so the candidates are known without reading the table.
        granted = [
            key.partition("/")[2]
            for key in principal.project_roles
            if key.startswith(f"{org}/")
            and principal.can(Permission.PROJECT_READ, org, key.partition("/")[2])
        ]
        query = query.where(Project.slug.in_(granted))
    window, meta = await keyset_page(
        session, query, sort=Project.slug, tiebreak=Project.id, page=page, descending=False
    )
    rates = await first_pass_merge_rates(session, [p.id for p in window])
    return ProjectPage(
        items=[await project_dto(session, p, org, first_pass=rates) for p in window], meta=meta
    )


@router.post(
    "/orgs/{org}/projects",
    response_model=ProjectDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="createProject",
)
async def create_project(org: str, body: ProjectCreate, session: Db, principal: Me) -> ProjectDto:
    # The one creation path, shared with Ask's confirmed proposal (`services.project_creation`).
    return await create_project_as(session, principal, org, body)


@router.get("/projects/{id}", response_model=ProjectDto, operation_id="getProject")
async def get_project(ctx: ProjectCtx, session: Db) -> ProjectDto:
    return await project_dto(session, ctx.project, ctx.org_slug)


@router.get(
    "/projects/{id}/events/stream",
    operation_id="streamProjectEvents",
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_project_events(ctx: SpaceCapableProjectCtx) -> Any:
    """What happens in the project from now on, as unnamed SSE messages (`type`, `subject`, `run_id`):
    its board, inbox and overview refetch on each one (S59-08). A space's too: a page of one of its work
    items refreshes on them (ADR 0348 §5)."""
    from ..events import live_signals

    return live_signals(f"project-id:{ctx.project.id}")


@router.get("/projects/{id}/tools", operation_id="getProjectTools")
async def get_project_tools(ctx: ProjectCtx, session: Db) -> dict[str, Any]:
    """The deployment catalogue, and what THIS project may call.

    Both sets, not only the second: without the complete list, one can neither
    know what could be authorised, nor understand why a tool is missing.
    """
    from ..catalogue import catalogue

    config = ctx.project.config or {}
    authorised = {str(t) for t in (config.get("tools") or [])}
    groups = [str(g) for g in (config.get("groups") or [])]
    everything = "*" in authorised
    return {
        "tools": [
            {
                "name": tool.name,
                "description": tool.description,
                "provider": tool.provider,
                "categories": tool.categories,
                "price_eur": tool.price_eur,
                # The key is never returned: only the fact that one is needed.
                "needs_credential": tool.credential_env is not None,
                # A remote tool: the platform calls the MCP server, and the run's token
                # never leaves. The screen says so, because that is what people come
                # to check.
                "source": "mcp" if tool.mcp is not None else "http",
                "groups": tool.groups,
                "allowed": (everything or tool.name in authorised)
                and tool.open_to(groups)
                and not tool.may_write,
            }
            for tool in catalogue().tools
        ],
        "allows_all": everything,
    }


def _lowers_floor(before: str | None, after: str | None) -> bool:
    """Whether a new `data_class` of a project is lower than the one it has (None is the lowest)."""
    if before is None:
        return False
    return after is None or DATA_CLASSES.index(after) < DATA_CLASSES.index(before)


@router.patch("/projects/{id}", response_model=ProjectDto, operation_id="updateProject")
async def update_project(ctx: ProjectCtx, body: ProjectUpdate, session: Db) -> ProjectDto:
    ctx.require(Permission.PROJECT_WRITE)
    # A row lock on PostgreSQL (a no-op on SQLite) that also reloads the instance the request resolved,
    # without expiring it: two editors of the same configuration are serialised, and the second compares
    # its `base_revision` with what the first wrote (S47-06).
    await session.execute(
        select(Project)
        .where(Project.id == ctx.project.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    current = config_revision(ctx.project.name, ctx.project.config)
    if body.base_revision is not None and body.base_revision != current:
        raise conflict(
            "the project changed since you read it: reload, then apply your change again",
            extra={"code": "stale_base", "latest_revision": current},
        )
    config_before = dict(ctx.project.config or {})
    name_before = ctx.project.name
    if body.name is not None:
        ctx.project.name = body.name
    if body.config is not None:
        groups_before = sorted({str(g) for g in ((ctx.project.config or {}).get("groups") or [])})
        groups_after = sorted(set(body.config.groups))
        if groups_after != groups_before:
            # The second lock of ADR 0014: groups decide what the DEPLOYMENT
            # opens to the project. Leaving them to the project team would make its own list the only
            # control — a project owner could thus open the tools of another trade.
            ctx.require(Permission.TOOLS_GRANT)
        # ADR 0351 §3: a project's owner may set or raise the floor of its class; lowering or clearing
        # it is the organisation administrator's (a configuration sent without `data_class` clears it).
        floor_before, floor_after = config_before.get("data_class"), body.config.data_class
        if _lowers_floor(floor_before, floor_after) and not ctx.principal.can(
            Permission.TOOLS_GRANT, ctx.org_slug
        ):
            raise forbidden(
                f"the class of data of {ctx.org_slug}/{ctx.project.slug} is a floor: its owner may raise it, "
                f"and lowering or clearing it (it is `{floor_before}`) is decided by the administrator of "
                f"{ctx.org_slug}"
            )
        lead = body.config.responsibility.tech_lead
        if lead is not None and lead != rule_of(ctx.project).tech_lead:
            await refuse_tech_lead(session, ctx.project, lead)
        routed = notice_routes.routing_of_project(ctx.project)
        await notice_routes.require_valid(
            session, ctx.project.org_id, ctx.project, body.config.notify, before=routed
        )
        await notice_routes.forget_keys(session, ctx.project, routed, body.config.notify)
        ctx.project.config = body.config.model_dump(mode="json", exclude_none=True)
    confidential_before = ctx.project.confidential
    if body.confidential is not None and body.confidential != confidential_before:
        # ADR 0372 §6: whoever marks a project keeps a role of their own on it, so nobody keeps a project
        # they would then not open, and nobody opens one they were never a member of.
        if f"{ctx.org_slug}/{ctx.project.slug}" not in ctx.principal.project_roles:
            raise conflict(
                "give yourself a role on the project first: keeping it to its members, or opening it "
                "again, is decided by one of them",
                extra={"code": "no_role_of_your_own"},
            )
        ctx.project.confidential = body.confidential
        if body.confidential:
            await detach_from_other_projects(session, ctx.project)  # its keys leave them (ADR 0390 §2)
    notes_changed = False
    if "assistant_notes" in body.model_fields_set:
        # Whoever may edit the project's settings (the gate above) may write them: nobody else. A blank
        # text clears them; the content is not copied into the audit line, only the fact.
        notes = (body.assistant_notes or "").strip() or None
        notes_changed = notes != ctx.project.assistant_notes
        ctx.project.assistant_notes = notes
    config_after = ctx.project.config or {}
    await record(
        session,
        ctx.principal,
        "project.update",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
        changes={
            key: {"before": config_before.get(key), "after": config_after.get(key)}
            for key in sorted(config_before.keys() | config_after.keys())
            if config_before.get(key) != config_after.get(key)
        },
        name_changed=ctx.project.name != name_before,
        assistant_notes_changed=notes_changed,
        confidential_changed=ctx.project.confidential != confidential_before,
        confidential=ctx.project.confidential,
    )
    return await project_dto(session, ctx.project, ctx.org_slug)


@router.delete("/projects/{id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteProject")
async def delete_project(ctx: ProjectCtx, session: Db) -> None:
    """Archive the project, whatever its status: a draft, a project left provisioning, a suspended one.

    Only an `active` project used to be archived: on any other the console's Archive answered 204,
    the audit said `project.archive`, and nothing changed (a draft could never be retired).
    Its owner may (ADR 0382); erasing what is archived stays the administrator's.
    """
    ctx.require(Permission.PROJECT_ARCHIVE)
    if ctx.project.status == "archived":
        return
    previous = ctx.project.status
    ctx.project.status = "archived"
    await record(
        session,
        ctx.principal,
        "project.archive",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
        previous_status=previous,
    )
    from ..temporal import stop_memory_ingestion, stop_tracker_reconciliation

    await stop_tracker_reconciliation(ctx.slug, ctx.project.org_id)
    await stop_memory_ingestion(ctx.slug, ctx.project.org_id)


#: Erasing is undone by nothing: the authentication must be recent (ADR 0313 §2).
ERASE_FRESH_MINUTES = 15


@router.post("/projects/{id}/erase", response_model=ProjectErasure, operation_id="eraseProject")
async def erase(ctx: ProjectCtx, body: ProjectEraseRequest, session: Db) -> ProjectErasure:
    """Erase an archived project for good (ADR 0313): its work items, runs, files and settings go, its spend
    stays as the organisation's, its slug is never given again. The organisation's administrator, signed in
    less than 15 minutes ago, repeating the slug in `confirm`."""
    ctx.require(Permission.PROJECT_DELETE)
    require_fresh_authentication(ctx.principal, ERASE_FRESH_MINUTES, gesture="erasing a project")
    return await erase_project(session, ctx.principal, ctx.project, confirm=body.confirm)


@router.post("/projects/{id}/suspend", response_model=ProjectDto, operation_id="suspendProject")
async def suspend_project(ctx: ProjectCtx, session: Db) -> ProjectDto:
    ctx.require(Permission.PROJECT_WRITE)
    ctx.project.status = "suspended"
    await record(
        session,
        ctx.principal,
        "project.suspend",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
    )
    return await project_dto(session, ctx.project, ctx.org_slug)


def _provision_status(project: Project) -> ProvisionStatus:
    state = project.provision_state or {}
    return ProvisionStatus(
        project_id=project.id,
        workflow_id=state.get("workflow_id"),
        status=state.get("status", "pending"),
        current_step=state.get("current_step"),
        steps=[ProvisionStep.model_validate(s) for s in state.get("steps", [])],
    )


def _nothing_to_provision(project: Project) -> bool:
    """No template and no repository: there is no repository to wire, no pipeline to create.

    The orchestrator falls back to the GitHub · Tekton · Argo steps when a project names no template;
    a project that has no repository would only fail them, and stayed a draft nobody could activate."""
    repo = ((project.config or {}).get("delivery") or {}).get("repo") or {}
    return not project.template_ref and not repo.get("url")


async def _activate_without_steps(ctx: ProjectCtx, session: Db, *, dry_run: bool) -> ProvisionStatus:
    if dry_run:
        return ProvisionStatus(project_id=ctx.id, status="pending")
    now = utcnow().isoformat()
    ctx.project.status = "active"
    ctx.project.provision_state = {
        **(ctx.project.provision_state or {}),
        "status": "succeeded",
        "workflow_id": None,
        "current_step": None,
        "steps": [],
        "started_at": now,
    }
    await persist_event(
        session,
        EventType.PROVISIONING_COMPLETED,
        project_id=ctx.id,
        project_slug=ctx.slug,
        subject=ctx.slug,
        failed=[],
    )
    await record(
        session,
        ctx.principal,
        "project.provision",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
        steps=0,
    )
    from ..services import policy_engine
    from ..temporal import start_memory_ingestion, start_tracker_reconciliation

    memory = (await policy_engine(session, ctx.id)).memory_enabled()
    with organisation_scope(ctx.project.org_id):
        await start_tracker_reconciliation(ctx.slug, ctx.project.org_id)
        # The memory is fed from activation on (S51-02), unless the project's policy disables it.
        if memory:
            await start_memory_ingestion(ctx.slug, ctx.project.org_id)
    return _provision_status(ctx.project)


@router.post(
    "/projects/{id}/provision",
    response_model=ProvisionStatus,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="provisionProject",
)
async def provision(ctx: ProjectCtx, body: ProvisionRequest, session: Db) -> ProvisionStatus:
    ctx.require(Permission.PROJECT_WRITE)
    if _nothing_to_provision(ctx.project):
        return await _activate_without_steps(ctx, session, dry_run=body.dry_run)
    workflow_id = await workflow_of_project(
        provisioning_id(ctx.org_slug, ctx.slug), former_provisioning_id(ctx.slug), ctx.project
    )
    payload = {
        "project_id": ctx.id,
        "project_slug": ctx.slug,
        "org": ctx.org_slug,
        "template_ref": ctx.project.template_ref,
        "inputs": {**(ctx.project.provision_state or {}).get("inputs", {}), **body.inputs},
        "dry_run": body.dry_run,
        "resume": body.resume,
    }
    if not body.dry_run:
        ctx.project.status = "provisioning"
    ctx.project.provision_state = {
        **(ctx.project.provision_state or {}),
        "status": "running",
        "workflow_id": workflow_id,
        "started_at": utcnow().isoformat(),
        "inputs": payload["inputs"],
    }
    if not body.dry_run:
        # Committed BEFORE the workflow starts (S62-13): a template with no step on this platform ends
        # in under a second, and its `finish_provisioning` wrote `succeeded` before this request
        # committed `running` over it; the project stayed `provisioning` (production, 2026-11-11).
        await release_connection(session)
        with organisation_scope(ctx.project.org_id):
            await get_temporal().start_provisioning(workflow_id, payload)
    await persist_event(
        session,
        EventType.PROVISIONING_STEP,
        project_id=ctx.id,
        project_slug=ctx.slug,
        subject=ctx.slug,
        step="start",
        status="running",
    )
    await record(
        session,
        ctx.principal,
        "project.provision",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
    )
    return _provision_status(ctx.project)


@router.get("/projects/{id}/provision", response_model=ProvisionStatus, operation_id="getProvisionStatus")
async def provision_status(
    request: Request,
    ctx: ProjectCtx,
    session: Db,
    id: Annotated[str, Path()],
) -> Any:
    """Provisioning status. With `Accept: text/event-stream`, follows the steps live."""
    if "text/event-stream" not in request.headers.get("accept", ""):
        return _provision_status(ctx.project)

    from ..events import get_bus, sse_format

    bus = get_bus()
    topic = f"project:{ctx.slug}"

    async def stream() -> Any:
        yield {"event": "snapshot", "data": _provision_status(ctx.project).model_dump_json()}
        async for event in bus.subscribe(topic, request.headers.get("last-event-id")):
            if not str(event.type).startswith(f"{wire.EVENT_TYPE_PREFIX}project.provisioning"):
                continue
            yield sse_format(event)
            if event.type in {
                str(EventType.PROVISIONING_COMPLETED),
                str(EventType.PROVISIONING_FAILED),
            }:
                break

    return EventStream(stream())
