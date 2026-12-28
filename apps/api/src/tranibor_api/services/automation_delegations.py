# SPDX-License-Identifier: Apache-2.0
"""A scheduled automation reads under its owner's standing delegation (S102-12, ADR 0338 §2, amending ADR 0334
§3 and ADR 0137 §1).

**What a delegation of an automation covers.** One automation (a person's artifact whose recipe names tools),
and the READ operations the revision agreed at (its script's digest) names in its `tools`, which a scheduled
run makes in the person's mode (`task_reads.delegable_mode`: `user_exchange`, `user_consent`, or
the member's own token, `member_secret`), grouped by connector. A write is never covered: a scheduled run
still proposes it in its batch, which its owner confirms (ADR 0334 §4). A read in the connector's own identity
needs no delegation and is not part of it. It covers every revision of the same automation whose reads in the
person's name are among those, in the same mode (`uncovered`, S102-25, ADR 0338 §2 as amended on 2026-12-23):
a new revision that reads no more keeps the agreement; one that reads more asks for its reads. It is a row of
`delegations` (`artifact_id`, `script_digest`; its
installation is the assistant whose `make` task runs the recipe, its `task` is `make`), so it shares the task
delegation's consent round trip, sealing, revocation, the rule of the shared offline session, its reminder and
`assistant_delegations.check`, whose automation's conditions are `reason_of` here.

**Agreeing.** `grant` (`POST /artifacts/{id}/delegation`): the owner, in their session, for the revision the
schedule runs (or one they name), with `agree_to` equal to the list of reads (409 that shows it otherwise).
When a read is made by `user_exchange`, an offline token of the identity provider is sealed; when the provider
will not issue it by exchange, 409 `offline_consent_required` with a `consent_url`, whose ticket carries the
artifact and the version instead of a task; the callback grants it with the consented token
(`grant(consented=…)`), once. A new agreement revokes the automation's previous one.

**Its end.** `assistant_delegations.end_of` (ADR 0356 §8): the days agreed, or the identity provider's
bound on the offline session when that is sooner; `bounded_by` says which. The owner renews by agreeing
again while it holds, which leaves the schedule as it is and serves a run already going.

**Reading under it.** `read_under`, from `task_reads.acting_for_read`, for a call of a scheduled run that
needs a person: the delegation the run started under (named in the run's work item by `make_again` at its
start) must hold now (`check`), be this automation's, the work item's own `script` must be one of the
automation's revisions, and the delegation must cover the operation; the call is then made as the person (the
delegation's sealed offline token for `user_exchange`). Refused otherwise, the schedule stopping with the
sentence, never made under the connector's own identity (ADR 0135 §3).

**Within the organisation's policy** (S108-02, ADR 0356 §3, `scheduled_reads`): a revision that names a read
a scheduled run cannot make is neither agreed to (409 `not_on_schedule`, naming each) nor started by its
schedule; `state` lists them (`refused_reads`).

**Before a scheduled run starts.** `for_scheduled_start`: a revision that reads in the person's name with no
delegation that holds for it is not started; the schedule stops saying "agree to the reads on its page", and
its owner is told (S102-08's notice). A run by the owner's gesture needs none. Moving the schedule to a
revision that reads beyond what the live delegation covers asks for a new agreement first (`require_for_move`,
409 `agreement_required`)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.make import TASK as MAKE_TASK
from tranibor_core.make import Recipe, tool_names

from ..audit import record as audit
from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    ConnectedAccount,
    Delegation,
    Organization,
    User,
    WorkItem,
)
from ..decision_session import require_person_session
from ..errors import ApiError, conflict
from ..logging import get_logger
from ..rbac import Permission, Principal
from ..schemas.delegations import (
    AutomationDelegation,
    AutomationDelegationCreate,
    AutomationRead,
    ScheduleRefusedRead,
)
from . import make_jobs, member_secrets, person_artifacts, recipe_tools, scheduled_reads, task_reads
from .assistant_access import holds
from .assistant_delegations import (
    ACTIVE,
    DEFAULT_DAYS,
    EXPIRED,
    Consented,
    DelegationRefused,
    PendingConsent,
    _revoke,
    _seal,
    _seal_offline_token,
    _utc,
    check,
    end_of,
    max_days_of,
    view_of,
)
from .broker import BrokerTool
from .connected_accounts import CONNECTED, connect_url, state_of
from .identity_exchange import SERVICE, USER_CONSENT, USER_EXCHANGE, Acting

logger = get_logger("tranibor.automation_delegations")

#: A scheduled run of a revision that reads in its owner's name with no delegation that holds for it: the
#: schedule stops before the run starts (`make_again.STOPS`).
DELEGATION_REQUIRED: Final = "delegation_required"
#: Moving the schedule to a revision the live delegation does not cover.
AGREEMENT_REQUIRED: Final = "agreement_required"
#: `agree_to` is not the list of the revision's reads in the person's name.
AGREE_TO_DIFFERS: Final = "agree_to_differs"
#: The revision reads nothing in the person's name: its schedule needs no delegation.
NOTHING_TO_DELEGATE: Final = "nothing_to_delegate"
#: The sentence of a refusal for want of an agreement (ADR 0338 §2).
AGREE_ON_ITS_PAGE: Final = "agree to the reads on its page"


def _refused(code: str, sentence: str, status: int = 409, **extra: Any) -> ApiError:
    return ApiError(status, "Conflict", sentence, extra={"code": code, **extra})


def script_digest_of(script: str) -> str:
    """The digest of a script as a recipe keeps it (`Recipe.script_digest`)."""
    return f"sha256:{hashlib.sha256(script.encode('utf-8')).hexdigest()}"


# -- the agreement ------------------------------------------------------------------------------------------


async def _installation_of(session: AsyncSession, head: Any) -> AssistantInstallation | None:
    """The installation whose `make` task runs the recipe: its discussion's, as `make_again` starts it, else
    the head's."""
    record = await session.get(AgentSessionRecord, head.origin)
    installation_id = (
        record.installation_id if record is not None and record.installation_id else head.installation_id
    )
    return await session.get(AssistantInstallation, installation_id) if installation_id else None


