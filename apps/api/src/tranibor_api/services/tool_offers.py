# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups; each member who takes it has their own (ADR 0338 §1, S102-11).

- **The offer.** The owner of an automation offers ONE revision of it (`offer`): its recipe is kept whole on
  the offer (script, digest, `tools`, `parameters`), with the groups that may take it, a description and the
  values a member starts from. Only its owner offers it (`person_artifacts.owned_head`: 404 for anyone else);
  a revision that reads the files of its discussion is not offered (they are its owner's), nor is a copy
  taken from someone else's offer. The owner withdraws it (`withdraw`): nobody takes it any more, and the
  copies already taken keep running.
- **The approval.** An offer is code others will run: the organisation's administrators (`tools:grant`, the
  router checks it) read its script, tools and form and `approve` it, naming the digest of the script they
  read (409 `digest_mismatch` otherwise), or `refuse` it. A newer revision is a new offer, approved again.
  `revoke` takes an approval back: every copy that follows the offer has its schedule stopped, its owner
  told in person (`make_again.stop_schedule`, the notice `automation_stopped`), and its runs refused
  (`copy_refusal`, `offer_revoked`).
- **The take.** A member of a named group lists the approved offers (`offered_to_me`) and `take`s one: a
  discussion of the assistant the revision was made with is opened for them, and in it an artifact of their
  own whose first revision is a note of the platform's (never the offer owner's output) with the offered
  recipe beside it, the offer's values, no schedule, and `taken_offer_id` naming the offer. It runs as them,
  so each member reads only what they may read. Refused (422 `offer_out_of_reach`, naming the connectors)
  when the member does not reach every operation the recipe names, as their own recipe would be.
- **The script stays the owner's.** A copy runs only the recipe of the offer it follows (`copy_refusal`,
  409 `taken_tool` for another revision), and its discussion proposes and starts no make
  (`refuse_in_a_taken_discussion`). The member changes values, the schedule and runs, never the code.
- **Updates.** When a newer revision of the same tool is approved for one of their groups, the copy's page
  says so (`offers_of_artifact`, `newer`); the member moves to it by a gesture (`follow`): the copy's next
  version is its latest content again with the newer recipe beside it, and their values are kept when they
  still fit the newer form (otherwise the answer says what to fix, and the offer's values run until then).
- **What the owner sees.** Who took the offer and on which revision (`takers`), never their outputs or runs:
  a copy is its member's artifact, and its owner's door answers anyone else 404.
- **What the administrator reads** (ADR 0341 §5, S102-19). On a pending offer, besides its script, the
  `review`: the last approved revision of the same tool (approved, then maybe withdrawn or revoked), each
  revision since it up to the offered one with the assistant's sentence of what it changes (the recipe's
  `summary`, which a revision proposed as edits carries, S102-17) or else what was asked for (`question`), the
  unified diff of the approved script to the offered one (`DIFF_CHARS` at most, `diff_truncated` when cut),
  and the figures of the offered revision's last replay (ADR 0341 §3) when there is one. The administrators'
  list alone carries it: the owner's and the members' answers never do.
