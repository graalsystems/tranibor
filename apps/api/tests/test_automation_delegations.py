# SPDX-License-Identifier: Apache-2.0
"""A scheduled automation reads under its owner's standing delegation (S102-12, ADR 0338 §2, §4).

A delegation may cover an automation: its artifact and the reads the revision agreed at makes in its owner's
name; it covers every revision of the automation that reads no more (S102-25). Each guard has its test, and
each turns red without it: the page shows what a scheduled run reads and as whom, and the state of the
agreement; the agreement is the exact list of reads (409 shows it), never a write; a scheduled run of a
revision with no delegation that holds is not started, its schedule stops with the sentence and its owner is
told; a scheduled read is made in the owner's name under the delegation, from its sealed offline token while
the owner is away, and journaled with it; it is refused for a script that is none of the automation's
revisions, and the schedule cannot move to a revision that reads beyond what the delegation covers; a write is
never covered; against a provider that issues an offline token only at its own consent, the round trip carries
the automation instead of a task; a revocation tells the provider only when no other live delegation of the
person holds an offline token. The connector and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_adapters.token_exchange import claims_of

from .kits.ask_sources import SUPPLIER
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _next_seven, _pass, _schedule
from .kits.make_jobs import (  # noqa: F401
    PAGE,
    QUESTION,
    _deliver,
    _job,
    _makes,
    _read_in_discussion,
    _revisions,
    checker,
    store,
)
from .kits.recipe_tools import INTERNAL, READ
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, SUBJECT, _calls, idp, source  # noqa: F401
from .kits.write_batches import TOOLS, WRITE, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SCRIPT_A = "open('out/totals.html', 'w').write('<h1>Totals, read in your name</h1>')\n"
SCRIPT_B = "open('out/totals.html', 'w').write('<h1>Totals, read in your name, the other way</h1>')\n"
#: The person's subject at a provider such as Keycloak, once their account is bound to it.
KC_SUBJECT = "kc-0b1e3d5f"


# ───────────────────────── the scene ─────────────────────────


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


async def _state(client: AsyncClient, artifact: str, **params: Any) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/delegation", params=params)
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _agree(client: AsyncClient, artifact: str, agree_to: list[str] | None = None, **extra: Any) -> Any:
    body = {"agree_to": [READ] if agree_to is None else agree_to, **extra}
    return await client.post(f"{API}/artifacts/{artifact}/delegation", json=body)


async def _scheduled(client: AsyncClient, artifact: str, **extra: Any) -> dict[str, str]:
    """The schedule set, then its first window passed: `{artifact: what it started}`."""
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, **extra})
    assert set_.status_code == 200, set_.text
    return await _pass(_next_seven())


async def _the_run(item_id: str) -> tuple[str, dict[str, str]]:
    """The job step of a scheduled make, in the `make` image, and its run token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    from .kits.make_jobs import MAKE_REF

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


async def _scheduled_item(artifact: str) -> Any:
    from tranibor_api.services.make_jobs import ON_SCHEDULE, again_of

    found = [i for i in await _makes() if (a := again_of(i)) is not None and a.by == ON_SCHEDULE]
    (item,) = [i for i in found if again_of(i).artifact == artifact]  # type: ignore[union-attr]
    return item


async def _read(client: AsyncClient, run_id: str, auth: dict[str, str]) -> dict[str, Any]:
    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)
    assert called.status_code == 200, called.text
    return dict(called.json())


