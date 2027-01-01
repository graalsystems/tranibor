# SPDX-License-Identifier: Apache-2.0
"""A person is invited to an app, and signs in again with a code (S112-23, ADR 0392).

The tests that name PostgreSQL run there only (`TRANIBOR_TEST_DATABASE_URL`): a race and a policy have no
equivalent on SQLite."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import structlog
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.app_people import Customer
from .kits.app_people import a_customer as _customer
from .kits.app_people import a_person as _person
from .kits.app_people import a_probe as _probe
from .kits.app_people import a_session as _open
from .kits.app_people import probe_path as _probe_path
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

SMTP = {"host": "smtp.northwind.example", "port": 465, "from_address": "t@northwind.example"}
ORG = "/api/v1/orgs/northwind"
ANN = "ann@client.test"


@dataclass
class Mail:
    sent: list[tuple[str, Any]] = field(default_factory=list)
    error: Exception | None = None

    def code(self) -> str:
        found = re.search(r"\b\d{6}\b", self.sent[-1][1].body)
        assert found, self.sent[-1][1].body
        return found[0]


@pytest.fixture
def mail() -> Iterator[Mail]:
    from tranibor_api.services.apps import mail as app_mail

    box = Mail()

    async def transport(kind: str, type_: str, configuration: Any, to: str, message: Any) -> None:
        assert (kind, type_) == ("notify", "email")
        if box.error is not None:
            raise box.error
        box.sent.append((to, message))

    app_mail.set_transport(transport)
    yield box
    app_mail.set_transport(None)


async def _connector(client: AsyncClient, name: str = "relay") -> None:
    body = {"name": name, "kind": "notify", "type": "email", "config": SMTP, "allow_egress": True}
    made = await client.post(f"{ORG}/connectors", json=body)
    assert made.status_code == 201, made.text


@pytest.fixture
async def partner(client: AsyncClient, admin: str) -> AsyncClient:
    """The organisation's administrator in the console, and a connector that can mail."""
    await _connector(client)
    return client


def _anonymous(app: Any) -> AsyncClient:
    """A browser nobody is signed in on."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _public(app: str, what: str = "", org: str = "northwind") -> str:
    return f"/api/v1/public/apps/{org}/{app}{'/' + what if what else ''}"


async def _customer_with_roles(slug: str, **values: Any) -> Customer:
    """A customer whose pinned version declares the roles `owner` and `office`, without its files."""
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    customer = await _customer(slug)
    async with session_scope(orgs="*") as session:
        row = await session.get(AppInstallation, customer.installation_id)
        assert row is not None
        for name, value in values.items():
            setattr(row, name, value)
    plugin_files._apps[(customer.org_id, "sha256:0", "a")] = plugin_files.AppFiles(
        document={
            "metadata": {"name": "a", "display": "Field desk"},
            "roles": {"owner": {"display": "Owner", "answers_for": ["owner"]}, "office": {}},
        },
        texts={},
        pages={},
        icon=b"",
    )
    return customer


@pytest.fixture(autouse=True)
def _no_app_is_remembered() -> Iterator[None]:
    from tranibor_api.services import plugin_files

    yield
    plugin_files._apps.clear()


async def _invite(
    client: AsyncClient, app: str, email: str = ANN, role: str = "owner", **more: Any
) -> dict[str, Any]:
    body = {"email": email, "role": role, **more}
    made = await client.post(f"{ORG}/apps/{app}/invitations", json=body)
    assert made.status_code == 201, made.text
    return dict(made.json())


def _token(invitation: dict[str, Any]) -> str:
    return str(invitation["link"]).split("#", 1)[1]


async def _join(app: Any, slug: str, token: str, **more: Any) -> Response:
    async with _anonymous(app) as browser:
        return await browser.post(_public(slug, "join"), json={"token": token, **more})


async def _ask(app: Any, slug: str, email: str = ANN) -> Response:
    async with _anonymous(app) as browser:
        return await browser.post(_public(slug, "sign-in-codes"), json={"email": email})


async def _sign_in(app: Any, slug: str, code: str, email: str = ANN, **more: Any) -> Response:
    async with _anonymous(app) as browser:
        body = {"email": email, "code": code, **more}
        return await browser.post(_public(slug, "sign-in"), json=body)


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.expire_on_commit = False
        return list((await session.execute(select(model).where(*where))).scalars())


def _other(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


async def _who(app: Any, slug: str, credential: str) -> Response:
    """What the phone's bearer opens, through a route of the app (`test_app_session._probe`)."""
    async with _anonymous(app) as phone:
        return await phone.get(_probe_path(slug), headers={"Authorization": f"Bearer {credential}"})


# ───────────────────────── the invitation ─────────────────────────


