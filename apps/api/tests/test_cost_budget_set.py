"""A cost report says whether a person set its budget (#2400).

The Spend page showed a month total and a percentage of a budget nobody set: each project's daily cap
written by its template or preset, summed. The report's `budget_set` tells a person's budget (the
organisation's ceiling, or a project policy published after the template's version) from a default.
"""

from __future__ import annotations

from typing import Any

import yaml
from httpx import AsyncClient

ORG = "northwind"


async def _total(client: AsyncClient, project: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    org = await client.get(f"/api/v1/orgs/{ORG}/costs")
    one = await client.get(f"/api/v1/projects/{project['id']}/costs")
    assert org.status_code == 200, org.text
    assert one.status_code == 200, one.text
    return org.json()["total"], one.json()["total"]


async def test_a_template_s_budget_is_not_a_budget_set_by_a_person(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    org, one = await _total(client, project)
    if one["budget_usd"] is None:
        assert one["budget_set"] is None
    else:
        assert (org["budget_set"], one["budget_set"]) == (False, False)


async def test_a_policy_a_person_publishes_sets_the_budget(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    url = f"/api/v1/projects/{project['id']}/policy"
    policy = yaml.safe_load((await client.get(url)).json()["yaml"])
    policy.setdefault("budgets", {})["daily_project_usd"] = 40
    assert (await client.put(url, json={"yaml": yaml.safe_dump(policy)})).status_code == 200
    org, one = await _total(client, project)
    assert one["budget_usd"] == 40
    assert (org["budget_set"], one["budget_set"]) == (True, True)


async def test_the_organisation_s_ceiling_sets_the_budget(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    ceiling = {"ceiling": {"budgets": {"daily_project_usd": 25}}}
    assert (await client.put(f"/api/v1/orgs/{ORG}/policy-ceiling", json=ceiling)).status_code == 200
    org, one = await _total(client, project)
    assert (org["budget_set"], one["budget_set"]) == (True, True)
