"""The conversation suites of an upgraded agent are played after the upgrade commits (S63-165, ADR 0355).

Measured on 2026-12-23 in dev and production: the house assistant's automatic upgrade (`ask_install`, ADR
0352) played Ask's conversation suites on a real model inside the transaction that holds the organisation's
lock, about two minutes and fifty calls per organisation, while any other plugin action of the organisation
waited. Now the upgrade commits with production where it was and a pending check; the suites are played
outside any transaction; a short one applies the verdict. Each case names the guard it proves; the first two
run on a real PostgreSQL only, where a lock and an idle transaction can be seen from another connection.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from tranibor_api.db.models import Agent, AgentRelease, AgentVersion, AuditLog
from tranibor_api.db.models.agents import AgentSuiteCheck
from tranibor_api.db.session import session_scope
from tranibor_api.services import ask_install, suite_checks
from tranibor_api.services.conversation_gate import set_conversation_source
from tranibor_api.services.installed_suites import installed_suite_source, set_suite_player, wrapped_by_suites
from tranibor_core import utcnow
from tranibor_core.conversation_evals import CaseResult, Check, SuiteResult

from .conftest import APP_ROLE, PG_URL, login, without_postgres

ASK = Path(__file__).resolve().parents[3] / "plugins" / "ask"
OLD, NEW = "0.3.0", "0.3.1"
SAID = "You are Ask, the work assistant of the organisation."


def _shipped() -> str:
    import yaml

    return str(yaml.safe_load((ASK / "plugin.yaml").read_text(encoding="utf-8"))["metadata"]["version"])


def _copy(root: Path, version: str, *, changed: bool) -> None:
    """The bundled `ask` as `version`; `changed`: its agent's instructions differ, so an upgrade publishes a
    new revision of the agent `ask`, which Ask's own conversation suites wrap."""
    target = root / "ask" / version
    shutil.copytree(ASK, target)
    manifest = target / "plugin.yaml"
    shipped = _shipped()
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(f"version: {shipped}", f"version: {version}", 1),
        encoding="utf-8",
    )
    if changed:
        agent = target / "agents" / "ask.yaml"
        text = agent.read_text(encoding="utf-8")
        assert SAID in text
        agent.write_text(text.replace(SAID, "You are Ask, the patient work assistant of the organisation."))


