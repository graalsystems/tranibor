# SPDX-License-Identifier: Apache-2.0
"""A dictated note in an app: `transcribeInApp` (S112-33).

The tests of the wall run on PostgreSQL only (`TRANIBOR_TEST_DATABASE_URL`): SQLite has no policies."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
import structlog
from httpx import AsyncClient
from sqlalchemy import select
from starlette.requests import Request
from tranibor_adapters.fakes import FakeGateway
from tranibor_api.services.apps import speech
from tranibor_core import utcnow
from tranibor_core.domain import GatewayModel

from .conftest import without_postgres
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

MODEL = "speech-1"
#: The first bytes of each container, followed by something recognisable.
MARK = b"the-plumber-said-something-private"
WEBM = b"\x1a\x45\xdf\xa3" + MARK
RECORDINGS = {
    "audio/webm": WEBM,
    "audio/mp4": b"\x00\x00\x00\x20ftypM4A " + MARK,
    "audio/mpeg": b"ID3\x04\x00\x00" + MARK,
    "audio/wav": b"RIFF\x24\x00\x00\x00WAVEfmt " + MARK,
    "audio/ogg": b"OggS\x00\x02" + MARK,
}


@dataclass
class Customer:
    org_id: str
    project_id: str
    installation_id: str
    app: str
    user_id: str
    session: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer cha_{self.session}"}


async def _customer(
    app_slug: str, *, model: str | None = MODEL, org: str = "northwind", email: str = "kim@example.org"
) -> Customer:
    """One installation, its confidential project, a person with a grant and their app session."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppGrant, AppInstallation, Organization, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org))
        ).scalar_one_or_none()
        if organisation is None:
            organisation = Organization(slug=org, name=org.title())
            session.add(organisation)
            await session.flush()
        organisation.settings = {
            **(organisation.settings or {}),
            **({"apps.transcription_model": model} if model else {}),
        }
        project = Project(
            org_id=organisation.id,
            slug=f"c-{app_slug}",
            name=app_slug,
            status="active",
            config={"slug": f"c-{app_slug}", "org": org},
            confidential=True,
        )
        session.add(project)
        await session.flush()
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=app_slug,
            plugin="p",
            app_name="a",
            plugin_version="1.0.0",
            plugin_digest="sha256:0",
            customer=app_slug.title(),
            status="ready",
        )
        session.add(installation)
        user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if user is None:
            user = User(email=email, display_name="Kim")
            session.add(user)
        await session.flush()
        session.add(
            AppGrant(org_id=organisation.id, installation_id=installation.id, user_id=user.id, role="owner")
        )
        await session.flush()
        request = Request(
            {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
        )
        row = await open_app_session(
            session,
            user,
            installation_id=installation.id,
            client="phone",
            request=request,
            settings=get_settings(),
        )
        return Customer(
            organisation.id,
            project.id,
            installation.id,
            app_slug,
            user.id,
            app_session_value(row, get_settings()),
        )


@pytest.fixture
def gateway(monkeypatch: pytest.MonkeyPatch) -> FakeGateway:
    """One fake gateway for every call of the test, so that what it was asked can be read."""
    fake = FakeGateway()

    async def _the_fake(session: Any, project: Any) -> FakeGateway:
        return fake

    monkeypatch.setattr(speech, "project_gateway", _the_fake)
    speech.LIMITER._windows.clear()
    return fake


async def _say(
    client: AsyncClient, customer: Customer, data: bytes = WEBM, media_type: str = "audio/webm"
) -> httpx.Response:
    return await client.post(
        f"/api/v1/me/apps/northwind/{customer.app}/transcriptions",
        headers=customer.headers,
        files={"file": ("note.webm", data, media_type)},
    )


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _add(row: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(row)


async def _daily_budget(project_id: str, usd: float) -> None:
    from tranibor_api.db.models import PolicyDef

    await _add(
        PolicyDef(
            project_id=project_id,
            name="default",
            version=1,
            yaml=(
                "apiVersion: tranibor/v1\nkind: Policy\nmetadata: {name: default, version: 1}\n"
                f"budgets: {{daily_project_usd: {usd}, alert_at_ratio: 0.8}}\n"
            ),
            is_active=True,
        )
    )


async def _spent(project_id: str, usd: float) -> None:
    from tranibor_api.db.models import CostLedger

    await _add(CostLedger(project_id=project_id, ts=utcnow(), cost_usd=usd, kind="model", model="x"))


@pytest.mark.parametrize("media_type", sorted(RECORDINGS))
async def test_a_voice_note_becomes_text(client: AsyncClient, gateway: FakeGateway, media_type: str) -> None:
    customer = await _customer("acme")

    # What the browser declares is not believed: the first bytes say what it is.
    answer = await _say(client, customer, RECORDINGS[media_type], "application/octet-stream")

    assert answer.status_code == 200, answer.text
    assert answer.json()["text"].startswith("Transcript of a note")
    assert [(sent.media_type, sent.model) for sent in gateway.transcribed] == [(media_type, MODEL)]
    # The key was minted for this model alone, for the route of transcriptions, and revoked after.
    assert gateway.revoked == ["key-1"]


async def test_the_audio_is_kept_nowhere(
    client: AsyncClient,
    gateway: FakeGateway,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    import tempfile

    from tranibor_api.db.models import AuditLog, CostLedger

    def _no_disk(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the recording went to a temporary file")

    customer = await _customer("acme")
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", _no_disk)
    big = WEBM + b"\x00" * (3 * 1024 * 1024)  # past the 1 MiB at which a form's file goes to disk
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as logs:
        answer = await _say(client, customer, big)

    assert answer.status_code == 200, answer.text
    text = answer.json()["text"]
    seen = capsys.readouterr()
    said = "\n".join([caplog.text, repr(logs), seen.out, seen.err])
    for row in [*await _rows(AuditLog), *await _rows(CostLedger)]:
        said += repr({c.name: getattr(row, c.name) for c in row.__table__.columns})
    assert MARK.decode() not in said
    assert text not in said
    assert MARK not in repr(gateway.transcribed).encode()
    assert [r.action for r in await _rows(AuditLog, AuditLog.action == "app.transcribe")] == [
        "app.transcribe"
    ]


async def test_a_gateway_that_fails_says_nothing_of_the_note(
    client: AsyncClient, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.errors import UpstreamError
    from tranibor_api.db.models import CostLedger, GatewayKeyRow

    async def _broken(*args: Any, **kwargs: Any) -> Any:
        raise UpstreamError("litellm", f"POST → 500 : {MARK.decode()}", status_code=500)

    customer = await _customer("acme")
    monkeypatch.setattr(gateway, "transcribe", _broken)
    with structlog.testing.capture_logs() as logs:
        answer = await _say(client, customer)

    assert answer.status_code == 502, answer.text
    assert MARK.decode() not in answer.text + repr(logs)
    assert await _rows(CostLedger) == []
    assert [row.revoked for row in await _rows(GatewayKeyRow)] == [True]
    assert gateway.revoked == ["key-1"]


async def test_a_gateway_nobody_reaches_answers_502(
    client: AsyncClient, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _down(*args: Any, **kwargs: Any) -> Any:
        raise httpx.ConnectError("no such host")

    customer = await _customer("acme")
    monkeypatch.setattr(gateway, "mint_key", _down)

    assert (await _say(client, customer)).status_code == 502


async def test_without_a_model_the_feature_is_off(client: AsyncClient, gateway: FakeGateway) -> None:
    customer = await _customer("acme", model=None)

    answer = await _say(client, customer)

    assert answer.status_code == 409, answer.text
    assert answer.json()["code"] == "transcription_off"
    assert gateway.transcribed == []


async def test_the_cost_is_the_customer_s(client: AsyncClient, gateway: FakeGateway) -> None:
    from tranibor_api.db.models import CostLedger, GatewayKeyRow
    from tranibor_api.db.models.usage import UsageActivity

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")

    assert (await _say(client, customer)).status_code == 200

    (line,) = await _rows(CostLedger)
    assert (line.project_id, line.model, line.kind, line.backend) == (
        customer.project_id,
        MODEL,
        "model",
        "app",
    )
    assert line.project_id != other.project_id
    assert line.cost_usd == pytest.approx(gateway.TRANSCRIPTION_COST_USD)
    assert line.user_id is None  # a customer's person is no member in the member reports
    (key,) = await _rows(GatewayKeyRow)
    assert (key.project_id, key.revoked) == (customer.project_id, True)
    doors = await _rows(UsageActivity, UsageActivity.user_id == customer.user_id)
    assert [row.door for row in doors] == ["app"]


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.7 not a sound",
        b"\x00\x00\x00\x20ftypheic a photo",
        b"\xff\xf1 aac in adts",
        b"",
    ],
)
async def test_a_file_that_is_not_audio_is_refused(
    client: AsyncClient, gateway: FakeGateway, data: bytes
) -> None:
    customer = await _customer("acme")

    answer = await _say(client, customer, data)

    assert answer.status_code == 422, answer.text
    assert answer.json()["code"] == "not_audio"
    assert gateway.transcribed == []


async def test_a_recording_over_10_mib_is_refused(client: AsyncClient, gateway: FakeGateway) -> None:
    customer = await _customer("acme")

    just_under = await _say(client, customer, WEBM + b"\x00" * (speech.MAX_BYTES - len(WEBM)))
    over = await _say(client, customer, WEBM + b"\x00" * (speech.MAX_BYTES - len(WEBM) + 1))

    assert just_under.status_code == 200, just_under.text
    assert (over.status_code, over.json()["code"]) == (422, "too_large")
    assert len(gateway.transcribed) == 1


async def test_a_request_without_a_file_is_refused(client: AsyncClient, gateway: FakeGateway) -> None:
    customer = await _customer("acme")

    answer = await client.post(
        f"/api/v1/me/apps/northwind/{customer.app}/transcriptions",
        headers=customer.headers,
        files={"other": ("note.webm", WEBM, "audio/webm")},
    )

    assert answer.status_code == 422, answer.text


async def test_a_model_the_data_class_refuses_is_not_called(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    customer = await _customer("acme")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, customer.org_id)
        assert organisation is not None
        organisation.settings = {
            **organisation.settings,
            "data_policy": {
                "mode": "enforce",
                "default_class": "restricted",
                "rules": {"restricted": {"hosting": ["self_hosted"]}},
            },
        }

    answer = await _say(client, customer)

    assert answer.status_code == 409, answer.text
    assert answer.json()["code"] == "transcription_off"
    # The person of the app is told it is off, not what the organisation's policy says.
    assert "restricted" not in answer.text
    assert gateway.transcribed == []
    assert gateway.keys == {}
    # The app does not offer what it would refuse, and the offer alone records no security event.
    assert await _offered(customer) is False
    assert await _checks() == 1


async def _checks() -> int:
    from sqlalchemy import func, select
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        kind = "tranibor.security.data_class_checked"
        return int((await session.execute(select(func.count()).where(Event.type == kind))).scalar_one())


async def _offered(customer: Customer) -> bool:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = await session.get_one(Organization, customer.org_id)
        project = await session.get_one(Project, customer.project_id)
        return await speech.transcription_on(session, organisation, project)


async def _entry(customer: Customer, *, enabled: bool) -> str:
    from tranibor_api.db.models import ModelCatalogueRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = ModelCatalogueRow(
            org_id=customer.org_id,
            model_name=MODEL,
            enabled=enabled,
            input_per_1k_override=0.001,
            output_per_1k_override=0.001,
        )
        session.add(row)
        await session.flush()
        return row.id


async def test_a_disabled_model_is_called_only_where_it_is_granted(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")
    entry_id = await _entry(customer, enabled=False)
    assert (await _say(client, customer)).status_code == 409

    await _add(
        ModelCatalogueGrantRow(
            org_id=customer.org_id,
            entry_id=entry_id,
            project_id=customer.project_id,
            granted_by="admin@example.org",
            granted_at=utcnow(),
        )
    )

    assert (await _say(client, customer)).status_code == 200
    assert (await _say(client, other)).status_code == 409


async def test_a_spent_day_opens_no_key(client: AsyncClient, gateway: FakeGateway) -> None:
    customer = await _customer("acme")
    await _daily_budget(customer.project_id, 1.0)
    await _spent(customer.project_id, 1.0)

    answer = await _say(client, customer)

    assert answer.status_code == 409, answer.text
    assert answer.json()["code"] == "budget_exhausted"
    assert gateway.transcribed == [] and gateway.keys == {}


async def test_the_spend_of_a_note_raises_the_project_s_alert(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models import BudgetAlert

    customer = await _customer("acme")
    await _daily_budget(customer.project_id, 1.0)
    await _spent(customer.project_id, 0.7999)

    answer = await _say(client, customer)

    assert answer.status_code == 200, answer.text
    alerts = await _rows(BudgetAlert)
    assert [(a.org_id, a.scope, a.subject, a.threshold) for a in alerts] == [
        (customer.org_id, "project", "c-acme", 80)
    ]


async def test_ten_a_minute_per_person(client: AsyncClient, gateway: FakeGateway) -> None:
    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")

    answers = [(await _say(client, customer)).status_code for _ in range(11)]
    refused = await _say(client, customer)

    assert answers == [200] * 10 + [429]
    assert int(refused.headers["retry-after"]) > 0
    assert (await _say(client, other)).status_code == 200


async def test_the_app_learns_whether_it_may_dictate(client: AsyncClient) -> None:
    """What S112-25 reads for `features` of `MyApp`."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    on = await _customer("acme")
    off = await _customer("bolt", org="contoso", model=None, email="lee@example.org")
    async with session_scope(orgs="*") as session:
        for customer, expected in ((on, True), (off, False)):
            organisation = await session.get(Organization, customer.org_id)
            project = await session.get(Project, customer.project_id)
            assert organisation is not None and project is not None
            assert await speech.transcription_on(session, organisation, project) is expected


# ─────────────────────────────── the gateway's side ───────────────────────────────


async def test_the_litellm_call_is_openai_s_with_the_minted_key() -> None:
    from tranibor_adapters.base import TRANSCRIPTION_METADATA_KEY
    from tranibor_adapters.gateway.litellm import LiteLlmGateway

    asked: list[httpx.Request] = []

    def _answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        if request.url.path.endswith("/key/generate"):
            return httpx.Response(200, json={"key": "sk-made", "token": "t-1"})
        return httpx.Response(
            200,
            json={"text": "hello", "usage": {"type": "tokens", "input_tokens": 12, "output_tokens": 3}},
            headers={"x-litellm-response-cost": "0.00042"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(_answer))
    gateway = LiteLlmGateway("http://gateway:4000/v1", "sk-master", client=client)

    said = await gateway.transcribe(WEBM, "audio/webm", MODEL, None, "sk-made")
    await gateway.mint_key({TRANSCRIPTION_METADATA_KEY: "allow"}, 0.5, 300, [MODEL])
    await gateway.mint_key({}, 0.5, 300, [MODEL])

    call = asked[0]
    assert str(call.url) == "http://gateway:4000/v1/audio/transcriptions"
    assert call.headers["authorization"] == "Bearer sk-made"
    body = call.content
    assert b'name="file"; filename="note.webm"' in body and b"Content-Type: audio/webm" in body
    assert b'name="model"' in body and MODEL.encode() in body and b'name="language"' not in body
    assert (said.text, said.language, said.input_tokens, said.output_tokens) == ("hello", None, 12, 3)
    assert said.cost_usd == pytest.approx(0.00042)
    routes = [__import__("json").loads(request.content)["allowed_routes"] for request in asked[1:]]
    assert "/v1/audio/transcriptions" in routes[0]
    assert not any("audio" in route for route in routes[1])  # a run's key opens no transcription


async def test_the_fake_answers_from_the_digest_and_to_its_own_keys_only() -> None:
    fake = FakeGateway(models=[GatewayModel(model_name=MODEL, litellm_model=MODEL)])
    key = await fake.mint_key({}, 1.0, 60, [MODEL])

    first = await fake.transcribe(WEBM, "audio/webm", MODEL, None, key.key)
    again = await fake.transcribe(WEBM, "audio/webm", MODEL, None, key.key)
    other = await fake.transcribe(RECORDINGS["audio/ogg"], "audio/ogg", MODEL, None, key.key)

    assert first.text == again.text != other.text
    with pytest.raises(PermissionError):
        await fake.transcribe(WEBM, "audio/webm", MODEL, None, "sk-nobody")


# ─────────────────────────────── behind the wall (PostgreSQL) ─────────────────────


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_behind_the_wall_the_cost_and_the_alert_are_written(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models import AuditLog, BudgetAlert, CostLedger, GatewayKeyRow
    from tranibor_api.db.models.usage import UsageActivity

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")
    await _daily_budget(customer.project_id, 1.0)
    await _spent(customer.project_id, 0.7999)
    await _spent(other.project_id, 50.0)  # another customer's spend is not this one's day

    answer = await _say(client, customer)

    assert answer.status_code == 200, answer.text
    lines = await _rows(CostLedger, CostLedger.backend == "app")
    assert [line.project_id for line in lines] == [customer.project_id]
    assert [(a.org_id, a.subject, a.threshold) for a in await _rows(BudgetAlert)] == [
        (customer.org_id, "c-acme", 80)
    ]
    assert [(k.project_id, k.revoked) for k in await _rows(GatewayKeyRow)] == [(customer.project_id, True)]
    assert len(await _rows(AuditLog, AuditLog.action == "app.transcribe")) == 1
    assert [r.door for r in await _rows(UsageActivity)] == ["app"]


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_behind_the_wall_the_organisation_s_cap_counts_every_customer(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, customer.org_id)
        assert organisation is not None
        organisation.settings = {
            **organisation.settings,
            CEILING_KEY: {"ceiling": {"budgets": {"monthly_org_usd": 10.0}}},
        }
    await _spent(other.project_id, 10.0)

    assert (await _say(client, customer)).status_code == 409


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_behind_the_wall_another_customer_s_open_key_counts_too(
    client: AsyncClient, gateway: FakeGateway
) -> None:
    from tranibor_api.db.models import GatewayKeyRow, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, customer.org_id)
        assert organisation is not None
        organisation.settings = {
            **organisation.settings,
            CEILING_KEY: {"ceiling": {"budgets": {"monthly_org_usd": 10.0}}},
        }
    await _add(
        GatewayKeyRow(key_id="open", run_id="note:other", project_id=other.project_id, budget_usd=10.0)
    )

    assert (await _say(client, customer)).status_code == 409


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_the_organisation_s_spend_is_one_number_and_every_customer_s(
    client: AsyncClient,
) -> None:
    """Neither the wall nor the filter of confidential projects takes a spend out of the cap; the wall is
    back after it, and no row stays behind."""
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger, GatewayKeyRow, Project
    from tranibor_api.db.session import limit_to_project, session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import confidential
    from tranibor_api.services.apps.organisation_spend import spent_and_reserved
    from tranibor_api.services.budgets import start_of_month

    customer = await _customer("acme")
    other = await _customer("bolt", email="lee@example.org")
    await _spent(customer.project_id, 1.0)
    await _spent(other.project_id, 2.0)
    await _add(GatewayKeyRow(key_id="open", run_id="note:other", project_id=other.project_id, budget_usd=4.0))
    reader = Principal(
        user_id="nobody", email="n@example.org", confidential={"northwind/c-bolt": other.project_id}
    )

    async with session_scope(orgs=["northwind"]) as session:
        await limit_to_project(session, customer.project_id)
        confidential.arm(session, reader)

        assert await spent_and_reserved(session, customer.org_id, start_of_month()) == 7.0
        assert list((await session.execute(select(Project.id))).scalars()) == [customer.project_id]
        assert [c.cost_usd for c in (await session.execute(select(CostLedger))).scalars()] == [1.0]


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_two_customers_never_reserve_the_same_remainder_of_the_month(
    client: AsyncClient, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The organisation's cap is read under its lock, as a session or a stage of a run reads it."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    customer = await _customer("acme")
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, customer.org_id)
        assert organisation is not None
        organisation.settings = {
            **organisation.settings,
            CEILING_KEY: {"ceiling": {"budgets": {"monthly_org_usd": 10.0}}},
        }
    locked: list[str] = []
    lock = speech.lock_budget_scopes

    async def _locked(session: Any, scopes: list[str]) -> None:
        locked.extend(scopes)
        await lock(session, scopes)

    monkeypatch.setattr(speech, "lock_budget_scopes", _locked)

    assert (await _say(client, customer)).status_code == 200
    assert f"org:{customer.org_id}" in locked


@pytest.mark.usefixtures("on_postgres")
@without_postgres
async def test_behind_the_wall_the_organisation_s_gateway_and_its_key_are_read(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real `project_gateway`: the organisation's connector and its stored key, from a walled session."""
    from tranibor_adapters.gateway.litellm import LiteLlmGateway
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store, store_ref

    speech.LIMITER._windows.clear()
    customer = await _customer("acme")
    async with session_scope(orgs="*") as session:
        await get_secret_store().put(
            session, customer.org_id, "connector/gw/master_key", "sk-the-organisation-s", "admin@example.org"
        )
        session.add(
            OrgConnector(
                org_id=customer.org_id,
                name="gw",
                kind="gateway",
                type="litellm",
                config={"base_url": "http://their-gateway:4000"},
                secret_refs={"master_key": store_ref("connector/gw/master_key")},
            )
        )
    asked: list[tuple[str, str]] = []
    fake = FakeGateway()

    async def _mint(self: LiteLlmGateway, *args: Any, **kwargs: Any) -> Any:
        asked.append((self.base_url, self.master_key))
        return await fake.mint_key(*args, **kwargs)

    async def _transcribe(self: LiteLlmGateway, *args: Any) -> Any:
        return await fake.transcribe(*args)

    async def _team(self: LiteLlmGateway, *args: Any) -> str:
        return await fake.ensure_team(*args)

    async def _revoke(self: LiteLlmGateway, key_id: str) -> None:
        await fake.revoke(key_id)

    # In fakes mode every connector builds the fake: this one is to be built as the organisation wrote it.
    monkeypatch.setattr("tranibor_adapters.registry.fakes_enabled", lambda: False)
    monkeypatch.setattr(LiteLlmGateway, "mint_key", _mint)
    monkeypatch.setattr(LiteLlmGateway, "transcribe", _transcribe)
    monkeypatch.setattr(LiteLlmGateway, "ensure_team", _team)
    monkeypatch.setattr(LiteLlmGateway, "revoke", _revoke)

    answer = await _say(client, customer)

    assert answer.status_code == 200, answer.text
    assert asked == [("http://their-gateway:4000", "sk-the-organisation-s")]