"""

from __future__ import annotations

import difflib
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.make import Recipe, tool_names
from tranibor_core.recipe_parameters import ParametersError, ordered, params_problem, read_parameters

from ..audit import record as audit
from ..db.models import AgentSessionRecord, AssistantInstallation, Organization, ToolOffer, User
from ..db.session import in_platform_scope
from ..decision_session import require_person_session
from ..errors import ApiError, not_found
from ..rbac import Permission, Principal
from ..schemas.tool_offers import (
    ArtifactOffers,
    TakenFrom,
    ToolFollowed,
    ToolOfferCreate,
    ToolOfferFigure,
    ToolOfferList,
    ToolOfferReplay,
    ToolOfferReview,
    ToolOfferRevisionNote,
    ToolOfferState,
    ToolOfferTaker,
    ToolOfferTool,
    ToolTaken,
)
from ..schemas.tool_offers import ToolOffer as ToolOfferDto
from . import make_jobs, person_artifacts, recipe_replays, recipe_tools
from .assistant_access import holds
from .connector_persons import groups_of_user
from .personal_spaces import personal_space

PENDING: Final = "pending"
APPROVED: Final = "approved"
REFUSED: Final = "refused"
WITHDRAWN: Final = "withdrawn"
REVOKED: Final = "revoked"
#: The refusals, each with its `code`.
TAKEN_TOOL: Final = "taken_tool"
OFFER_REVOKED: Final = "offer_revoked"
OUT_OF_REACH: Final = "offer_out_of_reach"
DIGEST_MISMATCH: Final = "digest_mismatch"
#: The note a copy's first revision is: the platform's words, nothing of the offer owner's output.
#: The longest diff an approval card carries, in characters; `diff_truncated` says when it was cut.
DIFF_CHARS: Final = 64_000
#: The most revisions an approval card lists, the newest kept.
MAX_NOTES: Final = 50
TAKEN_NOTE: Final = (
    "# {title}\n\nYou took this tool from an offer approved in your organisation. Its script is its owner's; "
    "the values, the schedule and the runs are yours, and it reads only what you may read.\n\n"
    "Set its values and run it: its first run makes this artifact's next version."
)


def _refused(status: int, code: str, sentence: str, **extra: Any) -> ApiError:
    title = {403: "Forbidden", 404: "Not Found", 409: "Conflict", 422: "Unprocessable Entity"}[status]
    return ApiError(status, title, sentence, extra={"code": code, **extra})


def _recipe(offer: ToolOffer) -> Recipe:
    return Recipe.model_validate(offer.recipe)


def _state(offer: ToolOffer) -> ToolOfferState:
    state = offer.state
    return state if state in (PENDING, APPROVED, REFUSED, WITHDRAWN, REVOKED) else PENDING  # type: ignore[return-value]


async def _names(session: AsyncSession, user_ids: set[str]) -> dict[str, str]:
    """How a member is named to another: their display name, else their address."""
    if not user_ids:
        return {}
    rows = await session.execute(select(User.id, User.display_name, User.email).where(User.id.in_(user_ids)))
    return {str(uid): str(name or email) for uid, name, email in rows.tuples()}


def _dto(
    offer: ToolOffer,
    owner: str,
    *,
    takers: list[ToolOfferTaker] | None = None,
    taken_artifact_id: str | None = None,
) -> ToolOfferDto:
    recipe = _recipe(offer)
    return ToolOfferDto(
        id=offer.id,
        artifact_id=offer.artifact_id,
        title=offer.title,
        description=offer.description,
        owner=owner,
        version=offer.version,
        script_digest=offer.script_digest,
        script=recipe.script,
        question=recipe.question,
        tools=[ToolOfferTool(connector=t.connector, operations=list(t.operations)) for t in recipe.tools],
        parameters=ordered(recipe.parameters),  # the order the form was written in (S63-156)
        params=dict(offer.params or {}),
        groups=list(offer.groups or []),
        state=_state(offer),
        created_at=offer.created_at,
        decided_by=offer.decided_by,
        decided_at=offer.decided_at,
        reason=offer.reason,
        withdrawn_at=offer.withdrawn_at,
        takers=takers or [],
        taken_artifact_id=taken_artifact_id,
    )


async def _dtos(session: AsyncSession, offers: list[ToolOffer]) -> list[ToolOfferDto]:
    names = await _names(session, {o.owner_user_id for o in offers})
    return [_dto(o, names.get(o.owner_user_id, "")) for o in offers]


# -- the owner -----------------------------------------------------------------------------------------------


async def offer(
    session: AsyncSession, principal: Principal, artifact_id: str, body: ToolOfferCreate
) -> ToolOfferDto:
    """The owner offers one revision of their automation to groups of the organisation; pending until an
    administrator approves it. 404 for anyone but its owner; 409 `taken_tool` for a copy taken from an offer,
    `no_recipe` or `revision_not_a_recipe`, `offer_reads_files`, `already_offered`; 422 `params_refused`."""
    from .make_again import NO_RECIPE, NOT_A_RECIPE

    require_person_session(principal, "offering a tool")
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    if person_artifacts.taken_offer_of(head) is not None:
        raise _refused(
            409,
            TAKEN_TOOL,
            "you took this tool from someone else's offer: its script is its owner's, and only they offer it",
        )
    made = (
        await person_artifacts.made_revision(session, head)
        if body.version is None
        else await person_artifacts.made_revision_at(session, head, body.version)
    )
    recipe = make_jobs.recipe_of(made) if made is not None else None
    if made is None or recipe is None:
        code = NO_RECIPE if body.version is None else NOT_A_RECIPE
        raise _refused(409, code, "only a revision a script made is offered: this one has no recipe")
    if recipe.inputs:
        raise _refused(
            409,
            "offer_reads_files",
            "this revision reads files of your discussion, which are yours: a tool offered to others reads "
            "through its connectors only",
        )
    if recipe.tools:
        await recipe_tools.refuse_when_off(session, head.org_id)
    groups = sorted({g.strip() for g in body.groups if g.strip()})
    if not groups:
        raise _refused(422, "no_group", "an offer names at least one group of the organisation")
    params = dict(recipe.params) if body.params is None else dict(body.params)
    try:
        problem = (
            params_problem(read_parameters(recipe.parameters), params)
            if recipe.parameters is not None
            else ("this revision declares no parameters: it takes no values" if params else None)
        )
    except ParametersError as unreadable:
        problem = str(unreadable)
    if problem is not None:
        raise _refused(422, make_jobs.PARAMS_REFUSED, problem)
    open_ = await session.execute(
        select(ToolOffer.id).where(
            ToolOffer.artifact_id == head.id,
            ToolOffer.script_digest == recipe.script_digest,
            ToolOffer.state.in_([PENDING, APPROVED]),
        )
    )
    if open_.first() is not None:
        raise _refused(
            409, "already_offered", "this revision is already offered: withdraw that offer to offer it again"
        )
    installation = head.installation_id
    if installation is None:
        record = await session.get(AgentSessionRecord, head.origin)
        installation = record.installation_id if record is not None else None
    row = ToolOffer(
        org_id=head.org_id,
        owner_user_id=head.owner_user_id,
        artifact_id=head.id,
        version=made.version,
        script_digest=recipe.script_digest,
        recipe=recipe.model_dump(mode="json"),
        params=params,
        groups=groups,
        title=(head.title or head.name)[:300],
        description=body.description.strip(),
        installation_id=installation,
        state=PENDING,
    )
    session.add(row)
    await session.flush()
    await audit(
        session,
        principal,
        "tool_offer.offered",
        org_id=head.org_id,
        target_type="tool_offer",
        target_id=row.id,
        artifact=head.id,
        version=made.version,
        script_digest=recipe.script_digest,
        groups=groups,
    )
    return _dto(row, principal.email)


async def _takers(session: AsyncSession, offers: list[ToolOffer]) -> dict[str, list[ToolOfferTaker]]:
    """For each offer, who took it and follows it: a name, the offer's revision and a date, nothing else."""
    by_id = {o.id: o for o in offers}
    async with in_platform_scope(session):  # a copy is its member's: its owner's id and date only are read
        copies = await person_artifacts.copies_taken(session, list(by_id))
    names = await _names(session, {c.owner_user_id for c in copies})
    found: dict[str, list[ToolOfferTaker]] = {}
    for copy in copies:
        found.setdefault(copy.offer_id, []).append(
            ToolOfferTaker(
                member=names.get(copy.owner_user_id, ""),
                version=by_id[copy.offer_id].version,
                taken_at=copy.taken_at,
            )
        )
    return found


