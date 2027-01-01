# SPDX-License-Identifier: Apache-2.0
"""An app a member installs for themselves works with their own account (ADR 0401).

**Person, account and reader are one and the same.** Everything here holds only while they are, so
`standing` is asked again at each call: the installation is there and not suspended, its project is
confidential and nobody else holds a role on it or a grant of the app, the person is still a member of the
organisation and their grant is live.

- **A read** (`acting_for_run`, from a run's tool call): made as the person when the operation is in the
  need's `reads` and the work item, or the one it descends from, was started by the person's own gesture in
  the app. Otherwise `PersonalRefused`, before anything leaves: never the connector's own identity, never
  another person.
- **A press** (`press_mark`, then `released_calls` when the action is proposed): it releases a write of the
  need's `operations` when the person pressed, and everything that leaves was shown to them
  (`tranibor_core.plugins.app_personal`). Anything else waits for its approver.
- **The call** (`guard_call`, `released_at_the_call`): asked again as it leaves.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins import app_personal

from ...db.models import (
    Action,
    AppGrant,
    AppInstallation,
    ConnectorOperation,
    HumanRequest,
    Membership,
    Organization,
    OrgConnector,
    Project,
    User,
    WorkItem,
)
from ...db.session import in_platform_scope
from ..action_identity import person_only, releasing_approver
from ..assistant_delegations import DelegationRefused
from ..catalogue_rights import connector_named
from ..confidential import ALL_PROJECTS
from ..connected_accounts import CONNECTED, account_state, connect_url
from ..identity_exchange import USER_CONSENT, USER_EXCHANGE, Acting, supports_identity
from ..member_secrets import member_named
from ..outpost_writes import platform_arguments_of
from ..plugin_files import app_at

#: The key of a request's decision that says the person pressed in their app, and what they were shown.
PRESS: Final = "app_press"
#: The key of an action's permit that says a personal app's press released it.
PERSONAL: Final = "personal"
#: What `Acting.actor` says of a read made for a personal app.
ACTOR: Final = "app"
#: How far a work item is followed to the one a person started.
_ANCESTORS: Final = 8


class PersonalRefused(DelegationRefused):
    """A call of a personal app that its rule does not allow: `code` says which condition. Nothing left."""


@dataclass(frozen=True, slots=True)
class Personal:
    """A project that is one person's app."""

    project: Project
    person_id: str
    installation: AppInstallation | None
    #: The pinned version's `app.yaml`; empty when it cannot be read.
    document: Mapping[str, Any]

    @property
    def needs(self) -> dict[str, Mapping[str, Any]]:
        return app_personal.personal_needs(self.document)


async def of_project(session: AsyncSession, project: Project) -> Personal | None:
    """None for every project that is not a person's app."""
    if project.app_person_id is None:
        return None
    installation = (
        await session.execute(
            select(AppInstallation)
            .where(AppInstallation.project_id == project.id)
            .execution_options(**ALL_PROJECTS)
        )
    ).scalar_one_or_none()
    files = None
    if installation is not None:
        files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    return Personal(project, project.app_person_id, installation, files.document if files else {})


async def need_of(
    session: AsyncSession, personal: Personal, connector: OrgConnector
) -> Mapping[str, Any] | None:
    """The need `as: person` that `connector` meets in this project, or None."""
    for name, need in personal.needs.items():
        found = await connector_named(session, personal.project, name)
        if found is not None and found.id == connector.id:
            return need
    return None


async def standing(session: AsyncSession, personal: Personal) -> User:
    """The person, while person and reader are still one; `PersonalRefused` otherwise."""
    project, person = personal.project, personal.person_id
    installation = personal.installation
    if installation is None or not personal.document:
        raise PersonalRefused("personal_app_gone", "the app of this project is not installed any more")
    if installation.suspended_at is not None:
        raise PersonalRefused("app_suspended", "the app is suspended")
    organisation = await session.get(Organization, project.org_id)
    settings = organisation.settings if organisation is not None else None
    if app_personal.personal_apps_of(settings) == app_personal.OFF:
        raise PersonalRefused("personal_apps_off", "the organisation turned personal apps off")
    if more := app_personal.beyond(project.app_agreed or {}, personal.document):
        raise PersonalRefused(
            "app_asks_more",
            f"this version of the app asks for more than its person agreed to: {', '.join(more[:5])}",
        )
    async with in_platform_scope(session):
        member = await session.scalar(
            select(Membership.id).where(
                Membership.user_id == person,
                Membership.org_id == project.org_id,
                Membership.project_id.is_(None),
            )
        )
        user = await session.get(User, person)
        if member is None or user is None:
            raise PersonalRefused("person_left", "the person of this app has left the organisation")
        grants = set(
            (
                await session.execute(
                    select(AppGrant.user_id)
                    .where(AppGrant.installation_id == installation.id, AppGrant.ended_at.is_(None))
                    .execution_options(**ALL_PROJECTS)
                )
            ).scalars()
        )
        readers = set(
            (
                await session.execute(
                    select(Membership.user_id)
                    .where(Membership.project_id == project.id)
                    .execution_options(**ALL_PROJECTS)
                )
            ).scalars()
        )
    if person not in grants:
        raise PersonalRefused("grant_ended", "the person's access to this app has ended")
    if not project.confidential or (grants | readers) - {person}:
        raise PersonalRefused(
            "app_not_alone",
            "somebody else can read this project: the person's account is used while they alone can",
        )
    return user


