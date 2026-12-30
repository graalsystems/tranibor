"""A member asks for a model in a project and an administrator decides (S106-42, ADR 0384): each transition
and each right, the data policy, the deduplication, the cap, the audit and the personal notices."""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.db.models import AuditLog, ModelCatalogueRow, PersonalNotice, Project, User
from tranibor_api.db.models.gateway import ModelCatalogueGrantRow, ModelRequestRow
from tranibor_api.db.models.providers import ModelProviderRow
from tranibor_api.db.session import session_scope
from tranibor_api.services import model_requests as service
from tranibor_api.services import personal_notices, spaces
from tranibor_core.models import CatalogueEntry

from .egress_support import ORG, as_person
from .kits.data_reach import ATTESTED, agent, checks, connect, floor, policy, vendor  # noqa: F401
from .test_agent_release_channels import token_client

REQUESTS = f"{ORG}/models/requests"
ASKER = "dev@northwind.dev"
PRICED = {"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}


async def _org_id() -> str:
    from tranibor_api.db.models import Organization

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        return found.scalar_one()


async def _entry(name: str = "acme/large", **fields: Any) -> str:
    fields.setdefault("enabled", False)
    fields.setdefault("gateway_facts", dict(PRICED))
    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        row = ModelCatalogueRow(org_id=org_id, model_name=name, source="manual", **fields)
        session.add(row)
        await session.flush()
        return row.id


async def _ask(client: AsyncClient, entry: str, project: str = "billing-api", reason: str = "need it") -> Any:
    return await client.post(REQUESTS, json={"entry_id": entry, "project": project, "reason": reason})


async def _all(model: type[Any]) -> list[Any]:
    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model))).scalars())


async def _audit() -> list[tuple[str, dict[str, Any]]]:
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AuditLog).where(AuditLog.action.like("model%")).order_by(AuditLog.ts)
            )
        ).scalars()
        return [(line.action, dict(line.payload)) for line in rows]


async def _notices() -> list[tuple[str, str, str]]:
    """(kind, the address told, the line)."""
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(PersonalNotice.kind, User.email, PersonalNotice.payload)
            .join(User, User.id == PersonalNotice.user_id)
            .order_by(PersonalNotice.kind, User.email)
        )
        return [(kind, email, payload["line"]) for kind, email, payload in rows.all()]


