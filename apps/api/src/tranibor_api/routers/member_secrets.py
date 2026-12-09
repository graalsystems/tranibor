# SPDX-License-Identifier: Apache-2.0
"""The secrets a plugin server asks of each member (ADR 0278, S63-123).

The member: `GET /me/connector-secrets`, `PUT` and `DELETE /me/connector-secrets/{connector}/{field}`. An
organisation's administrator: which members have set one, and removing it. No route returns a value, and no
route lets anyone but the member write one.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response, status

from ..decision_session import require_person_session
from ..deps import Db, Me
from ..freshness import require_fresh_authentication
from ..schemas.member_secrets import (
    ConnectorMemberSecretHolder,
    ConnectorMemberSecrets,
    ConnectorMemberSecretSet,
    MemberSecretValue,
    MyConnectorSecret,
    MyConnectorSecretField,
    MyConnectorSecretList,
)
from ..schemas.projects import MemberSecretFieldSpec
from ..services import member_secrets as service
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["connectors"])

Connector = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{1,62}$")]
Field = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
Org = Annotated[str, Query(min_length=1, max_length=63)]


def _field(state: service.FieldState) -> MyConnectorSecretField:
    return MyConnectorSecretField(
        name=state.name,
        title=state.title,
        description=state.description,
        set=state.set,
        updated_at=state.updated_at,
    )


@router.get(
    "/me/connector-secrets", response_model=MyConnectorSecretList, operation_id="listMyConnectorSecrets"
)
async def list_my_connector_secrets(session: Db, principal: Me) -> MyConnectorSecretList:
    return MyConnectorSecretList(
        items=[
            MyConnectorSecret(
                org=entry.org,
                connector=entry.connector,
                plugin=entry.plugin,
                fields=[_field(state) for state in entry.fields],
            )
            for entry in await service.mine(session, principal)
        ]
    )


@router.put(
    "/me/connector-secrets/{connector}/{field}",
    response_model=MyConnectorSecretField,
    operation_id="setMyConnectorSecret",
)
async def set_my_connector_secret(
    connector: Connector, field: Field, org: Org, body: MemberSecretValue, session: Db, principal: Me
) -> MyConnectorSecretField:
    """The person's own gesture, recently authenticated: a token under which their reads are made must not
    be swapped from a workstation left open (ADR 0278 §3)."""
    require_person_session(principal, "typing your own secret for a connector")
    require_fresh_authentication(
        principal, service.FRESH_MINUTES, gesture="typing your own secret for a connector"
    )
    return _field(await service.put(session, principal, org, connector, field, body.value))


@router.delete(
    "/me/connector-secrets/{connector}/{field}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMyConnectorSecret",
)
async def delete_my_connector_secret(
    connector: Connector, field: Field, org: Org, session: Db, principal: Me
) -> Response:
    require_person_session(principal, "deleting your own secret for a connector")
    await service.delete(session, principal, org, connector, field)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/orgs/{org}/connectors/{name}/member-secrets",
    response_model=ConnectorMemberSecrets,
    operation_id="listConnectorMemberSecrets",
)
async def list_connector_member_secrets(
    org: str, name: Connector, session: Db, principal: Me
) -> ConnectorMemberSecrets:
    """Who has set which field, and when. The administrator never reads a value."""
    require_connector_admin(principal, org)
    fields, holders = await service.holders(session, await organisation_by_slug(session, org), name)
    return ConnectorMemberSecrets(
        connector=name,
        fields=[MemberSecretFieldSpec(name=f.name, title=f.title, description=f.description) for f in fields],
        members=[
            ConnectorMemberSecretHolder(
                user_id=h.user_id,
                email=h.email,
                display_name=h.display_name,
                fields=[ConnectorMemberSecretSet(name=n, updated_at=t) for n, t in h.fields],
            )
            for h in holders
        ],
    )


@router.delete(
    "/orgs/{org}/connectors/{name}/member-secrets/{user_id}/{field}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteMemberConnectorSecret",
)
async def delete_member_connector_secret(
    org: str,
    name: Connector,
    user_id: Annotated[str, Path(min_length=1, max_length=36)],
    field: Field,
    session: Db,
    principal: Me,
) -> Response:
    require_connector_admin(principal, org)
    await service.admin_delete(
        session, principal, await organisation_by_slug(session, org), name, user_id, field
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