async def _as_person(session: AsyncSession, user: User, connector: OrgConnector) -> Acting:
    if not person_only(connector):
        raise PersonalRefused(
            "connector_not_personal",
            f"`{connector.name}` can be called in its own identity: an app uses a person's account only "
            "with a connector that answers a person only",
        )
    consent = supports_identity(connector, USER_CONSENT)
    if consent and await account_state(session, connector.org_id, user.id, connector) != CONNECTED:
        org = await session.get(Organization, connector.org_id)
        url = connect_url(org.slug if org is not None else "", connector.name)
        raise PersonalRefused(
            "account_not_connected", f"your account at `{connector.name}` is not connected: open {url}"
        )
    return Acting(
        USER_CONSENT if consent else USER_EXCHANGE,
        user_id=user.id,
        subject=user.oidc_sub or user.id,
        org_id=connector.org_id,
        actor=ACTOR,
    )


async def started_by_the_person(session: AsyncSession, personal: Personal, work_item_id: str | None) -> bool:
    """Whether the work item, or one it descends from, was started by the person's own gesture in the app."""
    item = await session.get(WorkItem, work_item_id) if work_item_id else None
    for _ in range(_ANCESTORS):
        if item is None or item.project_id != personal.project.id:
            return False
        if item.app_person_id == personal.person_id:
            return True
        # A fan-out child: the platform alone writes who started a work item.
        kind, _sep, key = (item.initiated_by or "").partition(":")
        if kind != "work_item" or not key:
            return False
        item = await session.scalar(
            select(WorkItem).where(WorkItem.project_id == personal.project.id, WorkItem.tracker_key == key)
        )
    return False


async def acting_for_run(
    session: AsyncSession,
    project: Project,
    work_item_id: str | None,
    connector: OrgConnector,
    operation: str,
    *,
    write: bool,
) -> Acting | None:
    """Who a run's read of `connector` is made as; None when the rule has nothing to say of it (the project
    is no person's app, or the connector is not one that answers a person only)."""
    personal = await of_project(session, project)
    if personal is None:
        return None
    need = await need_of(session, personal, connector)
    user = await standing(session, personal)
    if need is None:
        if person_only(connector):
            raise PersonalRefused(
                "not_a_need_of_the_app", f"`{connector.name}` is not a connector of this app"
            )
        return None
    if write or operation not in (need.get("reads") or []):
        raise PersonalRefused(
            "not_a_read_of_the_app",
            f"`{operation}` of `{connector.name}` is not in the `reads` of the app",
        )
    if not await started_by_the_person(session, personal, work_item_id):
        raise PersonalRefused(
            "not_started_by_the_person",
            f"`{connector.name}` is read only in work the person started from their app",
        )
    return await _as_person(session, user, connector)


async def guard_call(
    session: AsyncSession, project: Project, connector: OrgConnector, acting: Acting | None
) -> None:
    """A call of an approved action, as it leaves: of a personal need, as its person and nobody else."""
    personal = await of_project(session, project)
    if personal is None:
        return
    user = await standing(session, personal)
    if acting is None and await need_of(session, personal, connector) is None:
        return
    if acting is None or acting.user_id != user.id:
        raise PersonalRefused(
            "not_the_person", f"`{connector.name}` is called as the person of this app, or not at all"
        )


# -- a press ------------------------------------------------------------------------------------------------


def _same(a: Any, b: Any) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


def press_mark(
    *,
    person_id: str,
    digest: str,
    screen: str,
    block: str,
    choice: Mapping[str, Any],
    fields: Mapping[str, Any],
    stored: Mapping[str, Any],
    typed: Mapping[str, Any],
) -> dict[str, Any]:
    """What a person's press says of what they were shown: the values the work item holds after it that
    are the ones on the card or in the form. `choice`: the card's, with its form and its prefilled `values`;
    `stored`: the values the decision writes; `typed`: what the person sent."""
    form = set((choice.get("form") or {}).get("properties") or {})
    prefilled = choice.get("values") or {}
    shown = {}
    for name in set(fields) | form | set(stored):
        value = stored.get(name, fields.get(name))
        seen = typed.get(name, prefilled.get(name)) if name in form else fields.get(name)
        if _same(value, seen):
            shown[name] = value
    return {
        "user": person_id,
        "digest": digest,
        "screen": screen,
        "block": block,
        "choice": choice["id"],
        "shown": shown,
    }


def _pressed(
    document: Mapping[str, Any], mark: Mapping[str, Any]
) -> tuple[Mapping[str, Any], Mapping[str, Any]] | None:
    """The block and the choice the mark names, as the pinned version declares them."""
    for screen in document.get("screens") or []:
        for block in screen.get("blocks") or []:
            if screen.get("id") != mark.get("screen") or block.get("id") != mark.get("block"):
                continue
            for choice in block.get("choices") or []:
                if choice.get("id") == mark.get("choice"):
                    return block, choice
    return None