async def test_a_member_asks_and_the_administrators_are_told(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = await _ask(dev, entry)
    assert asked.status_code == 201, asked.text
    body = asked.json()
    assert (body["status"], body["project"], body["model_name"], body["requested_by"], body["reason"]) == (
        "pending",
        "billing-api",
        "acme/large",
        ASKER,
        "need it",
    )
    assert body["decided_by"] is None
    assert "may not be used with internal data" in body["data_warning"], "nobody attested the model (D4)"
    assert await _audit() == [
        ("model.request.created", {"model": "acme/large", "project": "billing-api", "reason": "need it"})
    ]
    told = await _notices()
    assert [(k, who) for k, who, _ in told] == [("model_requested", admin)]
    assert "need it" not in told[0][2] and ASKER not in told[0][2]


async def test_asking_again_answers_with_the_request_waiting(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        first = await _ask(dev, entry)
        again = await _ask(dev, entry, reason="still")
    assert (first.status_code, again.status_code) == (201, 200), again.text
    assert again.json()["id"] == first.json()["id"] and again.json()["reason"] == "need it"
    assert len(await _all(ModelRequestRow)) == 1
    assert len(await _audit()) == 1 and len(await _notices()) == 1


async def test_a_model_the_data_policy_admits_carries_no_warning(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    answer = await _ask(client, await _entry(data_handling_override=dict(ATTESTED)))
    assert answer.status_code == 201 and answer.json()["data_warning"] is None, answer.text


async def test_who_may_ask_and_what_cannot_be_asked_for(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, "reader@northwind.dev", "viewer") as viewer:
        assert (await _ask(viewer, entry)).status_code == 403, "a viewer starts no run"
    async with as_person(client, ASKER, "contributor") as dev:
        assert (await _ask(dev, entry, "nowhere")).status_code == 404
        assert (await _ask(dev, "no-such-entry")).status_code == 404
        assert (await _ask(dev, entry, reason="x" * 501)).status_code == 422
        assert (await _ask(dev, entry, reason="")).status_code == 422
        enabled = await _ask(dev, await _entry("acme/on", enabled=True))
        assert enabled.status_code == 409 and "already enabled" in enabled.json()["detail"]
        unpriced = await _ask(dev, await _entry("acme/unpriced", gateway_facts={}))
        assert unpriced.status_code == 409 and "no price" in unpriced.json()["detail"]
        gone = await _ask(dev, await _entry("acme/gone", missing_since=_now()))
        assert gone.status_code == 409 and "no longer listed" in gone.json()["detail"]
    assert await _all(ModelRequestRow) == [] and await _notices() == []


def _now() -> Any:
    from tranibor_core import utcnow

    return utcnow()


async def test_a_member_s_space_is_not_asked_for(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with session_scope(orgs="*") as session:
        slug = (
            await session.execute(select(Project.slug).where(Project.kind == spaces.PERSONAL))
        ).scalar_one()
    answer = await _ask(client, entry, slug)
    assert answer.status_code == 422, answer.text
    assert "space" in answer.json()["detail"]
    assert await _all(ModelRequestRow) == []


@pytest.mark.parametrize("served", [True, False])
@pytest.mark.parametrize(
    ("state", "said"),
    [("disabled", "is disabled"), ("error", "failed its last test"), ("no_key", "has no key")],
)
def test_a_broken_provider_refuses_direct_or_served(served: bool, state: str, said: str) -> None:
    entry = CatalogueEntry(
        enabled=False, provider_name="openrouter", served_through_gateway=served, provider_state=state
    )
    assert said in str(service.not_requestable("acme/large", entry, "p", missing=False))


def test_requestability_is_one_pure_rule() -> None:
    def why(entry: CatalogueEntry, *, missing: bool = False, data: str | None = None) -> str | None:
        return service.not_requestable("acme/large", entry, "p", missing=missing, data_refusal=data)

    fine = CatalogueEntry(enabled=False)
    assert why(fine) is None
    assert "already enabled" in str(why(CatalogueEntry()))
    assert "already granted" in str(why(CatalogueEntry(enabled=False, granted_projects=("p",))))
    assert "no longer listed" in str(why(fine, missing=True))
    assert "no price" in str(why(CatalogueEntry(enabled=False, priced=False)))
    assert why(fine, data="forbidden data") == "forbidden data"


@pytest.mark.parametrize("served", ["gateway", "direct"])
@pytest.mark.parametrize(
    ("broken", "said"),
    [
        ({"enabled": False}, "is disabled"),
        ({"test_status": "error"}, "failed its last test"),
        (None, "no longer exists"),
    ],
)
async def test_the_library_and_the_request_route_say_the_same_of_a_broken_provider(
    client: AsyncClient, admin: str, project: dict[str, Any], served: str, broken: Any, said: str
) -> None:
    entry = await _entry(provider_name="vendor")
    if broken is not None:
        org_id = await _org_id()
        fields = {"enabled": True, "test_status": "ok", "key_version": 1, "ciphertext": b"x", **broken}
        async with session_scope(orgs="*") as session:
            session.add(
                ModelProviderRow(
                    org_id=org_id, name="vendor", kind="openrouter", served_through=served, **fields
                )
            )
    refused = await _ask(client, entry)
    assert refused.status_code == 409 and said in refused.json()["detail"], refused.text
    listed = await client.get(
        f"{ORG}/models/usable", params={"include": "all", "project": "billing-api", "limit": 200}
    )
    item = next(m for m in listed.json()["items"] if m["model_name"] == "acme/large")
    assert (item["availability"], item["requestable"]) == ("unavailable", False)
    assert item["availability_reason"] == refused.json()["detail"]
    assert await _all(ModelRequestRow) == []


async def test_an_entry_granted_to_the_project_is_not_asked_for_again(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        approved = await client.post(f"{REQUESTS}/{asked['id']}/approve", json={"scope": "project"})
        assert approved.status_code == 200, approved.text
        again = await _ask(dev, entry)
    assert again.status_code == 409 and "already granted" in again.json()["detail"]


async def test_approving_for_the_project_writes_a_grant_and_tells_the_asker(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        url = f"{REQUESTS}/{asked['id']}/approve"
        assert (await dev.post(url, json={"scope": "project"})).status_code == 403
    done = await client.post(url, json={"scope": "project"})
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["status"], body["decision_scope"], body["decided_by"]) == ("approved", "project", admin)
    assert body["decided_at"]
    [grant] = await _all(ModelCatalogueGrantRow)
    assert (grant.entry_id, grant.project_id, grant.request_id) == (entry, project["id"], asked["id"])
    [row] = await _all(ModelCatalogueRow)
    assert row.enabled is False
    assert [a for a, _ in await _audit()] == [
        "model.request.created",
        "model.grant.added",
        "model.request.approved",
    ]
    assert ("model_request_decided", ASKER, "billing-api · acme/large: approved.") in await _notices()


async def test_approving_for_the_organisation_enables_the_entry(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
    done = await client.post(f"{REQUESTS}/{asked['id']}/approve", json={"scope": "organisation"})
    assert done.status_code == 200 and done.json()["decision_scope"] == "organisation", done.text
    [row] = await _all(ModelCatalogueRow)
    assert row.enabled is True and row.updated_by == admin
    assert await _all(ModelCatalogueGrantRow) == []
    assert [a for a, _ in await _audit()] == [
        "model.request.created",
        "models.catalogue.update",
        "model.request.approved",
    ]


async def test_refusing_needs_a_reason_the_audit_keeps_and_the_notice_does_not(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        url = f"{REQUESTS}/{asked['id']}/refuse"
        assert (await dev.post(url, json={"reason": "no"})).status_code == 403
        assert (await client.post(url, json={})).status_code == 422
        done = await client.post(url, json={"reason": "too dear"})
        assert done.status_code == 200, done.text
        assert (done.json()["status"], done.json()["decision_reason"]) == ("refused", "too dear")
        assert (await _ask(dev, entry)).status_code == 201, "a refused model may be asked for again"
    assert (await _audit())[1] == (
        "model.request.refused",
        {"model": "acme/large", "project": "billing-api", "reason": "too dear"},
    )
    assert ("model_request_decided", ASKER, "billing-api · acme/large: refused.") in await _notices()
    assert await _all(ModelCatalogueGrantRow) == []


async def test_only_the_asker_withdraws(client: AsyncClient, admin: str, project: dict[str, Any]) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        url = f"{REQUESTS}/{asked['id']}/withdraw"
        assert (await client.post(url)).status_code == 403, "not even an administrator"
        done = await dev.post(url)
        assert done.status_code == 200 and done.json()["status"] == "withdrawn", done.text
        assert (await dev.post(f"{REQUESTS}/nothing/withdraw")).status_code == 404
    assert (await _audit())[-1][0] == "model.request.withdrawn"


@pytest.mark.parametrize("first", ["approve", "refuse", "withdraw"])
async def test_a_decided_request_is_not_decided_again(
    client: AsyncClient, admin: str, project: dict[str, Any], first: str
) -> None:
    entry = await _entry()
    bodies: dict[str, Any] = {"approve": {"scope": "project"}, "refuse": {"reason": "no"}, "withdraw": None}
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        url = f"{REQUESTS}/{asked['id']}"
        by = {"approve": client, "refuse": client, "withdraw": dev}
        assert (await by[first].post(f"{url}/{first}", json=bodies[first])).status_code == 200
        lines = len(await _audit())
        for verb, body in bodies.items():
            again = await by[verb].post(f"{url}/{verb}", json=body)
            assert again.status_code == 409, (verb, again.text)
    assert len(await _audit()) == lines


@pytest.mark.parametrize(("verb", "body"), [("approve", {"scope": "project"}), ("refuse", {"reason": "n"})])
async def test_a_decision_needs_the_person_s_session(
    client: AsyncClient, app: Any, admin: str, project: dict[str, Any], verb: str, body: dict[str, str]
) -> None:
    entry = await _entry()
    asked = (await _ask(client, entry)).json()
    async with await token_client(app, client) as machine:
        refused = await machine.post(f"{REQUESTS}/{asked['id']}/{verb}", json=body)
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session", refused.text
    [row] = await _all(ModelRequestRow)
    assert row.status == "pending"


async def test_one_s_own_requests_are_everyone_s_and_all_of_them_the_administrator_s(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    first, second = await _entry("acme/one"), await _entry("acme/two")
    mine = (await _ask(client, first)).json()
    async with as_person(client, ASKER, "contributor") as dev:
        theirs = (await _ask(dev, second)).json()
        assert (await dev.get(REQUESTS)).status_code == 403
        own = await dev.get(REQUESTS, params={"mine": "true"})
        assert [r["id"] for r in own.json()["items"]] == [theirs["id"]]
    every = (await client.get(REQUESTS)).json()
    assert [r["id"] for r in every["items"]] == [theirs["id"], mine["id"]], "the newest first"
    page = (await client.get(REQUESTS, params={"limit": 1})).json()
    assert page["meta"]["has_more"] is True
    rest = (await client.get(REQUESTS, params={"limit": 1, "cursor": page["meta"]["next_cursor"]})).json()
    assert [r["id"] for r in rest["items"]] == [mine["id"]]
    await client.post(f"{REQUESTS}/{mine['id']}/refuse", json={"reason": "no"})
    pending = (await client.get(REQUESTS, params={"status": "pending"})).json()["items"]
    assert [r["id"] for r in pending] == [theirs["id"]]
    elsewhere = (await client.get(REQUESTS, params={"project": "nowhere"})).json()["items"]
    assert elsewhere == []


async def test_twenty_requests_wait_and_the_twenty_first_is_refused(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert service.MAX_PENDING_REQUESTS == 20
    entries = [await _entry(f"acme/m{i:02d}") for i in range(21)]
    async with as_person(client, ASKER, "contributor") as dev:
        for entry in entries[:20]:
            assert (await _ask(dev, entry)).status_code == 201
        over = await _ask(dev, entries[20])
        assert over.status_code == 429, over.text
        assert (await _ask(dev, entries[0])).status_code == 200, "asking again is not one more"
    assert (await _ask(client, entries[20])).status_code == 201, "the cap is per person"


async def _secret_project(client: AsyncClient, project: dict[str, Any]) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")
    pinned = await client.put(f"/api/v1/projects/{project['id']}/agents/helper", json={"channel": "stable"})
    assert pinned.status_code == 200, pinned.text


@pytest.mark.parametrize("reaching", ["connector", "floor"])
async def test_in_enforce_a_model_the_project_s_data_forbids_is_not_asked_for(
    client: AsyncClient, admin: str, project: dict[str, Any], vendor: Any, reaching: str
) -> None:
    if reaching == "floor":
        await floor(client, project, "secret")
    else:
        await _secret_project(client, project)
    await policy(client, "enforce")
    answer = await _ask(client, await _entry())
    assert answer.status_code == 409, answer.text
    assert "may not be used with secret data" in answer.json()["detail"]
    assert await _all(ModelRequestRow) == [] and await _notices() == []
    assert await checks() == [], "asking runs nothing: no security event"


@pytest.mark.parametrize("mode", ["report", "off"])
async def test_outside_enforce_the_request_carries_the_warning(
    client: AsyncClient, admin: str, project: dict[str, Any], vendor: Any, mode: str
) -> None:
    await _secret_project(client, project)
    await policy(client, mode)
    answer = await _ask(client, await _entry())
    assert answer.status_code == 201, answer.text
    assert "may not be used with secret data" in answer.json()["data_warning"]


async def test_a_withdrawn_request_closes_the_administrators_notice(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    entry = await _entry()
    async with as_person(client, ASKER, "contributor") as dev:
        asked = (await _ask(dev, entry)).json()
        async with session_scope(orgs="*") as session:
            [notice] = (await session.execute(select(PersonalNotice))).scalars().all()
            user = await session.get_one(User, notice.user_id)
            assert await personal_notices._still_waits(session, notice, user)
        assert (await dev.post(f"{REQUESTS}/{asked['id']}/withdraw")).status_code == 200
    async with session_scope(orgs="*") as session:
        [notice] = (await session.execute(select(PersonalNotice))).scalars().all()
        user = await session.get_one(User, notice.user_id)
        assert not await personal_notices._still_waits(session, notice, user)
