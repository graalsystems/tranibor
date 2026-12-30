"""The organisation's policy for its members' spaces (S105-05, ADR 0348 §6).

Each guard has its test:
- the policy is the organisation's administrator's to read and to set (403 for any other member, and nothing
  is stored); an organisation that never set it reads the defaults; setting it is audited;
- whether a space accepts a search engine that may reuse queries is off by default, the administrator's alone
  to switch, audited, and derived into no space's policy (#4028; what it opens is in
  `test_space_search_reuse`);
- it is derived into every space's own policy (network, memory, the personal runner) when it is set, and into
  a space created afterwards; a host the organisation's ceiling does not allow is refused (`outside_ceiling`);
- who may spend: a member outside its audience gets a refusal, not a rung; the monthly cap counts every line
  of the person's space, whatever installation or automation wrote it (the turn's and the task's refusals
  are in `test_assistant_rights` and `test_assistant_tasks`, the stage's in the orchestrator's
  `test_space_budget`);
- a connector is made available in spaces by the administrator only, audited, and no longer turned on for one
  space's hidden project; the migration moves those rows to the flag.
"""

from __future__ import annotations

import pathlib
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from httpx import AsyncClient
from sqlalchemy import create_engine, select, text
from tranibor_api.config import get_settings
from tranibor_api.schemas.spaces import DEFAULT_SPACE_HOSTS

from .agent_scopes_kit import add_member, as_user

ORG = "/api/v1/orgs/northwind"
POLICY = f"{ORG}/space-policy"
MEMBER = "member@northwind.dev"


async def _space_of(email: str) -> Any:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        session.expunge(space)
        return space


async def _space_policy(space_id: str) -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import active_policy, policy_model

    async with session_scope(orgs="*") as session:
        return policy_model(await active_policy(session, space_id))


async def test_only_the_administrator_reads_and_sets_the_space_policy(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import AuditLog, OrgSpacePolicy
    from tranibor_api.db.session import session_scope

    defaults = await client.get(POLICY)
    assert defaults.status_code == 200, defaults.text
    assert defaults.json() == {
        "audience_groups": ["@members"],
        "month_cap_usd": 50.0,
        "run_cap_usd": None,
        "network": {"allow_domains": list(DEFAULT_SPACE_HOSTS), "deny_domains": []},
        "memory_enabled": True,
        "personal_runner_allowed": True,
        "lent_subscription_allowed": True,
        "search_query_reuse_allowed": False,
        "run_retention_days": 90,
        "discussion_retention_days": None,
        "frozen_retention_days": 30,
    }

    await add_member(client, MEMBER, "project_owner")
    await as_user(client, MEMBER)
    assert (await client.get(POLICY)).status_code == 403
    refused = await client.put(POLICY, json={"month_cap_usd": 1})
    assert refused.status_code == 403, refused.text
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(OrgSpacePolicy))).first() is None

    await as_user(client, admin)
    # A PUT replaces the policy whole: an absent field takes its default.
    put = await client.put(POLICY, json={"month_cap_usd": 20, "audience_groups": ["finance"]})
    assert put.status_code == 200, put.text
    read = (await client.get(POLICY)).json()
    assert (read["month_cap_usd"], read["audience_groups"], read["run_retention_days"]) == (
        20,
        ["finance"],
        90,
    )
    assert (await client.put(POLICY, json={"month_cap_usd": None})).json()["audience_groups"] == ["@members"]
    assert (await client.get(POLICY)).json()["month_cap_usd"] is None, "null is no cap"
    async with session_scope(orgs="*") as session:
        audited = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "space_policy.update")))
            .scalars()
            .all()
        )
    assert len(audited) == 2 and audited[0].payload["month_cap_usd"] == 20
    assert (await client.put(POLICY, json={"surprise": 1})).status_code == 422


async def test_only_the_administrator_accepts_query_reuse_in_spaces_and_it_is_audited(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import AuditLog, OrgSpacePolicy, PolicyDef
    from tranibor_api.db.session import session_scope

    await add_member(client, MEMBER, "project_owner")
    space = await _space_of(MEMBER)
    await as_user(client, MEMBER)
    refused = await client.put(POLICY, json={"search_query_reuse_allowed": True})
    assert refused.status_code == 403, refused.text
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(OrgSpacePolicy))).first() is None

    await as_user(client, admin)
    assert (await client.put(POLICY, json={"search_query_reuse_allowed": "yes please"})).status_code == 422
    assert (await client.put(POLICY, json={})).json()["search_query_reuse_allowed"] is False

    async def versions() -> int:
        async with session_scope(orgs="*") as session:
            rows = await session.execute(select(PolicyDef).where(PolicyDef.project_id == space.id))
            return len(rows.scalars().all())

    before = await versions()
    put = await client.put(POLICY, json={"search_query_reuse_allowed": True})
    assert put.status_code == 200 and put.json()["search_query_reuse_allowed"] is True, put.text
    assert (await client.get(POLICY)).json()["search_query_reuse_allowed"] is True
    # Read where a search is judged, never written into a space's own policy.
    assert await versions() == before
    assert (await _space_policy(space.id)).web_search.allow_query_reuse is False
    async with session_scope(orgs="*") as session:
        audited = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "space_policy.update")))
            .scalars()
            .all()
        )
    assert sorted(entry.payload["search_query_reuse_allowed"] for entry in audited) == [False, True]
    assert {entry.target_type for entry in audited} == {"organization"}

    # Replaced whole: a later PUT that does not name it switches it off again.
    assert (await client.put(POLICY, json={"month_cap_usd": 5})).json()["search_query_reuse_allowed"] is False