async def released_calls(
    session: AsyncSession,
    project: Project,
    item: WorkItem,
    action: Mapping[str, Any],
    request_id: str | None,
) -> tuple[frozenset[tuple[str, str]], frozenset[tuple[str, str]], str | None]:
    """Of the writes of the transition's `action` (as the workflow writes it) on the app's connectors:
    those the press of request `request_id` releases and those that wait for the person's approval, each as
    `(connector id, operation)`, and why one waits."""
    personal = await of_project(session, project)
    if personal is None:
        return frozenset(), frozenset(), None
    request = None
    if request_id:
        request = (
            await session.execute(
                select(HumanRequest)
                .where(
                    HumanRequest.id == request_id,
                    HumanRequest.work_item_id == item.id,
                    HumanRequest.project_id == project.id,
                )
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
    decision = dict(request.decision or {}) if request is not None else {}
    mark = decision.get(PRESS) or {}
    # The decision names the transition only when it is not the request's own (ADR 0320).
    taken = decision.get("transition_id") or (request.transition_id if request is not None else None)
    released: set[tuple[str, str]] = set()
    held: set[tuple[str, str]] = set()
    refused: str | None = None
    params = action.get("params") or {}
    needs = {
        str(need["name"]): need for need in (personal.document.get("needs") or {}).get("connectors") or []
    }
    for effect in action.get("effects") or []:
        for declared, is_compensation in (
            (effect.get("with"), False),
            ((effect.get("compensate") or {}).get("with"), True),
        ):
            name, operation = str((declared or {}).get("connector")), str((declared or {}).get("operation"))
            need = needs.get(name)
            connector = await connector_named(session, project, name) if need is not None else None
            if need is None or connector is None or operation in (need.get("reads") or []):
                continue
            if is_compensation:
                why: str | None = "it is a `compensate`, a call nobody is shown"
            elif effect.get("effect") != "connector.call" or operation not in (need.get("operations") or []):
                why = "it is not in the `operations` of the app"
            else:
                why = await _why_not_released(
                    session, personal, item, connector, effect, params, need, operation, mark, taken
                )
            if why is None:
                released.add((connector.id, operation))
            else:
                held.add((connector.id, operation))
                refused = f"{name}/{operation} is not released: {why}"
    return frozenset(released - held), frozenset(held), refused


async def _why_not_released(  # noqa: PLR0913 - the facts of one call and of one press
    session: AsyncSession,
    personal: Personal,
    item: WorkItem,
    connector: OrgConnector | None,
    effect: Mapping[str, Any],
    params: Mapping[str, Any],
    need: Mapping[str, Any],
    operation: str,
    mark: Mapping[str, Any],
    taken: str | None,
) -> str | None:
    if connector is None:
        return "there is no such connector"
    if mark.get("user") != personal.person_id:
        return "the person of the app did not press in their app"
    try:
        user = await standing(session, personal)
        if need.get("as") == "person":
            await _as_person(session, user, connector)
    except PersonalRefused as refused:
        return str(refused)
    installation = personal.installation
    assert installation is not None  # `standing` said so
    if mark.get("digest") != installation.plugin_digest:
        return "the version of the app changed since the press"
    found = _pressed(personal.document, mark)
    if found is None or found[1].get("transition") != taken:
        return "the choice pressed is not the one that was taken"
    block, choice = found
    row = await session.scalar(
        select(ConnectorOperation).where(
            ConnectorOperation.connector_id == connector.id, ConnectorOperation.name == operation
        )
    )
    if row is None:
        return "there is no such operation"
    shown, hidden, problems = app_personal.read_call(
        effect,
        params,
        unshown=app_personal.unshown_of(need, operation),
        platform=set(platform_arguments_of(connector, operation, row.platform_arguments)),
    )
    if problems:
        return "; ".join(problems)
    if unseen := sorted(shown - app_personal.shown_fields(block, choice)):
        return f"the card does not show `{'`, `'.join(unseen)}`"
    fields, seen = item.fields or {}, mark.get("shown") or {}
    for name in sorted(shown | hidden):
        value = fields.get(name)
        if name not in seen or not _same(seen[name], value) or value is None:
            return f"`{name}` is not what was on the card"
        if name in shown and not app_personal.faithful(value, name, block, choice):
            return f"the card does not show `{name}` as it would leave"
        if name in hidden and not isinstance(value, str | int):
            return f"`{name}` is not one reference"
    return None


async def released_at_the_call(
    session: AsyncSession, project: Project, action: Action, connector: OrgConnector, operation: str
) -> bool:
    """Whether the press that released `action` is still its person's, of an operation of the app."""
    decisions = list(action.decisions or [])
    if not any((d.get("permit") or {}).get(PERSONAL) for d in decisions):
        return False
    personal = await of_project(session, project)
    if personal is None:
        return False
    need = await need_of(session, personal, connector)
    if need is None or operation not in (need.get("operations") or []):
        return False
    email = releasing_approver(action)
    return email is not None and await member_named(session, email, project.org_id) == personal.person_id
