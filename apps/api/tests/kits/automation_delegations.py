# SPDX-License-Identifier: Apache-2.0
"""Helpers shared by the tests of an automation's delegation (S102-12, S102-25) and of a schedule's
rehearsal (S102-27): a make that writes the artifact's next version, the owner's agreement, a scheduled
run's job step, the owner's sign-in forgotten, and what S108's tests read of a schedule and its agreement."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .ask_sources import ASK_CONNECTORS, SUPPLIER
from .conversations import ME
from .make_again import API, DAILY, _next_seven, _pass
from .make_jobs import PAGE, QUESTION, _deliver, _job, _makes, _read_in_discussion, _revisions
from .recipe_tools import INTERNAL, READ
from .task_inputs import _actions
from .task_inputs import _call as propose
from .user_exchange import EMAIL
from .write_batches import TOOLS

SCRIPT_A = "open('out/totals.html', 'w').write('<h1>Totals, read in your name</h1>')\n"


async def _made(client: AsyncClient, conversation: str, script: str) -> str:
    """A make of `script` naming the supplier's read and write, proposed in the discussion, confirmed by the
    person and delivered: it writes the artifact's next version. The artifact's id."""
    before = {i.id for i in await _makes()}
    await _read_in_discussion(conversation, READ)
    told = await propose(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": script, "tools": TOOLS}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    assert (await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")).status_code == 200
    (item,) = [i for i in await _makes() if i.id not in before]
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    return str((await _revisions(conversation))["totals.html"].head_id)


async def _agree(client: AsyncClient, artifact: str, agree_to: list[str] | None = None, **extra: Any) -> Any:
    body = {"agree_to": [READ] if agree_to is None else agree_to, **extra}
    return await client.post(f"{API}/artifacts/{artifact}/delegation", json=body)


async def _the_run(item_id: str) -> tuple[str, dict[str, str]]:
    """The job step of a scheduled make, in the `make` image, and its run token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    from .make_jobs import MAKE_REF

    run_id = f"run-scheduled-{item_id[-12:]}"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=row.id,
                project_id=row.project_id,
                stage_role="make",
                status="running",
                backend="job",
                initiated_by=row.initiated_by,
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}


async def _forget_sign_in() -> None:
    """The owner is away: their sign-in token is not there any more."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import forget_refresh_token

    from .user_exchange import _person

    user_id, org_id = await _person()
    async with session_scope(orgs="*") as session:
        await forget_refresh_token(session, [org_id], user_id)


#: The person's subject at a provider such as Keycloak, once their account is bound to it.
KC_SUBJECT = "kc-0b1e3d5f"


async def _state(client: AsyncClient, artifact: str, **params: Any) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/delegation", params=params)
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _scheduled(client: AsyncClient, artifact: str, **extra: Any) -> dict[str, str]:
    """The schedule set, then its first window passed: `{artifact: what it started}`."""
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, **extra})
    assert set_.status_code == 200, set_.text
    return await _pass(_next_seven())


async def _scheduled_item(artifact: str) -> Any:
    from tranibor_api.services.make_jobs import ON_SCHEDULE, again_of

    found = [i for i in await _makes() if (a := again_of(i)) is not None and a.by == ON_SCHEDULE]
    (item,) = [i for i in found if again_of(i).artifact == artifact]  # type: ignore[union-attr]
    return item


async def _read(client: AsyncClient, run_id: str, auth: dict[str, str]) -> dict[str, Any]:
    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)
    assert called.status_code == 200, called.text
    return dict(called.json())


async def _sealed(name: str) -> str | None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store
    from tranibor_core.secrets import SecretNotFound

    from .user_exchange import _person

    _, org_id = await _person()
    async with session_scope(orgs="*") as session:
        try:
            return (await get_secret_store().get_many(session, org_id, [name])).get(name)
        except SecretNotFound:
            return None


async def _delegations() -> list[Any]:
    from tranibor_api.db.models import Delegation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(Delegation).order_by(Delegation.granted_at))).scalars())
        for row in rows:
            session.expunge(row)
        return rows


async def _notices() -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(PersonalNotice))).scalars())
        for row in rows:
            session.expunge(row)
        return rows


@pytest.fixture
def keycloak(monkeypatch: pytest.MonkeyPatch, idp: FakeIdentityProvider) -> Iterator[FakeIdentityProvider]:
    """The instance's provider behaves as Keycloak 26 did in production on 2026-12-19: it refuses an offline
    token by exchange, and a person's offline tokens share one offline session."""
    from tranibor_adapters.fakes import identity_provider as fake
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_OIDC_ISSUER", fake.ISSUER)
    monkeypatch.setenv("TRANIBOR_OIDC_AUTHORIZATION_ENDPOINT", fake.AUTHORIZATION_ENDPOINT)
    monkeypatch.setenv("TRANIBOR_OIDC_TOKEN_ENDPOINT", fake.ENDPOINT)
    monkeypatch.setenv("TRANIBOR_OIDC_USERINFO_ENDPOINT", fake.USERINFO_ENDPOINT)
    reset_settings_cache()
    idp.refuse_offline_exchange = True
    idp.shared_offline_session = True
    idp.people[KC_SUBJECT] = {"email": EMAIL, "name": "Owner", "email_verified": True}
    idp.signed_in = KC_SUBJECT
    yield idp
    reset_settings_cache()


SWITCH = f"{ASK_CONNECTORS}/{SUPPLIER}/scheduled-reads"


async def _keep_off(client: AsyncClient) -> None:
    turned = await client.put(SWITCH, json={"allowed": False})
    assert turned.status_code == 200, turned.text


async def _clones(artifact: str, count: int) -> None:
    """`count` more automations like `artifact`: its head, its revisions, its schedule and its last run."""
    from tranibor_api.db.models import (
        ArtifactHead,
        ArtifactRecord,
        ArtifactSchedule,
        Delegation,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope

    def copy(row: Any, **changed: Any) -> Any:
        values = {c.key: getattr(row, c.key) for c in type(row).__table__.columns if c.key != "id"}
        return type(row)(**{**values, "id": str(uuid.uuid4()), **changed})

    async with session_scope(orgs="*") as session:
        head = await session.get(ArtifactHead, artifact)
        assert head is not None
        schedule = (
            await session.execute(select(ArtifactSchedule).where(ArtifactSchedule.artifact_id == artifact))
        ).scalar_one()
        item = await session.get(WorkItem, schedule.last_work_item_id)
        assert item is not None
        revisions = list(
            (
                await session.execute(select(ArtifactRecord).where(ArtifactRecord.head_id == artifact))
            ).scalars()
        )
        delegation = (
            await session.execute(select(Delegation).where(Delegation.artifact_id == artifact))
        ).scalar_one()
        for n in range(count):
            other = copy(head, name=f"{head.name}-{n}")
            run = copy(item, tracker_key=f"{item.tracker_key}-{n}")
            session.add_all([other, run])
            await session.flush()
            # Half follow the newest revision, half are pinned to the first.
            session.add(
                copy(schedule, artifact_id=other.id, last_work_item_id=run.id, version=None if n % 2 else 1)
            )
            session.add(copy(delegation, artifact_id=other.id))
            session.add_all(
                [copy(r, head_id=other.id, name=f"{r.name}-{n}", work_item_id=None) for r in revisions]
            )
