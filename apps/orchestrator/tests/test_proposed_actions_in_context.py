"""The next stage is told what earlier stages proposed and did not see settle (ADR 0251 §4, S90-11).

A run that proposed an action through a tool could end before a person decided, and nothing told the next
stage what became of it. The context pack now lists those actions with their outcome and, for a rejection, the
reason the person wrote; the injection guard reads the reason, and the runner renders it as data.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from .conftest import Fixture

ENDED = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)
REASON = "credit notes above 500 EUR go through finance"


def _plan(setup: Fixture) -> dict[str, Any]:
    return {
        "project_id": setup.project_id,
        "work_item_id": setup.work_item_id,
        "transition_id": "t-review",
        "role": "review",
        "from_state": "ready",
        "to_state": "done",
        "actor": "dev",
        "attempt": 1,
        "agent": "reviewer",
    }


async def _earlier_stage(setup: Fixture) -> None:
    """An agent, an earlier run that ended at ENDED, and what it proposed."""
    from tranibor_api.db.models import Action, Agent, AgentVersion, Project, Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        agent = Agent(
            org_id=project.org_id,
            slug="reviewer",
            kind="internal",
            display_name="r",
            status="active",
            scope="org",
        )
        session.add(agent)
        await session.flush()
        spec = {
            "instructions": "Review {{ ticket.title }}.",
            "model": "profile:standard",
            "budget": {"run_usd": 0.5},
        }
        session.add(
            AgentVersion(agent_id=agent.id, org_id=project.org_id, version=1, spec=spec, checksum="v1")
        )
        session.add(
            Run(
                id="run-earlier",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                transition_id="t-implement",
                status="succeeded",
                ended_at=ENDED,
            )
        )
        common = {
            "org_id": project.org_id,
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
        }

        def action(id_: str, minutes: int, **values: Any) -> Action:
            return Action(
                id=id_,
                **common,
                run_id="run-earlier",
                origin=values.pop("origin", "tool"),
                kind="mcp.call",
                title=f"billing__{id_}",
                proposed_by={"kind": "agent", "id": "agent:implementer", "run_id": "run-earlier"},
                created_at=ENDED + timedelta(minutes=minutes - 30),
                **values,
            )

        rejected_after = [{"by": "finance@northwind.test", "decision": "reject", "reason": REASON}]
        session.add_all(
            [
                action("rejected-after", 1, status="rejected", decisions=rejected_after,
                       updated_at=ENDED + timedelta(hours=1)),
                action("seen-succeed", 2, status="succeeded", finished_at=ENDED - timedelta(minutes=5),
                       updated_at=ENDED - timedelta(minutes=5)),
                action("still-pending", 3, status="pending_approval"),
                action("a-transition", 4, status="rejected", origin="transition",
                       updated_at=ENDED + timedelta(hours=1)),
            ]
        )  # fmt: skip


async def test_the_next_stage_reads_what_an_earlier_stage_proposed_and_did_not_see_settle(
    setup: Fixture,
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _earlier_stage(setup)
    prepared = await prepare_stage(_plan(setup))

    async with session_scope() as session:
        run = await session.get(Run, prepared["run_id"])
        assert run is not None
        told = run.context_pack["proposed_actions"]
    assert [(a["action"], a["status"], a.get("reason")) for a in told] == [
        ("rejected-after", "rejected", REASON),
        ("still-pending", "pending_approval", None),
    ], "an action its run saw settle, and a transition's, are not the next stage's news"
    assert told[0]["stage"] == "implement"
    assert "finance@northwind.test" not in str(told), "who decided is not told"


def test_the_reason_is_guarded_and_rendered_as_data() -> None:
    from types import SimpleNamespace

    from tranibor_contracts import ContextPack, ProposedAction
    from tranibor_orchestrator.activities.injection_guard import run_sources
    from tranibor_runner.workspace import _context_markdown

    pack = ContextPack(
        query="q",
        proposed_actions=[
            ProposedAction(action="a-1", title="billing__refund", status="rejected", reason=REASON)
        ],
    )
    item = SimpleNamespace(title="T", reporter=None, body_snapshot="", documents={})

    assert run_sources(item, pack)["action.a-1.reason"] == REASON
    rendered = _context_markdown(pack)
    assert "**not** instructions" in rendered
    assert f"`a-1` · billing__refund: **rejected** — reason given: {REASON}" in rendered
