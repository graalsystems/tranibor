"""The cost report, in every grouping, at project and organisation scope, in JSON and CSV (S29-02).

One seeded ledger; each grouping must give the totals it should, and every grouping must add up to
the same total.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.cost_ledger import seed_cost_ledger

GROUPS = [
    "day", "stage", "model", "backend", "size", "kind", "agent", "workflow", "work_item", "project", "origin",
    "run", "assistant", "person", "code_session",
]  # fmt: skip


@pytest.fixture
async def seeded(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    await seed_cost_ledger(project["id"])
    return project


def _by_key(report: dict[str, Any]) -> dict[str, float]:
    return {row["key"]: row["cost_usd"] for row in report["rows"]}


EXPECTED = {
    "agent": {"coordinator": 5.0, "reviewer": 2.0},
    "workflow": {"delivery": 6.0, "onboarding": 1.0},
    "work_item": {"B-1": 6.0, "B-2": 1.0},
    "project": {"billing-api": 7.0},
    "kind": {"model": 6.0, "tool": 1.0},
    "model": {"m-big": 4.0, "m-small": 2.0, "crm_export": 1.0},
    "stage": {"implement": 5.0, "review": 2.0},
    # The door of a tool call (S57-06); a model line says none and is `—`.
    "origin": {"script": 1.0},
    # The installation that spent it, by its slug (S64-09b); a line no assistant spent is `—`.
    "assistant": {"concierge": 4.0, "analyst": 2.0},
}


@pytest.mark.parametrize("group", GROUPS)
async def test_every_grouping_adds_up_at_project_scope(
    client: AsyncClient, seeded: dict[str, Any], group: str
) -> None:
    response = await client.get(f"/api/v1/projects/{seeded['id']}/costs", params={"group_by": group})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["group_by"] == group
    assert report["total"]["cost_usd"] == 7.0, "the 45-day-old line is outside the default period"
    assert sum(r["cost_usd"] for r in report["rows"]) == pytest.approx(7.0)
    if group in EXPECTED:
        wanted = EXPECTED[group]
        got = {k: v for k, v in _by_key(report).items() if k != "—"}
        assert got == wanted


@pytest.mark.parametrize("group", GROUPS)
async def test_every_grouping_adds_up_at_organisation_scope(
    client: AsyncClient, seeded: dict[str, Any], group: str
) -> None:
    report = (await client.get("/api/v1/orgs/northwind/costs", params={"group_by": group})).json()
    assert report["group_by"] == group
    assert report["total"]["cost_usd"] == 7.0
    if group in EXPECTED:
        assert {k: v for k, v in _by_key(report).items() if k != "—"} == EXPECTED[group]


async def test_a_line_without_an_agent_is_shown_as_such_not_dropped(
    client: AsyncClient, seeded: dict[str, Any]
) -> None:
    window = {"group_by": "agent", "since": (datetime.now(UTC) - timedelta(days=60)).date().isoformat()}
    report = (await client.get(f"/api/v1/projects/{seeded['id']}/costs", params=window)).json()
    assert _by_key(report)["—"] == 3.0 and report["total"]["cost_usd"] == 10.0


async def test_the_period_filters_both_scopes(client: AsyncClient, seeded: dict[str, Any]) -> None:
    today = datetime.now(UTC).date()
    old = {
        "group_by": "agent",
        "since": str(today - timedelta(days=60)),
        "until": str(today - timedelta(days=40)),
    }
    for url in (f"/api/v1/projects/{seeded['id']}/costs", "/api/v1/orgs/northwind/costs"):
        report = (await client.get(url, params=old)).json()
        assert report["total"]["cost_usd"] == 3.0, url
    assert (await client.get("/api/v1/orgs/northwind/costs", params={"group_by": "bogus"})).status_code == 422


@pytest.mark.parametrize("group", GROUPS)
async def test_the_csv_follows_the_grouping(client: AsyncClient, seeded: dict[str, Any], group: str) -> None:
    for url in (f"/api/v1/projects/{seeded['id']}/costs.csv", "/api/v1/orgs/northwind/costs.csv"):
        response = await client.get(url, params={"group_by": group})
        assert response.status_code == 200, response.text
        lines = response.text.lstrip("﻿").splitlines()
        assert lines[0].startswith(f"{group};cost_usd;"), lines[0]
        assert any(line.startswith("total;7.000000;") for line in lines), lines
    detail = (await client.get("/api/v1/orgs/northwind/costs.csv", params={"group_by": "agent"})).text
    assert "coordinator;5.000000;" in detail and "reviewer;2.000000;" in detail


async def test_the_kind_filter_separates_models_from_tools(
    client: AsyncClient, seeded: dict[str, Any]
) -> None:
    for url in (f"/api/v1/projects/{seeded['id']}/costs", "/api/v1/orgs/northwind/costs"):
        tools = (await client.get(url, params={"group_by": "model", "kind": "tool"})).json()
        assert _by_key(tools) == {"crm_export": 1.0}, url
        models = (await client.get(url, params={"group_by": "model", "kind": "model"})).json()
        assert _by_key(models) == {"m-big": 4.0, "m-small": 2.0}, url
    csv = await client.get("/api/v1/orgs/northwind/costs.csv", params={"group_by": "model", "kind": "tool"})
    assert "crm_export;1.000000;" in csv.text and "m-big" not in csv.text
    assert (await client.get("/api/v1/orgs/northwind/costs", params={"kind": "bogus"})).status_code == 422


async def _subscription_line(project_id: str) -> None:
    """A run on its work owner's subscription, as `book_spend` books it (ADR 0264 §7): kind `subscription`, at
    0, unmeasured, the provider named and the model marked."""
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(
            CostLedger(
                project_id=project_id,
                kind="subscription",
                provider="anthropic",
                model="claude-sonnet-5-5 (subscription)",
                backend="claude-code",
                stage_role="implement",
                cost_usd=0.0,
                cost_eur=0.0,
                ts=datetime.now(UTC),
            )
        )


async def test_the_kind_filter_keeps_the_subscription_lines_apart(
    client: AsyncClient, seeded: dict[str, Any]
) -> None:
    """`kind=subscription`, which the contract lists (S89-08), is served at both scopes and in both CSV
    exports, and keeps only the lines of runs on a person's own subscription: none of the models' or the
    tools' lines, and none of their money."""
    await _subscription_line(seeded["id"])
    for url in (f"/api/v1/projects/{seeded['id']}/costs", "/api/v1/orgs/northwind/costs"):
        response = await client.get(url, params={"group_by": "model", "kind": "subscription"})
        assert response.status_code == 200, (url, response.text)
        report = response.json()
        assert _by_key(report) == {"claude-sonnet-5-5 (subscription)": 0.0}, url
        assert report["total"]["cost_usd"] == 0.0
        everything = (await client.get(url, params={"group_by": "kind"})).json()
        assert _by_key(everything) == {"model": 6.0, "tool": 1.0, "subscription": 0.0}, url
    for url in (f"/api/v1/projects/{seeded['id']}/costs.csv", "/api/v1/orgs/northwind/costs.csv"):
        csv = await client.get(url, params={"group_by": "model", "kind": "subscription"})
        assert csv.status_code == 200, (url, csv.text)
        assert "claude-sonnet-5-5 (subscription);0.000000;" in csv.text and "m-big" not in csv.text, csv.text