async def test_the_policy_is_derived_into_every_space_and_into_a_new_one(
    client: AsyncClient, admin: str
) -> None:
    await add_member(client, MEMBER, "viewer")
    await add_member(client, "late@northwind.dev", "viewer")
    space = await _space_of(MEMBER)
    before = await _space_policy(space.id)
    assert before.sandbox.network.allow_domains == list(DEFAULT_SPACE_HOSTS) and before.memory.enabled is True

    body = {
        "network": {"allow_domains": ["example.com"], "deny_domains": ["evil.example.com"]},
        "memory_enabled": False,
        "personal_runner_allowed": False,
    }
    assert (await client.put(POLICY, json=body)).status_code == 200
    derived = await _space_policy(space.id)
    assert derived.sandbox.network.allow_domains == ["example.com"]
    assert derived.sandbox.network.deny_domains == ["evil.example.com"]
    assert derived.memory.enabled is False
    assert derived.sandbox.personal_runner.placement == "never"
    assert derived.sandbox.personal_runner.credential == ["gateway"]
    # Everything else is the space's own: its budgets and the rest of its sandbox did not move.
    assert derived.budgets == before.budgets and derived.sandbox.runtime == before.sandbox.runtime

    # A space created afterwards is born with it.
    late = await _space_of("late@northwind.dev")
    assert (await _space_policy(late.id)).sandbox.network.allow_domains == ["example.com"]

    # Setting the same policy again writes no new version.
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async def versions() -> int:
        async with session_scope(orgs="*") as session:
            return len(
                (await session.execute(select(PolicyDef).where(PolicyDef.project_id == space.id))).all()
            )

    count = await versions()
    assert (await client.put(POLICY, json=body)).status_code == 200
    assert await versions() == count


async def test_a_team_project_s_policy_is_not_derived(client: AsyncClient, admin: str) -> None:
    from tranibor_api.services.space_policy import derive_into

    from .agent_scopes_kit import make_project

    project = await make_project(client, "billing-api")
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        assert await derive_into(session, row) is None


async def test_a_host_outside_the_organisation_s_ceiling_is_refused(client: AsyncClient, admin: str) -> None:
    ceiling = await client.put(
        f"{ORG}/policy-ceiling", json={"ceiling": {"network": {"allow_domains": ["example.com"]}}}
    )
    assert ceiling.status_code == 200, ceiling.text
    outside = await client.put(POLICY, json={"network": {"allow_domains": ["other.org"]}})
    assert outside.status_code == 422, outside.text
    assert outside.json()["code"] == "outside_ceiling" and "other.org" in outside.json()["detail"]
    assert (await client.get(POLICY)).json()["network"]["allow_domains"] == list(DEFAULT_SPACE_HOSTS), (
        "nothing was stored"
    )
    inside = await client.put(POLICY, json={"network": {"allow_domains": ["api.example.com"]}})
    assert inside.status_code == 200, inside.text
    malformed = await client.put(POLICY, json={"network": {"allow_domains": ["https://example.com/x"]}})
    assert malformed.status_code == 422


async def test_a_member_outside_the_audience_may_not_spend_and_the_month_counts_the_whole_space(
    client: AsyncClient, admin: str
) -> None:
    """The rungs `reserve_budget` and the stage add: a refusal outside the audience; inside, the month counts
    every line of the space, a discussion's, a task's and an automation's alike."""
    from tranibor_api.db.models import CostLedger, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.space_policy import SPACE_MONTH, spend_rungs
    from tranibor_core import utcnow

    await add_member(client, MEMBER, "viewer")
    space = await _space_of(MEMBER)
    await as_user(client, admin)
    assert (
        await client.put(POLICY, json={"audience_groups": ["finance"], "month_cap_usd": 5})
    ).status_code == 200
    async with session_scope(orgs="*") as session:
        _, refusal = await spend_rungs(session, space)
        assert refusal is not None and "finance" in refusal
        user = (await session.execute(select(User).where(User.email == MEMBER))).scalar_one()
        user.groups = ["finance"]
        # A discussion's turn and an automation's run, both booked in the space.
        session.add(CostLedger(project_id=space.id, user_id=user.id, kind="model", cost_usd=1.5, ts=utcnow()))
        session.add(CostLedger(project_id=space.id, kind="tool", cost_usd=1.5, ts=utcnow()))
    async with session_scope(orgs="*") as session:
        left, refusal = await spend_rungs(session, space)
    assert refusal is None and left[SPACE_MONTH] == pytest.approx(2.0)


