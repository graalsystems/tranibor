# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295): `GET /me/artifacts`, `GET|DELETE /artifacts/{id}`,
`PUT|DELETE /artifacts/{id}/keep` (S95-04), `GET /artifacts/{id}/versions/{version}`, its `/content` and its
`/export` (S95-03); and how one is shared (S95-06): `GET|POST /artifacts/{id}/grants`,
`DELETE /artifacts/{id}/grants/{grant_id}`, `POST /artifacts/{id}/publish`, `GET /me/artifacts/shared`;
and where one that runs is opened (S95-15, ADR 0301): `POST /artifacts/{id}/versions/{version}/page`;
and how one a make wrote is made again from its recipe (S97-11, ADR 0309 §5): `POST /artifacts/{id}/again`, by
its owner's hand, and `GET|PUT|DELETE /artifacts/{id}/schedule`, on its owner's schedule
(`services.make_again`), which `POST /artifacts/{id}/schedule/rehearse` tests now (S102-27); its recipe as its
owner manages it (S102-06, ADR 0334): `GET /artifacts/{id}/recipe` (`services.automations`); and the form of
its recipe (S102-05, ADR 0334 §5): `GET|PUT /artifacts/{id}/recipe/params`, and `GET
/artifacts/{id}/recipe/options` for a table column's values (`services.recipe_params`); and the agreement to
its reads in its owner's name on its schedule (S102-12, ADR 0338 §2, §4): `GET|POST|DELETE
/artifacts/{id}/delegation` (`services.automation_delegations`).

A ticket's output is shared here too (S95-11, ADR 0295 §14): `POST /work-items/{id}/artifacts/{ref}/share`
copies it to an artifact the caller owns, and everything after it goes through the routes above
(`services.shared_outputs`).

A person's artifact is its owner's, and its readers' for the one version that is published: another member,
and an administrator whatever their role, is answered 404 on every one of these, as if it did not exist;
never 403. No route here selects a head or a revision: each gets its head from a door of
`person_artifacts`, which asks `artifact_access.readable` (ADR 0295 §8). The five routes that READ
(`getArtifact`, `getArtifactVersion`, its content, its export, its page's address) take `readable_head` and
answer a reader in the reader's view, for the published version only; every other route takes `owned_head`,
and a reader is answered 404 there. No revision is written here: one is written by the assistant's tools
(S95-03, `services.conversation_documents`), and an export is rendered, never stored
(`services.artifact_exports`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from typing import Annotated, Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Query, Request, Response, status
from tranibor_contracts import ARTIFACT_TYPES, Artifact, ArtifactProducer
from tranibor_core.recipe_parameters import ordered
from tranibor_core.recipe_trace import MAX_CALL_BYTES, MAX_RUN_BYTES

from ..db.models import ArtifactRecord
from ..db.models import ArtifactSchedule as ArtifactScheduleRow
from ..deps import Config, Db, Me, Pagination
from ..errors import not_found, unprocessable
from ..object_store import object_store
from ..origin_guard import console_of
from ..schemas.delegations import AutomationDelegation, AutomationDelegationCreate
from ..schemas.person_artifacts import (
    ArtifactAgain,
    ArtifactGrantCreate,
    ArtifactGrantDto,
    ArtifactGrants,
    ArtifactHeadDetail,
    ArtifactHeadDto,
    ArtifactHeadPage,
    ArtifactHeadSchedule,
    ArtifactMadeAgain,
    ArtifactOwner,
    ArtifactPublish,
    ArtifactRecipe,
    ArtifactRecipeOption,
    ArtifactRecipeOptions,
    ArtifactRecipeParams,
    ArtifactRecipeParamsSet,
    ArtifactRecipeReach,
    ArtifactRecipeRevision,
    ArtifactReplay,
    ArtifactSchedule,
    ArtifactScheduleSet,
    ArtifactTicketSource,
    AutomationRun,
    AutomationRunCall,
    AutomationRunDetail,
    AutomationRunFigure,
    AutomationRunFigureChange,
    AutomationRunList,
    AutomationRunTrace,
    AutomationRunTraceCall,
    AutomationRunTraceCallPage,
    AutomationSuspension,
    PageAddress,
    PageRecords,
    PageRecordsCollection,
    SharedArtifactDetail,
    SharedArtifactDto,
    SharedArtifactPage,
    SharedOutput,
)
from ..schemas.tickets import ArtifactPage
from ..services import (
    artifact_exports,
    artifact_grants,
    artifact_pages,
    artifact_records,
    automation_delegations,
    automations,
    make_again,
    person_artifacts,
    recipe_params,
    scheduled_heads,
    shared_outputs,
)
from ..services.artifacts import content_headers, content_or_conflict, to_contract

#: The extension of a source that runs as a page or is drawn as a diagram, for its download.
EXTENSIONS = {type_: ARTIFACT_TYPES[type_].extension for type_ in artifact_pages.TYPES}
#: What a reader is told produced a revision: an assistant, and not in which discussion (ADR 0295 §9).
BY_AN_ASSISTANT = "assistant"
#: ... or, for a copy of a ticket's output (S95-11), a ticket: not which one, and not which run.
BY_A_WORK_ITEM = "work-item"

router = APIRouter(tags=["agents"])


async def _dtos(
    session: Db, principal: Me, listed: Sequence[person_artifacts.Listed]
) -> list[ArtifactHeadDto]:
    """Heads as their OWNER is shown them, with the ticket each copy comes from while they read it."""
    sources = await shared_outputs.sources_of(session, principal, listed)
    schedules = await scheduled_heads.of_heads(session, principal, listed)
    return [_dto(each, sources.get(each.head.id), schedules.get(each.head.id)) for each in listed]


async def _owned_dto(session: Db, principal: Me, listed: person_artifacts.Listed) -> ArtifactHeadDto:
    return (await _dtos(session, principal, [listed]))[0]


def _dto(
    listed: person_artifacts.Listed,
    source: shared_outputs.SourceNow | None,
    schedule: ArtifactHeadSchedule | None,
) -> ArtifactHeadDto:
    head = listed.head
    return ArtifactHeadDto(
        id=head.id,
        org=listed.org,
        name=head.name,
        title=head.title,
        layout=head.layout if head.layout in person_artifacts.LAYOUTS else None,
        origin=head.origin,
        source=ArtifactTicketSource(**asdict(source)) if source is not None else None,
        origin_exists=listed.origin_exists,
        kept=head.kept_at is not None,
        kept_at=head.kept_at,
        version=listed.version,
        type=listed.type,
        media_type=listed.media_type,
        size=listed.size,
        restricted=listed.restricted,
        shared=listed.shared,
        published_version=head.published_version if listed.shared else None,
        published_at=head.published_at if listed.shared else None,
        created_at=head.created_at,
        updated_at=head.updated_at,
        schedule=schedule,
    )


def _as_read(row: ArtifactRecord) -> Artifact:
    """A revision as a READER reads it: what it is, its digest, its date, what it was made from and whether
    it is restricted. Not the discussion that wrote it (the producer is `assistant`, without its id), nor the
    ticket it was copied from (`work-item`, without its id), not where its bytes are kept, and not what its
    render check showed, which was told to its owner and the model that wrote it (S97-04)."""
    producer = BY_AN_ASSISTANT if row.source_version is None else BY_A_WORK_ITEM
    return to_contract(row).model_copy(
        update={"produced_by": ArtifactProducer(run_id=producer), "storage_url": None, "checks": None}
    )


def _shared_dto(shown: person_artifacts.SharedListed) -> SharedArtifactDto:
    """The reader's view of a head (ADR 0295 §9): built from named fields, never from the owner's DTO."""
    head, published = shown.head, shown.published
    return SharedArtifactDto(
        id=head.id,
        # What it was when this version was published: never `head.title` or `head.layout`, which a write
        # the owner has not published may have changed since.
        title=person_artifacts.published_title(head),
        layout=person_artifacts.published_layout(head),
        owner=ArtifactOwner(id=head.owner_user_id, display_name=shown.owner_name),
        published_version=published.version,
        published_at=head.published_at,
        made_at=published.created_at,
        type=published.type,
        media_type=published.media_type,
        size=published.size,
        restricted=bool(published.restricted),
    )


@router.get("/me/artifacts", response_model=ArtifactHeadPage, operation_id="listMyArtifacts")
async def list_my_artifacts(
    session: Db,
    principal: Me,
    page: Pagination,
    conversation: Annotated[
        str | None, Query(max_length=64, description="only those this discussion wrote")
    ] = None,
    kept: Annotated[
        bool | None, Query(description="only those the caller kept (true) or did not (false)")
    ] = None,
    scheduled: Annotated[
        bool | None, Query(description="only those with a schedule (true) or without one (false)")
    ] = None,
) -> ArtifactHeadPage:
    """The caller's own artifacts, the last written first, one page at a time (ADR 0206)."""
    listed, meta = await person_artifacts.list_heads(
        session, principal, page, conversation=conversation, kept=kept, scheduled=scheduled
    )
    return ArtifactHeadPage(items=await _dtos(session, principal, listed), meta=meta)


@router.get(
    "/me/artifacts/shared", response_model=SharedArtifactPage, operation_id="listArtifactsSharedWithMe"
)
async def list_artifacts_shared_with_me(session: Db, principal: Me, page: Pagination) -> SharedArtifactPage:
    """The artifacts shared with the caller (ADR 0295 §7 to §9), the last published first, one page at a
    time: each in the reader's view."""
    listed, meta = await person_artifacts.list_shared(session, principal, page)
    return SharedArtifactPage(items=[_shared_dto(item) for item in listed], meta=meta)


@router.get(
    "/artifacts/{id}",
    response_model=ArtifactHeadDetail | SharedArtifactDetail,
    operation_id="getArtifact",
)
async def get_artifact(
    id: str, session: Db, principal: Me, page: Pagination
) -> ArtifactHeadDetail | SharedArtifactDetail:
    """Its owner: the head and its revisions, the newest first (the cursor pages the revisions). A reader:
    the published version and who holds it, nothing else (ADR 0295 §9)."""
    opened = await person_artifacts.readable_head(session, principal, id)
    if not opened.is_owner:
        if opened.published is None:  # `readable` said yes only with a published revision
            raise not_found("Artifact", id)
        shown = person_artifacts.SharedListed(opened.head, opened.published, opened.owner_name)
        return SharedArtifactDetail(**_shared_dto(shown).model_dump(), revision=_as_read(opened.published))
    head = opened.head
    rows, meta = await person_artifacts.versions_of(session, head, page)
    return ArtifactHeadDetail(
        **(await _owned_dto(session, principal, await person_artifacts.shown(session, head))).model_dump(),
        versions=ArtifactPage(items=[to_contract(row) for row in rows], meta=meta),
    )


@router.delete("/artifacts/{id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteArtifact")
async def delete_artifact(id: str, session: Db, principal: Me) -> Response:
    """The owner erases the artifact: its bytes first, then its revisions, its grants and its head; one
    audit row. Its readers are answered 404 at their next request."""
    head = await person_artifacts.owned_head(session, principal, id)
    await person_artifacts.erase_head(session, object_store(), head, principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put("/artifacts/{id}/keep", response_model=ArtifactHeadDto, operation_id="keepArtifact")
async def keep_artifact(id: str, session: Db, principal: Me) -> ArtifactHeadDto:
    """The owner keeps the artifact (ADR 0295 §6): it outlives its discussion. Asked again, nothing changes:
    the first date stays, and no second audit row is written."""
    head = await person_artifacts.owned_head(session, principal, id)
    await person_artifacts.keep_head(session, head, principal)
    return await _owned_dto(session, principal, await person_artifacts.shown(session, head))


@router.delete("/artifacts/{id}/keep", response_model=ArtifactHeadDto, operation_id="unkeepArtifact")
async def unkeep_artifact(id: str, session: Db, principal: Me) -> ArtifactHeadDto:
    """The owner stops keeping the artifact: it is erased with its discussion again. 409 (`shared`) while it
    is shared: sharing keeps. 409 (`discussion_gone`) once that discussion no longer exists: the artifact
    would belong to nothing, so it is erased instead. 409 (`from_a_work_item`) for a copy of a ticket's
    output, which no discussion wrote."""
    head = await person_artifacts.owned_head(session, principal, id)
    await person_artifacts.unkeep_head(session, head, principal)
    return await _owned_dto(session, principal, await person_artifacts.shown(session, head))


async def _grants_dto(session: Db, principal: Me, artifact_id: str) -> ArtifactGrants:
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    sharing, shown = await artifact_grants.grants_of(session, head, principal)
    return ArtifactGrants(
        sharing=sharing,
        published_version=head.published_version if shown else None,
        published_at=head.published_at if shown else None,
        grants=[
            ArtifactGrantDto(
                id=item.grant.id,
                subject_type=item.grant.subject_type,
                subject=item.grant.subject,
                display=item.display,
                role=item.grant.role,
                created_by=item.grant.created_by,
                created_at=item.grant.created_at,
            )
            for item in shown
        ],
    )


@router.get("/artifacts/{id}/grants", response_model=ArtifactGrants, operation_id="listArtifactGrants")
async def list_artifact_grants(id: str, session: Db, principal: Me) -> ArtifactGrants:
    """Who the artifact is shared with: shown to its owner only (404 for anyone else, a reader included)."""
    return await _grants_dto(session, principal, id)


@router.post(
    "/artifacts/{id}/grants",
    response_model=ArtifactGrants,
    operation_id="shareArtifact",
    responses={201: {"model": ArtifactGrants}},
)
async def share_artifact(
    id: str, body: ArtifactGrantCreate, session: Db, principal: Me, response: Response
) -> ArtifactGrants:
    """The owner shares the artifact with a person, a group, a project or the organisation (ADR 0295 §7).
    The first share publishes a version and keeps the artifact. 201 for a new grant, 200 for one that
    existed: asked again, nothing changes and nobody is told twice. `role` makes the subject a viewer or an
    editor (S97-09c); asked again with another role, the grant's role changes."""
    head = await person_artifacts.owned_head(session, principal, id)
    _, made = await artifact_grants.share(
        session,
        head,
        principal,
        subject_type=body.subject_type,
        subject=body.subject,
        version=body.version,
        confirm_restricted=body.confirm_restricted,
        role=body.role,
    )
    response.status_code = status.HTTP_201_CREATED if made else status.HTTP_200_OK
    return await _grants_dto(session, principal, id)


@router.post(
    "/work-items/{id}/artifacts/{ref}/share",
    response_model=SharedOutput,
    operation_id="shareWorkItemArtifact",
    responses={201: {"model": SharedOutput}},
)
async def share_work_item_artifact(
    id: str, ref: str, body: ArtifactGrantCreate, session: Db, principal: Me, response: Response
) -> SharedOutput:
    """A person who reads the ticket shares one of its outputs with people who may not (S95-11, ADR 0295 §14):
    the version asked for is copied to an artifact of their own, and published to the subject named. `ref` and
    `version` are the ticket's. 404 and 403 as the output's content route; 403 for a machine account, and
    for a person with no role in the organisation itself. 201 for a new grant, 200 for one that existed."""
    artifact_id, made = await shared_outputs.share_output(
        session,
        object_store(),
        principal,
        id,
        ref,
        shared_outputs.Share(
            subject_type=body.subject_type,
            subject=body.subject,
            version=body.version,
            confirm_restricted=body.confirm_restricted,
            role=body.role,
        ),
    )
    response.status_code = status.HTTP_201_CREATED if made else status.HTTP_200_OK
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    return SharedOutput(
        artifact=await _owned_dto(session, principal, await person_artifacts.shown(session, head)),
        grants=await _grants_dto(session, principal, artifact_id),
    )


@router.delete(
    "/artifacts/{id}/grants/{grant_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="unshareArtifact",
)
async def unshare_artifact(id: str, grant_id: str, session: Db, principal: Me) -> Response:
    """The owner removes one grant: its subject is answered 404 at the next request."""
    head = await person_artifacts.owned_head(session, principal, id)
    await artifact_grants.unshare(session, head, principal, grant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/artifacts/{id}/publish", response_model=ArtifactHeadDto, operation_id="publishArtifact")
async def publish_artifact(id: str, body: ArtifactPublish, session: Db, principal: Me) -> ArtifactHeadDto:
    """The owner chooses the version the readers read (ADR 0295 §9): a version written after sharing is
    the owner's alone until then. With `source_version`, a version of the ticket's output the artifact was
    copied from is copied first (S95-11): 403 (`source_not_readable`) once the owner no longer reads it."""
    head = await person_artifacts.owned_head(session, principal, id)
    if body.source_version is not None:
        await shared_outputs.publish_version(
            session,
            object_store(),
            principal,
            head.id,
            body.source_version,
            confirm_restricted=body.confirm_restricted,
        )
    elif body.version is not None:
        await artifact_grants.publish(
            session, head, principal, version=body.version, confirm_restricted=body.confirm_restricted
        )
    return await _owned_dto(session, principal, await person_artifacts.shown(session, head))


@router.post(
    "/artifacts/{id}/again",
    response_model=ArtifactMadeAgain,
    status_code=status.HTTP_201_CREATED,
    operation_id="makeArtifactAgain",
)
async def make_artifact_again(
    id: str,
    session: Db,
    principal: Me,
    body: ArtifactAgain | None = None,
    again: Annotated[bool, Query()] = False,
) -> ArtifactMadeAgain:
    """The owner runs the artifact's recipe again (S97-11, ADR 0309 §5): the same script on its input files as
    they are now, in a make of its own, whose delivery writes the artifact's next version. Their session only
    (403 `decision_requires_session`); 404 for anyone else; 409 or 403 with a `code` when it cannot run. With
    `version`, that revision's recipe runs (ADR 0334 §6; 409 `revision_not_a_recipe` for a version no make
    wrote). While a run of the same revision is open, that run is answered and nothing starts, unless
    `again` asks for another (ADR 0348 §9)."""
    version = body.version if body is not None else None
    after = body.after if body is not None else None
    item = await make_again.make_again(
        session, principal, id, version=version, after=after, join_open=not again
    )
    return ArtifactMadeAgain(work_item_id=item.id, key=item.tracker_key, budget_usd=item.budget_usd)


@router.post(
    "/artifacts/{id}/replay",
    response_model=ArtifactMadeAgain,
    status_code=status.HTTP_201_CREATED,
    operation_id="replayArtifact",
)
async def replay_artifact(
    id: str, session: Db, principal: Me, body: ArtifactReplay | None = None
) -> ArtifactMadeAgain:
    """The owner replays the tool on a previous run's recorded answers (ADR 0341 §3, S102-18): its current
    revision, or the revision `action` proposed in its discussion, runs with every call answered from the
    trace of `run` (the newest run that ended when none is named); nothing is read from a source, written or
    proposed, and no version is made. Their session only; 404 for anyone else."""
    item = await make_again.replay(
        session,
        principal,
        id,
        of=body.run if body is not None else None,
        action=body.action if body is not None else None,
    )
    return ArtifactMadeAgain(work_item_id=item.id, key=item.tracker_key, budget_usd=item.budget_usd)


def _schedule_dto(found: ArtifactScheduleRow) -> ArtifactSchedule:
    return ArtifactSchedule(
        artifact_id=found.artifact_id,
        cron=found.cron,
        timezone=found.timezone,
        enabled=found.enabled,
        next_run_at=make_again.next_window(found),
        last_run_at=found.last_run_at,
        last_work_item_id=found.last_work_item_id,
        last_refusal=found.last_refusal,
        stopped=found.stopped,
        version=found.version,
        follows_latest=found.version is None,
        created_at=found.created_at,
        updated_at=found.updated_at,
        # Who suspended it is not told to its owner (ADR 0356 §4).
        suspended=(
            AutomationSuspension(at=found.suspended_at, reason=found.suspended_reason or "")
            if found.suspended_at is not None
            else None
        ),
    )


@router.get("/artifacts/{id}/schedule", response_model=ArtifactSchedule, operation_id="getArtifactSchedule")
async def get_artifact_schedule(id: str, session: Db, principal: Me) -> ArtifactSchedule:
    """When the artifact is made again, for its owner only; 404 when it has no schedule."""
    return _schedule_dto(await make_again.get_schedule(session, principal, id))


@router.put("/artifacts/{id}/schedule", response_model=ArtifactSchedule, operation_id="setArtifactSchedule")
async def set_artifact_schedule(
    id: str, body: ArtifactScheduleSet, session: Db, principal: Me
) -> ArtifactSchedule:
    """The owner sets when the artifact is made again: a cron in a time zone, at most once an hour (422
    otherwise), on one revision of its recipe (`version`, ADR 0334 §6: named, the schedule moves to it). Their
    session only; refused as running it now would be."""
    found = await make_again.put_schedule(
        session,
        principal,
        id,
        cron=body.cron,
        timezone=body.timezone,
        enabled=body.enabled,
        version=body.version,
        follow_latest=body.follow_latest,
    )
    return _schedule_dto(found)


@router.delete(
    "/artifacts/{id}/schedule", status_code=status.HTTP_204_NO_CONTENT, operation_id="deleteArtifactSchedule"
)
async def delete_artifact_schedule(id: str, session: Db, principal: Me) -> Response:
    """The owner removes the schedule: the artifact is no longer made again by itself."""
    await make_again.delete_schedule(session, principal, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/artifacts/{id}/schedule/rehearse",
    response_model=ArtifactMadeAgain,
    status_code=status.HTTP_201_CREATED,
    operation_id="rehearseArtifactSchedule",
)
async def rehearse_artifact_schedule(id: str, session: Db, principal: Me) -> ArtifactMadeAgain:
    """The owner tests the schedule now (S102-27, ADR 0338 §2): the revision it runs starts as its next window
    would, under the owner's delegation of its reads, so that its success proves the window's. It leaves the
    schedule as it was, and a refusal of one of its calls is said on its run, never by stopping the schedule.
    Their session only (403 `decision_requires_session`); 404 for anyone else; 409 `not_scheduled` without a
    schedule; refused before it starts as the window would be (409 `delegation_required`, …)."""
    item = await make_again.rehearse(session, principal, id)
    return ArtifactMadeAgain(work_item_id=item.id, key=item.tracker_key, budget_usd=item.budget_usd)


@router.get(
    "/artifacts/{id}/delegation", response_model=AutomationDelegation, operation_id="getArtifactDelegation"
)
async def get_artifact_delegation(
    id: str,
    session: Db,
    principal: Me,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> AutomationDelegation:
    """What a scheduled run of the automation reads and as whom, for the revision its schedule runs (or
    `version`, else the newest), and the state of the owner's agreement to its reads in their name (S102-12,
    ADR 0338 §4): `not_needed`, `none`, `active` until a date, `expired` or `suspended` with why. Its owner
    only (404 otherwise); 409 `no_recipe` or `revision_not_a_recipe`."""
    return await automation_delegations.state(session, principal, id, version=version)


@router.post(
    "/artifacts/{id}/delegation",
    response_model=AutomationDelegation,
    status_code=status.HTTP_201_CREATED,
    operation_id="agreeArtifactDelegation",
)
async def agree_artifact_delegation(
    id: str, body: AutomationDelegationCreate, session: Db, principal: Me
) -> AutomationDelegation:
    """The owner agrees that the automation's scheduled runs read in their name the reads one revision makes
    so (S102-12, ADR 0338 §2): `agree_to` equal to the list `GET` shows (409 `agree_to_differs` otherwise).
    Their session only; 404 for anyone else; 409 `offline_consent_required` with `consent_url` when the
    identity provider issues the offline token only at a consent of its own."""
    return await automation_delegations.grant(session, principal, id, body)


@router.delete(
    "/artifacts/{id}/delegation",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="revokeArtifactDelegation",
)
async def revoke_artifact_delegation(id: str, session: Db, principal: Me) -> Response:
    """The owner revokes their agreement to the automation's reads: its scheduled runs no longer read in their
    name. 404 for anyone else."""
    await automation_delegations.revoke(session, principal, id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/artifacts/{id}/recipe", response_model=ArtifactRecipe, operation_id="getArtifactRecipe")
async def get_artifact_recipe(id: str, session: Db, principal: Me) -> ArtifactRecipe:
    """The artifact's recipe as its owner manages it (S102-06, ADR 0334): its revisions, which one runs by
    hand and on the schedule, what a scheduled run reaches operation by operation, and its last batch. Its
    owner only (404 otherwise); 409 `no_recipe` when no make wrote it."""
    found = await automations.overview(session, principal, id)
    return ArtifactRecipe(
        artifact_id=found.artifact_id,
        current_version=found.current_version,
        scheduled_version=found.scheduled_version,
        last_batch_id=found.last_batch_id,
        automations=found.automations,
        revisions=[
            ArtifactRecipeRevision(
                version=r.version,
                last_version=r.last_version,
                versions=r.versions,
                script_digest=r.script_digest,
                question=r.question,
                made_at=r.made_at,
                parameters=ordered(r.parameters),  # the order the form was written in (S63-156)
                tools=[
                    ArtifactRecipeReach(
                        connector=t.connector,
                        operation=t.operation,
                        access=t.access,
                        on_schedule=t.on_schedule,
                        sentence=t.sentence,
                    )
                    for t in r.tools
                ],
            )
            for r in found.revisions
        ],
    )


def _run_fields(found: automations.Run) -> dict[str, Any]:
    return {
        "work_item_id": found.work_item_id,
        "key": found.key,
        "started": found.started,
        "started_at": found.started_at,
        "ended_at": found.ended_at,
        "duration_s": found.duration_s,
        "state": found.state,
        "version": found.version,
        "made_version": found.made_version,
        "script_digest": found.script_digest,
        "params": found.params,
        "reads": found.reads,
        "proposed": found.proposed,
        "left_out": found.left_out,
        "batch_id": found.batch_id,
        "batch_state": found.batch_state,
        "failure": found.failure,
        "replay_of": found.replay_of,
    }


@router.get("/artifacts/{id}/runs", response_model=AutomationRunList, operation_id="listArtifactRuns")
async def list_artifact_runs(id: str, session: Db, principal: Me) -> AutomationRunList:
    """The runs of the artifact's recipe, newest first (S102-08, ADR 0334 §9): its owner only, 404 to
    anyone else."""
    found = await automations.runs(session, principal, id)
    return AutomationRunList(items=[AutomationRun(**_run_fields(one)) for one in found])


@router.get(
    "/artifacts/{id}/runs/{run_id}", response_model=AutomationRunDetail, operation_id="getArtifactRun"
)
async def get_artifact_run(
    id: str, run_id: Annotated[str, Path(min_length=1, max_length=36)], session: Db, principal: Me
) -> AutomationRunDetail:
    """One run of the artifact's recipe: its tool calls by operation (never what they carried), its batch,
    what went wrong and the last 200 lines its script printed, masked. Its owner only: 404 to anyone else,
    and for a work item that is not one of its runs."""
    found = await automations.run(session, principal, id, run_id)
    return AutomationRunDetail(
        **_run_fields(found.run),
        calls=[
            AutomationRunCall(
                connector=c.connector,
                operation=c.operation,
                access=c.access,
                identity=c.identity,
                count=c.count,
                succeeded=c.succeeded,
                refused=c.refused,
                failed=c.failed,
                first_at=c.first_at,
                last_at=c.last_at,
            )
            for c in found.calls
        ],
        output=found.output,
        printed=found.printed,
        figures=[
            AutomationRunFigure(name=f.name, value=f.value, unit=f.unit, sources=f.sources)
            for f in found.figures
        ],
        figures_refused=found.figures_refused,
        trace=AutomationRunTrace(
            calls=found.traced_calls,
            bytes=found.traced_bytes,
            max_call_bytes=MAX_CALL_BYTES,
            max_run_bytes=MAX_RUN_BYTES,
        ),
        comparison=[
            AutomationRunFigureChange(
                name=c.name,
                before=c.before,
                after=c.after,
                unit=c.unit,
                difference=c.difference,
                changed=c.changed,
            )
            for c in found.comparison
        ],
    )


@router.get(
    "/artifacts/{id}/runs/{run_id}/calls",
    response_model=AutomationRunTraceCallPage,
    operation_id="listArtifactRunCalls",
)
async def list_artifact_run_calls(
    id: str,
    run_id: Annotated[str, Path(min_length=1, max_length=36)],
    session: Db,
    principal: Me,
    page: Pagination,
) -> AutomationRunTraceCallPage:
    """What each call of one run of the artifact's recipe answered, from its trace (ADR 0341 §1, S102-16): one
    page at a time, in the order they were made, masked and bounded. Its owner only: 404 to anyone else, and
    for a work item that is not one of its runs."""
    calls, meta = await automations.trace_calls(
        session, principal, id, run_id, cursor=page.cursor, limit=page.limit
    )
    return AutomationRunTraceCallPage(
        items=[
            AutomationRunTraceCall(
                position=c.position,
                connector=c.connector,
                operation=c.operation,
                access=c.access,
                status_code=c.status_code,
                arguments=c.arguments,
                result=c.result,
                head=c.head,
                bytes=c.bytes,
                cut=c.cut,
                cut_sentence=c.cut_sentence,
                at=c.at,
            )
            for c in calls
        ],
        meta=meta,
    )


def _form_dto(form: recipe_params.Form) -> ArtifactRecipeParams:
    return ArtifactRecipeParams(
        artifact_id=form.artifact_id,
        parameters=form.parameters,
        params=form.params,
        script_digest=form.script_digest,
        version=form.version,
    )


@router.get(
    "/artifacts/{id}/recipe/params",
    response_model=ArtifactRecipeParams,
    operation_id="getArtifactRecipeParams",
)
async def get_artifact_recipe_params(id: str, session: Db, principal: Me) -> ArtifactRecipeParams:
    """The form of the artifact's recipe and the values its next run takes (S102-05, ADR 0334 §5), for its
    owner only (404 for anyone else); 409 `no_recipe` when no make wrote it."""
    return _form_dto(await recipe_params.read(session, principal, id))


@router.put(
    "/artifacts/{id}/recipe/params",
    response_model=ArtifactRecipeParams,
    operation_id="setArtifactRecipeParams",
)
async def set_artifact_recipe_params(
    id: str, body: ArtifactRecipeParamsSet, session: Db, principal: Me
) -> ArtifactRecipeParams:
    """The owner sets the values of the recipe's parameters: checked against its form (422 `params_refused`),
    kept beside it; neither the script nor its digest changes, and no model is called. Their session only."""
    return _form_dto(await recipe_params.put(session, principal, id, body.params))


@router.get(
    "/artifacts/{id}/recipe/options",
    response_model=ArtifactRecipeOptions,
    operation_id="listArtifactRecipeOptions",
)
async def list_artifact_recipe_options(
    id: str,
    session: Db,
    principal: Me,
    parameter: Annotated[str, Query(min_length=1, max_length=64)],
    column: Annotated[str, Query(min_length=1, max_length=64)],
) -> ArtifactRecipeOptions:
    """The values offered to a table column whose `options_from` names a read: that read, called as the owner
    (ADR 0282); a write is refused (422 `options_from_write`) and never called. Their session only."""
    found = await recipe_params.options(session, principal, id, parameter, column)
    return ArtifactRecipeOptions(
        parameter=found.parameter,
        column=found.column,
        connector=found.connector,
        operation=found.operation,
        options=[ArtifactRecipeOption(value=o.value, label=o.label) for o in found.options],
        truncated=found.truncated,
    )


@router.get("/artifacts/{id}/versions/{version}", response_model=Artifact, operation_id="getArtifactVersion")
async def get_artifact_version(id: str, version: int, session: Db, principal: Me) -> Artifact:
    """One revision, without its content: what it is, who produced it, what it was made from and whether it
    is restricted (ADR 0295 §10). A reader reads the published version only, without its discussion."""
    opened = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_for(session, opened, version)
    return to_contract(row) if opened.is_owner else _as_read(row)


@router.get("/artifacts/{id}/versions/{version}/content", operation_id="getArtifactVersionContent")
async def get_artifact_version_content(
    id: str,
    version: int,
    session: Db,
    principal: Me,
    download: Annotated[bool, Query(description="attachment rather than inline")] = False,
) -> Response:
    """The bytes of a revision, served with its media type once their digest is checked again: content
    altered behind the platform is refused (409), never served. A reader: the published version only."""
    opened = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_for(session, opened, version)
    data = await content_or_conflict(object_store(), row)
    return Response(content=data, media_type=row.media_type, headers=content_headers(row, download=download))


#: What the console is told of a page's channel to its records, by the service's state (ADR 0314 §4, §6).
_CHANNEL_STATES: dict[str, Literal["open", "none", "off", "owner_not_opened"]] = {
    artifact_records.CHANNEL_OPEN: "open",
    artifact_records.CHANNEL_NONE: "none",
    artifact_records.CHANNEL_OFF: "off",
    artifact_records.CHANNEL_OWNER_NOT_OPENED: "owner_not_opened",
}


@router.post(
    "/artifacts/{id}/versions/{version}/page", response_model=PageAddress, operation_id="openArtifactPage"
)
async def open_artifact_page(
    id: str, version: int, request: Request, session: Db, principal: Me, settings: Config
) -> PageAddress:
    """The address the console frames this revision at, for five minutes and this browser session (ADR 0301
    point 6), or why it does not run (`code`). A reader: the published version only. `records` says whether
    the console answers the page's request for a channel to its records, and what it relays (S97-09d, ADR
    0314 §4): asked only of a revision that runs."""
    opened = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_for(session, opened, version)
    address = await artifact_pages.ask(
        session,
        principal,
        row,
        org_id=opened.head.org_id,
        holder_id=opened.head.id,
        console=await console_of(request, settings),
        item=await person_artifacts.copied_from(session, opened),
    )
    # A page of a file of the owner's runs no script (ADR 0374): it asks for no record, and nothing is noted.
    if address.inert and (row.provenance or {}).get("tainted"):
        return PageAddress(url=address.url, expires_at=address.expires_at, inert=True)
    channel = await artifact_records.channel_for(session, object_store(), opened, row)
    records = PageRecords(
        state=_CHANNEL_STATES[channel.state],
        collections=[PageRecordsCollection(name=each.name, scope=each.scope) for each in channel.collections],
        role="owner" if channel.rights.owner else ("editor" if channel.rights.writes_shared else "viewer"),
        writes_shared=channel.rights.writes_shared,
    )
    return PageAddress(url=address.url, expires_at=address.expires_at, records=records, inert=address.inert)


@router.get(
    "/artifacts/{id}/versions/{version}/export",
    operation_id="exportArtifactVersion",
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}, "text/markdown": {}}}},
)
async def export_artifact_version(
    id: str,
    version: int,
    session: Db,
    principal: Me,
    format: Annotated[
        Literal["pptx", "docx", "xlsx", "md"] | None,
        Query(description="the file to lay out; by default the layout's own (slides: pptx, sheet: xlsx)"),
    ] = None,
) -> Response:
    """A Markdown revision as a file (ADR 0295 §4): a pptx, a docx or an xlsx laid out from it, or `md`, the
    source itself. Always a download. Rendered on demand and kept in this process's memory for a short while,
    never stored: who reads the head is decided before the cache is looked at, at every request, so a
    reader whose grant was removed is answered 404 whatever the cache holds. A reader: the published
    version only."""
    opened = await person_artifacts.readable_head(session, principal, id)
    row = await person_artifacts.revision_for(session, opened, version)
    if row.type in artifact_pages.TYPES:
        # Its `md` is its source, whatever its layout; no Office file is laid out from it (ADR 0301 point 12).
        if format not in {None, "md"}:
            raise unprocessable(
                f"a page or a diagram is not exported to {format}: its only export is its source (`md`)"
            )
        source = await content_or_conflict(object_store(), row)
        return _a_download(row, source, f"{opened.title}.{EXTENSIONS[row.type]}", "text/plain; charset=utf-8")
    # A reader's file is named and laid out as the published version was, not as the head is now.
    chosen = artifact_exports.format_for(opened.layout, format)
    served = await artifact_exports.download(session, object_store(), row, chosen, title=opened.title)
    return Response(content=served.data, media_type=served.media_type, headers=served.headers)


def _a_download(row: ArtifactRecord, data: bytes, filename: str, media_type: str) -> Response:
    """Never a page of this origin: an export is saved, or read by the console's own viewers."""
    sandboxed = content_headers(row, download=True)
    return Response(
        content=data,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "X-Content-Type-Options": sandboxed["X-Content-Type-Options"],
            "Content-Security-Policy": sandboxed["Content-Security-Policy"],
        },
    )