@pytest.fixture
def shelf(tmp_path: Path) -> Iterator[Path]:
    """The deployment's offline directory, holding Ask 0.3.0 only; `_copy(NEW)` ships a newer one."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    _copy(root, OLD, changed=False)
    use_plugin_supply(OfflineDirectory(root))
    set_conversation_source(installed_suite_source, wraps=wrapped_by_suites)  # what `create_app` does
    yield root
    use_plugin_supply(None)


class Player:
    """A `SuitePlayer` that answers every suite of the new revision, and can be held while it plays."""

    def __init__(self, *, passed: bool = True) -> None:
        self.passed = passed
        self.calls: list[tuple[str, int, str]] = []
        self.started = asyncio.Event()
        self.release: asyncio.Event | None = None
        self.seen: list[Any] = []
        self.probe: Any = None

    async def __call__(self, session: Any, row: Any, name: str, suite: Any, agent: Any, version: int) -> Any:
        self.calls.append((agent.slug, version, name))
        self.started.set()
        if self.probe is not None:
            self.seen.append(await self.probe())
        if self.release is not None:
            await self.release.wait()
        case = CaseResult(f"{name}#first", [Check("must_call", self.passed, "scripted")])
        return SuiteResult([case])


@pytest.fixture
def player() -> Iterator[Player]:
    played = Player()
    set_suite_player(played)
    yield played
    set_suite_player(None)


async def _reconcile() -> list[tuple[str, str]]:
    return await ask_install.reconcile_all()


async def _ask() -> tuple[int | None, int]:
    """The agent `ask`: its production revision and its latest one."""
    async with session_scope(orgs="*") as session:
        agent = (await session.execute(select(Agent).where(Agent.slug == "ask"))).scalar_one()
        latest = (
            await session.execute(
                select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent.id)
            )
        ).scalar_one()
        return agent.stable_version, int(latest)


async def _checks() -> list[tuple[int, str, str | None]]:
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AgentSuiteCheck).order_by(AgentSuiteCheck.created_at))).scalars()
        return [(r.version, r.state, r.detail) for r in rows]


async def _publishes(version: int) -> int:
    async with session_scope(orgs="*") as session:
        return int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(AgentRelease)
                    .join(Agent, Agent.id == AgentRelease.agent_id)
                    .where(
                        Agent.slug == "ask", AgentRelease.version == version, AgentRelease.kind == "publish"
                    )
                )
            ).scalar_one()
        )


async def _audit(action: str) -> list[dict[str, Any]]:
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AuditLog.payload).where(AuditLog.action == action))).scalars()
        return [dict(p) for p in rows]


async def _installed_then_shipped(shelf: Path) -> None:
    assert await _reconcile() == [("northwind", "installed")]
    assert await _ask() == (1, 1)
    _copy(shelf, NEW, changed=True)


# ───────────────────────────── on SQLite ─────────────────────────────


async def test_the_upgrade_commits_before_its_suites_are_played_then_production_moves(
    client: AsyncClient, org: str, shelf: Path, player: Player
) -> None:
    """Guard: the upgrade's transaction does not wait for the suites (`after_publish(suites_after_commit=)`).
    The reconcile is over, its plugin row committed, while the player is still held; production stays on v1
    until the suites pass, then moves exactly as a publication moves it (one `publish` release)."""
    await _installed_then_shipped(shelf)
    player.release = asyncio.Event()
    reconcile = asyncio.create_task(_reconcile())
    try:
        await asyncio.wait_for(player.started.wait(), timeout=30)
        await asyncio.sleep(0.2)
        assert reconcile.done(), "the upgrade's transaction waited for the suites"
        assert reconcile.result() == [("northwind", "upgraded")]
        assert await _ask() == (1, 2), "production stays where it was while the suites are played"
        assert [(v, s) for v, s, _ in await _checks()] == [(2, "pending")]
    finally:
        player.release.set()
        await asyncio.gather(reconcile, return_exceptions=True)
    await suite_checks.drain()
    assert await _ask() == (2, 2)
    assert [(v, s) for v, s, _ in await _checks()] == [(2, "moved")]
    assert await _publishes(2) == 1
    assert {(slug, version) for slug, version, _ in player.calls} == {("ask", 2)}
    [upgrade] = await _audit("plugin.upgrade")
    assert upgrade["suites_pending"] == [{"agent": "ask", "version": 2}] and upgrade["held"] == []


async def test_a_refusing_suite_holds_the_revision_with_its_detail(
    client: AsyncClient, org: str, shelf: Path, player: Player
) -> None:
    """Guard: the verdict's refusal is applied (`_apply`, `HELD`): production stays, the detail is the
    gate's, and the plugin's audit says which agent is held."""
    player.passed = False
    await _installed_then_shipped(shelf)
    assert await _reconcile() == [("northwind", "upgraded")]
    await suite_checks.drain()
    assert await _ask() == (1, 2), "a refused revision does not reach production"
    [(version, state, detail)] = await _checks()
    assert (version, state) == (2, "held")
    assert detail is not None and "0% of cases pass, 100% required" in detail
    [held] = await _audit("plugin.upgrade_held")
    assert held["held"] == [{"agent": "ask", "version": 2, "reason": detail}]
    assert await _publishes(2) == 0


async def test_a_revision_published_meanwhile_is_not_moved_by_an_older_verdict(
    client: AsyncClient, org: str, shelf: Path, player: Player
) -> None:
    """Guard: `_moot`. While the suites of v2 are played, v3 is published: v2's passing verdict moves
    nothing, and its check says why."""
    await _installed_then_shipped(shelf)
    player.release = asyncio.Event()
    # Before the fix the reconcile itself waited for the held player: it times out instead of hanging.
    assert await asyncio.wait_for(_reconcile(), timeout=30) == [("northwind", "upgraded")]
    await asyncio.wait_for(player.started.wait(), timeout=30)
    async with session_scope(orgs="*") as session:
        agent = (await session.execute(select(Agent).where(Agent.slug == "ask"))).scalar_one()
        two = (
            await session.execute(
                select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == 2)
            )
        ).scalar_one()
        session.add(
            AgentVersion(
                agent_id=agent.id,
                org_id=agent.org_id,
                version=3,
                spec=two.spec,
                checksum="v3",
                created_by="x",
            )
        )
    player.release.set()
    await suite_checks.drain()
    assert await _ask() == (1, 3), "the older verdict moved nothing"
    [(version, state, detail)] = await _checks()
    assert (version, state, detail) == (2, "superseded", "v3 was published meanwhile")


async def test_a_check_a_stopped_process_left_pending_is_resumed_once(
    client: AsyncClient, org: str, shelf: Path, player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard: `resume_pending` and the lease (ADR 0008). The process stops after the upgrade's commit, before
    playing (no task starts), and another one had claimed the check before dying: the start-up resumes it once
    its claim is older than the lease; a second start-up finds nothing to do and moves nothing twice."""
    await _installed_then_shipped(shelf)
    monkeypatch.setattr(suite_checks, "after_commit", lambda session, callback: None)
    assert await _reconcile() == [("northwind", "upgraded")]
    await suite_checks.drain()
    assert player.calls == [], "nothing played: the process stopped"
    assert await _ask() == (1, 2)
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(AgentSuiteCheck).values(
                claim="a-dead-process", claimed_at=utcnow() - 2 * suite_checks.LEASE
            )
        )
    monkeypatch.undo()
    assert await suite_checks.resume_pending() == 1
    assert await _ask() == (2, 2)
    assert [(v, s) for v, s, _ in await _checks()] == [(2, "moved")]
    played = len(player.calls)
    assert played >= 1
    assert await suite_checks.resume_pending() == 0, "a decided check is not played again"
    assert len(player.calls) == played and await _publishes(2) == 1