async def test_an_invitation_opens_one_session_once(app: Any, partner: AsyncClient, mail: Mail) -> None:
    from tranibor_api.db.models import AppGrant, User, UserSession

    await _customer_with_roles("mine", customer="Martin")
    invited = await _invite(partner, "mine", send_mail=True, display_name="Ann")
    assert invited["mailed"] is True
    assert invited["link"] == f"http://localhost:3000/a/northwind/mine/join#{_token(invited)}"
    assert mail.sent[-1][0] == ANN and mail.sent[-1][1].url == invited["link"]
    joined = await _join(app, "mine", _token(invited), device_name="Phone browser")
    assert joined.status_code == 200, joined.text
    assert joined.json()["app"] == {
        "org": "northwind",
        "slug": "mine",
        "name": "Field desk",
        "customer": "Martin",
        "look": {"colour": None, "logo": None},
    }
    assert joined.json()["credential"] is None
    cookie = joined.headers["set-cookie"]
    assert cookie.startswith("tranibor_app=") and "Path=/api/v1/me/apps/northwind/mine" in cookie
    assert "HttpOnly" in cookie and "Domain" not in cookie and joined.headers["cache-control"] == "no-store"
    again = await _join(app, "mine", _token(invited))
    assert (again.status_code, again.json()["code"]) == (422, "invitation_not_usable")
    (user,) = await _rows(User, User.email == ANN)
    assert user.display_name == "Ann"
    (grant,) = await _rows(AppGrant, AppGrant.user_id == user.id)
    assert (grant.role, grant.ended_at) == ("owner", None)
    (session,) = await _rows(UserSession, UserSession.user_id == user.id)
    assert (session.kind, session.client, session.client_name) == ("app", "browser", "Phone browser")


async def test_a_phone_gets_a_bearer_and_no_cookie(app: Any, partner: AsyncClient) -> None:
    _probe(app)
    await _customer_with_roles("mine")
    joined = await _join(app, "mine", _token(await _invite(partner, "mine")), client="phone")
    assert joined.status_code == 200, joined.text
    assert "set-cookie" not in joined.headers
    credential = joined.json()["credential"]
    assert credential.startswith("cha_")
    seen = await _who(app, "mine", credential)
    assert seen.status_code == 200, seen.text
    assert (seen.json()["role"], seen.json()["roles"]) == ("owner", [])


