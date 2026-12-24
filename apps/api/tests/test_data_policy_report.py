# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

"""The report of what the data policy would refuse (S106-15, ADR 0351 §10).

It is read before a mode is chosen, so it answers in every mode, `off` included; an agent's row is `refused`
only in `enforce`; a use that is not an agent's is `would_refuse` in every mode and never `refused`; it
writes nothing and records no event; it is the administrator's.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import event, func, select
from tranibor_api.config import get_settings
from tranibor_api.services import data_policy_report

from .conftest import login
from .kits.data_reach import ATTESTED, ORG, agent, attest, checks, connect, floor, policy, vendor  # noqa: F401
from .kits.knowledge import create_base

REPORT = f"{ORG}/data-policy/report"
USAGES = {"embed", "decide", "distill", "route", "eval"}


async def _project(client: AsyncClient, slug: str) -> dict[str, Any]:
    made = await client.post(
        f"{ORG}/projects", json={"slug": slug, "name": slug, "config": {"slug": slug, "org": "northwind"}}
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _pin(client: AsyncClient, project: dict[str, Any], slug: str) -> None:
    done = await client.put(f"/api/v1/projects/{project['id']}/agents/{slug}", json={"channel": "stable"})
    assert done.status_code == 200, done.text


async def _agent_with_model(client: AsyncClient, slug: str, model: str, connector: str | None = None) -> None:
    spec: dict[str, Any] = {"instructions": "Be brief.", "runtime": {"kind": "prompt"}, "model": model}
    if connector:
        spec["mcp_servers"] = [{"connector": connector, "tools": ["*"]}]
    made = await client.post(f"{ORG}/agents", json={"slug": slug, "display_name": slug.title(), "spec": spec})
    assert made.status_code == 201, made.text


async def _rows(client: AsyncClient, **match: Any) -> list[dict[str, Any]]:
    got = await client.get(REPORT)
    assert got.status_code == 200, got.text
    return [r for r in got.json()["rows"] if all(r[k] == v for k, v in match.items())]


@pytest.fixture
async def three(client: AsyncClient, project: dict[str, Any], vendor: Any) -> dict[str, dict[str, Any]]:
    """(a) a project whose agent reaches a `secret` connector on a model nobody attested; (b) one whose agent
    runs an attested model; (c) a project with a floor and no agent."""
    await connect(client, "hr-suite", data_class="secret")
    await _agent_with_model(client, "payroll", "acme/unknown", connector="hr-suite")
    await _agent_with_model(client, "writer", "acme/attested")
    await attest("acme/attested", ATTESTED)
    await _pin(client, project, "payroll")
    other = await _project(client, "docs-site")
    await _pin(client, other, "writer")
    bare = await _project(client, "bare")
    await floor(client, bare, "secret")
    return {"a": project, "b": other, "c": bare}


@pytest.mark.parametrize(
    ("mode", "verdict"), [("off", "would_refuse"), ("report", "would_refuse"), ("enforce", "refused")]
)
async def test_an_agent_that_reaches_secret_on_an_unattested_model_is_judged_in_every_mode(
    client: AsyncClient, three: Any, mode: str, verdict: str
) -> None:
    await policy(client, mode)
    (row,) = await _rows(client, subject="Payroll")
    assert row["verdict"] == verdict
    assert (row["subject_kind"], row["project"], row["data_class"]) == ("agent", "billing-api", "secret")
    assert row["raised_by"] == "the connector `hr-suite`" and row["model"] == "acme/unknown"
    for fragment in ("`acme/unknown`", "secret", "the connector `hr-suite`"):
        assert fragment in row["message"], row["message"]
    assert (await client.get(REPORT)).json()["mode"] == mode


async def test_an_attested_model_is_allowed_and_says_so(client: AsyncClient, three: Any) -> None:
    await policy(client, "enforce")
    (row,) = await _rows(client, subject="Writer")
    assert row["verdict"] == "allowed" and row["project"] == "docs-site"
    assert row["data_class"] == "internal" and row["raised_by"] is None
    assert "acme/attested" in row["message"]


async def test_a_project_with_no_agent_is_one_row_at_its_floor(client: AsyncClient, three: Any) -> None:
    (row,) = await _rows(client, project="bare")
    assert row["subject_kind"] == "project" and row["subject"] == "bare"
    assert (row["data_class"], row["verdict"]) == ("secret", "allowed")
    assert row["raised_by"] == "the project's minimum data class"
    assert row["model"] is None, "no model is not a model named by an empty string"


async def test_a_cut_report_says_so(client: AsyncClient, three: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    whole = (await client.get(REPORT)).json()
    assert whole["truncated"] is False
    monkeypatch.setattr(data_policy_report, "MAX_ROWS", len(whole["rows"]) - 1)
    cut = (await client.get(REPORT)).json()
    assert cut["truncated"] is True and len(cut["rows"]) == len(whole["rows"]) - 1


@pytest.mark.parametrize("mode", ["off", "report", "enforce"])
async def test_a_use_outside_an_agent_is_reported_and_never_refused(
    client: AsyncClient, three: Any, mode: str
) -> None:
    await create_base(client, "board-minutes", restricted=True)
    await policy(client, mode)
    usages = {r["subject"]: r for r in await _rows(client, subject_kind="usage")}
    assert set(usages) == USAGES
    for usage, row in usages.items():
        assert row["verdict"] == "would_refuse" and row["project"] is None, (usage, row)
        assert row["message"].endswith("This usage is reported, not refused.")
    # What reads knowledge sees its highest class, and names the base; the others see the default.
    for usage in ("embed", "distill"):
        assert usages[usage]["data_class"] == "secret"
        assert usages[usage]["raised_by"] == "the restricted knowledge base `board-minutes`"
    for usage in ("decide", "route", "eval"):
        assert usages[usage]["data_class"] == "internal" and usages[usage]["raised_by"] is None


async def test_the_rows_are_sorted_refusals_first_then_project_then_subject(
    client: AsyncClient, three: Any
) -> None:
    rows = (await client.get(REPORT)).json()["rows"]
    verdicts = [r["verdict"] == "allowed" for r in rows]
    assert verdicts == sorted(verdicts), "refusals come first"
    refused = [r for r in rows if r["verdict"] != "allowed"]
    assert refused[0]["project"] == "billing-api" and refused[0]["subject"] == "Payroll"
    allowed = [(r["project"] or "~", r["subject"]) for r in rows if r["verdict"] == "allowed"]
    assert allowed == sorted(allowed)


async def test_an_agent_that_follows_the_size_profile_has_one_row_per_distinct_model(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await agent(client, "sized")
    await _pin(client, project, "sized")
    models = sorted(r["model"] for r in await _rows(client, subject="sized"))
    assert models == ["platform/standard", "platform/strong"], "S and M share a tier, L and XL another"


async def test_another_organisations_projects_never_appear(client: AsyncClient, three: Any) -> None:
    from tranibor_api import edition
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    edition.declare(edition.ENTERPRISE, features=frozenset({"multi-org"}))
    try:
        async with session_scope(orgs="*") as session:
            session.add(Organization(slug="elsewhere", name="Elsewhere"))
        rows = (await client.get(REPORT)).json()["rows"]
        assert {r["project"] for r in rows} <= {None, "billing-api", "docs-site", "bare"}
        assert (await client.get("/api/v1/orgs/elsewhere/data-policy/report")).status_code in {403, 404}
    finally:
        edition.declare(edition.COMMUNITY)


async def test_an_archived_project_is_left_out(client: AsyncClient, three: Any) -> None:
    assert (await client.delete(f"/api/v1/projects/{three['b']['id']}")).status_code == 204
    assert await _rows(client, project="docs-site") == []
    assert await _rows(client, project="billing-api") != []


async def test_a_plain_member_is_refused(client: AsyncClient, admin: str) -> None:
    member = await client.post(f"{ORG}/members", json={"email": "po@northwind.dev", "role": "project_owner"})
    assert member.status_code in {200, 201}
    await login(client, "po@northwind.dev")
    assert (await client.get(REPORT)).status_code == 403


async def test_a_report_writes_nothing_and_records_no_event(client: AsyncClient, three: Any) -> None:
    from tranibor_api.db.models import AuditLog, Event
    from tranibor_api.db.session import session_scope

    await policy(client, "enforce")

    async def counts() -> tuple[int, int]:
        async with session_scope(orgs="*") as session:
            return (
                (await session.execute(select(func.count()).select_from(Event))).scalar_one(),
                (await session.execute(select(func.count()).select_from(AuditLog))).scalar_one(),
            )

    before = await counts()
    assert (await client.get(REPORT)).status_code == 200
    assert await counts() == before
    assert await checks() == [], "the check's event is the run's, not the report's"


async def _statements(client: AsyncClient) -> list[str]:
    from tranibor_api.db.session import get_engine

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        assert (await client.get(REPORT)).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", count)
    return seen


async def test_the_catalogue_is_read_once_however_many_projects_there_are(
    client: AsyncClient, three: Any
) -> None:
    """A first version reads each agent on its own (N+1) but never the catalogue again: its reads are the
    same with three projects as with seven, and the cost of one more agent is a handful of statements."""
    small = await _statements(client)
    for n in range(4):
        extra = await _project(client, f"extra-{n}")
        await _pin(client, extra, "writer")
    large = await _statements(client)
    reads = [len([s for s in seen if "FROM model_catalogue" in s]) for seen in (small, large)]
    assert reads[0] == reads[1], reads
    assert (len(large) - len(small)) / 4 <= 10, f"{len(small)} statements for 3 projects, {len(large)} for 7"


async def test_a_members_space_and_their_own_base_are_never_in_the_report(
    client: AsyncClient, three: Any
) -> None:
    """A member's space (always there) and a person's base are that person's (ADRs 0348 §3 and 0237):
    the administrator's report neither lists the space, its floor or its agents, nor names the base."""
    from tranibor_api.db.models import KnowledgeBase, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import PERSONAL_PREFIX, space_of

    added = await client.post(f"{ORG}/members", json={"email": "po@northwind.dev", "role": "project_owner"})
    assert added.status_code in {200, 201}, added.text
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == "po@northwind.dev"))).scalar_one()
        space = await space_of(session, organisation, user)
        space.config = {**space.config, "data_class": "secret"}
        for slug, kind, owner in (("po-notes", "personal", None), ("po-space-base", "standard", space.slug)):
            session.add(
                KnowledgeBase(
                    org_id=organisation.id,
                    slug=slug,
                    name=slug,
                    kind=kind,
                    owner_project=owner,
                    restricted=True,
                )
            )
    rows = (await client.get(REPORT)).json()["rows"]
    assert rows, "the organisation's own projects are still reported"
    assert not [r for r in rows if (r["project"] or "").startswith(PERSONAL_PREFIX)]
    named = " ".join(f"{r['raised_by']} {r['message']}" for r in rows)
    assert "po-notes" not in named and "po-space-base" not in named
    # Nothing else raises the usages that read knowledge: they stay at the organisation's default.
    for row in rows:
        if row["subject_kind"] == "usage":
            assert row["raised_by"] is None, row


async def test_a_reranking_model_is_a_row_once_named_and_its_verdict_is_what_a_search_does(
    client: AsyncClient, three: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await policy(client, "off")
    assert await _rows(client, subject="rerank") == [], "no model is named: nothing to judge"
    monkeypatch.setattr(get_settings(), "knowledge_rerank_model", "acme/unknown")
    (row,) = await _rows(client, subject="rerank")
    assert (row["subject_kind"], row["model"], row["verdict"]) == ("usage", "acme/unknown", "refused")
    assert row["message"].endswith(data_policy_report.REFUSED_ALONE)
    monkeypatch.setattr(get_settings(), "knowledge_rerank_model", "acme/attested")
    assert [r["verdict"] for r in await _rows(client, subject="rerank")] == ["allowed"]