async def test_a_connector_is_made_available_in_spaces_by_the_administrator_only(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import AuditLog, Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        session.add(
            OrgConnector(
                org_id=org_id,
                name="feed",
                kind="mcp",
                type="mcp",
                config={"url": "https://feed.test/mcp"},
                availability="selected_projects",
            )
        )
    read = (await client.get(f"{ORG}/connectors/feed")).json()
    assert read["available_in_spaces"] is False
    made = await client.patch(f"{ORG}/connectors/feed", json={"available_in_spaces": True})
    assert made.status_code == 200 and made.json()["available_in_spaces"] is True, made.text
    async with session_scope(orgs="*") as session:
        (entry,) = (
            await session.execute(select(AuditLog).where(AuditLog.action == "org.connector.spaces"))
        ).scalars()
        assert entry.payload["available_in_spaces"] is True

    await add_member(client, MEMBER, "project_owner")
    await as_user(client, MEMBER)
    refused = await client.patch(f"{ORG}/connectors/feed", json={"available_in_spaces": False})
    assert refused.status_code == 403, refused.text

    # Nobody turns it on for one space's hidden project any more: the flag decides.
    space = await _space_of(MEMBER)
    turned = await client.put(f"/api/v1/projects/{space.id}/org-connectors/feed/enablement")
    assert turned.status_code in {404, 409}, turned.text


# ── the migration ──

API = pathlib.Path(__file__).resolve().parents[1]
BEFORE = "3e9b7a1d5c42"
AFTER = "7b3e5d1a9c60"
NOW = "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP"


def _config(url: str) -> Config:
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def test_the_migration_moves_a_space_s_connector_rows_to_the_flag(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A connector turned on for a member's space becomes available in spaces, and the space's rows go; a
    team project's rows stay. The downgrade gives the spaces their rows back."""
    database = tmp_path / "migrated.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    project = (
        "INSERT INTO projects (id, org_id, slug, name, config, status, provision_state, workflow_routing, "
        "routing_hints, kind, owner_user_id, created_at, updated_at) "
        f"VALUES (:id, 'o', :slug, :slug, '{{}}', 'active', '{{}}', '[]', '[]', :kind, :owner, {NOW})"
    )
    try:
        command.upgrade(_config(url), BEFORE)
        engine = create_engine(url)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO organizations (id, slug, name, settings, created_at, updated_at) "
                    f"VALUES ('o', 'o', 'O', '{{}}', {NOW})"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO users (id, email, display_name, is_service, groups, created_at, updated_at) "
                    f"VALUES ('u', 'u@o.test', 'U', false, '[]', {NOW})"
                )
            )
            connection.execute(
                text(project), {"id": "space", "slug": "personal-x", "kind": "personal", "owner": "u"}
            )
            connection.execute(
                text(project), {"id": "team", "slug": "team", "kind": "standard", "owner": None}
            )
            for connector in ("in-space", "in-team"):
                connection.execute(
                    text(
                        "INSERT INTO org_connectors (id, org_id, name, kind, type, config, status, "
                        "availability, created_at, updated_at) "
                        f"VALUES (:id, 'o', :id, 'mcp', 'mcp', '{{}}', 'unknown', 'selected_projects', {NOW})"
                    ),
                    {"id": connector},
                )
            for row, connector, project_id in (("r1", "in-space", "space"), ("r2", "in-team", "team")):
                connection.execute(
                    text(
                        "INSERT INTO org_connector_projects "
                        "(id, org_id, connector_id, project_id, created_at, updated_at) "
                        f"VALUES (:id, 'o', :connector, :project, {NOW})"
                    ),
                    {"id": row, "connector": connector, "project": project_id},
                )
        command.upgrade(_config(url), AFTER)
        with engine.connect() as connection:
            flags = dict(connection.execute(text("SELECT id, available_in_spaces FROM org_connectors")).all())
            rows = sorted(connection.execute(text("SELECT id FROM org_connector_projects")).scalars())
            policies = connection.execute(text("SELECT count(*) FROM org_space_policies")).scalar_one()
        command.downgrade(_config(url), BEFORE)
        with engine.connect() as connection:
            restored = sorted(
                tuple(r)
                for r in connection.execute(
                    text("SELECT connector_id, project_id FROM org_connector_projects")
                )
            )
        command.upgrade(_config(url), "head")
    finally:
        get_settings.cache_clear()

    assert {k: bool(v) for k, v in flags.items()} == {"in-space": True, "in-team": False}
    assert rows == ["r2"] and policies == 0
    assert restored == [("in-space", "space"), ("in-team", "team")]


def test_a_space_reaches_by_default_what_any_new_project_reaches() -> None:
    """The space policy's default hosts are the default project policy's: a space made under a policy nobody
    set keeps the network a member's space had before ADR 0348, and a new preset host reaches spaces too."""
    from tranibor_api.services.definitions import DEFAULT_POLICY_PRESET
    from tranibor_core.policy import load_preset

    preset = load_preset(DEFAULT_POLICY_PRESET).sandbox.network
    assert list(DEFAULT_SPACE_HOSTS) == list(preset.allow_domains)
    assert not preset.deny_domains