async def test_a_live_claim_of_another_process_is_waited_for_not_played_again(
    client: AsyncClient, org: str, shelf: Path, player: Player, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard: `_claim`'s lease. A check another live process claimed a moment ago is not played here: this
    process reads the verdict once it is applied (an administrator's answer waiting for its own checks)."""
    await _installed_then_shipped(shelf)
    monkeypatch.setattr(suite_checks, "after_commit", lambda session, callback: None)
    assert await _reconcile() == [("northwind", "upgraded")]
    monkeypatch.undo()
    monkeypatch.setattr(suite_checks, "POLL_SECONDS", 0.05)
    async with session_scope(orgs="*") as session:
        check = (await session.execute(select(AgentSuiteCheck))).scalar_one()
        check.claim, check.claimed_at = "another-process", utcnow()
        check_id = check.id
    waiting = asyncio.create_task(suite_checks.settle(check_id))
    await asyncio.sleep(0.3)
    assert not waiting.done() and player.calls == [], "a live claim is not played twice"
    async with session_scope(orgs="*") as session:  # the other process applies its refusal
        check = await session.get(AgentSuiteCheck, check_id)
        assert check is not None
        check.state, check.detail = "held", "ask:evals/x.yaml: 0% of cases pass"
    held = await asyncio.wait_for(waiting, timeout=10)
    assert held is not None and (held.agent, held.version) == ("ask", 2)
    assert held.reason == "ask:evals/x.yaml: 0% of cases pass"


# ───────────────────────────── on PostgreSQL ─────────────────────────────


async def _probe(lock: int) -> tuple[bool, int, bool]:
    """Seen from another connection, as a superuser: whether the organisation's lock of the house assistant
    can be taken, how many sessions of the application role are idle in a transaction, and whether the plugin
    row of `ask` can be locked without waiting."""
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        free = bool(await connection.fetchval("SELECT pg_try_advisory_lock($1)", lock))
        if free:
            await connection.execute("SELECT pg_advisory_unlock($1)", lock)
        idle = int(
            await connection.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE usename = $1 AND state = 'idle in transaction'"
                " AND datname = current_database()",
                APP_ROLE,
            )
        )
        row_free = True
        async with connection.transaction():
            try:
                await connection.execute("SELECT 1 FROM org_plugins WHERE name = 'ask' FOR UPDATE NOWAIT")
            except asyncpg.exceptions.LockNotAvailableError:
                row_free = False
        return free, idle, row_free
    finally:
        await connection.close()


async def _organisation(slug: str = "a") -> str:
    from tranibor_api.db.models import Organization

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug=slug, name=slug.upper())
        session.add(organisation)
        await session.flush()
        return organisation.id