async def offers_of_artifact(session: AsyncSession, principal: Principal, artifact_id: str) -> ArtifactOffers:
    """The offers on an automation's page: those its owner made of it, with who took each; or, for a copy a
    member took, the offer it follows and a newer approved one. 404 for anyone but its owner; 409
    `no_recipe` for an artifact no make wrote."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    followed = person_artifacts.taken_offer_of(head)
    if followed is not None:
        current = await session.get(ToolOffer, followed)
        if current is None:
            return ArtifactOffers(artifact_id=head.id, items=[])
        names = await _names(session, {current.owner_user_id})
        newer = await _newer(session, principal, current)
        return ArtifactOffers(
            artifact_id=head.id,
            items=[],
            taken=TakenFrom(
                offer=_dto(current, names.get(current.owner_user_id, "")),
                newer=_dto(newer, names.get(newer.owner_user_id, "")) if newer is not None else None,
                revoked=current.state == REVOKED,
            ),
        )
    if await person_artifacts.made_revision(session, head) is None:
        from .make_again import NO_RECIPE

        raise _refused(409, NO_RECIPE, "this artifact was not made by a script: it has no tool to offer")
    offers = list(
        (
            await session.execute(
                select(ToolOffer)
                .where(ToolOffer.artifact_id == head.id, ToolOffer.owner_user_id == head.owner_user_id)
                .order_by(ToolOffer.created_at.desc(), ToolOffer.id.desc())
            )
        ).scalars()
    )
    takers = await _takers(session, offers)
    return ArtifactOffers(
        artifact_id=head.id,
        items=[_dto(o, principal.email, takers=takers.get(o.id, [])) for o in offers],
    )


async def withdraw(
    session: AsyncSession, principal: Principal, artifact_id: str, offer_id: str
) -> ToolOfferDto:
    """The owner withdraws an offer of their automation (idempotent): nobody takes it any more; the copies
    already taken keep running. 404 for anyone else."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    row = await session.get(ToolOffer, offer_id)
    if row is None or row.artifact_id != head.id or row.owner_user_id != head.owner_user_id:
        raise not_found("Tool offer", offer_id)
    if row.state in (PENDING, APPROVED):
        row.state, row.withdrawn_at = WITHDRAWN, utcnow()
        await session.flush()
        await audit(
            session,
            principal,
            "tool_offer.withdrawn",
            org_id=row.org_id,
            target_type="tool_offer",
            target_id=row.id,
        )
    return _dto(row, principal.email)


