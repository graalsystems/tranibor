"""The organisation's policy ceiling (S27-05): a project policy may only tighten it."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .conftest import login

CEILING = {
    "budgets": {"ticket_usd": {"M": 20}, "stage_usd": {"default": {"M": 6}}, "max_turns": {"default": 60},
                "daily_project_usd": 100},
    "attempts": {"default_max": 2},
}  # fmt: skip


def _policy(ticket_m: float = 10, stage_m: float = 5, turns: int = 40, daily: float = 50) -> str:
    return f"""apiVersion: choregos/v1
kind: Policy
metadata: {{ name: tight, version: 1 }}
budgets:
  ticket_usd: {{ S: 5, M: {ticket_m}, L: 15, XL: 20 }}
  stage_usd: {{ default: {{ S: 2, M: {stage_m}, L: 6, XL: 6 }} }}
  max_turns: {{ default: {turns} }}
  daily_project_usd: {daily}
"""


async def _ceiling(client: AsyncClient, ceiling: Any = CEILING) -> Any:
    return await client.put("/api/v1/orgs/northwind/policy-ceiling", json={"ceiling": ceiling})


async def test_a_policy_wider_than_the_organisation_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The acceptance of S27-05: 422, each widened field named."""
    assert (await _ceiling(client)).status_code == 200
    wider = await client.put(
        f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(ticket_m=30, turns=90, daily=500)}
    )
    assert wider.status_code == 422, wider.text
    detail = wider.json()["detail"]
    assert "budgets.ticket_usd.M: 30 exceeds the organisation's ceiling of 20" in detail
    assert "budgets.max_turns.default: 90 exceeds the organisation's ceiling of 60" in detail
    assert "budgets.daily_project_usd: 500 exceeds the organisation's ceiling of 100" in detail
    assert {tuple(e["loc"]) for e in wider.json()["errors"]} >= {("policy", "budgets", "ticket_usd", "M")}

    within = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy()})
    assert within.status_code == 200, within.text
    assert within.json()["clamps"] == []


async def test_a_policy_above_a_newer_ceiling_runs_clamped_and_says_so(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import policy_engine

    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(ticket_m=30)})
    assert saved.status_code == 200
    assert (await _ceiling(client)).status_code == 200

    read = (await client.get(f"/api/v1/projects/{project['id']}/policy")).json()
    assert "ticket_usd: { S: 5, M: 30" in read["yaml"], "what was written stays as written"
    assert read["clamps"] == ["budgets.ticket_usd.M: 30 exceeds the organisation's ceiling of 20"]
    async with session_scope() as session:
        engine = await policy_engine(session, project["id"])
    assert engine.budget_ticket("M") == 20, "what runs is clamped"
    assert engine.budget_ticket("L") == 15


async def test_the_orchestrator_runs_the_clamped_policy(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import project_bundle

    await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(stage_m=9)})
    await _ceiling(client)
    async with session_scope() as session:
        bundle = await project_bundle(session, project["id"])
    assert bundle.engine.stage_usd("implement", "M") == 6


async def test_only_an_org_admin_sets_the_ceiling(client: AsyncClient, admin: str) -> None:
    await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "dev@northwind.dev", "role": "contributor"}
    )
    await login(client, "dev@northwind.dev")
    assert (await _ceiling(client)).status_code == 403
    assert (await client.get("/api/v1/orgs/northwind/policy-ceiling")).json()["ceiling"] is None


@pytest.mark.parametrize(
    "ceiling",
    [
        {"budgets": {"ticket_usd": {"M": "a lot"}}},
        {"budgets": {"unknown_cap": 1}},
        {"attempts": {"default_max": 0}},
    ],
)
async def test_a_ceiling_that_is_not_one_is_refused(client: AsyncClient, admin: str, ceiling: Any) -> None:
    assert (await _ceiling(client, ceiling)).status_code == 422


async def test_a_ceiling_is_read_audited_and_removed(client: AsyncClient, admin: str) -> None:
    set_ = (await _ceiling(client)).json()
    assert set_["ceiling"]["budgets"]["ticket_usd"] == {"M": 20.0}
    assert set_["updated_by"] == "admin@northwind.dev" and set_["updated_at"]
    assert (await client.get("/api/v1/orgs/northwind/policy-ceiling")).json()["ceiling"] == set_["ceiling"]
    assert (await _ceiling(client, None)).json()["ceiling"] is None


