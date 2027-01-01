# SPDX-License-Identifier: Apache-2.0
"""A person accepts in advance the work items given to them (ADR 0404, S89-99).

`GET` and `POST /me/standing-acceptances`, `DELETE /me/standing-acceptances/{agreement_id}`: theirs alone. No
route gives or reads someone else's, whoever asks."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from ..deps import Db, Me
from ..schemas.standing_acceptances import (
    StandingAcceptanceDto,
    StandingAcceptanceList,
    StandingAcceptanceProject,
    StandingAcceptanceRequest,
)
from ..services import standing_acceptances as service
from ..services.default_responsible import rule_of

router = APIRouter(tags=["work-items"])

Org = Annotated[str, Query(min_length=1, max_length=63)]
AgreementId = Annotated[str, Path(min_length=1, max_length=36)]


def _dto(agreed: service.Agreed) -> StandingAcceptanceDto:
    row = agreed.row
    return StandingAcceptanceDto.model_validate(
        {
            "id": row.id,
            "project": agreed.project.slug if agreed.project is not None else None,
            "openers": row.openers,
            "max_open": row.max_open,
            "given_at": service.aware(row.given_at),
            "expires_at": service.aware(row.expires_at),
            "ended": agreed.ended,
        }
    )


@router.get(
    "/me/standing-acceptances",
    response_model=StandingAcceptanceList,
    operation_id="listMyStandingAcceptances",
)
async def list_my_standing_acceptances(org: Org, session: Db, principal: Me) -> StandingAcceptanceList:
    organisation = await service.own_organisation(session, principal, org)
    projects = await service.maintained(session, organisation, principal.user_id)
    return StandingAcceptanceList(
        items=[_dto(agreed) for agreed in await service.mine(session, principal, organisation)],
        projects=[
            StandingAcceptanceProject(slug=p.slug, name=p.name, admits=rule_of(p).standing_acceptance)
            for p in projects
        ],
        open_items=await service.open_items(session, organisation.id, principal.user_id),
    )


@router.post(
    "/me/standing-acceptances",
    response_model=StandingAcceptanceDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="giveMyStandingAcceptance",
)
async def give_my_standing_acceptance(
    org: Org, body: StandingAcceptanceRequest, session: Db, principal: Me
) -> StandingAcceptanceDto:
    organisation = await service.own_organisation(session, principal, org)
    return _dto(
        await service.give(
            session,
            principal,
            organisation,
            project_slug=body.project,
            openers=body.openers,
            max_open=body.max_open,
            days=body.days,
        )
    )


@router.delete(
    "/me/standing-acceptances/{agreement_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="revokeMyStandingAcceptance",
)
async def revoke_my_standing_acceptance(
    agreement_id: AgreementId, org: Org, session: Db, principal: Me
) -> Response:
    organisation = await service.own_organisation(session, principal, org)
    await service.revoke(session, principal, organisation, agreement_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