async def _forget_sign_in() -> None:
    """The owner is away: their sign-in token is not there any more."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import forget_refresh_token

    from .kits.user_exchange import _person

    user_id, org_id = await _person()
    async with session_scope(orgs="*") as session:
        await forget_refresh_token(session, [org_id], user_id)


async def _sealed(name: str) -> str | None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store
    from tranibor_core.secrets import SecretNotFound

    from .kits.user_exchange import _person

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


# ───────────────────────── what the page shows, and the agreement ─────────────────────────


async def test_the_page_shows_the_reads_in_the_owner_s_name_and_the_agreement_is_their_exact_list(
    client: AsyncClient, ready: str, idp: FakeIdentityProvider
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)

    shown = await _state(client, artifact)
    assert shown["state"] == "none" and shown["version"] == 1 and shown["delegation"] is None, shown
    assert shown["agree_to"] == [READ], "only the read made in the person's name, never the write"
    (read,) = shown["reads"]
    assert read == {"connector": SUPPLIER, "operations": ["suivi_commande"], "identity": "person",
                    "mode": "user_exchange"}  # fmt: skip

    # A write is never part of an agreement, and the agreement is the exact list.
    for wrong in ([READ, WRITE], [WRITE], []):
        refused = await _agree(client, artifact, wrong)
        assert refused.status_code == 409 and refused.json()["code"] == "agree_to_differs", refused.text
        assert refused.json()["agree_to"] == [READ]
    assert await _delegations() == []

    agreed = await _agree(client, artifact)
    assert agreed.status_code == 201, agreed.text
    body = agreed.json()
    assert body["state"] == "active" and body["expires_at"] is not None, body
    assert body["delegation"]["artifact"] == artifact and body["delegation"]["task"] == "make"
    (row,) = await _delegations()
    assert row.script_digest == body["script_digest"] and row.artifact_id == artifact
    assert [n["need"] for n in row.needs] == [SUPPLIER] and row.needs[0]["operations"] == ["suivi_commande"]
    sealed = await _sealed(f"user/{row.user_id}/delegation/{row.id}")
    assert sealed in idp.offline_tokens, "an offline token of the provider is sealed"
    listed = (await client.get(f"{ME.rsplit('/', 1)[0]}/delegations")).json()["items"]
    assert [d["artifact"] for d in listed] == [artifact], "the person's delegations list it"

    # The page's reach says the read is made in the owner's name now.
    recipe = (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()
    reach = {f"{t['connector']}__{t['operation']}": t for t in recipe["revisions"][0]["tools"]}
    assert reach[READ]["on_schedule"] == "reaches" and "in your name" in reach[READ]["sentence"]
    assert reach[WRITE]["on_schedule"] == "proposes"

    # Revoked: the state says so, the sealed token is gone.
    assert (await client.delete(f"{API}/artifacts/{artifact}/delegation")).status_code == 204
    assert (await _state(client, artifact))["state"] == "none"
    assert await _sealed(f"user/{row.user_id}/delegation/{row.id}") is None


# ───────────────────────── before a scheduled run starts ─────────────────────────


async def test_without_a_delegation_a_scheduled_run_is_not_started_its_schedule_stops_and_its_owner_is_told(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.services.personal_notices import AUTOMATION_STOPPED

    artifact = await _made(client, ready, SCRIPT_A)
    before = {i.id for i in await _makes()}

    assert await _scheduled(client, artifact) == {}, "nothing started"
    assert {i.id for i in await _makes()} == before, "no work item was opened"
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "agree to the reads on its page" in str(stopped.stopped), (
        stopped.stopped
    )
    assert READ in str(stopped.stopped) and "was not started" in str(stopped.stopped)
    (notice,) = [n for n in await _notices() if n.kind == AUTOMATION_STOPPED]
    assert notice.payload["refs"] == {"artifact_id": artifact}

    # A run by its owner's gesture needs no delegation.
    assert (await client.post(f"{API}/artifacts/{artifact}/again")).status_code == 201


async def test_an_expired_delegation_starts_nothing_and_the_page_says_it_expired(
    client: AsyncClient, ready: str
) -> None:
    from datetime import timedelta

    from tranibor_api.db.models import Delegation
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Delegation))).scalar_one()
        row.expires_at = utcnow() - timedelta(minutes=1)

    shown = await _state(client, artifact)
    assert shown["state"] == "expired" and "expired" in str(shown["reason"]), shown
    assert await _scheduled(client, artifact) == {}
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "expired" in str(stopped.stopped), stopped.stopped


# ───────────────────────── a scheduled read under the delegation ─────────────────────────


async def test_a_scheduled_read_is_made_in_the_owner_s_name_under_the_delegation_while_they_are_away(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_api.db.models import AssistantRead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_jobs import again_of

    artifact = await _made(client, ready, SCRIPT_A)
    agreed = (await _agree(client, artifact)).json()
    started = await _scheduled(client, artifact)
    assert list(started) == [artifact], started
    item = await _scheduled_item(artifact)
    assert again_of(item).delegation == agreed["delegation"]["id"], "the run names the delegation"  # type: ignore[union-attr]
    run_id, auth = await _the_run(item.id)
    await _forget_sign_in()
    source.received.clear()

    answer = await _read(client, run_id, auth)

    assert answer["status_code"] == 200, answer
    (headers,) = _calls(source)
    claims = claims_of(headers["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT, "in the owner's name, from the sealed offline token"
    assert (await _schedule(artifact)).enabled is True
    async with session_scope(orgs="*") as session:
        (line,) = (
            await session.execute(select(AssistantRead).where(AssistantRead.work_item_key.is_not(None)))
        ).scalars()
        assert line.delegation_id == agreed["delegation"]["id"] and line.operation == "suivi_commande"


async def test_an_agreement_covers_every_revision_that_reads_no_more_and_only_those(
    client: AsyncClient, ready: str, source: Any
) -> None:
    """S102-25 (ADR 0338 §2 as amended on 2026-12-23): the agreement is to reads, not to one script."""
    from tranibor_api.db.models import Delegation, WorkItem
    from tranibor_api.db.session import session_scope

    await _made(client, ready, SCRIPT_A)
    artifact = await _made(client, ready, SCRIPT_B)
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200 and set_.json()["version"] == 2
    assert (await _agree(client, artifact)).status_code == 201, "agreed for the revision the schedule runs"

    # Revision 1 reads the same in the owner's name: the schedule moves to it with no new agreement.
    assert (await _state(client, artifact, version=1))["state"] == "active"
    moved = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 1})
    assert moved.status_code == 200 and moved.json()["version"] == 1, moved.text
    assert len(await _delegations()) == 1, "no second agreement was asked for"

    # A run that carries a script that is none of the automation's revisions reads nothing in their name.
    assert list(await _pass(_next_seven())) == [artifact]
    item = await _scheduled_item(artifact)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        row.fields = {**(row.fields or {}), "script": SCRIPT_A + "# not a revision of it\n"}
    run_id, auth = await _the_run(item.id)
    source.received.clear()

    answer = await _read(client, run_id, auth)

    assert answer["status_code"] == 422 and answer["result"]["type"] == "identity_unavailable", answer
    assert _calls(source) == [], "nothing left, under no identity"
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "none of the automation's revisions" in str(stopped.stopped), (
        stopped.stopped
    )

    # An agreement to fewer reads than a revision makes does not cover it: the move asks for its reads.
    async with session_scope(orgs="*") as session:
        (agreed,) = (await session.execute(select(Delegation))).scalars()
        agreed.needs = [{**n, "operations": []} for n in agreed.needs]
    shown = await _state(client, artifact, version=2)
    assert shown["state"] == "suspended" and READ in shown["reason"], shown
    moved = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 2})
    assert moved.status_code == 409 and moved.json()["code"] == "agreement_required", moved.text
    assert moved.json()["agree_to"] == [READ] and moved.json()["version"] == 2
    assert (await _schedule(artifact)).version == 1, "the schedule did not move"

    # Agreed for revision 2, the schedule moves to it.
    assert (await _agree(client, artifact, version=2)).status_code == 201
    moved = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 2})
    assert moved.status_code == 200 and moved.json()["version"] == 2, moved.text


async def test_a_schedule_that_follows_the_newest_revision_runs_each_new_one_under_the_same_agreement(
    client: AsyncClient, ready: str, source: Any
) -> None:
    """S102-26: a schedule may follow the newest revision; a new one that reads no more runs on it as is."""
    from tranibor_api.services.make_jobs import again_of

    artifact = await _made(client, ready, SCRIPT_A)
    both = await client.put(
        f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 1, "follow_latest": True}
    )
    assert both.status_code == 422, "it follows the newest or runs one revision, not both"
    set_ = await client.put(
        f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "follow_latest": True}
    )
    assert (
        set_.status_code == 200 and set_.json()["follows_latest"] is True and set_.json()["version"] is None
    )
    agreed = (await _agree(client, artifact)).json()
    assert agreed["version"] == 1 and agreed["state"] == "active", agreed

    await _made(client, ready, SCRIPT_B)  # the owner's next revision, which reads the same
    kept = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert kept.status_code == 200 and kept.json()["follows_latest"] is True, "set again, it keeps its way"
    assert list(await _pass(_next_seven())) == [artifact]
    item = await _scheduled_item(artifact)
    assert (item.fields or {}).get("script") == SCRIPT_B and again_of(item).version == 2  # type: ignore[union-attr]
    run_id, auth = await _the_run(item.id)
    source.received.clear()

    answer = await _read(client, run_id, auth)

    assert answer["status_code"] == 200, answer
    assert len(_calls(source)) == 1 and (await _schedule(artifact)).enabled is True
    pinned = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 1})
    assert (
        pinned.status_code == 200
        and pinned.json()["follows_latest"] is False
        and pinned.json()["version"] == 1
    )


async def test_a_write_is_never_covered_by_an_automation_s_delegation(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_api.db.models import OrgConnector, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import DelegationRefused
    from tranibor_api.services.broker import BrokerTool
    from tranibor_api.services.task_reads import acting_for_read

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert list(await _scheduled(client, artifact)) == [artifact]
    run_id, auth = await _the_run((await _scheduled_item(artifact)).id)

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        write = BrokerTool(WRITE, connector, SimpleNamespace(name="commander_poste", access="write"))  # type: ignore[arg-type]
        assert run is not None
        with pytest.raises(DelegationRefused) as refused:
            await acting_for_read(session, run, write, recipe=True)
    assert refused.value.code == "write_under_delegation"

    # Called by the run, the write is proposed in its batch and reaches no source.
    source.received.clear()
    proposed = await client.post(
        f"{INTERNAL}/{run_id}/tools/{WRITE}", json={"modele": "m-1", "key": "A1"}, headers=auth
    )
    assert proposed.status_code == 200, proposed.text
    assert _calls(source) == [], "a write under a delegation is never made"


# ───────────────────────── the consent at the provider ─────────────────────────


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


async def test_against_keycloak_the_consent_round_trip_carries_the_automation_and_comes_back_to_its_page(
    client: AsyncClient, ready: str, keycloak: FakeIdentityProvider
) -> None:
    import httpx
    from tranibor_adapters.fakes.identity_provider import AUTHORIZATION_ENDPOINT, ISSUER
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_A)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        user.oidc_sub, user.oidc_issuer = KC_SUBJECT, ISSUER

    refused = await _agree(client, artifact)
    assert refused.status_code == 409 and refused.json()["code"] == "offline_consent_required", refused.text
    url = refused.json()["consent_url"]
    assert url.startswith("/api/v1/auth/login?consent=") and await _delegations() == []

    start = await client.get(url)
    assert start.status_code == 307 and start.headers["location"].startswith(AUTHORIZATION_ENDPOINT)
    back = keycloak.respond(httpx.Request("GET", start.headers["location"]))
    answer = {k: v[0] for k, v in parse_qs(urlparse(back.headers["location"]).query).items()}
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="fake-idp.test").mock(side_effect=keycloak.respond)
        done = await client.get("/api/v1/auth/callback", params=answer)

    assert done.status_code == 307, done.text
    target = urlparse(done.headers["location"])
    assert target.path == f"/artifacts/{artifact}", "back to the automation's page"
    assert {k: v[0] for k, v in parse_qs(target.query).items()} == {
        "delegation": "agreed",
        "artifact": artifact,
    }
    (row,) = await _delegations()
    assert row.artifact_id == artifact and row.status == "active"
    sealed = await _sealed(f"user/{row.user_id}/delegation/{row.id}")
    assert sealed in keycloak.offline_tokens and claims_of(sealed or "")["typ"] == "Offline"
    assert (await _state(client, artifact))["state"] == "active"


# ───────────────────────── revocation and the shared offline session ─────────────────────────


async def test_a_revocation_tells_the_provider_only_when_no_other_live_delegation_holds_an_offline_token(
    client: AsyncClient, ready: str, idp: FakeIdentityProvider
) -> None:
    from .kits.make_jobs import _conversation

    idp.shared_offline_session = True
    first = await _made(client, ready, SCRIPT_A)
    second = await _made(client, await _conversation(client), SCRIPT_B)
    assert first != second
    assert (await _agree(client, first)).status_code == 201
    assert (await _agree(client, first)).status_code == 201, "a new agreement replaces the previous one"
    assert idp.revoked == [], (
        "the replaced one shares the new one's offline session: the provider is not told"
    )
    assert (await _agree(client, second)).status_code == 201

    assert (await client.delete(f"{API}/artifacts/{first}/delegation")).status_code == 204
    assert idp.revoked == [], "the other automation's delegation still holds an offline token"
    live = [d for d in await _delegations() if d.revoked_at is None]
    (kept,) = live
    token = await _sealed(f"user/{kept.user_id}/delegation/{kept.id}")
    assert (await client.delete(f"{API}/artifacts/{second}/delegation")).status_code == 204
    assert idp.revoked == [token], "the last one held: the provider ends the offline session"


async def test_erasing_the_automation_revokes_its_delegation_and_its_sealed_token(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    (row,) = await _delegations()
    assert await _sealed(f"user/{row.user_id}/delegation/{row.id}")

    assert (await client.delete(f"{API}/artifacts/{artifact}")).status_code == 204

    assert await _sealed(f"user/{row.user_id}/delegation/{row.id}") is None
    assert all(d.revoked_at is not None for d in await _delegations())


async def test_another_member_never_reads_agrees_or_revokes_someone_s_automation(
    client: AsyncClient, ready: str
) -> None:
    from .agent_scopes_kit import add_member, as_user
    from .kits.write_batches import CAROL

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.get(f"{API}/artifacts/{artifact}/delegation")).status_code == 404
    assert (await _agree(client, artifact)).status_code == 404
    assert (await client.delete(f"{API}/artifacts/{artifact}/delegation")).status_code == 404
    await as_user(client, EMAIL)
    assert (await _state(client, artifact))["state"] == "active"