async def test_a_policy_offering_tool_scripts_under_a_ceiling_that_forbids_them_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """S57-05 (ADR 0122 §6, ADR 0101): refused at PUT like every widening, each offer named."""
    assert (await _ceiling(client, {"tools": {"scripts": "off"}})).status_code == 200
    stored = (await client.get("/api/v1/orgs/northwind/policy-ceiling")).json()["ceiling"]
    assert stored == {"tools": {"scripts": "off"}}
    offering = _policy() + "tools:\n  scripts: offer\n  per_role:\n    review: { scripts: off }\n"
    refused = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": offering})
    assert refused.status_code == 422, refused.text
    assert (
        "tools.scripts: `offer` is refused, the organisation forbids tool scripts" in refused.json()["detail"]
    )
    assert ("policy", "tools", "scripts") in {tuple(e["loc"]) for e in refused.json()["errors"]}

    without = _policy() + "tools:\n  scripts: off\n  max_concurrent_calls: 2\n"
    assert (
        await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": without})
    ).status_code == 200
    assert (await _ceiling(client, {"tools": {"scripts": "offer"}})).status_code == 200
    allowed = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": offering})
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["json"]["tools"]["scripts"] == "offer"


async def test_the_diff_caps_are_the_ceiling_s_delivery_section(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """S83-13 (ADR 0181): the caps on a diff live in the ceiling's `delivery` section, the software-delivery
    plugin's; written at their former place, the ceiling is refused, naming the section."""
    former = await _ceiling(client, {"scope": {"max_diff_files": 10}})
    assert former.status_code == 422, former.text
    assert "moved to the `delivery` section of the policy ceiling" in former.text
    saved = await _ceiling(client, {"delivery": {"scope": {"max_diff_files": 10}}})
    assert saved.status_code == 200, saved.text
    assert saved.json()["ceiling"] == {"delivery": {"scope": {"max_diff_files": 10}}}
    wider = await client.put(
        f"/api/v1/projects/{project['id']}/policy",
        json={"yaml": _policy() + "delivery:\n  scope: { max_diff_files: 50 }\n"},
    )
    assert wider.status_code == 422, wider.text
    assert (
        "delivery.scope.max_diff_files: 50 exceeds the organisation's ceiling of 10" in wider.json()["detail"]
    )


async def test_the_ceiling_guardrails_hold_where_the_run_reads_the_policy(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """S91-19: a policy that loosens the run protections runs brought back to the floor (ADR 0257 §6)."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import effective_policy

    loose = """apiVersion: tranibor/v1
kind: Policy
metadata: { name: loose, version: 1 }
sandbox:
  prompt_injection: ignore
  llm_security_analyzer: false
"""
    assert (
        await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": loose})
    ).status_code == 200
    ceiling = {"guardrails": {"prompt_injection": "block", "secret_masking": "required"}}
    assert (await _ceiling(client, ceiling)).status_code == 200
    async with session_scope() as session:
        policy = await effective_policy(session, project["id"])
    assert policy.sandbox.prompt_injection == "block"
    assert policy.sandbox.llm_security_analyzer is True


async def test_a_rule_a_deny_covers_is_warned_about_on_the_put_and_not_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    yaml = _policy() + "permissions:\n  deny: ['mcp:fs/*']\n  ask: ['mcp:fs/read']\n"
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": yaml})
    assert saved.status_code == 200, saved.text
    assert saved.json()["warnings"] == [
        "`ask: mcp:fs/read` decides nothing: a `deny` rule of the same level covers it"
    ]
    clean = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy()})
    assert clean.json()["warnings"] == []


async def test_the_regulated_preset_is_a_ceiling_the_organisation_can_set(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    preset = await client.get("/api/v1/orgs/northwind/policy-ceiling/presets/regulated")
    assert preset.status_code == 200, preset.text
    body = preset.json()
    assert body["guardrails"] == {"prompt_injection": "block", "secret_masking": "required"}
    assert body["content"]["pii"]["mode"] == "mask"
    assert (await _ceiling(client, body)).status_code == 200, "what it hands out is a ceiling that validates"
    assert (await client.get("/api/v1/orgs/northwind/policy-ceiling/presets/nope")).status_code == 404