async def _reach(session: AsyncSession, head: Any) -> tuple[Any, dict[str, BrokerTool]]:
    """The owner's personal space and what they reach in Ask from it (`recipe_tools.owner_reach`)."""
    organisation = await session.get(Organization, head.org_id)
    user = await session.get(User, head.owner_user_id)
    if organisation is None or user is None:
        return None, {}  # the artifact's organisation or owner is gone: nothing reached
    space = await recipe_tools.owner_space(session, organisation, user)
    return space, await recipe_tools.owner_reach(session, space, user.id)


async def _refused_reads(session: AsyncSession, head: Any, recipe: Recipe) -> list[ScheduleRefusedRead]:
    """The reads of the revision a scheduled run of its owner cannot make (S108-02, ADR 0356 §3)."""
    organisation = await session.get(Organization, head.org_id)
    owner = await session.get(User, head.owner_user_id)
    if organisation is None or owner is None:
        return []
    try:
        space = await recipe_tools.owner_space(session, organisation, owner)
    except ApiError:  # no member any more: their space is frozen, and refuses every run itself
        return []
    return await scheduled_reads.refused_reads(session, space, tool_names(list(recipe.tools)))


async def reads_of(
    session: AsyncSession, head: Any, recipe: Recipe, installation_id: str
) -> tuple[list[dict[str, Any]], list[AutomationRead]]:
    """`(the agreement, every read by connector)`: the reads of the revision a scheduled run makes in the
    person's name, by connector with their mode (what a delegation covers), and every read the revision names
    that its owner may call now, each said in the person's name or in the connector's own identity."""
    space, found = await _reach(session, head)
    agreement: dict[str, dict[str, Any]] = {}
    shown: dict[tuple[str, str], list[str]] = {}
    modes: dict[str, str] = {}
    for name in tool_names(list(recipe.tools)):
        tool = found.get(name)
        if tool is None or tool.is_write or space is None:
            continue
        if await recipe_tools.refusal_of(session, space, found, name) is not None:
            continue
        mode = await task_reads.delegable_mode(session, installation_id, tool)
        connector, operation = tool.connector.name, tool.operation.name
        if mode is not None:
            entry = agreement.setdefault(connector, {"need": connector, "operations": [], "identity": mode})
            entry["operations"].append(operation)
            modes[connector] = mode
        shown.setdefault((connector, "person" if mode is not None else "connector"), []).append(operation)
    reads = [
        AutomationRead(
            connector=connector,
            operations=sorted(operations),
            identity="person" if identity == "person" else "connector",
            mode=modes.get(connector) if identity == "person" else None,
        )
        for (connector, identity), operations in sorted(shown.items())
    ]
    for entry in agreement.values():
        entry["operations"] = sorted(entry["operations"])
    return [agreement[c] for c in sorted(agreement)], reads