# -- the administrators --------------------------------------------------------------------------------------


def _was_approved(offer: ToolOffer) -> bool:
    """Whether an administrator approved the offer, whatever happened to it since: still approved, revoked,
    or withdrawn after its approval (a pending offer withdrawn was never decided)."""
    return offer.state in (APPROVED, REVOKED) or (offer.state == WITHDRAWN and offer.decided_by is not None)


def unified_diff(before: str, after: str, *, before_label: str, after_label: str) -> tuple[str, bool]:
    """The unified diff of `before` to `after`, at most `DIFF_CHARS` characters, cut at a line; and whether it
    was cut."""
    text = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=before_label,
            tofile=after_label,
        )
    )
    if len(text) <= DIFF_CHARS:
        return text, False
    cut = text.rfind("\n", 0, DIFF_CHARS)
    return text[: cut + 1 if cut >= 0 else DIFF_CHARS], True


def _notes(recipes: list[tuple[int, dict[str, Any]]], since: str | None) -> list[ToolOfferRevisionNote]:
    """One note per revision of the recipe: a version whose script is the one before it again (a run again),
    or the approved one's (`since`) for the first, is not one. The newest `MAX_NOTES`."""
    notes: list[ToolOfferRevisionNote] = []
    previous = since
    for version, recipe in recipes:
        digest = str(recipe.get("script_digest") or "")
        if digest == previous:
            continue
        previous = digest
        summary = recipe.get("summary")
        notes.append(
            ToolOfferRevisionNote(
                version=version,
                script_digest=digest,
                summary=summary.strip() if isinstance(summary, str) and summary.strip() else None,
                question=str(recipe.get("question") or ""),
            )
        )
    return notes[-MAX_NOTES:]


async def last_replay(session: AsyncSession, offer: ToolOffer) -> ToolOfferReplay | None:
    """The figures of the offered revision's last replay on a previous run's trace (ADR 0341 §3 and §5), for
    its approval card; None until one ended.

    Only its owner's replays of the offered artifact count (`automations.run_items`: their personal space,
    the work items whose `Again` names this artifact), and of those only a replay whose script is the
    offered one (`recipe_replays.replayed_digest` equals `offer.script_digest`): a replay of an older
    revision, or of a proposal never offered, is never shown for this offer. The newest that ended wins,
    failed or not; its figures beside the run it replayed (`recipe_replays.comparison`). `run_id` is the
    replay's own run (its work item), `at` when it ended. Among the `MAX_RUNS` newest runs of the tool."""
    from .automations import Owned, run_items  # `automations` reads `make_again`, which reads this module

    runs = await run_items(session, Owned(offer.artifact_id, offer.org_id, offer.owner_user_id), [])
    ended = [
        item
        for item in runs
        if item.closed_at is not None and recipe_replays.replayed_digest(item) == offer.script_digest
    ]
    if not ended:
        return None
    newest = max(ended, key=lambda item: (item.closed_at, item.created_at))
    _, changes = await recipe_replays.comparison(session, newest)
    return ToolOfferReplay(
        run_id=newest.id,
        at=newest.closed_at,
        figures=[
            ToolOfferFigure(
                name=change.name, before=change.before, after=change.after, difference=change.difference
            )
            for change in changes
        ],
    )