async def test_every_dead_link_is_one_refusal(app: Any, partner: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation, AppInvitation
    from tranibor_api.db.session import session_scope

    mine = await _customer_with_roles("mine")
    await _customer_with_roles("other")
    former = _token(await _invite(partner, "mine"))
    newer = await _invite(partner, "mine")  # the same address: the former ends
    revoked = await _invite(partner, "mine", "bob@client.test")
    gone = await partner.delete(f"{ORG}/apps/mine/invitations/{revoked['invitation']['id']}")
    assert gone.status_code == 204, gone.text
    expired = await _invite(partner, "mine", "carl@client.test")
    async with session_scope(orgs="*") as session:
        row = await session.get(AppInvitation, expired["invitation"]["id"])
        assert row is not None
        row.expires_at = utcnow() - timedelta(seconds=1)
    refused = [
        await _join(app, "mine", former),
        await _join(app, "mine", _token(revoked)),
        await _join(app, "mine", _token(expired)),
        await _join(app, "mine", "x" * 43),
        await _join(app, "other", _token(newer)),  # a link of one customer, at another's
        await _join(app, "nobody", _token(newer)),
    ]
    async with session_scope(orgs="*") as session:
        row = await session.get(AppInstallation, mine.installation_id)
        assert row is not None
        row.suspended_at = utcnow()
    refused.append(await _join(app, "mine", _token(newer)))
    bodies = {(a.status_code, a.json()["code"], a.json()["detail"]) for a in refused}
    assert len(bodies) == 1 and next(iter(bodies))[:2] == (422, "invitation_not_usable"), bodies
    async with session_scope(orgs="*") as session:
        row = await session.get(AppInstallation, mine.installation_id)
        assert row is not None
        row.suspended_at = None
    assert (await _join(app, "mine", _token(newer))).status_code == 200  # no refusal spent it


async def test_an_invitation_is_refused_for_what_is_no_address_or_no_role(partner: AsyncClient) -> None:
    await _customer_with_roles("mine")
    for address in (
        "ann@client.test,eve@evil.test",  # the mailer splits on commas
        "Ann <ann@client.test>",
        "аnn@client.test",  # a Cyrillic letter that looks like a Latin one
        "ann@client.test\r\nBcc: eve@evil.test",
        "a" * 240 + "@client.test",
        "ann",
    ):
        answer = await partner.post(f"{ORG}/apps/mine/invitations", json={"email": address, "role": "owner"})
        assert answer.status_code == 422, f"{address!r}: {answer.text}"
    long = {"email": "a" * 5000 + "@client.test", "role": "owner"}
    assert (await partner.post(f"{ORG}/apps/mine/invitations", json=long)).status_code == 422
    role = await partner.post(f"{ORG}/apps/mine/invitations", json={"email": ANN, "role": "boss"})
    assert (role.status_code, role.json()["code"]) == (422, "unknown_role")


async def test_without_a_connector_the_link_is_given_and_nothing_is_mailed(
    client: AsyncClient, admin: str, mail: Mail
) -> None:
    await _customer_with_roles("mine")
    invited = await _invite(client, "mine", send_mail=True)
    assert invited["mailed"] is False and "#" in invited["link"]
    await _connector(client)
    mail.error = OSError("refused ann@client.test")
    assert (await _invite(client, "mine", send_mail=True))["mailed"] is False
    mail.error = None
    assert (await _invite(client, "mine"))["mailed"] is False and not mail.sent


async def test_the_link_s_host_is_the_configured_one_and_no_name_breaks_the_mail(
    app: Any, partner: AsyncClient, mail: Mail
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    mine = await _customer_with_roles("mine", customer="Martin\r\nBcc: eve@evil.test", language="fr")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, mine.org_id)
        assert organisation is not None
        organisation.name = "North\r\nBcc: eve@evil.test\u202ewind"
    made = await partner.post(
        f"{ORG}/apps/mine/invitations",
        json={"email": ANN, "role": "owner", "send_mail": True},
        headers={"Host": "evil.test", "X-Forwarded-Host": "evil.test"},
    )
    assert made.status_code == 201, made.text
    assert made.json()["link"].startswith("http://localhost:3000/a/northwind/mine/join#")
    message = mail.sent[-1][1]
    assert not set("\r\n\u202e") & set(message.title)
    assert message.subject == message.title  # the customer reads the app's name, not the platform's
    assert "\nBcc:" not in message.body and "invitation" in message.title and "Martin" not in message.body


async def test_two_spellings_of_an_address_are_one_person(app: Any, partner: AsyncClient, mail: Mail) -> None:
    from tranibor_api.db.models import AppGrant, User
    from tranibor_api.db.session import session_scope

    await _customer_with_roles("mine")
    async with session_scope(orgs="*") as session:  # an older row, as `addMember` could write it
        session.add(User(email="Ann@Client.test ", display_name="Old Ann"))
    first = await _invite(partner, "mine", "  ANN@client.TEST ")
    assert first["invitation"]["email"] == ANN
    assert (await _join(app, "mine", _token(first))).status_code == 200
    refused = await partner.post(
        f"{ORG}/apps/mine/invitations", json={"email": "ann@CLIENT.test", "role": "office"}
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "already_in_app")
    (held,) = (await partner.get(f"{ORG}/apps/mine/people")).json()["people"]
    assert (await partner.delete(f"{ORG}/apps/mine/people/{held['id']}")).status_code == 204
    again = await _invite(partner, "mine", ANN, role="office")  # this is how a role changes
    assert (await _join(app, "mine", _token(again))).status_code == 200
    users = [u for u in await _rows(User) if u.email.strip().lower() == ANN]
    (grant,) = await _rows(AppGrant, AppGrant.ended_at.is_(None))
    assert len(users) == 1 and (grant.user_id, grant.role) == (users[0].id, "office")
    assert (await _ask(app, "mine", " aNN@client.test ")).status_code == 202
    assert mail.sent[-1][0] == "Ann@Client.test"  # to what the account holds, not to what was typed
    assert (await _sign_in(app, "mine", mail.code(), "ANN@CLIENT.TEST")).status_code == 200


async def _left_over(customer: Customer, role: str = "office") -> str:
    """The token of an invitation of Ann that waits although she is in the app, as no route makes one."""
    from sqlalchemy import select
    from tranibor_api.db.models import AppInstallation, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services.apps import people

    async with session_scope(orgs="*") as session:
        installation = await session.get(AppInstallation, customer.installation_id)
        assert installation is not None
        admin = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        partner = Principal(user_id=admin.id, email=admin.email)
        _, token = await people.invite(
            session, installation, address=ANN, display_name=None, role=role, by=partner, org="northwind"
        )
    return token


async def test_an_invitation_never_opens_the_session_of_a_person_who_is_in_the_app(
    app: Any, partner: AsyncClient
) -> None:
    """The partner sees every link: one for Ann, once she is in, would make them Ann."""
    from tranibor_api.db.models import AppGrant, UserSession

    mine = await _customer_with_roles("mine")
    await _joined(app, partner, "mine")
    refused = await partner.post(f"{ORG}/apps/mine/invitations", json={"email": ANN, "role": "office"})
    assert (refused.status_code, refused.json()["code"]) == (409, "already_in_app")
    assert "link" not in refused.json()

    stolen = await _join(app, "mine", await _left_over(mine))
    assert (stolen.status_code, stolen.json()["code"]) == (422, "invitation_not_usable")
    assert not stolen.cookies
    (grant,) = await _rows(AppGrant)
    assert grant.role == "owner"
    assert len(await _rows(UserSession, UserSession.kind == "app")) == 1


async def test_joining_with_a_member_s_address_opens_no_console_session(
    app: Any, partner: AsyncClient, mail: Mail
) -> None:
    await _customer_with_roles("mine")
    token = _token(await _invite(partner, "mine", "admin@northwind.dev"))
    joined = await _join(app, "mine", token, client="phone")
    assert (await _ask(app, "mine", "admin@northwind.dev")).status_code == 202
    browsed = await _sign_in(app, "mine", mail.code(), "admin@northwind.dev")
    assert list(browsed.cookies) == ["tranibor_app"]
    value = browsed.cookies["tranibor_app"]
    bearer = {"Authorization": f"Bearer {joined.json()['credential']}"}
    async with _anonymous(app) as thief:
        for path in ("/api/v1/me", "/api/v1/orgs/northwind/members", f"{ORG}/apps/mine/people"):
            assert (await thief.get(path, headers=bearer)).status_code == 403, path
            as_app = await thief.get(path, headers={"Cookie": f"tranibor_app={value}"})
            assert as_app.status_code == 401, path
            as_console = await thief.get(path, headers={"Cookie": f"tranibor_session={value}"})
            assert as_console.status_code == 401, path


async def test_a_link_of_one_customer_opens_no_other_customer_of_that_person(
    app: Any, partner: AsyncClient
) -> None:
    _probe(app)
    await _customer_with_roles("mine")
    theirs = await _customer_with_roles("other")
    await _person(ANN, theirs)
    joined = await _join(app, "mine", _token(await _invite(partner, "mine")), client="phone")
    credential = joined.json()["credential"]
    assert (await _who(app, "mine", credential)).status_code == 200
    assert (await _who(app, "other", credential)).status_code == 404


async def test_a_form_of_another_site_joins_nothing(app: Any, partner: AsyncClient) -> None:
    """A page elsewhere can send a body without a preflight only if it names no JSON content type."""
    await _customer_with_roles("mine")
    token = _token(await _invite(partner, "mine"))
    body = f'{{"token": "{token}"}}'.encode()
    async with _anonymous(app) as browser:
        for headers in (
            {},
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/x-www-form-urlencoded"},
        ):
            answer = await browser.post(_public("mine", "join"), content=body, headers=headers)
            assert answer.status_code == 422 and "set-cookie" not in answer.headers, answer.text
    assert (await _join(app, "mine", token)).status_code == 200


async def test_an_extension_that_refuses_sessions_has_no_say_on_an_app_s(
    app: Any, partner: AsyncClient
) -> None:
    from tranibor_api import edition

    def refuse(*_: Any) -> None:
        raise edition.SessionRefused("not this one")

    _probe(app)
    await _customer_with_roles("mine")
    invited = await _invite(partner, "mine")
    edition.declare_session_validation(refuse)
    try:
        assert (await partner.get(f"{ORG}/apps/mine/people")).status_code == 401  # the console's is refused
        joined = await _join(app, "mine", _token(invited), client="phone")
        assert joined.status_code == 200, joined.text
        assert (await _who(app, "mine", joined.json()["credential"])).status_code == 200
    finally:
        edition._SESSION_VALIDATIONS.remove(refuse)


# ───────────────────────── the code ─────────────────────────


async def _joined(app: Any, partner: AsyncClient, slug: str, email: str = ANN) -> None:
    joined = await _join(app, slug, _token(await _invite(partner, slug, email)))
    assert joined.status_code == 200, joined.text


async def test_a_code_opens_a_session_once(app: Any, partner: AsyncClient, mail: Mail) -> None:
    _probe(app)
    await _customer_with_roles("mine")
    await _joined(app, partner, "mine")
    assert (await _ask(app, "mine")).status_code == 202
    code = mail.code()
    signed = await _sign_in(app, "mine", code, client="phone")
    assert signed.status_code == 200, signed.text
    assert (await _who(app, "mine", signed.json()["credential"])).status_code == 200
    again = await _sign_in(app, "mine", code)
    assert (again.status_code, again.json()["code"]) == (422, "code_not_usable")


async def test_a_code_request_says_nothing_of_who_exists(app: Any, partner: AsyncClient, mail: Mail) -> None:
    from tranibor_api.db.models import AppInstallation, AppSignInCode
    from tranibor_api.db.session import session_scope

    await _customer_with_roles("mine")
    closed = await _customer_with_roles("closed")
    await _joined(app, partner, "mine")
    await _joined(app, partner, "closed", "bob@client.test")
    async with session_scope(orgs="*") as session:
        row = await session.get(AppInstallation, closed.installation_id)
        assert row is not None
        row.suspended_at = utcnow()
    answers = [
        await _ask(app, "closed", "bob@client.test"),
        await _ask(app, "nobody"),
        await _ask(app, "mine", "stranger@client.test"),
        await _ask(app, "mine", "admin@northwind.dev"),  # an account, but not of this app
        await _ask(app, "mine", "not an address"),
    ]
    assert not mail.sent and not await _rows(AppSignInCode)
    answers.append(await _ask(app, "mine"))
    assert [to for to, _ in mail.sent] == [ANN]
    said = {(a.status_code, a.content, tuple(sorted(a.headers))) for a in answers}
    assert len(said) == 1 and next(iter(said))[:2] == (202, b""), said


async def test_the_mail_leaves_after_the_answer(app: Any, partner: AsyncClient) -> None:
    """Through the whole stack of middlewares: the answer is complete before the mailer is called."""
    from tranibor_api.services.apps import mail as app_mail

    order: list[str] = []

    async def transport(*_: Any) -> None:
        order.append("mail")

    await _customer_with_roles("mine")
    await _joined(app, partner, "mine")

    async def watched(scope: Any, receive: Any, send: Any) -> None:
        async def watch(message: Any) -> None:
            if message["type"] == "http.response.body" and not message.get("more_body"):
                order.append("answer")
            await send(message)

        await app(scope, receive, watch)

    app_mail.set_transport(transport)
    try:
        assert (await _ask(watched, "mine")).status_code == 202
    finally:
        app_mail.set_transport(None)
    assert order == ["answer", "mail"]


async def test_five_wrong_codes_end_it(app: Any, partner: AsyncClient, mail: Mail) -> None:
    from tranibor_api.db.models import AppSignInCode

    await _customer_with_roles("mine")
    await _joined(app, partner, "mine")
    await _ask(app, "mine")
    code = mail.code()
    refused = [await _sign_in(app, "mine", _other(code)) for _ in range(5)]
    refused.append(await _sign_in(app, "mine", code))  # the right one, too late
    refused.append(await _sign_in(app, "mine", code, "stranger@client.test"))
    refused.append(await _sign_in(app, "nobody", code))
    said = {(a.status_code, a.json()["code"], a.json()["detail"]) for a in refused}
    assert len(said) == 1 and next(iter(said))[:2] == (422, "code_not_usable"), said
    assert [row.tries for row in await _rows(AppSignInCode)] == [5]  # each try was kept


async def test_a_code_lasts_ten_minutes_and_a_new_one_ends_it_three_an_hour(
    app: Any, partner: AsyncClient, mail: Mail
) -> None:
    from tranibor_api.db.models import AppSignInCode
    from tranibor_api.db.session import session_scope

    await _customer_with_roles("mine")
    await _customer_with_roles("other")
    await _joined(app, partner, "mine")
    await _joined(app, partner, "other")
    await _ask(app, "mine")
    first = mail.code()
    await _ask(app, "mine")
    second = mail.code()
    if first != second:
        assert (await _sign_in(app, "mine", first)).status_code == 422
    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(AppSignInCode))).scalars():
            row.expires_at = utcnow() - timedelta(seconds=1)
    assert (await _sign_in(app, "mine", second)).status_code == 422
    await _ask(app, "mine")
    await _ask(app, "mine")  # the fourth of the hour
    await _ask(app, "other")  # and in another app of the same person
    assert len(mail.sent) == 3


