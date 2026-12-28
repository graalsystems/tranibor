# SPDX-License-Identifier: Apache-2.0
"""An organisation's last administrator, in doubt at a sign-in or withdrawn by a directory (ADR 0100).

A sign-in that no longer gives them the role keeps it, and tells whoever else administers the platform. An
extension whose directory withdraws the person tells them too, once they are gone."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text

from .kits.idp_sign_in import EMAIL, idp, memberships, revocations, seed, sign_in

__all__ = ["idp"]

KEPT = "last_administrator_kept"
GONE = "no_administrator_left"
OPERATOR = "ops@acme.example"
ADMINS = ["tranibor:northwind:org-admins"]


@pytest.fixture(autouse=True)
def _nothing_declared_after() -> Iterator[None]:
    from tranibor_api import edition
    from tranibor_api.services import personal_notices

    yield
    edition.reset()
    personal_notices.set_channels(None)


def _listed(*addresses: str) -> None:
    from tranibor_api.edition import declare_platform_administrator

    async def listing(_session: Any) -> list[str]:
        return list(addresses)

    declare_platform_administrator(
        lambda _session, principal: principal.email in addresses, addresses=listing
    )


async def _account(email: str, *, service: bool = False) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = User(email=email, display_name=email, is_service=service)
        session.add(user)
        await session.flush()
        return str(user.id)


async def _notices(kind: str = KEPT) -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(PersonalNotice).where(PersonalNotice.kind == kind))).scalars()
        )


async def _organisation() -> Any:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()


async def test_the_role_is_kept_and_whoever_administers_the_platform_is_told(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    operator = await _account(OPERATOR)
    _listed(OPERATOR.upper(), EMAIL)
    await sign_in(client, idp, ADMINS)
    assert await _notices() == []
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")}
    assert await revocations() == []
    (told,) = await _notices()
    assert told.user_id == operator, "not the person in doubt, listed too"
    assert told.payload["title"] == "The last administrator of an organisation is in doubt"
    assert told.payload["line"].startswith("northwind: the identity provider no longer gives them the role")
    assert EMAIL not in str(told.payload), "nobody is named"


async def test_it_is_told_once_a_month_while_it_lasts(
    client: AsyncClient, org: str, idp: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import administrator_notices

    await _account(OPERATOR)
    _listed(OPERATOR)
    await sign_in(client, idp, ADMINS)
    told = []
    for month, day in ((1, 4), (1, 28), (2, 2)):
        now = datetime(2027, month, day, tzinfo=UTC)
        monkeypatch.setattr(administrator_notices, "utcnow", lambda now=now: now)
        await sign_in(client, idp, [])
        told.append(len(await _notices()))
    assert told == [1, 1, 2]


@pytest.mark.parametrize(
    "who", ["nobody", "themselves", "no-account", "a-machine", "a-failure", "a-database-failure"]
)
async def test_without_anybody_to_tell_the_sign_in_goes_on(
    client: AsyncClient, org: str, idp: dict[str, Any], who: str
) -> None:
    from tranibor_api.edition import declare_platform_administrator

    if who == "themselves":
        _listed(EMAIL)
    elif who == "no-account":
        _listed("never.signed.in@acme.example")
    elif who == "a-machine":
        await _account(OPERATOR, service=True)
        _listed(OPERATOR)
    elif who == "a-failure":
        await _account(OPERATOR)

        def broken(_session: Any) -> list[str]:
            raise RuntimeError("the list is not available")

        declare_platform_administrator(lambda _session, _principal: False, addresses=broken)
    elif who == "a-database-failure":
        # On PostgreSQL a failed statement aborts the transaction it is in: the sign-in must not be in it.
        await _account(OPERATOR)

        async def without_its_table(session: Any) -> list[str]:
            return list(
                (await session.execute(text("SELECT email FROM a_table_that_is_not_there"))).scalars()
            )

        declare_platform_administrator(lambda _session, _principal: False, addresses=without_its_table)
    await sign_in(client, idp, ADMINS)
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")}
    assert await revocations() == [] and await _notices() == []


async def test_one_list_that_fails_does_not_hide_another(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    from tranibor_api.edition import declare_platform_administrator

    async def without_its_table(session: Any) -> list[str]:
        return list((await session.execute(text("SELECT email FROM a_table_that_is_not_there"))).scalars())

    await _account(OPERATOR)
    declare_platform_administrator(lambda _session, _principal: False, addresses=without_its_table)
    _listed(OPERATOR)
    await sign_in(client, idp, ADMINS)
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")} and len(await _notices()) == 1


async def test_a_machine_that_administers_the_organisation_is_nobody_to_ask(
    client: AsyncClient, org: str, idp: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    await _account(OPERATOR)
    _listed(OPERATOR)
    machine = await _account("robot@acme.example", service=True)
    organisation = await _organisation()
    async with session_scope(orgs="*") as session:
        session.add(Membership(user_id=machine, org_id=organisation.id, role="org_admin"))
    await sign_in(client, idp, ADMINS)
    await sign_in(client, idp, [])
    assert await memberships(client) == {("northwind", "org_admin")}
    assert len(await _notices()) == 1, "the person is the last one"


async def _delivered(user_id: str) -> list[str]:
    """The titles that leave when the notices due are delivered to `user_id`."""
    from tranibor_api.db.models import NoticeChannel
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    sent: list[str] = []

    class Recorder:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            sent.append(payload["title"])
            return "sent"

    organisation = await _organisation()
    async with session_scope(orgs="*") as session:
        session.add(NoticeChannel(org_id=organisation.id, user_id=user_id, channels=["mail"]))
    channels: dict[str, Any] = {"mail": Recorder()}
    personal_notices.set_channels(channels)
    async with session_scope(orgs="*") as session:
        await personal_notices.deliver_due(session)
    return sent


@pytest.mark.parametrize("replaced", [False, True])
async def test_once_another_person_administers_it_the_notice_is_dropped_and_the_role_goes(
    client: AsyncClient, org: str, idp: dict[str, Any], replaced: bool
) -> None:
    operator = await _account(OPERATOR)
    _listed(OPERATOR)
    await sign_in(client, idp, ADMINS)
    await sign_in(client, idp, [])
    if replaced:
        await seed("northwind", "org_admin", "manual", email="next@northwind.dev")
    title = "The last administrator of an organisation is in doubt"
    assert await _delivered(operator) == ([] if replaced else [title])
    await sign_in(client, idp, [])
    assert await memberships(client) == (set() if replaced else {("northwind", "org_admin")})
    assert len(await revocations()) == int(replaced)


@pytest.mark.parametrize("replaced", [False, True])
async def test_an_extension_tells_that_a_directory_withdrew_the_last_administrator(
    client: AsyncClient, org: str, idp: dict[str, Any], replaced: bool
) -> None:
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.administrator_notices import tell_no_administrator_is_left

    operator = await _account(OPERATOR)
    _listed(OPERATOR, EMAIL)
    await sign_in(client, idp, ADMINS)
    organisation = await _organisation()
    async with session_scope(orgs="*") as session:
        gone = (
            await session.execute(
                select(Membership).where(Membership.org_id == organisation.id, Membership.role == "org_admin")
            )
        ).scalar_one()
        await session.delete(gone)
        await session.flush()
        for _ in range(2):
            await tell_no_administrator_is_left(session, organisation, gone.user_id, gone.id)
    (told,) = await _notices(GONE)
    assert told.user_id == operator and told.payload["line"] == "northwind: name another one."
    assert EMAIL not in str(told.payload), "nobody is named"
    if replaced:
        await seed("northwind", "org_admin", "manual", email="next@northwind.dev")
    title = "An organisation has no administrator left"
    assert await _delivered(operator) == ([] if replaced else [title])
