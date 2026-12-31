# SPDX-License-Identifier: Apache-2.0
"""The organisation's policy for its members' spaces (ADR 0348 §6, S105-05).

One row per organisation (`org_space_policies`); an organisation without one reads the defaults of
`schemas.spaces.SpacePolicy`. What it decides, and where:

- **who may spend in their space** (`audience_groups`, `@members` by default): `spend_rungs` refuses a turn
  (`agent_sessions.reserve_budget`) and a stage (the orchestrator's reservation) of a person outside it, and
  `over_budget` refuses a task's run before it is opened (`assistant_tasks`);
- **the monthly cap per person** (`month_cap_usd`, 50 USD by default) is a rung of the reservation (ADR
  0047): the cap, minus what the person's space spent since the first of the month (every ledger line of
  the space: discussions, tasks, automations, runs, whatever installation), minus the keys still open on it;
- **the cap of one run** (`run_cap_usd`) is another rung, on the work item of a stage;
- **the network, memory and the personal runner** are derived into each space's own `policies` row
  (`derive_into`) when the policy is set and when a space is created, so a space's run reads them where any
  run reads its project's policy. On a personal installation (ADR 0242) the space's owner edits their own
  policy, and nothing is derived;
- **a lent subscription** answers a turn in one's own space only while `lent_subscription_allowed`
  (`lent_turns.account_for`);
- **a search engine that may reuse queries** serves a space only while `search_query_reuse_allowed`
  (`web_search_policy`, which `web_search.backends_under` reads for a space and for nothing else): off by
  default, and never wider than the organisation's ceiling (ADR 0386).

A space is any project of kind `personal` (`spaces`); every other project gets no rung here.
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import wire
from tranibor_contracts.policy import WebSearchPolicy
from tranibor_core.network import covered, outside, validate_pattern
from tranibor_core.policy import parse_policy, preset_yaml
from tranibor_core.policy_ceiling import PolicyCeiling
from tranibor_core.production import is_personal as personal_posture

from ..config import get_settings
from ..db.models import OrgSpacePolicy, PolicyDef, Project
from ..db.session import in_platform_scope
from ..schemas.spaces import MEMBERS, SpaceNetwork, SpacePolicy
from .spaces import FROZEN_REFUSAL, is_frozen, is_space, spaces_only

#: The rungs of the reservation this module adds, as `Reservation.bound_by` names them.
SPACE_MONTH = "space_month"
SPACE_RUN = "space_run"
#: The rung a stage of a person outside the audience reserves nothing under.
SPACE_AUDIENCE = "space_audience"


async def stored(session: AsyncSession, org_id: str) -> OrgSpacePolicy | None:
    return (
        await session.execute(select(OrgSpacePolicy).where(OrgSpacePolicy.org_id == org_id))
    ).scalar_one_or_none()


def as_dto(row: OrgSpacePolicy | None) -> SpacePolicy:
    """The policy a row holds; the defaults without one."""
    if row is None:
        return SpacePolicy()
    return SpacePolicy(
        audience_groups=list(row.audience_groups or []),
        month_cap_usd=row.month_cap_usd,
        run_cap_usd=row.run_cap_usd,
        network=SpaceNetwork(
            allow_domains=list(row.allow_domains or []), deny_domains=list(row.deny_domains or [])
        ),
        memory_enabled=row.memory_enabled,
        personal_runner_allowed=row.personal_runner_allowed,
        lent_subscription_allowed=row.lent_subscription_allowed,
        search_query_reuse_allowed=row.search_query_reuse_allowed,
        run_retention_days=row.run_retention_days,
        discussion_retention_days=row.discussion_retention_days,
        frozen_retention_days=row.frozen_retention_days,
    )


async def policy_of(session: AsyncSession, org_id: str) -> SpacePolicy:
    return as_dto(await stored(session, org_id))


def outside_ceiling(network: SpaceNetwork, ceiling: PolicyCeiling | None) -> list[str]:
    """The allowed hosts the organisation's network ceiling does not allow, one sentence each."""
    if ceiling is None:
        return []
    found: list[str] = []
    for domain in network.allow_domains:
        pattern = validate_pattern(domain)
        if (hit := covered(pattern, ceiling.network.deny_domains)) is not None:
            found.append(f"`{domain}` is denied by the organisation's ceiling (`{hit}`)")
        elif outside([pattern], ceiling.network.allow_domains):
            found.append(f"`{domain}` is outside the hosts the organisation's ceiling allows")
    return found