async def test_a_code_of_one_app_opens_no_other(app: Any, partner: AsyncClient, mail: Mail) -> None:
    await _customer_with_roles("mine")
    await _customer_with_roles("other")
    await _joined(app, partner, "mine")
    await _joined(app, partner, "other")
    await _ask(app, "mine")
    code = mail.code()
    assert (await _sign_in(app, "other", code)).status_code == 422
    assert (await _sign_in(app, "mine", code)).status_code == 200


# ───────────────────────── the doors and what they are told ─────────────────────────


async def test_opening_an_app_spends_no_sign_in_budget(
    app: Any, monkeypatch: pytest.MonkeyPatch, org: str
) -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.main import create_app

    monkeypatch.setenv("TRANIBOR_RATE_LIMIT_PER_MINUTE", "3")
    reset_settings_cache()
    await _customer_with_roles("mine")
    async with _anonymous(create_app()) as village:
        for _ in range(5):
            for what in ("", "manifest", "icon"):
                assert (await village.get(_public("mine", what))).status_code == 200
        posts = [
            (await village.post(_public("mine", what), json={})).status_code
            for what in ("join", "sign-in", "sign-in-codes", "join")
        ]
        assert posts == [422, 422, 422, 429], posts
        assert (await village.get("/api/v1/auth/methods")).status_code == 200
    reset_settings_cache()


