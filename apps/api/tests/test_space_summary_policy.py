"""A member's space summary says what the organisation's space policy decided (#4037, ADR 0348 §6).

One test per field of `MySpace.policy` that the policy decides, each against a value that differs from the
default, read by the member whose space it is. `search_may_reuse_queries` is in `test_space_search_reuse`.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services import space_automations

from .agent_scopes_kit import add_member, as_user
from .kits.spaces import POLICY

ORG = "/api/v1/orgs/northwind"
SPACE = f"{ORG}/me/space"
MEMBER = "member@northwind.dev"


async def _summary(client: AsyncClient, admin: str, decided: dict[str, Any]) -> dict[str, Any]:
    """The administrator sets the space policy; the member reads their space's summary."""
    await add_member(client, MEMBER, "viewer")
    put = await client.put(POLICY, json=decided)
    assert put.status_code == 200, put.text
    await as_user(client, MEMBER)
    summary = await client.get(SPACE)
    assert summary.status_code == 200, summary.text
    return dict(summary.json())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("month_cap_usd", 12.5),
        ("month_cap_usd", None),
        ("run_cap_usd", 3.0),
        ("personal_runner_allowed", False),
        ("lent_subscription_allowed", False),
        ("memory_enabled", False),
        ("run_retention_days", 14),
        ("discussion_retention_days", 45),
    ],
)
async def test_the_summary_says_what_the_space_policy_decided(
    client: AsyncClient, admin: str, field: str, value: Any
) -> None:
    summary = await _summary(client, admin, {field: value})
    assert summary["policy"][field] == value
    if field == "month_cap_usd":
        assert summary["month"]["cap_usd"] == value, "the month reads the same cap"


async def test_the_summary_says_the_network_of_the_space_policy(client: AsyncClient, admin: str) -> None:
    network = {"allow_domains": ["docs.example.org"], "deny_domains": ["ads.example.org"]}
    assert (await _summary(client, admin, {"network": network}))["policy"]["network"] == network


@pytest.mark.parametrize(("audience", "may"), [(["@members"], True), (["finance"], False)])
async def test_the_summary_says_whether_the_member_may_spend(
    client: AsyncClient, admin: str, audience: list[str], may: bool
) -> None:
    summary = await _summary(client, admin, {"audience_groups": audience})
    assert summary["policy"]["may_spend"] is may


async def test_a_personal_installation_is_not_told_its_runner_is_taken_back(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing is derived into its space's policy (ADR 0242), so the switch forbids no runner there."""
    assert (await client.put(POLICY, json={"personal_runner_allowed": False})).status_code == 200
    # Only what the summary reads: a personal installation's sign-in and door are not what is tried here.
    monkeypatch.setattr(space_automations, "is_personal", lambda env: True)
    summary = await client.get(SPACE)
    assert summary.status_code == 200, summary.text
    assert summary.json()["policy"]["personal_runner_allowed"] is True
