"""S89-95 (ADR 0305): a step that names no backend runs on the CLI its work owner's subscription needs.

The project's default backend is `opencode`, which no vendor's subscription serves. Ada accepted the work
item and lent her Claude subscription for all her runs: her run is on `claude-code`, on it. Where the step
names its backend, the project does not allow the CLI, or the platform disabled it, the run stays on
`opencode` and on the organisation's gateway, and its `placement.decided` line says why."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture
from .kits.cross_backend import implemented_by, set_cross_backend, stage_plan
from .kits.lent_subscription import ADA_TOKEN, choose, lend, lending, serve
from .kits.work_owner import holds, switch_project_subscriptions
from .test_placement import GATEWAY_ONLY, _prepared, _run, _scene, _start

pytestmark = pytest.mark.asyncio

__all__ = ["lending"]


async def _enable(name: str, enabled: bool) -> None:
    from tranibor_api.db.models import BackendRegistryRow
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(select(BackendRegistryRow).where(BackendRegistryRow.name == name))
        ).scalar_one_or_none()
        if row is None:
            row = BackendRegistryRow(name=name, capabilities=[])
            session.add(row)
        row.enabled = enabled


async def _team(setup: Fixture, *allowed: str) -> dict[str, str]:
    """A team's project on `opencode`, whose item Ada accepted, in an organisation that lets a person's
    subscription serve every project. `allowed`: the project's allowed backends, none for no restriction."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    ids = await _scene(setup, personal=False, ada_runner=None, bob_runner=None, personal_runner=GATEWAY_ONLY)
    await holds(setup.work_item_id, ids["ada"])
    await switch_project_subscriptions(setup, "every_project")
    await _enable("opencode", True)
    await _enable("claude-code", True)
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        agent = {"default_backend": "opencode", "allowed_backends": list(allowed)}
        project.config = {**(project.config or {}), "agent": agent}
    return ids


async def _ada_lends(setup: Fixture, ids: dict[str, str], **choice: Any) -> None:
    await lend(setup, ids["ada"], ADA_TOKEN)
    await choose(setup, ids["ada"], **({"serves": "all"} | choice))


async def _why(run: Any) -> str:
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        event = (
            await session.execute(
                select(RunEvent).where(RunEvent.run_id == run.id, RunEvent.type == "placement.decided")
            )
        ).scalar_one()
        return str(event.payload["why"])


@pytest.mark.parametrize("allowed", [(), ("opencode", "claude-code")])
async def test_a_step_that_names_no_backend_runs_on_the_cli_of_the_subscription(
    setup: Fixture, lending: None, allowed: tuple[str, ...]
) -> None:
    await _ada_lends(setup, await _team(setup, *allowed))
    run = await _prepared(setup)
    assert (run.backend, run.executed_at, run.credential) == ("claude-code", "platform", "subscription")
    assert "not on the project's default, `opencode`" in await _why(run)
    await _start(setup, run)
    assert setup.adapters.executor.started[-1].lent_subscription == ("CLAUDE_CODE_OAUTH_TOKEN", ADA_TOKEN)


async def test_nobody_s_subscription_leaves_the_project_s_default(setup: Fixture, lending: None) -> None:
    await _team(setup)
    run = await _prepared(setup)
    assert (run.backend, run.credential) == ("opencode", "gateway")
    assert await _why(run) == "`sandbox.personal_runner.placement` is `never`", "nothing to say of one"


async def test_a_deployment_that_lends_nothing_keeps_the_project_s_default(
    setup: Fixture, lending: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ada_lends(setup, await _team(setup))
    serve(monkeypatch, False)
    run = await _prepared(setup)
    assert (run.backend, run.credential) == ("opencode", "gateway")


@pytest.mark.parametrize(
    ("keeps", "said"),
    [
        ("step", "the step or its agent names the backend `opencode`"),
        ("project", "the project allows `opencode` only"),
        ("platform", "the platform administrator disabled `claude-code`"),
    ],
)
async def test_what_keeps_the_run_off_that_cli_is_obeyed_and_said(
    setup: Fixture, lending: None, keeps: str, said: str
) -> None:
    ids = await _team(setup, *(("opencode",) if keeps == "project" else ()))
    await _ada_lends(setup, ids)
    if keeps == "platform":
        await _enable("claude-code", False)
    run = await _prepared(setup, **({"backend": "opencode"} if keeps == "step" else {}))
    assert (run.backend, run.executed_at, run.credential) == ("opencode", "platform", "gateway")
    why = await _why(run)
    assert "`vendor_cli_not_used`" in why and said in why, why


async def test_a_person_s_own_choice_still_keeps_it_on_the_gateway(setup: Fixture, lending: None) -> None:
    """She lent it for her own space only: the project's default, and the reason."""
    await _ada_lends(setup, await _team(setup), serves="personal")
    run = await _prepared(setup)
    assert (run.backend, run.credential) == ("opencode", "gateway")
    assert "`lent_not_for_this_project`" in await _why(run)


async def test_a_review_of_what_that_cli_wrote_stays_with_the_project_s_default(
    setup: Fixture, lending: None
) -> None:
    """The policy wants another backend to review: `claude-code` wrote the code, on her subscription."""
    await _ada_lends(setup, await _team(setup))
    await set_cross_backend(setup.project_id, True)
    await implemented_by(setup, "claude-code")
    from tranibor_orchestrator.activities import stage

    prepared = await stage.prepare_stage(stage_plan(setup, "review"))
    run = await _run(prepared["run_id"])
    assert (run.backend, run.credential) == ("opencode", "gateway")
    assert "`lent_reviews_its_own`" in await _why(run)
