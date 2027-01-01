# SPDX-License-Identifier: Apache-2.0
"""The pass of every minute of apps (S112-12): five steps, each in its own `try`, on one replica at a time."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime
from typing import Any

import pytest
import structlog
from sqlalchemy import text
from tranibor_api.config import get_settings
from tranibor_api.services.apps import exports, outbox, passes, requests, uploads, versions

from .conftest import without_postgres
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture

STEPS: tuple[tuple[Any, str], ...] = (
    (uploads, "purge"),
    (requests, "purge"),
    (outbox, "expire"),
    (exports, "run"),
    (versions, "forget"),
)
NAMES = ["uploads.purge", "requests.purge", "outbox.expire", "exports.run", "versions.forget"]


def _record(monkeypatch: pytest.MonkeyPatch, failing: str | None = None) -> list[str]:
    """Each of the five functions replaced by one that says it ran; the `failing` one raises after that."""
    ran: list[str] = []
    for module, attribute in STEPS:
        name = f"{module.__name__.rsplit('.', 1)[1]}.{attribute}"

        async def step(settings: Any, *, now: datetime, name: str = name) -> int:
            ran.append(name)
            if name == failing:
                raise RuntimeError("boom")
            return 1

        monkeypatch.setattr(module, attribute, step)
    return ran


async def test_the_five_functions_do_nothing_yet(app: Any) -> None:
    now = datetime.now(UTC)
    for module, attribute in STEPS:
        assert await getattr(module, attribute)(get_settings(), now=now) == 0


async def test_a_pass_that_raises_does_not_stop_the_next(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _record(monkeypatch, failing="uploads.purge")
    with structlog.testing.capture_logs() as logs:
        done = await passes.run_pass(get_settings())
    assert ran == NAMES
    assert done == dict.fromkeys(NAMES[1:], 1)
    failed = [line for line in logs if line["event"] == "apps.pass_failed"]
    assert [(line["step"], line["error"]) for line in failed] == [("uploads.purge", "RuntimeError")]
    assert [line["step"] for line in logs if line["event"] == "apps.pass"] == NAMES[1:]


async def _two_replicas(monkeypatch: pytest.MonkeyPatch) -> None:
    ran = _record(monkeypatch)
    inside, leave = asyncio.Event(), asyncio.Event()
    record = uploads.purge

    async def slow(settings: Any, *, now: datetime) -> int:
        inside.set()
        await leave.wait()
        return await record(settings, now=now)

    monkeypatch.setattr(uploads, "purge", slow)
    first = asyncio.create_task(passes.run_pass(get_settings()))
    await asyncio.wait_for(inside.wait(), 10)
    try:
        assert await asyncio.wait_for(passes.run_pass(get_settings()), 10) is None
        assert ran == []
    finally:
        leave.set()
    assert await asyncio.wait_for(first, 10) == dict.fromkeys(NAMES, 1)
    assert ran == NAMES
    # The first one left: the lock is free again.
    assert await passes.run_pass(get_settings()) is not None
    assert ran == NAMES * 2


async def test_two_replicas_run_one(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await _two_replicas(monkeypatch)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_replicas_run_one_on_postgres(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two database sessions and PostgreSQL's advisory lock: no in-process lock can say this."""
    assert not get_settings().is_sqlite
    await _two_replicas(monkeypatch)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_a_lock_another_process_holds_keeps_the_pass_out(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.session import get_engine

    ran = _record(monkeypatch)
    async with get_engine().connect() as other:
        await other.execute(text("SELECT pg_advisory_xact_lock(:n)"), {"n": passes.LOCK_NUMBER})
        assert await asyncio.wait_for(passes.run_pass(get_settings()), 10) is None
        await other.rollback()
    assert ran == []
    assert await passes.run_pass(get_settings()) is not None


async def test_the_loop_goes_on_after_a_round_that_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    rounds: list[int] = []
    third = asyncio.Event()

    async def run_pass(settings: Any, **_: Any) -> None:
        rounds.append(len(rounds))
        if len(rounds) == 3:
            third.set()
        raise RuntimeError("the database is away")

    monkeypatch.setattr(passes, "run_pass", run_pass)
    loop = asyncio.create_task(passes.apps_loop(get_settings(), interval_s=0.001))
    await asyncio.wait_for(third.wait(), 10)
    loop.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await loop
    assert len(rounds) >= 3


async def test_the_api_starts_the_loop_once(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api import main

    started: list[float] = []
    stopped: list[bool] = []

    async def apps_loop(settings: Any, interval_s: float = passes.INTERVAL_S) -> None:
        started.append(interval_s)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(True)

    monkeypatch.setattr(main, "apps_loop", apps_loop)
    async with main.lifespan(app):
        await asyncio.sleep(0)
    assert started == [60.0]
    assert stopped == [True]