async def put(session: AsyncSession, org_id: str, policy: SpacePolicy, actor: str) -> int:
    """Store the policy whole and derive it into every space of the organisation; returns how many spaces'
    policies changed."""
    row = await stored(session, org_id)
    if row is None:
        row = OrgSpacePolicy(org_id=org_id)
        session.add(row)
    row.audience_groups = list(policy.audience_groups)
    row.month_cap_usd = policy.month_cap_usd
    row.run_cap_usd = policy.run_cap_usd
    row.allow_domains = list(policy.network.allow_domains)
    row.deny_domains = list(policy.network.deny_domains)
    row.memory_enabled = policy.memory_enabled
    row.personal_runner_allowed = policy.personal_runner_allowed
    row.lent_subscription_allowed = policy.lent_subscription_allowed
    row.search_query_reuse_allowed = policy.search_query_reuse_allowed
    row.run_retention_days = policy.run_retention_days
    row.discussion_retention_days = policy.discussion_retention_days
    row.frozen_retention_days = policy.frozen_retention_days
    row.updated_by = actor
    await session.flush()
    return await derive_everywhere(session, org_id, policy)


# ───────────────────────────── the space's own policy ─────────────────────────────


def _section(document: dict[str, Any], key: str) -> dict[str, Any]:
    section = document.get(key)
    if not isinstance(section, dict):
        section = document[key] = {}
    return section


def derived_document(document: dict[str, Any], policy: SpacePolicy) -> dict[str, Any]:
    """A space's policy document with what the organisation's space policy decides set: the network, memory,
    and the personal runner switched off when it may not serve (a `required` or `preferred` placement, or a
    subscription credential, written before is taken back). Every other key is the space's, as written: the
    whole model is never dumped, since its defaults hold fields a policy may not declare (ADR 0101)."""
    derived = copy.deepcopy(document)
    sandbox = _section(derived, "sandbox")
    network = _section(sandbox, "network")
    network["allow_domains"] = list(policy.network.allow_domains)
    network["deny_domains"] = list(policy.network.deny_domains)
    _section(derived, "memory")["enabled"] = policy.memory_enabled
    if not policy.personal_runner_allowed:
        runner = _section(sandbox, "personal_runner")
        runner["placement"] = "never"
        runner["credential"] = ["gateway"]
    return derived


async def derive_into(
    session: AsyncSession, space: Project, policy: SpacePolicy | None = None
) -> PolicyDef | None:
    """Write the organisation's space policy into the space's own policy, as its next version (the earlier
    one kept, inactive); nothing when its policy (or, without a row, the default preset it reads) already
    says so, when `space` is no space, or on a personal installation, where the space's owner edits their
    own (ADR 0242). Returns the version written."""
    from .definitions import DEFAULT_POLICY_PRESET, active_policy, policy_model

    if not is_space(space) or personal_posture(get_settings().env):
        return None
    policy = policy if policy is not None else await policy_of(session, space.org_id)
    current = await active_policy(session, space.id)
    before = policy_model(current)
    source = current.yaml if current is not None else preset_yaml(DEFAULT_POLICY_PRESET)
    document = derived_document(yaml.safe_load(source) or {}, policy)
    text = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=110)
    derived = parse_policy(text, recorded=True)
    if derived == before:  # a space without a row reads the default preset, which may already say so
        return None
    version = derived.metadata.version
    if current is not None:
        current.is_active = False
        version = max(version, current.version + 1)
    row = PolicyDef(
        project_id=space.id,
        name=derived.metadata.name,
        version=version,
        yaml=text,
        json_doc=derived.model_dump(mode="json", exclude_none=True),
        is_active=True,
    )
    session.add(row)
    await session.flush()
    return row


async def derive_everywhere(session: AsyncSession, org_id: str, policy: SpacePolicy) -> int:
    """Every space of the organisation, read and written in the platform scope: row-level security shows a
    space to its owner only (ADR 0134), and the administrator who sets the policy owns none but their own."""
    changed = 0
    async with in_platform_scope(session):
        spaces = (
            await session.execute(select(Project).where(Project.org_id == org_id, spaces_only()))
        ).scalars()
        for space in list(spaces):
            if await derive_into(session, space, policy) is not None:
                changed += 1
    return changed


# ───────────────────────────── who may spend, and how much ─────────────────────────────


def _names(audience: list[str], org_slug: str) -> set[str]:
    """The audience's groups under every name a person may carry them by (as `assistant_reach._audience`)."""
    names: set[str] = set()
    for ref in audience:
        names.add(ref)
        named = wire.group_org_and_name(ref)
        if named is not None and named[0] == org_slug:
            names.add(named[1])
    return names


async def may_spend(session: AsyncSession, space: Project, policy: SpacePolicy) -> bool:
    """Whether the space's owner is in the policy's audience: `@members` is every member; otherwise one of
    the groups they carry in the organisation (the identity provider's claim and the organisation's table)."""
    from ..db.models import Organization
    from .connector_persons import groups_of_user

    if MEMBERS in policy.audience_groups:
        return True
    groups = await groups_of_user(session, space.org_id, space.owner_user_id)
    organisation = await session.get(Organization, space.org_id)
    if not groups or organisation is None:
        return False
    return bool(set(groups) & _names(policy.audience_groups, organisation.slug))


