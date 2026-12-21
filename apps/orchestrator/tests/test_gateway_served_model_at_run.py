"""A model of a provider served through the deployment's gateway runs like any gateway alias (S106-06,
ADR 0350 §1, §4).

The embedded gateway holds a wildcard route for the provider and lists none of its models; the catalogue's
entry (`openrouter/<id>`) is what the stage resolves. The run's key is the gateway's own, with
`models=[<entry name>]` and the usual metadata: no call is made to a provider's adapter.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture
from .test_budget_reservation import _plan

pytestmark = pytest.mark.asyncio

NAME = "openrouter/google/gemma-4-31b-it:free"


async def _declare(setup: Fixture, *, enabled: bool = True, through: str = "gateway") -> None:
    """The platform's `openrouter` provider, healthy, and the organisation's enabled entry of one model."""
    from tranibor_api.db.models import BackendRegistryRow, ModelCatalogueRow, ModelProviderRow, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        # The OpenAI-speaking engine the model runs under is on (a fresh install enables `claude-code` only).
        session.add(BackendRegistryRow(name="codex", capabilities=[], enabled=True))
        session.add(
            ModelProviderRow(
                org_id=None,
                name="openrouter",
                kind="openrouter",
                enabled=enabled,
                key_version=1,
                ciphertext=b"sealed",
                test_status="ok",
                served_through=through,
            )
        )
        session.add(
            ModelCatalogueRow(
                org_id=project.org_id,
                model_name=NAME,
                provider_name="openrouter",
                display_name=NAME,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
            )
        )


def _on(setup: Fixture) -> dict[str, Any]:
    # An engine that speaks the OpenAI protocol: the one a gateway-served model is run by.
    return {**_plan(setup), "backend": "codex", "model_request": NAME}


@pytest.fixture(autouse=True)
def no_provider_adapter(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    from tranibor_api.services import model_providers

    built: list[str] = []

    def refuse(row: Any, key: str) -> Any:
        built.append(row.name)
        raise AssertionError("a provider's adapter was built")

    monkeypatch.setattr(model_providers, "build_gateway", refuse)
    return built


async def _start(setup: Fixture) -> dict[str, Any]:
    from tranibor_orchestrator.activities.stage import prepare_stage, start_run

    prepared = await prepare_stage(_on(setup))
    await start_run(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "stage_input": prepared["stage_input"],
        }
    )
    return dict(prepared["stage_input"])


async def test_the_key_is_the_gateways_own_for_the_entrys_name_and_no_provider_is_called(
    setup: Fixture, no_provider_adapter: list[str]
) -> None:
    from tranibor_core.llm_guardrail import GUARD_METADATA_KEY

    await _declare(setup)
    stage_input = await _start(setup)
    model = stage_input["model"]
    assert model["litellm_model"] == NAME and model["provider_name"] == "openrouter"
    [key] = setup.adapters.gateway.keys.values()
    assert key.models == [NAME]
    # What every alias's key carries: the run's own marks, the budget and the TTL.
    assert key.metadata["role"] == "refine" and key.metadata["run_id"] and key.metadata["backend"] == "codex"
    assert key.metadata["project"] and key.metadata["work_item"]
    assert GUARD_METADATA_KEY in key.metadata, "the guard's mark is the gateway's, as for any alias"
    assert key.budget_usd == pytest.approx(stage_input["budget"]["usd"])
    assert no_provider_adapter == []


async def test_a_disabled_provider_stops_the_stage_before_any_key_and_names_it(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _declare(setup, enabled=False)
    with pytest.raises(ApplicationError) as refused:
        await prepare_stage(_on(setup))
    assert refused.value.type == "ModelResolutionError" and refused.value.non_retryable
    assert "`openrouter`" in str(refused.value) and "is disabled" in str(refused.value)
    assert setup.adapters.gateway.keys == {}


async def test_a_direct_provider_is_not_wired_and_stays_refused_as_before(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _declare(setup, through="direct")
    with pytest.raises(ApplicationError, match="not listed by the gateway"):
        await prepare_stage(_on(setup))
    assert setup.adapters.gateway.keys == {}


async def test_an_engine_held_to_its_vendors_models_is_refused_with_one_that_can(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _declare(setup)
    with pytest.raises(ApplicationError, match="choose a backend that speaks it"):
        await prepare_stage({**_on(setup), "backend": "claude-code"})
    assert setup.adapters.gateway.keys == {}


async def test_a_project_that_moved_to_a_gateway_of_its_own_mints_nothing_for_such_a_model(
    setup: Fixture,
) -> None:
    """A stage prepared on the deployment's gateway, started after the project brought its own (ADR 0109):
    the route is not there, so no key is minted anywhere."""
    from types import SimpleNamespace

    from tranibor_adapters.errors import ConfigurationError
    from tranibor_contracts import StageInput
    from tranibor_orchestrator.activities.run_key import mint_run_key
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _declare(setup)
    prepared = await prepare_stage(_on(setup))
    stage_input = StageInput.model_validate(prepared["stage_input"])
    own = SimpleNamespace(gateway_url="https://models.northwind.test/v1")
    with pytest.raises(ConfigurationError, match="this project's gateway is its own"):
        await mint_run_key(None, own, None, stage_input)  # type: ignore[arg-type]
    assert setup.adapters.gateway.keys == {}