async def review_of(session: AsyncSession, offer: ToolOffer) -> ToolOfferReview:
    """What an administrator reads beside a pending offer's script (the module's docstring)."""
    approved = next(
        (
            row
            for row in (
                await session.execute(
                    select(ToolOffer)
                    .where(
                        ToolOffer.org_id == offer.org_id,
                        ToolOffer.artifact_id == offer.artifact_id,
                        ToolOffer.id != offer.id,
                        ToolOffer.version <= offer.version,
                    )
                    .order_by(ToolOffer.version.desc(), ToolOffer.created_at.desc(), ToolOffer.id.desc())
                )
            ).scalars()
            if _was_approved(row)
        ),
        None,
    )
    after = approved.version if approved is not None else None
    recipes = await person_artifacts.recipes_of_offered(
        session, offer.artifact_id, after=after, upto=offer.version
    )
    diff: str | None = None
    truncated = False
    if approved is not None:
        diff, truncated = unified_diff(
            _recipe(approved).script,
            _recipe(offer).script,
            before_label=f"version {approved.version} (approved)",
            after_label=f"version {offer.version} (offered)",
        )
    return ToolOfferReview(
        approved_version=after,
        approved_offer_id=approved.id if approved is not None else None,
        revisions=_notes(recipes, approved.script_digest if approved is not None else None),
        diff=diff,
        diff_truncated=truncated,
        replay=await last_replay(session, offer),
    )


async def admin_list(session: AsyncSession, organisation: Organization, *, can_decide: bool) -> ToolOfferList:
    """Every offer of the organisation, pending first, then the newest: what an administrator reviews. Each
    pending offer carries its `review` (ADR 0341 §5)."""
    offers = list(
        (
            await session.execute(
                select(ToolOffer)
                .where(ToolOffer.org_id == organisation.id)
                .order_by(ToolOffer.created_at.desc(), ToolOffer.id.desc())
            )
        ).scalars()
    )
    offers.sort(key=lambda o: o.state != PENDING)
    items = await _dtos(session, offers)
    for offer, item in zip(offers, items, strict=True):
        if offer.state == PENDING:
            item.review = await review_of(session, offer)
    return ToolOfferList(items=items, can_decide=can_decide)


async def _of_organisation(session: AsyncSession, organisation: Organization, offer_id: str) -> ToolOffer:
    row = await session.get(ToolOffer, offer_id)
    if row is None or row.org_id != organisation.id:
        raise not_found("Tool offer", offer_id)
    return row


async def _decided(
    session: AsyncSession, principal: Principal, row: ToolOffer, state: str, reason: str | None
) -> ToolOfferDto:
    row.state, row.decided_by, row.decided_at = state, principal.email, utcnow()
    row.reason = (reason or "").strip() or None
    await session.flush()
    await audit(
        session,
        principal,
        f"tool_offer.{state}",
        org_id=row.org_id,
        target_type="tool_offer",
        target_id=row.id,
        script_digest=row.script_digest,
        reason=row.reason,
    )
    return (await _dtos(session, [row]))[0]


async def approve(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    offer_id: str,
    script_digest: str | None,
) -> ToolOfferDto:
    """An administrator approves a pending offer for the digest of the script they read: 409 `not_pending`
    for one already decided, `digest_mismatch` when the digest named is not the offer's."""
    row = await _of_organisation(session, organisation, offer_id)
    if row.state != PENDING:
        raise _refused(409, "not_pending", f"this offer is {row.state}: only a pending offer is approved")
    if script_digest != row.script_digest:
        raise _refused(
            409,
            DIGEST_MISMATCH,
            "an approval names the digest of the script it approves, and this is not the offered script's",
        )
    return await _decided(session, principal, row, APPROVED, None)


async def refuse(
    session: AsyncSession, principal: Principal, organisation: Organization, offer_id: str, reason: str | None
) -> ToolOfferDto:
    """An administrator refuses a pending offer, saying why: nobody takes it."""
    row = await _of_organisation(session, organisation, offer_id)
    if row.state != PENDING:
        raise _refused(409, "not_pending", f"this offer is {row.state}: only a pending offer is refused")
    return await _decided(session, principal, row, REFUSED, reason)