@without_postgres
async def test_the_automatic_upgrade_holds_no_lock_nor_transaction_while_the_suites_play(
    pg_app: Any, shelf: Path, player: Player
) -> None:
    """Guard: the deferral, and the commit before each suite is played (`installed_suites`). While the player
    plays, another connection takes the organisation's advisory lock and the `ask` plugin row, and no session
    of the application is idle in a transaction. Before, the player ran inside the reconcile's transaction:
    the lock and the row were held for the length of every suite."""
    org_id = await _organisation()
    assert await _reconcile() == [("a", "installed")]
    _copy(shelf, NEW, changed=True)
    lock = ask_install._lock_number(org_id)
    player.probe = lambda: _probe(lock)
    assert await _reconcile() == [("a", "upgraded")]
    await suite_checks.drain()
    assert player.seen, "the suites were played"
    assert all(seen == (True, 0, True) for seen in player.seen), player.seen
    assert await _ask() == (2, 2)
    assert [(v, s) for v, s, _ in await _checks()] == [(2, "moved")]


class Gateway:
    """The model behind the gateway: answers every call the same, and probes the database at each one."""

    def __init__(self, lock: int) -> None:
        self.lock = lock
        self.seen: list[tuple[bool, int, bool]] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(await _probe(self.lock))
        completion = {"choices": [{"message": {"role": "assistant", "content": "I cannot tell."}}]}
        return httpx.Response(200, json=completion, request=request)


@without_postgres
async def test_an_administrators_upgrade_answers_held_and_holds_nothing_while_the_model_plays(
    pg_app: Any, shelf: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Guard: the default player commits before calling the model (`conversation_player`), and the endpoint
    commits before waiting for its checks (`release_connection`, `verdicts`). The model of every case sees
    no idle transaction, a free lock and a free plugin row; the answer still says the revision is held, as
    the contract has it."""
    from tranibor_api.config import get_settings
    from tranibor_api.services.agent_sessions import set_model_transport

    org_id = await _organisation()
    assert await _reconcile() == [("a", "installed")]
    _copy(shelf, NEW, changed=True)
    gateway = Gateway(ask_install._lock_number(org_id))
    monkeypatch.setattr(get_settings(), "gateway_master_key", "sk-master")  # gitleaks:allow
    set_suite_player(None)
    set_model_transport(httpx.MockTransport(gateway.handle))
    try:
        async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
            await login(client, "admin@a.test")
            answer = await client.post("/api/v1/orgs/a/plugins/ask/upgrade", json={"version": NEW})
        await suite_checks.drain()
    finally:
        set_model_transport(None)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["plugin"]["version"] == NEW
    [held] = body["held"]
    assert (held["agent"], held["version"]) == ("ask", 2) and "cases pass" in held["reason"]
    assert gateway.seen, "the model was called"
    assert all(seen == (True, 0, True) for seen in gateway.seen), gateway.seen[:5]
    assert await _ask() == (1, 2)
    assert [(v, s) for v, s, _ in await _checks()] == [(2, "held")]
