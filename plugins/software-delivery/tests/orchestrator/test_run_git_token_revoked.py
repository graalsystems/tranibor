# SPDX-License-Identifier: Apache-2.0
"""A GitLab run's token is revoked when the run ends (finding (GitLab run token), #1289).

The API mints it on the project's GitLab connector, named after the run, and journals
`credential.git_token_minted`; `release_run_key`, the end of every run, has the project's SCM adapter delete
it and journals `credential.git_token_revoked`. Replayed, it asks the forge nothing more (ADR 0008).

The SCM adapter that mints and revokes is the `software-delivery` plugin's (the `scm` kind, ADR 0181 round D):
these tests left `apps/orchestrator/tests` for the plugin's suite.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_testkit.orchestrator import Fixture

pytestmark = pytest.mark.asyncio


async def _run_with_a_minted_token(setup: Fixture, *, minted: bool = True) -> str:
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_core.run_journal import GIT_TOKEN_MINTED

    async with session_scope(orgs="*") as session:
        run = Run(work_item_id=setup.work_item_id, project_id=setup.project_id, stage_role="implement")
        session.add(run)
        await session.flush()
        if minted:
            payload = {"forge": "gitlab", "repository": "acme/app", "connector_id": "c-1"}
            session.add(RunEvent(run_id=run.id, seq=-1, type=GIT_TOKEN_MINTED, payload=payload, ts=utcnow()))
            await setup.adapters.scm.mint_token("acme/app", 3600, ["write_repository"], run_id=run.id)
        return str(run.id)


async def _end(setup: Fixture, run_id: str) -> list[dict[str, Any]]:
    """The run's end, as `collect_spend` and `cancel_run` reach it; the platform's revocation lines."""
    from sqlalchemy import select
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core.run_journal import GIT_TOKEN_REVOKED
    from tranibor_orchestrator.activities.base import project_bundle
    from tranibor_orchestrator.activities.run_key import release_run_key

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        await release_run_key(session, await project_bundle(session, setup.project_id), run)
    async with session_scope(orgs="*") as session:
        query = select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.type == GIT_TOKEN_REVOKED)
        return [line.payload for line in (await session.execute(query)).scalars()]


async def test_the_run_s_gitlab_token_is_revoked_at_its_end_once(setup: Fixture) -> None:
    run_id = await _run_with_a_minted_token(setup)
    assert await _end(setup, run_id) == [
        {"forge": "gitlab", "repository": "acme/app", "ok": True, "revoked": 1}
    ]
    assert setup.adapters.scm.tokens_revoked == [run_id]
    assert len(await _end(setup, run_id)) == 1, "a revocation already journaled is not asked again"
    assert setup.adapters.scm.tokens_revoked == [run_id]


async def test_a_run_without_a_minted_token_asks_the_forge_nothing(setup: Fixture) -> None:
    run_id = await _run_with_a_minted_token(setup, minted=False)
    assert await _end(setup, run_id) == []
    assert setup.adapters.scm.tokens_revoked == []


async def test_a_forge_that_refuses_the_revocation_does_not_fail_the_run_s_end(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refused(repo: str, run_id: str) -> int:
        raise RuntimeError("403 Forbidden")

    run_id = await _run_with_a_minted_token(setup)
    monkeypatch.setattr(setup.adapters.scm, "revoke_run_token", refused)
    lines = await _end(setup, run_id)
    assert [(line["ok"], line["error"]) for line in lines] == [(False, "403 Forbidden")]
    monkeypatch.undo()
    assert [line["ok"] for line in await _end(setup, run_id)] == [False, True], "a failed one is asked again"