async def revoke(
    session: AsyncSession, principal: Principal, organisation: Organization, offer_id: str, reason: str | None
) -> ToolOfferDto:
    """An administrator takes an approval back (an approved or withdrawn offer): nobody takes it any more,
    every copy that follows it has its schedule stopped with a notice that says why, and its runs are refused.
    Idempotent."""
    from .make_again import stop_schedule

    row = await _of_organisation(session, organisation, offer_id)
    if row.state == REVOKED:
        return (await _dtos(session, [row]))[0]
    if row.state not in (APPROVED, WITHDRAWN):
        raise _refused(409, "not_approved", f"this offer is {row.state}: only an approval is revoked")
    decided = await _decided(session, principal, row, REVOKED, reason)
    why = "an administrator revoked the approval of the tool it was taken from" + (
        f" ({row.reason})" if row.reason else ""
    )
    async with in_platform_scope(session):
        copies = await person_artifacts.copies_taken(session, [row.id])
        for copy in copies:
            await stop_schedule(session, copy.artifact_id, why)
    return decided


# -- the members ---------------------------------------------------------------------------------------------


async def _member_groups(session: AsyncSession, principal: Principal, org_id: str) -> frozenset[str] | None:
    return await groups_of_user(session, org_id, principal.user_id)


def _named(offer: ToolOffer, groups: frozenset[str] | None) -> bool:
    return bool(groups and groups & set(offer.groups or []))


async def offered_to_me(session: AsyncSession, principal: Principal) -> ToolOfferList:
    """The approved offers of the caller's organisations that name one of their groups, and not their own:
    what they may take, each with the copy they already took of that tool."""
    organisations = list(
        (
            await session.execute(
                select(Organization).where(Organization.slug.in_(sorted(principal.org_roles)))
            )
        ).scalars()
    )
    offered: list[ToolOffer] = []
    for organisation in organisations:
        groups = await _member_groups(session, principal, organisation.id)
        rows = (
            await session.execute(
                select(ToolOffer)
                .where(
                    ToolOffer.org_id == organisation.id,
                    ToolOffer.state == APPROVED,
                    ToolOffer.owner_user_id != principal.user_id,
                )
                .order_by(ToolOffer.created_at.desc(), ToolOffer.id.desc())
            )
        ).scalars()
        offered.extend(row for row in rows if _named(row, groups))
    taken = await _taken_of_tools(session, principal, {o.artifact_id for o in offered})
    names = await _names(session, {o.owner_user_id for o in offered})
    return ToolOfferList(
        items=[
            _dto(o, names.get(o.owner_user_id, ""), taken_artifact_id=taken.get(o.artifact_id))
            for o in offered
        ]
    )


async def _taken_of_tools(session: AsyncSession, principal: Principal, tools: set[str]) -> dict[str, str]:
    """`{tool (the owner's artifact id): the caller's copy}`, whichever offer of the tool the copy follows."""
    if not tools:
        return {}
    offers = (
        await session.execute(
            select(ToolOffer.id, ToolOffer.artifact_id).where(ToolOffer.artifact_id.in_(tools))
        )
    ).tuples()
    tool_of = {str(offer_id): str(tool) for offer_id, tool in offers}
    mine = await person_artifacts.taken_by(session, principal, list(tool_of))
    return {tool_of[offer_id]: copy_id for offer_id, copy_id in mine.items()}


async def _offered_to(session: AsyncSession, principal: Principal, offer_id: str) -> ToolOffer:
    """An approved offer that names one of the caller's groups, of an organisation they belong to, not
    theirs; 404 otherwise, as if it did not exist."""
    row = await session.get(ToolOffer, offer_id)
    organisation = await session.get(Organization, row.org_id) if row is not None else None
    if (
        row is None
        or organisation is None
        or organisation.slug not in principal.org_roles
        or row.state != APPROVED
        or row.owner_user_id == principal.user_id
        or not _named(row, await _member_groups(session, principal, row.org_id))
    ):
        raise not_found("Tool offer", offer_id)
    return row