def agree_to_of(agreement: list[dict[str, Any]]) -> list[str]:
    """The operations the agreement covers, as `POST` takes them in `agree_to`."""
    return sorted(f"{n['need']}__{o}" for n in agreement for o in n["operations"])


def uncovered(delegation: Delegation, agreement: list[dict[str, Any]]) -> list[str]:
    """The reads of `agreement` (a revision's, as `reads_of` gives it) that `delegation` does not cover, as
    `connector__operation`: a read is covered when the person agreed to that operation of that connector in
    the same mode (S102-25). Empty: the delegation covers the revision, whatever its script."""
    agreed = {
        (n.get("need"), n.get("identity")): set(n.get("operations") or []) for n in delegation.needs or []
    }
    return sorted(
        f"{n['need']}__{operation}"
        for n in agreement
        for operation in n["operations"]
        if operation not in agreed.get((n["need"], n["identity"]), set())
    )


def digest_of(artifact_id: str, script_digest: str, agreement: list[dict[str, Any]]) -> str:
    """The digest of what the person agreed to: the automation, the revision's script and its reads."""
    canonical = json.dumps(
        {"artifact": artifact_id, "script": script_digest, "reads": agreement},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _revision(session: AsyncSession, head: Any, version: int | None) -> tuple[int, Recipe]:
    """The revision named, else the one the schedule runs, else the newest a make wrote; 409 otherwise."""
    from .make_again import NO_RECIPE, NOT_A_RECIPE, schedule_of

    if version is None:
        scheduled = await schedule_of(session, head.id)
        version = scheduled.version if scheduled is not None else None
    made = (
        await person_artifacts.made_revision(session, head)
        if version is None
        else await person_artifacts.made_revision_at(session, head, version)
    )
    recipe = make_jobs.recipe_of(made) if made is not None else None
    if made is None or recipe is None:
        if version is not None:
            raise _refused(NOT_A_RECIPE, f"version {version} of this artifact was not made by a script")
        raise _refused(NO_RECIPE, "this artifact was not made by a script: it has no recipe")
    return made.version, recipe


async def _revision_of_digest(session: AsyncSession, head: Any, script_digest: str | None) -> Recipe | None:
    for row in reversed(await person_artifacts.made_revisions(session, head)):
        recipe = make_jobs.recipe_of(row)
        if recipe is not None and recipe.script_digest == script_digest:
            return recipe
    return None


# -- judging one (`assistant_delegations.check`) ------------------------------------------------------------


async def _owned(session: AsyncSession, user: User, artifact_id: str) -> Any | None:
    """The artifact through its owner's door, as `make_again` reads a schedule's: `None` once they no longer
    hold it."""
    from ..deps import principal_for_user  # `deps` imports the services

    principal = await principal_for_user(session, user, narrow=False)
    try:
        return await person_artifacts.owned_head(session, principal, artifact_id)
    except ApiError:
        return None


async def reason_of(session: AsyncSession, delegation: Delegation, user: User) -> str | None:
    """Why an automation's delegation does not hold now, past the conditions every delegation meets (expiry,
    membership, the assistant's audience): the artifact is no longer the person's, the revision is no longer
    one of it, or its reads in the person's name changed since they agreed."""
    if delegation.artifact_id is None:
        return "this delegation does not cover an automation"
    head = await _owned(session, user, delegation.artifact_id)
    if head is None:
        return "the automation is no longer yours"
    recipe = await _revision_of_digest(session, head, delegation.script_digest)
    if recipe is None:
        return "the revision of the recipe you agreed to is no longer one of the automation's"
    agreement, _ = await reads_of(session, head, recipe, delegation.installation_id)
    if digest_of(head.id, recipe.script_digest, agreement) != delegation.manifest_digest:
        return f"the reads it makes in your name changed since you agreed: {AGREE_ON_ITS_PAGE} again"
    return None


async def _latest(session: AsyncSession, artifact_id: str, user_id: str) -> list[Delegation]:
    """The person's delegations of the automation not revoked, newest first."""
    rows = await session.execute(
        select(Delegation)
        .where(
            Delegation.artifact_id == artifact_id,
            Delegation.user_id == user_id,
            Delegation.revoked_at.is_(None),
        )
        .order_by(Delegation.granted_at.desc(), Delegation.id)
    )
    return list(rows.scalars())


async def holding(
    session: AsyncSession,
    artifact_id: str,
    user_id: str,
    agreement: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> Delegation | None:
    """The person's delegation of the automation that holds now and covers the reads of `agreement` (a
    revision's, `reads_of`)."""
    for delegation in await _latest(session, artifact_id, user_id):
        if not uncovered(delegation, agreement) and await check(session, delegation, now=now) is None:
            return delegation
    return None


async def holding_for(session: AsyncSession, head: Any, recipe: Recipe, user_id: str) -> Delegation | None:
    """The person's delegation that holds now and covers the reads of `recipe`, a revision of `head`."""
    row = await _installation_of(session, head)
    if row is None:
        return None
    agreement, _ = await reads_of(session, head, recipe, row.id)
    return await holding(session, head.id, user_id, agreement)


# -- the state the page shows (ADR 0338 §4) -----------------------------------------------------------------


async def state(
    session: AsyncSession, principal: Principal, artifact_id: str, *, version: int | None = None
) -> AutomationDelegation:
    """`GET /artifacts/{id}/delegation`: for the revision the schedule runs (or the newest), what a scheduled
    run reads and as whom, and the state of the delegation that would cover it. Its owner only (404
    otherwise)."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    number, recipe = await _revision(session, head, version)
    row = await _installation_of(session, head)
    if row is None:
        raise _refused("assistant_gone", "the assistant that made this artifact is no longer installed")
    agreement, reads = await reads_of(session, head, recipe, row.id)
    shown = AutomationDelegation(
        artifact_id=head.id,
        version=number,
        script_digest=recipe.script_digest,
        state="not_needed" if not agreement else "none",
        agree_to=agree_to_of(agreement),
        reads=reads,
        refused_reads=await _refused_reads(session, head, recipe),
    )
    latest = await _latest(session, head.id, principal.user_id)
    organisation = await session.get(Organization, head.org_id)
    if not latest or organisation is None:
        return shown
    now = utcnow()
    delegation = next((d for d in latest if not uncovered(d, agreement)), latest[0])
    shown.delegation = view_of(delegation, organisation.slug, row.slug, now)
    shown.expires_at, shown.bounded_by = end_of(delegation)
    beyond = uncovered(delegation, agreement)
    if beyond:
        shown.state, shown.reason = (
            "suspended",
            f"version {number} also reads {', '.join(beyond)} in your name, which your agreement does not "
            f"cover: {AGREE_ON_ITS_PAGE}",
        )
        return shown
    reason = await check(session, delegation, now=now)
    if reason is None:
        shown.state = "active" if agreement else "not_needed"
    elif end_of(delegation)[0] <= now:
        shown.state, shown.reason = EXPIRED, reason
    else:
        shown.state, shown.reason = "suspended", reason
    shown.delegation = view_of(delegation, organisation.slug, row.slug, now)
    return shown


# -- grant and revoke ---------------------------------------------------------------------------------------


async def _require_connected(
    session: AsyncSession, organisation: Organization, user_id: str, agreement: list[dict[str, Any]]
) -> None:
    """A read by the person's connected account (`user_consent`) needs the account connected first."""
    for entry in agreement:
        if entry["identity"] != USER_CONSENT:
            continue
        account = (
            await session.execute(
                select(ConnectedAccount).where(
                    ConnectedAccount.org_id == organisation.id,
                    ConnectedAccount.user_id == user_id,
                    ConnectedAccount.connector == entry["need"],
                    ConnectedAccount.status == CONNECTED,
                )
            )
        ).scalar_one_or_none()
        if account is None or state_of(account) != CONNECTED:
            url = connect_url(organisation.slug, entry["need"])
            raise conflict(
                f"connect your `{entry['need']}` account first: open {url}",
                extra={"code": "account_not_connected", "connect_url": url},
            )


async def _require_fresh_consent(
    session: AsyncSession, artifact_id: str, user_id: str, pending: PendingConsent, digest: str
) -> None:
    """A consent serves once, for the reads it showed (as a task's, `assistant_delegations`)."""
    if pending.digest != digest:
        raise conflict("the reads of the recipe changed since you agreed: review them and agree again")
    asked = datetime.fromtimestamp(pending.asked_at, tz=UTC)
    granted = (
        await session.execute(
            select(Delegation.granted_at).where(
                Delegation.artifact_id == artifact_id, Delegation.user_id == user_id
            )
        )
    ).scalars()
    if any(_utc(moment) >= asked for moment in granted):
        raise conflict("this agreement was already given: a consent at the identity provider serves once")


async def grant(
    session: AsyncSession,
    principal: Principal,
    artifact_id: str,
    body: AutomationDelegationCreate,
    *,
    now: datetime | None = None,
    consented: Consented | None = None,
) -> AutomationDelegation:
    """`POST /artifacts/{id}/delegation`: the owner agrees to the reads of one revision of their automation in
    their name. Their session only (403 `decision_requires_session`); 404 for anyone else; 409
    `nothing_to_delegate` for a revision that reads nothing in their name; 409 `agree_to_differs` with the
    list when `agree_to` is not it; 409 `account_not_connected`; 403 `not_in_audience`; 409
    `offline_consent_required` with its `consent_url` when the provider would not issue the offline token by
    exchange. `consented`: the sign-in callback's, after the person agreed at the provider."""
    require_person_session(principal, "agreeing to an automation's reads")
    now = now or utcnow()
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    version, recipe = await _revision(session, head, body.version)
    row = await _installation_of(session, head)
    organisation = await session.get(Organization, head.org_id)
    if row is None or organisation is None:
        raise _refused("assistant_gone", "the assistant that made this artifact is no longer installed")
    if not holds(principal, Permission.ASSISTANT_USE, organisation.slug, row):
        raise _refused(
            "not_in_audience", "you are no longer among the people who use the assistant that runs it", 403
        )
    # Before anything else, and for the consent's callback too: nothing is agreed to for a schedule that
    # could not be set (ADR 0356 §3).
    refused = await _refused_reads(session, head, recipe)
    if refused:
        raise scheduled_reads.not_on_schedule(refused)
    agreement, _ = await reads_of(session, head, recipe, row.id)
    if not agreement:
        raise _refused(
            NOTHING_TO_DELEGATE,
            f"version {version} of this automation reads nothing in your name: its schedule needs no "
            "delegation",
        )
    wanted = agree_to_of(agreement)
    if sorted(body.agree_to) != wanted:
        raise _refused(
            AGREE_TO_DIFFERS,
            "an automation's delegation is the agreement to exactly the reads it makes in your name: "
            f"{wanted}; send them in `agree_to` to agree",
            needs=agreement,
            agree_to=wanted,
        )
    await _require_connected(session, organisation, principal.user_id, agreement)
    digest = digest_of(head.id, recipe.script_digest, agreement)
    if consented is not None:
        await _require_fresh_consent(session, head.id, principal.user_id, consented.pending, digest)
    days = min(body.expires_in_days or DEFAULT_DAYS, max_days_of(row))
    delegation = Delegation(
        org_id=row.org_id,
        installation_id=row.id,
        user_id=principal.user_id,
        task=MAKE_TASK,
        needs=[dict(n) for n in agreement],
        granted_at=now,
        expires_at=now + timedelta(days=days),
        manifest_digest=digest,
        status=ACTIVE,
        artifact_id=head.id,
        script_digest=recipe.script_digest,
    )
    session.add(delegation)
    await session.flush()
    if any(n["identity"] == USER_EXCHANGE for n in agreement):
        if consented is not None:
            await _seal(session, row, delegation, consented.offline_token)
        else:
            pending = PendingConsent(
                user_id=principal.user_id,
                org=organisation.slug,
                assistant=row.slug,
                task=MAKE_TASK,
                agree_to=wanted,
                expires_in_days=body.expires_in_days,
                digest=digest,
                asked_at=now.timestamp(),
                artifact=head.id,
                version=version,
            )
            await _seal_offline_token(session, row, delegation, pending)
    # One agreement per automation: the new one sealed first, so that revoking the old one does not end the
    # provider's offline session the new token shares.
    for old in await _latest(session, head.id, principal.user_id):
        if old.id != delegation.id:
            await _revoke(session, old, now)
    await audit(
        session,
        principal,
        "automation.delegation.granted",
        org_id=row.org_id,
        target_type="delegation",
        target_id=delegation.id,
        organisation=organisation.slug,
        artifact=head.id,
        version=version,
        reads=wanted,
        expires_at=delegation.expires_at.isoformat(),
        offline_token="consented" if consented is not None else "exchanged",
    )
    return await state(session, principal, head.id, version=version)


async def revoke(session: AsyncSession, principal: Principal, artifact_id: str) -> int:
    """`DELETE /artifacts/{id}/delegation`: the owner revokes every agreement to their automation's reads that
    still stands (sealed token deleted; the provider told only when no other live delegation of theirs holds
    an offline token). 404 for anyone else. How many were revoked."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    now = utcnow()
    rows = await _latest(session, head.id, principal.user_id)
    for delegation in rows:
        await _revoke(session, delegation, now)
        await audit(
            session,
            principal,
            "automation.delegation.revoked",
            org_id=delegation.org_id,
            target_type="delegation",
            target_id=delegation.id,
            artifact=head.id,
        )
    return len(rows)


# -- the schedule (make_again) ------------------------------------------------------------------------------


async def for_scheduled_start(
    session: AsyncSession, artifact_id: str, user: User, recipe: Recipe, installation_id: str
) -> str | None:
    """The delegation a scheduled run of this revision starts under, or `None` when it reads nothing in its
    owner's name. 409 `delegation_required` (which stops the schedule) when it does and no delegation holds
    for it, and 409 `not_on_schedule` when it names a read a scheduled run cannot make (S108-02): the run is
    not started."""
    head = await _owned(session, user, artifact_id)
    if head is None:
        return None  # `make_again.prepared` has already refused it
    refused = await _refused_reads(session, head, recipe)
    if refused:
        raise scheduled_reads.not_on_schedule(refused)  # stops the schedule before the run starts
    agreement, _ = await reads_of(session, head, recipe, installation_id)
    if not agreement:
        return None
    delegation = await holding(session, artifact_id, user.id, agreement)
    if delegation is not None:
        return delegation.id
    latest = await _latest(session, artifact_id, user.id)
    why = next(
        (d.suspended_reason for d in latest if not uncovered(d, agreement) and d.suspended_reason),
        None,
    )
    reads = ", ".join(agree_to_of(agreement))
    raise _refused(
        DELEGATION_REQUIRED,
        (f"your agreement to its reads does not hold ({why}); " if why else "")
        + f"it reads {reads} in your name and nobody stands behind a scheduled run: {AGREE_ON_ITS_PAGE}, "
        "then set the schedule again. The run was not started",
    )


async def require_for_move(
    session: AsyncSession, principal: Principal, artifact_id: str, version: int, recipe: Recipe
) -> None:
    """Moving the schedule to revision `version` while a delegation of the automation stands: the revision's
    reads in the person's name must be covered by one that holds (whatever revision it was agreed at,
    S102-25), else 409 `agreement_required` with what to agree to: the revision's whole list, as `grant`
    takes it. Without any delegation, nothing to ask: its runs are refused at their start."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    latest = await _latest(session, head.id, principal.user_id)
    if not latest:
        return
    row = await _installation_of(session, head)
    if row is None:
        return
    agreement, _ = await reads_of(session, head, recipe, row.id)
    if not agreement or await holding(session, head.id, principal.user_id, agreement) is not None:
        return
    wanted = agree_to_of(agreement)
    beyond = uncovered(latest[0], agreement) or wanted
    raise _refused(
        AGREEMENT_REQUIRED,
        f"version {version} reads {', '.join(beyond)} in your name, which your agreement does not cover: "
        f"{AGREE_ON_ITS_PAGE} for this version first, then move the schedule",
        version=version,
        agree_to=wanted,
    )


# -- reading under it (task_reads.acting_for_read) ----------------------------------------------------------


def _acting(delegation: Delegation, user: User, mode: str, actor: str) -> Acting:
    subject = user.oidc_sub or user.id
    if mode == USER_EXCHANGE:
        return Acting(
            USER_EXCHANGE,
            user_id=user.id,
            subject=subject,
            org_id=delegation.org_id,
            actor=actor,
            refresh_secret=delegation.secret_ref or "",
        )
    if mode == USER_CONSENT:
        return Acting(USER_CONSENT, user_id=user.id, subject=subject, org_id=delegation.org_id, actor=actor)
    # ADR 0334 §10: the connector's own identity FOR the person, whose own token goes with the call.
    return Acting(SERVICE, org_id=delegation.org_id, actor=actor, person=user.id)


async def _judged(
    session: AsyncSession, item: WorkItem, delegation_id: str, artifact_id: str, tool: BrokerTool
) -> tuple[Delegation, str] | str:
    """The delegation and the agreed mode of the call, or why it does not let the call through."""
    delegation = await session.get(Delegation, delegation_id)
    if delegation is None or delegation.artifact_id != artifact_id:
        return "the delegation the run started under is gone"
    if delegation.revoked_at is not None:
        # Renewed while the run was going (ADR 0356 §8): the agreement that replaced it judges the call.
        newer = await _latest(session, artifact_id, delegation.user_id)
        delegation = newer[0] if newer else delegation
    reason = await check(session, delegation)
    if reason is not None:
        return reason
    script = (item.fields or {}).get("script")
    user = await session.get(User, delegation.user_id)
    head = await _owned(session, user, artifact_id) if user is not None else None
    if (
        not isinstance(script, str)
        or head is None
        or await _revision_of_digest(session, head, script_digest_of(script)) is None
    ):
        return "the run carries a script that is none of the automation's revisions"
    agreed = next((n for n in delegation.needs if n.get("need") == tool.connector.name), None)
    if agreed is None or tool.operation.name not in agreed.get("operations", []):
        return f"`{tool.name}` is not one of the reads you agreed to"
    return delegation, str(agreed.get("identity") or "")


async def read_under(
    session: AsyncSession, found: Any, tool: BrokerTool, acting: Acting | None
) -> tuple[Acting, Delegation] | None:
    """Who a call of a scheduled run of an automation is made as under the delegation it started under, or
    `None` when the call needs no person, or the run is no automation's scheduled run under a delegation (the
    caller then applies the rule without one). A delegation that does not let the call through refuses it
    (`task_reads.NobodyBehind`, `delegation_refused`) and stops the schedule, saying why; a write is refused
    `write_under_delegation`."""
    from ..db.session import in_platform_scope

    item: WorkItem = found.item
    again = make_jobs.again_of(item)
    if again is None or again.by != make_jobs.ON_SCHEDULE or not again.delegation:
        return None
    if tool.is_write:
        raise DelegationRefused(
            "write_under_delegation",
            "a delegation covers reads only: a write is proposed in the run's batch and never made under it",
        )
    if task_reads._why_a_person(tool, acting, delegated=False) is None:
        return None
    async with in_platform_scope(session):  # the delegation and the artifact are their owner's rows
        judged = await _judged(session, item, again.delegation, again.artifact, tool)
        if isinstance(judged, str):
            sentence = (
                f"a scheduled run cannot call `{tool.name}` in your name: {judged}. It was not called under "
                f"the connector's own account either: {AGREE_ON_ITS_PAGE}, then set the schedule again"
            )
            from .make_again import stop_for  # `make_again` reaches the task loop, which reaches the broker

            await stop_for(session, item, sentence)
            raise task_reads.NobodyBehind(sentence)
        delegation, mode = judged
        user = await session.get(User, delegation.user_id)
    if user is None:
        raise task_reads.NobodyBehind("the person the delegation is from no longer exists")
    actor = f"assistant:{found.installation.assistant_name}"
    made = _acting(delegation, user, mode, actor)
    if member_secrets.identifies_the_person(tool.connector) and made.mode not in (
        USER_EXCHANGE,
        USER_CONSENT,
    ):
        made = Acting(SERVICE, org_id=delegation.org_id, actor=actor, person=user.id)
    logger.info("automation.read_under_delegation", delegation=delegation.id, operation=tool.name)
    return made, delegation


__all__ = [
    "AGREEMENT_REQUIRED",
    "AGREE_ON_ITS_PAGE",
    "AGREE_TO_DIFFERS",
    "DELEGATION_REQUIRED",
    "NOTHING_TO_DELEGATE",
    "agree_to_of",
    "digest_of",
    "for_scheduled_start",
    "grant",
    "holding",
    "holding_for",
    "read_under",
    "reads_of",
    "reason_of",
    "require_for_move",
    "revoke",
    "script_digest_of",
    "state",
    "uncovered",
]
