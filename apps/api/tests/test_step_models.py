"""An agent step of a workflow says which model, provider and effort it resolves to (S91-16, D8).

The project's validation adds `resolved_model`, `provider` and `resolved_effort` to each agent step of the
process view, so the card of a step draws the provider's mark and the effort with no second request. The
version's model wins when it names one (ADR 0127 §4, as the orchestrator runs it); the actor's serves a
version that names none; the step's effort wins
over the version's (ADR 0255). A step that is not an agent's gets none of them.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import ORG


def _workflow(actor: str) -> str:
    from tranibor_core.dsl import template_yaml

    yaml = template_yaml("default-request").replace(
        'assistant: { type: agent, role: deliver, model: "profile:by_size" }', f"assistant: {actor}"
    )
    assert f"assistant: {actor}" in yaml
    return yaml


async def _agent(client: AsyncClient, slug: str, **spec: Any) -> None:
    body = {"instructions": "Answer the request.", **spec}
    response = await client.post(f"{ORG}/agents", json={"slug": slug, "display_name": slug, "spec": body})
    assert response.status_code == 201, response.text


async def _provider(model: str, provider: str) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(ModelCatalogueRow(org_id=org.id, model_name=model, gateway_facts={"provider": provider}))


async def _step(client: AsyncClient, project: dict[str, Any], actor: str) -> dict[str, Any]:
    url = f"/api/v1/projects/{project['id']}/workflows/validate"
    validation = (await client.post(url, json={"yaml": _workflow(actor)})).json()
    assert validation["valid"] is True, validation
    return next(s for s in validation["process"] if s["actor"] == "assistant")


async def test_a_profile_resolves_to_the_agent_versions_model_provider_and_effort(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client, "triage-agent", model="anthropic/claude-sonnet-4-6", effort="medium")
    await _provider("anthropic/claude-sonnet-4-6", "anthropic")
    step = await _step(
        client, project, '{ type: agent, role: deliver, model: "profile:by_size", agent: triage-agent }'
    )
    assert (step["model"], step["resolved_model"], step["provider"]) == (
        "profile:by_size",
        "anthropic/claude-sonnet-4-6",
        "anthropic",
    )
    assert step["resolved_effort"] == "medium"


async def test_the_versions_model_wins_the_steps_effort_wins_and_the_provider_falls_back_to_the_prefix(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client, "writer-agent", model="anthropic/claude-sonnet-4-6", effort="low")
    step = await _step(
        client,
        project,
        "{ type: agent, role: deliver, model: openai/gpt-5, effort: high, agent: writer-agent }",
    )
    assert (step["resolved_model"], step["provider"], step["resolved_effort"]) == (
        "anthropic/claude-sonnet-4-6",
        "anthropic",
        "high",
    )


async def test_the_actors_model_serves_a_version_that_names_none(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client, "bare-agent")
    step = await _step(
        client, project, "{ type: agent, role: deliver, model: openai/gpt-5, agent: bare-agent }"
    )
    assert (step["resolved_model"], step["provider"]) == ("openai/gpt-5", "openai")


async def test_an_agent_that_does_not_resolve_keeps_what_the_workflow_wrote(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    step = await _step(
        client, project, '{ type: agent, role: deliver, model: "profile:by_size", agent: no-such-agent }'
    )
    assert (step["resolved_model"], step["provider"], step["resolved_effort"]) == (None, None, None)


async def test_a_step_that_is_not_an_agents_carries_none_of_them(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    url = f"/api/v1/projects/{project['id']}/workflows/validate"
    from tranibor_core.dsl import template_yaml

    process = (await client.post(url, json={"yaml": template_yaml("default-request")})).json()["process"]
    humans = [s for s in process if s["actor_type"] != "agent"]
    assert humans and all("resolved_model" not in s for s in humans)


async def test_a_run_shows_the_effort_its_agent_version_is_configured_with(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """S91-21: the run view's gauge; a version that sets none, or no agent, gives None."""
    from types import SimpleNamespace

    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.step_models import configured_effort_of

    await _agent(client, "gauge-agent", model="anthropic/claude-sonnet-4-6", effort="high")
    await _agent(client, "plain-agent", model="anthropic/claude-sonnet-4-6")
    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        ran = lambda slug, version: SimpleNamespace(agent_slug=slug, agent_version=version)  # noqa: E731
        assert await configured_effort_of(session, ran("gauge-agent", 1), org.id) == "high"  # type: ignore[arg-type]
        assert await configured_effort_of(session, ran("plain-agent", 1), org.id) is None  # type: ignore[arg-type]
        assert await configured_effort_of(session, ran(None, None), org.id) is None  # type: ignore[arg-type]