async def test_the_token_is_in_no_log_and_no_audit_row(
    app: Any, partner: AsyncClient, mail: Mail, caplog: pytest.LogCaptureFixture
) -> None:
    from tranibor_api.db.models import AuditLog

    await _customer_with_roles("mine")
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as logged:
        mail.error = OSError("refused")
        first = await _invite(partner, "mine", send_mail=True)  # a failing mailer is logged
        mail.error = None
        invited = await _invite(partner, "mine", send_mail=True)
        assert (await _join(app, "mine", _token(invited))).status_code == 200
        assert (await _join(app, "mine", _token(invited))).status_code == 422
        await _ask(app, "mine")
        code = mail.code()
        await _sign_in(app, "mine", _other(code))
        assert (await _sign_in(app, "mine", code)).status_code == 200
    assert any(event["event"] == "apps.mail_failed" for event in logged), logged
    rows = await _rows(AuditLog, AuditLog.action.like("app.%"))
    assert [row.action for row in sorted(rows, key=lambda r: r.ts)] == [
        "app.invitation.create",
        "app.invitation.create",
        "app.join",
        "app.sign_in_refused",
        "app.sign_in",
    ]
    assert all(row.payload["email"] == ANN for row in rows)
    written = repr(logged) + caplog.text + repr([(r.payload, r.target_id) for r in rows])
    for secret in (_token(first), _token(invited), code, _other(code)):
        assert not re.search(rf"(?<![0-9A-Za-z_-]){re.escape(secret)}(?![0-9A-Za-z_-])", written), secret


# ───────────────────────── the people of an app ─────────────────────────


async def test_only_who_manages_apps_sees_and_changes_the_people(app: Any, partner: AsyncClient) -> None:
    from .agent_scopes_kit import add_member, as_user

    await _customer_with_roles("mine")
    invited = await _invite(partner, "mine")
    await add_member(partner, "eve@northwind.dev", "approver")
    await as_user(partner, "eve@northwind.dev")
    for method, path in (
        ("GET", "people"),
        ("POST", "invitations"),
        ("DELETE", f"invitations/{invited['invitation']['id']}"),
        ("DELETE", "people/x"),
    ):
        body = {"json": {"email": ANN, "role": "owner"}} if method == "POST" else {}
        answer = await partner.request(method, f"{ORG}/apps/mine/{path}", **body)
        assert answer.status_code == 403, f"{method} {path}: {answer.text}"