async def _check_reach(session: AsyncSession, principal: Principal, row: ToolOffer, recipe: Recipe) -> None:
    """The member reaches every operation the recipe names, as their own recipe would (ADR 0334 §1, §10):
    422 `offer_out_of_reach` naming the connectors and each operation otherwise."""
    if recipe.tools:
        await recipe_tools.refuse_when_off(session, row.org_id)
    organisation = await session.get(Organization, row.org_id)
    user = await session.get(User, principal.user_id)
    if organisation is None or user is None:
        raise not_found("Tool offer", row.id)
    space = await personal_space(session, organisation, user)
    found = await recipe_tools.owner_reach(session, space, user.id)
    refused: dict[str, str] = {}
    for name in tool_names(list(recipe.tools)):
        why = await recipe_tools.refusal_of(session, space, found, name)
        if why is not None:
            refused[name] = why
    if refused:
        connectors = sorted({name.partition("__")[0] for name in refused})
        raise ApiError(
            422,
            "Unprocessable Entity",
            f"this tool calls connectors you do not reach: {', '.join(connectors)}. Ask an administrator to "
            "open them to you, then take it",
            errors=[
                {"code": OUT_OF_REACH, "loc": ["tools", name], "msg": why} for name, why in refused.items()
            ],
            extra={"code": OUT_OF_REACH, "connectors": connectors},
        )


def _copy_recipe(row: ToolOffer) -> dict[str, Any]:
    """The offered recipe as a copy keeps it: the offer's values, the offer in place of the owner's run."""
    marker = f"offer:{row.id}"
    recipe = _recipe(row).model_copy(
        update={"params": dict(row.params or {}), "work_item_id": marker, "run_id": marker}
    )
    return recipe.model_dump(mode="json")


async def take(session: AsyncSession, principal: Principal, offer_id: str) -> ToolTaken:
    """The member takes an approved offer: an automation of their own in their personal space (module
    docstring). 404 for an offer they may not take; 409 `already_taken` (with `artifact_id`); 403
    `not_in_audience` when they do not use the assistant it runs under; 422 `offer_out_of_reach`."""
    from ..object_store import object_store
    from .assistant_conversations import open_assistant_conversation

    require_person_session(principal, "taking a tool")
    row = await _offered_to(session, principal, offer_id)
    already = (await _taken_of_tools(session, principal, {row.artifact_id})).get(row.artifact_id)
    if already is not None:
        raise _refused(
            409, "already_taken", "you already took this tool: open it to run it", artifact_id=already
        )
    recipe = _recipe(row)
    await _check_reach(session, principal, row, recipe)
    organisation = await session.get(Organization, row.org_id)
    installation = (
        await session.get(AssistantInstallation, row.installation_id) if row.installation_id else None
    )
    if organisation is None or installation is None:
        raise _refused(409, "assistant_gone", "the assistant this tool runs under is no longer installed")
    if not holds(principal, Permission.ASSISTANT_USE, organisation.slug, installation):
        raise _refused(
            403, "not_in_audience", "this tool runs under an assistant you do not use: ask its owners for it"
        )
    record = await open_assistant_conversation(session, principal, organisation.slug, installation.slug, None)
    record.title = row.title[:200]
    head, revision = await person_artifacts.write_taken_revision(
        session,
        object_store(),
        org_id=row.org_id,
        owner_user_id=principal.user_id,
        origin=record.id,
        name=recipe.output,
        title=row.title,
        content=TAKEN_NOTE.format(title=row.title),
        offer_id=row.id,
        recipe=_copy_recipe(row),
    )
    record.messages = [
        *(record.messages or []),
        {
            "role": "assistant",
            "content": f"This discussion holds the tool {row.title}, which you took from an offer. Its "
            "script is its owner's: set its values, its schedule and run it from its page; no other make is "
            "started here.",
        },
    ]
    await session.flush()
    await audit(
        session,
        principal,
        "tool_offer.taken",
        org_id=row.org_id,
        target_type="tool_offer",
        target_id=row.id,
        artifact=head.id,
    )
    return ToolTaken(artifact_id=head.id, offer_id=row.id, version=revision.version)


async def _newer(session: AsyncSession, principal: Principal, current: ToolOffer) -> ToolOffer | None:
    """The newest approved offer of the same tool, made after the one the copy follows, that names one of the
    member's groups."""
    groups = await _member_groups(session, principal, current.org_id)
    rows = (
        await session.execute(
            select(ToolOffer)
            .where(
                ToolOffer.artifact_id == current.artifact_id,
                ToolOffer.state == APPROVED,
                ToolOffer.id != current.id,
                ToolOffer.created_at >= current.created_at,
            )
            .order_by(ToolOffer.created_at.desc(), ToolOffer.id.desc())
        )
    ).scalars()
    return next(
        (r for r in rows if _named(r, groups) and r.script_digest != current.script_digest),
        None,
    )


