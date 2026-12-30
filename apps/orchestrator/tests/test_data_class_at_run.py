"""A run's model answers to the data its agent can reach, before its key exists (S106-13, ADR 0351 §8).

`mint_run_key` calls the API's one check right after the permission rules' `model_refusal`: with the policy
in `enforce` a run whose model cannot see what its agent reaches fails its stage with the sentence and the
gateway minted nothing; in `report` the key is minted and the event says what would have been refused; in
`off`, which every organisation is until it writes a policy, nothing is read and nothing changes.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from temporalio.exceptions import ApplicationError

from .conftest import Fixture
from .kits.stage_start import _prepare, _start

pytestmark = pytest.mark.asyncio

MODEL = "platform/standard"
PRICED = {"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}
ATTESTED = {"retention_days": 0, "assurance": "contract", "hosting": "vendor"}


async def _reaching_a_connector(setup: Fixture, run_id: str, data_class: str = "secret") -> None:
    """A connector of the given class with one open operation, named by the run's draft (a trial's)."""
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project, Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        connector = OrgConnector(
            org_id=project.org_id, name="hr-suite", kind="mcp", type="mcp", config={}, data_class=data_class
        )
        session.add(connector)
        await session.flush()
        session.add(
            ConnectorOperation(
                org_id=project.org_id, connector_id=connector.id, name="payslip", policy="allowed"
            )
        )
        run = await session.get(Run, run_id)
        assert run is not None
        run.trial_spec = {"mcp_servers": [{"connector": "hr-suite", "tools": ["*"]}]}


async def _policy(setup: Fixture, mode: str) -> None:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_core.data_classes import DEFAULT_RULES

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        organisation = await session.get(Organization, project.org_id)
        assert organisation is not None
        organisation.settings = {
            **(organisation.settings or {}),
            "data_policy": {
                "mode": mode,
                "default_class": "internal",
                "rules": {k: [dict(a) for a in v] for k, v in DEFAULT_RULES.items()},
            },
        }


async def _attest(setup: Fixture, handling: dict[str, Any]) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        session.add(
            ModelCatalogueRow(
                org_id=project.org_id,
                model_name=MODEL,
                display_name=MODEL,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts=dict(PRICED),
                data_handling_override=handling,
            )
        )


async def _events() -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Event.payload).where(Event.type == "tranibor.security.data_class_checked")
        )
        return [dict(p) for p in rows.scalars()]


async def _plan(setup: Fixture, mode: str | None) -> dict[str, Any]:
    if mode is not None:
        await _policy(setup, mode)
    plan = await _prepare(setup)
    await _reaching_a_connector(setup, str(plan["run_id"]))
    return plan


async def test_enforce_fails_the_stage_with_the_sentence_and_mints_nothing(setup: Fixture) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.execution import START_REFUSED

    plan = await _plan(setup, "enforce")
    with pytest.raises(ApplicationError) as raised:
        await _start(setup, plan)
    assert raised.value.non_retryable is True and raised.value.type == START_REFUSED
    sentence = str(raised.value)
    assert (
        f"The model `{MODEL}` may not be used with secret data (required by the connector `hr-suite`)"
        in sentence
    )
    assert setup.adapters.gateway.keys == {}, "no key was minted"
    async with session_scope() as session:
        run = await session.get(Run, str(plan["run_id"]))
        assert run is not None and run.status == "failed"
        assert run.result is not None and "may not be used with secret data" in run.result["summary"]
    (event,) = await _events()
    assert event["refused"] is True and event["would_refuse"] is False
    assert (event["site"], event["raised_by_kind"], event["model"]) == ("mint_run_key", "connector", MODEL)
    assert event["run_id"] == str(plan["run_id"]) and event["sentence"] in sentence


async def test_report_mints_the_key_and_records_what_would_be_refused(setup: Fixture) -> None:
    plan = await _plan(setup, "report")
    await _start(setup, plan)
    assert len(setup.adapters.gateway.keys) == 1, "reported, not refused"
    (event,) = await _events()
    assert event["would_refuse"] is True and event["refused"] is False
    assert event["data_class"] == "secret" and event["raised_by"] == "the connector `hr-suite`"


async def test_off_is_todays_behaviour_and_reads_nothing(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import data_class_check, data_reach

    async def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("`off` reads neither the catalogue nor what the run reaches")

    monkeypatch.setattr(data_class_check, "catalogue_row", forbidden)
    monkeypatch.setattr(data_reach, "run_reach", forbidden)
    plan = await _plan(setup, None)  # no policy was ever written
    await _start(setup, plan)
    assert len(setup.adapters.gateway.keys) == 1
    assert await _events() == []
    await _policy(setup, "off")
    again = await _prepare(setup)
    await _reaching_a_connector_again(setup, str(again["run_id"]))
    await _start(setup, again)
    assert await _events() == []


async def _reaching_a_connector_again(setup: Fixture, run_id: str) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.trial_spec = {"mcp_servers": [{"connector": "hr-suite", "tools": ["*"]}]}


async def test_a_model_that_attests_what_the_rule_asks_runs_under_enforce(setup: Fixture) -> None:
    await _attest(setup, ATTESTED)
    plan = await _plan(setup, "enforce")
    await _start(setup, plan)
    assert len(setup.adapters.gateway.keys) == 1
    assert await _events() == []


async def test_a_class_the_model_cannot_serve_is_refused_when_it_only_declares_its_handling(
    setup: Fixture,
) -> None:
    await _attest(setup, {"retention_days": 0, "assurance": "declared", "hosting": "vendor"})
    plan = await _plan(setup, "enforce")
    with pytest.raises(ApplicationError, match=r"a contract covering its data handling"):
        await _start(setup, plan)
    assert setup.adapters.gateway.keys == {}