async def test_an_invitation_of_one_app_is_not_revoked_from_another(partner: AsyncClient) -> None:
    await _customer_with_roles("mine")
    await _customer_with_roles("other")
    invited = await _invite(partner, "mine")
    wrong = await partner.delete(f"{ORG}/apps/other/invitations/{invited['invitation']['id']}")
    assert wrong.status_code == 404


async def _lived_in(app: Any, partner: AsyncClient, mine: Customer, theirs: Customer) -> dict[str, Any]:
    """Ann in two apps, in each a session, a phone and notifications; an invitation and a code that wait."""
    from tranibor_api.db.models import AppDevice, PushSubscription, User
    from tranibor_api.db.session import session_scope

    await _joined(app, partner, "mine")
    await _joined(app, partner, "other")
    (user,) = await _rows(User, User.email == ANN)
    sessions = {}
    for customer in (mine, theirs):
        sid, value = await _open(user.id, customer, "phone")
        sessions[customer.app] = (sid, f"cha_{value}")
        async with session_scope(orgs="*") as session:
            session.add(
                AppDevice(
                    org_id=customer.org_id,
                    installation_id=customer.installation_id,
                    user_id=user.id,
                    session_id=sid,
                    name="phone",
                )
            )
            session.add(
                PushSubscription(
                    user_id=user.id,
                    session_id=sid,
                    installation_id=customer.installation_id,
                    endpoint=f"https://push.example/{sid}",
                    endpoint_hash=sid,
                    host="push.example",
                    p256dh="p",
                    auth="a",
                    device_name="phone",
                    confirmed_at=utcnow(),
                )
            )
    return {"user": user.id, "sessions": sessions}


async def _removal(app: Any, partner: AsyncClient, mail: Mail) -> None:
    from tranibor_api.db.models import AppDevice, AppGrant, AuditLog, PushSubscription, UserSession

    _probe(app)
    mine = await _customer_with_roles("mine")
    theirs = await _customer_with_roles("other")
    lived = await _lived_in(app, partner, mine, theirs)
    user = lived["user"]
    waiting = await _left_over(mine)
    await _ask(app, "mine")
    code = mail.code()
    people = (await partner.get(f"{ORG}/apps/mine/people")).json()["people"]
    (ann,) = people
    assert (await _who(app, "mine", lived["sessions"]["mine"][1])).status_code == 200
    removed = await partner.delete(f"{ORG}/apps/mine/people/{ann['id']}")
    assert removed.status_code == 204, removed.text

    assert (await _who(app, "mine", lived["sessions"]["mine"][1])).status_code == 401
    assert (await _who(app, "other", lived["sessions"]["other"][1])).status_code == 200
    assert (await _join(app, "mine", waiting)).status_code == 422
    assert (await _sign_in(app, "mine", code)).status_code == 422
    sessions = await _rows(UserSession, UserSession.user_id == user)
    assert {s.revoked_at is None for s in sessions if s.app_installation_id == mine.installation_id} == {
        False
    }
    assert {s.revoked_at is None for s in sessions if s.app_installation_id == theirs.installation_id} == {
        True
    }
    for model in (AppDevice, PushSubscription):
        assert [r.installation_id for r in await _rows(model, model.user_id == user)] == [
            theirs.installation_id
        ], model.__name__
    grants = await _rows(AppGrant, AppGrant.user_id == user)
    assert {g.installation_id: g.ended_at is None for g in grants} == {
        mine.installation_id: False,
        theirs.installation_id: True,
    }
    (row,) = await _rows(AuditLog, AuditLog.action == "app.person.remove")
    assert row.payload["email"] == ANN
    assert (await partner.delete(f"{ORG}/apps/mine/people/{ann['id']}")).status_code == 404
    assert (await partner.get(f"{ORG}/apps/mine/people")).json() == {"people": [], "invitations": []}


async def test_removing_a_person_ends_their_access(app: Any, partner: AsyncClient, mail: Mail) -> None:
    await _removal(app, partner, mail)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_removing_a_person_ends_their_access_within_the_request(
    app: Any, partner: AsyncClient, mail: Mail
) -> None:
    """Under row-level security, by an administrator who shares nothing with them: the rows are read back."""
    await _removal(app, partner, mail)


async def _the_list(app: Any, partner: AsyncClient) -> None:
    mine = await _customer_with_roles("mine")
    theirs = await _customer_with_roles("other")
    await _lived_in(app, partner, mine, theirs)
    await _invite(partner, "mine", "bob@client.test", role="office")
    listed = (await partner.get(f"{ORG}/apps/mine/people")).json()
    (ann,) = listed["people"]
    assert (ann["email"], ann["display_name"], ann["role"], ann["phone"]) == (ANN, "ann", "owner", True)
    assert ann["last_seen_at"] and ann["since"]
    (bob,) = listed["invitations"]
    assert (bob["email"], bob["role"], bob["invited_by"]) == (
        "bob@client.test",
        "office",
        "admin@northwind.dev",
    )


