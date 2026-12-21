"""An organisation's data policy is stored and served (S106-12, ADR 0351). Nothing enforces it yet."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core.data_classes import DEFAULT_RULES

from .conftest import login

URL = "/api/v1/orgs/northwind/data-policy"


def _policy(**changes: Any) -> dict[str, Any]:
    policy: dict[str, Any] = {
        "mode": "report",
        "default_class": "internal",
        "rules": {k: [dict(a) for a in v] for k, v in DEFAULT_RULES.items()},
    }
    return {**policy, **changes}


async def test_an_organisation_that_never_wrote_a_policy_is_off_with_the_core_s_rules(
    client: AsyncClient, admin: str
) -> None:
    body = (await client.get(URL)).json()
    assert body["mode"] == "off"
    assert body["default_class"] == "internal"
    assert body["rules"] == {k: list(v) for k, v in DEFAULT_RULES.items()}


async def test_a_policy_written_is_the_policy_read(client: AsyncClient, admin: str) -> None:
    wanted = _policy(
        mode="enforce",
        default_class="secret",
        rules={
            "public": [{}],
            "internal": [{"vendor": "acme", "max_retention_days": 30}],
            "secret": [{"hosting": ["on_premise"], "training_use": False}],
        },
    )
    put = await client.put(URL, json=wanted)
    assert put.status_code == 200, put.text
    assert put.json() == wanted
    assert (await client.get(URL)).json() == wanted


@pytest.mark.parametrize(
    ("change", "fragments"),
    [
        (lambda p: p["rules"]["internal"][0].update(colour="red"), ["internal[0].colour", "unknown"]),
        (lambda p: p["rules"]["secret"][1].update(training_use=True), ["secret[1].training_use", "false"]),
        (
            lambda p: p["rules"]["public"].__setitem__(0, {"model": "acme-5>=2"}),
            ["public[0].model", "version"],
        ),
        (lambda p: p["rules"]["internal"][1].update(hosting=[]), ["internal[1].hosting", "empty"]),
        (lambda p: p["rules"].pop("secret"), ["secret", "missing"]),
        (lambda p: p.update(mode="loud"), ["mode", "loud"]),
        (lambda p: p.update(default_class="top"), ["default_class", "top"]),
    ],
)
async def test_a_fault_is_refused_naming_the_class_the_index_and_the_key(
    client: AsyncClient, admin: str, change: Any, fragments: list[str]
) -> None:
    policy = copy.deepcopy(_policy())
    change(policy)
    refused = await client.put(URL, json=policy)
    assert refused.status_code == 422, refused.text
    assert all(f in refused.text for f in fragments), refused.text
    assert (await client.get(URL)).json()["mode"] == "off", "a refused policy stores nothing"


async def test_every_sentence_of_the_rules_is_in_the_refusal(client: AsyncClient, admin: str) -> None:
    policy = _policy()
    policy["rules"]["public"] = [{"bogus": 1}]
    policy["rules"]["internal"] = [{"region": []}]
    refused = await client.put(URL, json=policy)
    assert refused.status_code == 422
    assert "public[0].bogus" in refused.text and "internal[0].region" in refused.text


async def test_a_stored_policy_that_lacks_a_class_is_filled_from_the_defaults(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import data_policy
    from tranibor_api.services.organisations import organisation_by_slug

    async with session_scope(orgs=["northwind"]) as session:
        organisation = await organisation_by_slug(session, "northwind")
        organisation.settings = {"data_policy": {"mode": "report", "rules": {"secret": [{}]}}}
        loaded = data_policy.load_policy(organisation)
    assert loaded["mode"] == "report" and loaded["default_class"] == "internal"
    assert loaded["rules"]["secret"] == [{}]
    assert loaded["rules"]["internal"] == [dict(a) for a in DEFAULT_RULES["internal"]]


async def test_only_an_org_admin_writes_and_every_member_reads(client: AsyncClient, admin: str) -> None:
    member = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "po@northwind.dev", "role": "project_owner"}
    )
    assert member.status_code in {200, 201}
    await login(client, "po@northwind.dev")
    assert (await client.get(URL)).status_code == 200
    assert (await client.put(URL, json=_policy())).status_code == 403


async def test_a_change_is_audited_with_the_mode_and_whether_the_rules_changed(
    client: AsyncClient, admin: str
) -> None:
    await client.put(URL, json=_policy(mode="report"))
    changed = _policy(mode="enforce")
    changed["rules"]["public"] = [{"vendor": "acme"}]
    await client.put(URL, json=changed)
    audit = [
        r
        for r in (await client.get("/api/v1/audit")).json()["items"]
        if r["action"] == "models.data_policy.set"
    ]
    assert len(audit) == 2
    text = str(audit)
    assert "mode_before" in text and "rules_changed" in text
    assert "acme" not in text, "the rules themselves are not dumped into the audit"
    details = [r.get("details") or r.get("payload") or r for r in audit]
    flags = sorted((d["mode_before"], d["mode"], d["rules_changed"]) for d in details)
    assert flags == [("off", "report", False), ("report", "enforce", True)]


async def test_another_organisation_keeps_its_own_policy(client: AsyncClient, admin: str) -> None:
    from tranibor_api import edition
    from tranibor_api.services import org_setup

    edition.declare(edition.ENTERPRISE, features=frozenset({"multi-org"}))
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "fresh", "name": "Fresh"})
        assert created.status_code == 201, created.text
    finally:
        edition.reset()
    await org_setup.drain()
    assert (await client.put(URL, json=_policy(mode="enforce", default_class="secret"))).status_code == 200
    other = (await client.get("/api/v1/orgs/fresh/data-policy")).json()
    assert other["mode"] == "off" and other["default_class"] == "internal"