@pytest.mark.parametrize("scope", ["project", "org", "project.csv", "org.csv"])
async def test_every_kind_the_contract_lists_is_served(
    client: AsyncClient, seeded: dict[str, Any], scope: str
) -> None:
    """The four cost reports accept every `kind` their contract's enum lists: a kind added to the contract
    and not to the route is a 422 here, not a drift nobody sees."""
    import tranibor_contracts as contracts

    paths = contracts.load_openapi()["paths"]
    path = {
        "project": "/projects/{id}/costs",
        "org": "/orgs/{org}/costs",
        "project.csv": "/projects/{id}/costs.csv",
        "org.csv": "/orgs/{org}/costs.csv",
    }[scope]
    [kind] = [p for p in paths[path]["get"]["parameters"] if p.get("name") == "kind"]
    listed = kind["schema"]["enum"]
    assert "subscription" in listed, listed
    url = "/api/v1" + path.format(id=seeded["id"], org="northwind")
    for value in listed:
        response = await client.get(url, params={"kind": value})
        assert response.status_code == 200, (scope, value, response.text)


@pytest.mark.parametrize(
    "path", ["/projects/{id}/costs", "/orgs/{org}/costs", "/projects/{id}/costs.csv", "/orgs/{org}/costs.csv"]
)
async def test_the_kind_filter_is_exactly_the_contract_s_enum(app: Any, path: str) -> None:
    """Both ways: the `kind` the route accepts, as its own OpenAPI says (`^(a|b)$`), is the contract's enum,
    no value more and none less. A kind the route takes and the contract does not list is a drift too."""
    import re

    import tranibor_contracts as contracts

    [listed] = [
        p for p in contracts.load_openapi()["paths"][path]["get"]["parameters"] if p.get("name") == "kind"
    ]
    [served] = [
        p for p in app.openapi()["paths"]["/api/v1" + path]["get"]["parameters"] if p["name"] == "kind"
    ]
    [pattern] = [option["pattern"] for option in served["schema"]["anyOf"] if "pattern" in option]
    accepted = re.fullmatch(r"\^\((?P<alternatives>[a-z|]+)\)\$", pattern)
    assert accepted is not None, pattern
    assert set(accepted["alternatives"].split("|")) == set(listed["schema"]["enum"]), (pattern, listed)