async def follow(
    session: AsyncSession, principal: Principal, artifact_id: str, offer_id: str
) -> ToolFollowed:
    """The member moves their copy to a newer approved revision of the same tool (module docstring). 404 for
    anyone but the copy's owner and for an offer they may not take; 409 `not_taken`, `not_newer`."""
    from ..object_store import object_store

    require_person_session(principal, "moving a tool to its newer revision")
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    followed = person_artifacts.taken_offer_of(head)
    current = await session.get(ToolOffer, followed) if followed is not None else None
    if current is None:
        raise _refused(409, "not_taken", "this automation was not taken from an offer: it follows none")
    target = await _offered_to(session, principal, offer_id)
    if target.artifact_id != current.artifact_id or target.id == current.id:
        raise not_found("Tool offer", offer_id)
    if target.created_at < current.created_at:
        raise _refused(409, "not_newer", "this copy follows a newer revision of the tool already")
    recipe = _recipe(target)
    await _check_reach(session, principal, target, recipe)
    made = await person_artifacts.made_revision(session, head)
    before = make_jobs.recipe_of(made) if made is not None else None
    values = (
        make_jobs.current_params(person_artifacts.recipe_params_of(head, before.script_digest), before)
        if before is not None
        else {}
    )
    revision = await person_artifacts.follow_offer(
        session, object_store(), head, target.id, _copy_recipe(target)
    )
    problem: str | None = None
    kept = False
    if recipe.parameters is not None and values:
        problem = params_problem(read_parameters(recipe.parameters), values)
        if problem is None:
            await person_artifacts.keep_recipe_params(session, head, principal, recipe.script_digest, values)
            kept = True
    await audit(
        session,
        principal,
        "tool_offer.followed",
        org_id=target.org_id,
        target_type="tool_offer",
        target_id=target.id,
        artifact=head.id,
        version=revision.version,
    )
    return ToolFollowed(
        artifact_id=head.id,
        offer_id=target.id,
        version=revision.version,
        params_kept=kept,
        params_problem=(
            f"your values do not fit the newer form: {problem}. The offer's values run until you set them"
            if problem is not None
            else None
        ),
    )


# -- what a copy runs, and where it is held ------------------------------------------------------------------


async def copy_refusal(session: AsyncSession, offer_id: str | None, recipe: Recipe) -> ApiError | None:
    """Why a copy taken from the offer `offer_id` may not run `recipe` now, or None (and None for an
    automation taken from no offer): its approval was revoked (`offer_revoked`, which stops its schedule), or
    the recipe is not the one of the offer it follows (`taken_tool`: its script is its owner's)."""
    if offer_id is None:
        return None
    row = await session.get(ToolOffer, offer_id)
    if row is None or row.state == REVOKED:
        return _refused(
            409,
            OFFER_REVOKED,
            "an administrator revoked the approval of the tool this was taken from: it no longer runs",
        )
    if recipe.script_digest != row.script_digest:
        return _refused(
            409,
            TAKEN_TOOL,
            "you took this tool from an offer: it runs the revision it follows, whose script is its owner's; "
            "move it to a newer revision when one is approved",
        )
    return None


async def refuse_in_a_taken_discussion(session: AsyncSession, record: AgentSessionRecord) -> None:
    """A discussion that holds a taken tool proposes and starts no make (409 `taken_tool`): a make there
    would write the copy's next version with another script."""
    if await person_artifacts.holds_a_taken_tool(session, record.id):
        raise _refused(
            409,
            TAKEN_TOOL,
            "this discussion holds a tool you took from an offer: its script is its owner's, and no make is "
            "started here; run it from its page, or ask for a new make in another discussion",
        )


__all__ = [
    "APPROVED",
    "OFFER_REVOKED",
    "OUT_OF_REACH",
    "PENDING",
    "REVOKED",
    "TAKEN_TOOL",
    "admin_list",
    "approve",
    "copy_refusal",
    "follow",
    "last_replay",
    "offer",
    "offered_to_me",
    "offers_of_artifact",
    "refuse",
    "refuse_in_a_taken_discussion",
    "review_of",
    "revoke",
    "take",
    "unified_diff",
    "withdraw",
]