async def test_the_list_names_the_people(app: Any, partner: AsyncClient) -> None:
    await _the_list(app, partner)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_list_shows_names_to_an_administrator(app: Any, partner: AsyncClient) -> None:
    await _the_list(app, partner)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_joins_at_the_same_time_open_one_session(app: Any, partner: AsyncClient) -> None:
    from tranibor_api.db.models import AppGrant, UserSession

    await _customer_with_roles("mine")
    await _customer_with_roles("other")
    for round_ in range(5):
        address = f"p{round_}@client.test"
        token = _token(await _invite(partner, "mine", address))
        both = await asyncio.gather(_join(app, "mine", token), _join(app, "mine", token))
        assert sorted(a.status_code for a in both) == [200, 422], [a.text for a in both]
        # And one address accepting two apps at once is one account.
        twice = [_token(await _invite(partner, slug, f"q{round_}@client.test")) for slug in ("mine", "other")]
        two = await asyncio.gather(_join(app, "mine", twice[0]), _join(app, "other", twice[1]))
        assert [a.status_code for a in two] == [200, 200], [a.text for a in two]
    assert len(await _rows(UserSession, UserSession.kind == "app")) == 15
    assert len(await _rows(AppGrant)) == 15


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_tries_and_requests_made_at_once_are_counted(
    app: Any, partner: AsyncClient, mail: Mail
) -> None:
    from tranibor_api.db.models import AppSignInCode
    from tranibor_api.db.session import session_scope

    await _customer_with_roles("mine")
    await _customer_with_roles("other")
    await _joined(app, partner, "mine")
    await _joined(app, partner, "other")
    # In two apps of one person at once: three in all reach the mailbox.
    await asyncio.gather(*(_ask(app, slug) for slug in ("mine", "other") * 6))
    rows = await _rows(AppSignInCode)
    assert len(rows) == 3 and len(mail.sent) == 3, (len(rows), len(mail.sent))
    async with session_scope(orgs="*") as session:  # one live code, in `mine`, for what follows
        for row in (await session.execute(select(AppSignInCode))).scalars():
            await session.delete(row)
    mail.sent.clear()
    await asyncio.gather(*(_ask(app, "mine") for _ in range(8)))
    rows = await _rows(AppSignInCode)
    assert len(rows) == 3 and len(mail.sent) == 3
    assert [r.used_at is None for r in rows].count(True) == 1
    codes = {re.search(r"\b\d{6}\b", m.body)[0] for _, m in mail.sent}  # type: ignore[index]
    wrong = next(f"{n:06d}" for n in range(10) if f"{n:06d}" not in codes)
    await asyncio.gather(*(_sign_in(app, "mine", wrong) for _ in range(12)))
    (live,) = [r for r in await _rows(AppSignInCode) if r.used_at is None]
    assert live.tries == 5


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_sign_in_waits_for_a_removal_in_progress(app: Any, partner: AsyncClient, mail: Mail) -> None:
    """The removal's transaction is not committed yet when the code arrives: no session may come of it."""
    from tranibor_api.db.models import AppGrant, UserSession
    from tranibor_api.db.session import session_scope

    await _customer_with_roles("mine")
    await _joined(app, partner, "mine")
    await _ask(app, "mine")
    code = mail.code()
    before = len(await _rows(UserSession, UserSession.kind == "app"))
    async with session_scope(orgs="*") as session:
        (grant,) = (await session.execute(select(AppGrant))).scalars()
        grant.ended_at = utcnow()
        await session.flush()
        trying = asyncio.create_task(_sign_in(app, "mine", code))
        await asyncio.sleep(1)
    assert (await trying).status_code == 422
    assert len(await _rows(UserSession, UserSession.kind == "app")) == before


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_tries_for_a_stranger_queue_like_a_person_s(app: Any, partner: AsyncClient) -> None:
    """A try in progress for an address holds the next one, whether the address has a grant or not."""
    from sqlalchemy import func
    from tranibor_api.db.session import session_scope

    mine = await _customer_with_roles("mine")
    async with session_scope(orgs="*") as session:
        name = f"app-sign-in:{mine.installation_id}:stranger@client.test"
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))
        trying = asyncio.create_task(_sign_in(app, "mine", "000000", "stranger@client.test"))
        done, _ = await asyncio.wait({trying}, timeout=1)
        assert not done
    assert (await trying).status_code == 422


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_what_no_database_holds_is_an_unknown_app_and_no_error(app: Any, org: str) -> None:
    async with _anonymous(app) as browser:
        assert (await browser.get(_public("a%00b"))).status_code == 404
        answer = await browser.post(_public("a%00b", "join"), json={"token": "x" * 43})
        assert answer.status_code == 422
        surrogate = b'{"token": "\\ud800xxxxxxxxxxxxxxxxxxxxxxxx"}'
        headers = {"Content-Type": "application/json"}
        answer = await browser.post(_public("mine", "join"), content=surrogate, headers=headers)
        assert answer.status_code == 422, answer.text


# ───────────────────────── what is read before signing in ─────────────────────────