def refusal_outside_the_audience(policy: SpacePolicy) -> str:
    return (
        "the organisation's space policy does not let this person spend in their space: they carry none of "
        f"its groups ({', '.join(policy.audience_groups) or 'none'})"
    )


async def month_spent(session: AsyncSession, space_id: str) -> float:
    """What the space spent since the first of the month (UTC): every line of its ledger."""
    from .budgets import project_spent_since, start_of_month

    return await project_spent_since(session, space_id, start_of_month())


async def spend_rungs(
    session: AsyncSession,
    project: Project,
    *,
    work_item_id: str | None = None,
    since: datetime | None = None,
    exclude_run: str | None = None,
    lock: bool = False,
) -> tuple[dict[str, float | None], str | None]:
    """The rungs a space adds to a reservation (ADR 0047), and the refusal of a person outside the audience.

    `space_month`: the monthly cap per person, minus the space's month, minus the keys still open on it.
    `space_run`: with a work item, the cap of one run, minus what the work item spent (since `since`, the
    start of its current pass), minus its open keys.
    A project that is no space gets nothing. `lock`: a reservation follows, so the space's month is locked
    until the transaction ends (`budgets.lock_budget_scopes`), after the caller's own scopes: two turns or
    stages of one person read each other's reservation instead of the same remainder."""
    from .budgets import lock_budget_scopes, open_reservations, ticket_spent

    if not is_space(project):
        return {}, None
    if await is_frozen(session, project):
        # Its member left the organisation: nothing of it spends (ADR 0348 §10).
        return {}, FROZEN_REFUSAL
    policy = await policy_of(session, project.org_id)
    if not await may_spend(session, project, policy):
        return {}, refusal_outside_the_audience(policy)
    left: dict[str, float | None] = {}
    if lock and (policy.month_cap_usd is not None or policy.run_cap_usd is not None):
        await lock_budget_scopes(session, [f"space:{project.id}"])
    if policy.month_cap_usd is not None:
        left[SPACE_MONTH] = (
            policy.month_cap_usd
            - await month_spent(session, project.id)
            - await open_reservations(session, project_id=project.id, exclude_run=exclude_run)
        )
    if policy.run_cap_usd is not None and work_item_id is not None:
        left[SPACE_RUN] = (
            policy.run_cap_usd
            - await ticket_spent(session, work_item_id, since)
            - await open_reservations(session, work_item_id=work_item_id, exclude_run=exclude_run)
        )
    return left, None


async def over_budget(session: AsyncSession, space: Project) -> str | None:
    """Why a run cannot start in the space, before it is opened: its owner is outside the audience, or the
    person's month is spent. `None`: it may start (its stages still reserve under every rung)."""
    left, refusal = await spend_rungs(session, space)
    if refusal is not None:
        return refusal
    if (month := left.get(SPACE_MONTH)) is not None and month <= 0:
        return "the person's monthly cap across their space is spent"
    return None


async def lent_subscription_allowed(session: AsyncSession, org_id: str) -> bool:
    return (await policy_of(session, org_id)).lent_subscription_allowed


async def web_search_policy(session: AsyncSession, org_id: str, own: WebSearchPolicy) -> WebSearchPolicy:
    """The web search policy a space of the organisation is judged under: its own, with query reuse accepted
    when the organisation's space policy accepts it (`search_query_reuse_allowed`, ADR 0386).

    A space's own policy is the default one, which nobody edits, so without this an engine that reuses
    queries, or does not say whether it does, could serve no space whatever the organisation's ceiling
    accepts. Nothing else of `own` moves, and the result is never wider than the ceiling:
    `tranibor_core.web_search.shortfalls` accepts reuse only when the ceiling accepts it too."""
    if own.allow_query_reuse or not (await policy_of(session, org_id)).search_query_reuse_allowed:
        return own
    return own.model_copy(update={"allow_query_reuse": True})


async def search_reuse_in_effect(session: AsyncSession, org_id: str) -> bool:
    """Whether a web search made from a space of the organisation may go to an engine that may reuse it: its
    space policy accepts it (`search_query_reuse_allowed`) and its ceiling opens web search and accepts reuse
    too. What a member reads in their own space's summary (`MySpace.policy`): false while the setting has no
    effect. It does not say that such an engine is declared, only that one would be asked."""
    from ..db.models import Organization
    from .definitions import ceiling_of

    if not (await policy_of(session, org_id)).search_query_reuse_allowed:
        return False
    ceiling = ceiling_of(await session.get(Organization, org_id))
    bound = ceiling.web_search if ceiling is not None else None
    return bound is not None and bound.mode == "allow" and bound.allow_query_reuse
