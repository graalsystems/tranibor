# SPDX-License-Identifier: Apache-2.0
"""An extension tells the administrators, by the personal notice outbox (ADR 0364)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select

pytestmark = pytest.mark.asyncio

KIND = "widget_failing"


@pytest.fixture(autouse=True)
def _declared() -> Iterator[None]:
    from tranibor_api import extensions
    from tranibor_api.services import personal_notices

    extensions.declare_notice_kind(
        extensions.NoticeKind(KIND, "A widget fails", "Open the console to read why.")
    )
    yield
    extensions.reset()
    personal_notices.set_channels(None)


async def _people(*, organisations: int = 1) -> tuple[list[str], dict[str, str]]:
    """`ada` administers the first organisation, `zoe` every one, `max` is a member, `ops` belongs to none."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = list((await session.execute(select(Organization))).scalars())
        while len(found) < organisations:
            found.append(Organization(slug=f"globex-{len(found)}", name="Globex"))
            session.add(found[-1])
            await session.flush()
        users: dict[str, str] = {}
        for name in ("ada", "zoe", "max", "ops"):
            user = User(email=f"{name}@acme.example", display_name=name)
            session.add(user)
            await session.flush()
            users[name] = user.id
        session.add(Membership(org_id=found[0].id, user_id=users["ada"], role="org_admin"))
        session.add(Membership(org_id=found[0].id, user_id=users["max"], role="member"))
        for organisation in found:
            session.add(Membership(org_id=organisation.id, user_id=users["zoe"], role="org_admin"))
        return [o.id for o in found], users


async def _tell(org_id: str, reference: str = "w1:1", **extra: Any) -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import administrator_notices

    extra.setdefault("path", "/admin")
    async with session_scope(orgs="*") as session:
        return await administrator_notices.tell_administrators(
            session, extra.pop("kind", KIND), reference, org_id=org_id, **extra
        )


async def _told(users: dict[str, str]) -> set[str]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    names = {value: key for key, value in users.items()}
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(PersonalNotice).where(PersonalNotice.kind == KIND))).scalars()
        return {names.get(row.user_id, "other") for row in rows}


async def test_the_administrators_of_the_organisation_are_told_once(app: Any, org: str) -> None:
    (org_id, _), users = await _people(organisations=2)
    first = await _tell(org_id)
    assert await _told(users) >= {"ada", "zoe"}
    assert not await _told(users) & {"max", "ops"}
    assert first >= 2 and await _tell(org_id) == 0, "the same reference tells nobody twice"
    assert await _tell(org_id, "w1:2") == first


async def test_the_platform_s_are_those_of_every_organisation_and_those_the_extension_names(
    app: Any, org: str
) -> None:
    (org_id, _), users = await _people(organisations=2)
    await _tell(org_id, platform=True, also=["OPS@acme.example", "nobody@acme.example"])
    told = await _told(users)
    assert {"zoe", "ops"} <= told and not told & {"ada", "max"}


async def test_the_words_are_the_declared_ones_and_reach_the_person_s_channel(app: Any, org: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    (org_id,), users = await _people()
    sent: list[dict[str, Any]] = []

    class Recorder:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            sent.append({"to": who.user.id, **payload})
            return "sent"

    await _tell(org_id, "secret-looking-reference", path="/admin/widgets")
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import NoticeChannel

        for user_id in users.values():
            session.add(NoticeChannel(org_id=org_id, user_id=user_id, channels=["mail"]))
    personal_notices.set_channels({"mail": Recorder()})
    async with session_scope(orgs="*") as session:
        await personal_notices.deliver_due(session)
    (to_ada,) = [m for m in sent if m["to"] == users["ada"]]
    assert to_ada["title"] == "A widget fails"
    assert to_ada["line"].endswith(" · Open the console to read why.")
    assert to_ada["url"].endswith("/admin/widgets")
    assert "secret-looking-reference" not in str(sent)


@pytest.mark.parametrize(
    "extra",
    [{"kind": "gossip"}, {"path": "/admin?token=x"}, {"path": "https://evil.example"}, {"path": "//evil"}],
)
async def test_an_undeclared_kind_or_a_link_that_carries_something_tells_nobody(
    app: Any, org: str, extra: dict[str, str]
) -> None:
    (org_id,), users = await _people()
    assert await _tell(org_id, **extra) == 0
    assert await _told(users) == set()


async def test_a_declaration_is_once_and_never_takes_a_core_name() -> None:
    from tranibor_api import extensions

    extensions.declare_notice_kind(
        extensions.NoticeKind(KIND, "A widget fails", "Open the console to read why.")
    )
    with pytest.raises(RuntimeError):
        extensions.declare_notice_kind(extensions.NoticeKind(KIND, "Other", "Other."))
    for name, line in (("human_step", "x"), ("several", "x"), ("ok_name", "see https://x.example")):
        with pytest.raises(ValueError, match="notice kind"):
            extensions.declare_notice_kind(extensions.NoticeKind(name, "T", line))