async def test_an_unknown_a_removed_and_a_suspended_app_are_one_404(app: Any, org: str) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    closed = await _customer_with_roles("closed", suspended_at=utcnow())
    gone = await _customer_with_roles("gone")
    async with session_scope(orgs="*") as session:
        await session.delete(await session.get(AppInstallation, gone.installation_id))
    assert closed
    async with _anonymous(app) as browser:
        for what in ("", "manifest", "icon"):
            said = []
            for slug in ("closed", "gone", "never"):
                answer = await browser.get(_public(slug, what))
                said.append((answer.status_code, answer.json()["detail"].replace(slug, "…")))
            assert len(set(said)) == 1 and said[0][0] == 404, said


async def test_the_page_the_manifest_and_the_icon(app: Any, org: str) -> None:
    from tranibor_api.services.apps.manifest import platform_icon

    await _customer_with_roles("mine", customer="Martin", look={"colour": "#0a7d5a"}, language="fr")
    async with _anonymous(app) as browser:
        page = await browser.get(_public("mine"))
        assert page.json() == {
            "name": "Field desk",
            "customer": "Martin",
            "partner": "Northwind",
            "look": {"colour": "#0a7d5a", "logo": None},
            "language": "fr",
        }
        manifest = await browser.get(_public("mine", "manifest"))
        assert manifest.headers["content-type"] == "application/manifest+json"
        read = manifest.json()
        assert (read["name"], read["start_url"], read["scope"], read["display"]) == (
            "Field desk",
            "/a/northwind/mine/s",
            "/a/northwind/mine/",
            "standalone",
        )
        assert (read["theme_color"], read["lang"]) == ("#0a7d5a", "fr")
        (entry,) = read["icons"]
        assert entry["sizes"] == "512x512" and entry["type"] == "image/png"
        icon = await browser.get(entry["src"])
        assert icon.content == platform_icon() and icon.headers["content-type"] == "image/png"
        assert icon.headers["x-content-type-options"] == "nosniff"
        assert icon.headers["cache-control"] == "public, max-age=31536000, immutable"
        plain = await browser.get(_public("mine", "icon"))
        assert plain.headers["cache-control"] == "public, max-age=86400"
        same = await browser.get(_public("mine", "icon"), headers={"If-None-Match": plain.headers["etag"]})
        assert same.status_code == 304


FIELD_DESK = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"


async def test_the_icon_a_plugin_ships_is_served_as_it_is_and_one_without_is_read(tmp_path: Path) -> None:
    import shutil

    import yaml
    from tranibor_api.services.plugin_files import _read_app

    found = _read_app(FIELD_DESK, "field-desk")
    assert found is not None and found.icon == (FIELD_DESK / "apps/field-desk/icon.png").read_bytes()
    bare = tmp_path / "bare"
    shutil.copytree(FIELD_DESK, bare)
    document = yaml.safe_load((bare / "apps/field-desk.yaml").read_text(encoding="utf-8"))
    del document["metadata"]["icon"]
    (bare / "apps/field-desk.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    without = _read_app(bare, "field-desk")
    assert without is not None and without.icon == b""


# ───────────────────────── beside the app ─────────────────────────


async def test_merging_two_accounts_moves_what_lets_the_person_in(app: Any, partner: AsyncClient) -> None:
    from tranibor_api.db.models import (
        AgentSessionRecord,
        AppDevice,
        AppGrant,
        PushSubscription,
        User,
        UserSession,
    )
    from tranibor_api.db.session import session_scope

    mine = await _customer_with_roles("mine")
    theirs = await _customer_with_roles("other")
    lived = await _lived_in(app, partner, mine, theirs)  # Ann: both apps
    source = lived["user"]
    target = await _person("ann.new@client.test", theirs)  # already in `other`
    async with session_scope(orgs="*") as session:
        session.add(
            AgentSessionRecord(
                org_id=mine.org_id,
                project_id=mine.project_id,
                agent_slug="a",
                agent_version=1,
                user_id=source,
                app_installation_id=mine.installation_id,
                expires_at=utcnow() + timedelta(days=1),
            )
        )
    merged = await partner.post(f"/api/v1/platform/users/{source}/merge-into/{target}")
    assert merged.status_code == 200, merged.text
    live = [g for g in await _rows(AppGrant) if g.ended_at is None]
    assert sorted((g.installation_id, g.user_id) for g in live) == sorted(
        [(mine.installation_id, target), (theirs.installation_id, target)]
    )
    assert not await _rows(AppGrant, AppGrant.user_id == source)
    (conversation,) = await _rows(AgentSessionRecord)
    assert conversation.user_id == target
    assert not await _rows(AppDevice) and not await _rows(PushSubscription)
    assert all(s.revoked_at for s in await _rows(UserSession, UserSession.user_id == source))
    (retired,) = await _rows(User, User.id == source)
    assert retired.email.endswith("@merged.invalid")


async def test_an_organisation_is_told_nothing_of_a_member_s_app_sessions(
    app: Any, partner: AsyncClient
) -> None:
    from .agent_scopes_kit import add_member

    elsewhere = await _customer("away", org="southwind")
    await add_member(partner, "eve@northwind.dev", "viewer")
    person = await _person("eve@northwind.dev", elsewhere)
    await _open(person, elsewhere)
    profile = await partner.get(f"{ORG}/members/{person}/profile")
    assert profile.status_code == 200, profile.text
    assert profile.json()["sessions"] == {"open": 0, "last_activity_at": None}
