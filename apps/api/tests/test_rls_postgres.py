"""Does PostgreSQL RLS REALLY isolate one organisation from another?

Never exercised before 2026-09-24: the whole suite ran on SQLite, where the policy does not
exist, and the policy itself was fail-open. This test runs only against a real PostgreSQL
(`TRANIBOR_TEST_DATABASE_URL`): the CI starts one, locally `docs/development.md` says how.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import and_, delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from .conftest import login, without_postgres

pytestmark = without_postgres


@pytest.fixture
async def two_organisations(pg_app: Any) -> dict[str, str]:
    """`a` and `b`, each with a `billing-api` project and a work item."""
    from tranibor_api.db.models import Organization, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import ensure_defaults

    ids: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug.upper())
            session.add(org)
            await session.flush()
            project_row = Project(
                org_id=org.id,
                slug="billing-api",
                name="Billing",
                status="active",
                config={"slug": "billing-api", "org": slug},
            )
            session.add(project_row)
            await session.flush()
            await ensure_defaults(session, project_row)
            session.add(
                WorkItem(project_id=project_row.id, tracker_key=f"{slug}-1", title="T", state="ready")
            )
            ids[slug] = project_row.id
    return ids


async def test_a_session_without_an_organisation_sees_nothing(two_organisations: dict[str, str]) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:  # no scope: it was the omission that opened everything
        assert (await session.execute(select(Project))).scalars().all() == []
        assert (await session.execute(select(WorkItem))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        projects = (await session.execute(select(Project))).scalars().all()
        assert [p.id for p in projects] == [two_organisations["a"]]
        work_items = (await session.execute(select(WorkItem.tracker_key))).scalars().all()
        assert work_items == ["a-1"]
        # even by identifier: the row of the other organisation does not exist for this session
        assert await session.get(Project, two_organisations["b"]) is None
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(Project))).scalars().all()) == 2


async def test_through_the_api_a_member_of_a_does_not_see_b(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """The principal bounds the session: the project of `b` does not exist for a member of `a` (404)."""
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "dev@a.test")  # developer of `a` only (OIDC_DEFAULT_ORG=a)
        me = (await client.get("/api/v1/me")).json()
        assert {m["org"] for m in me["memberships"]} == {"a"}

        assert (await client.get(f"/api/v1/projects/{two_organisations['a']}")).status_code == 200
        assert (await client.get(f"/api/v1/projects/{two_organisations['b']}")).status_code == 404
        assert (await client.get("/api/v1/projects/b:billing-api")).status_code == 404
        listing = (await client.get("/api/v1/orgs/a/projects")).json()
        assert [p["slug"] for p in listing["items"]] == ["billing-api"]


async def test_an_administrator_creates_a_project_in_their_organisation(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """The INSERT passes the policy (judged on `org_id`, not on a sub-select that does not see the row)."""
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        created = await client.post(
            "/api/v1/orgs/a/projects",
            json={"slug": "fresh", "name": "Fresh", "config": {"slug": "fresh", "org": "a"}},
        )
        assert created.status_code == 201, created.text
        assert (
            await client.post(
                "/api/v1/orgs/b/projects",
                json={"slug": "intruder", "name": "Intruder", "config": {"slug": "intruder", "org": "b"}},
            )
        ).status_code in {403, 404}  # 404 under the identity RLS: `b` is invisible


async def test_a_run_token_sees_its_run_whatever_the_organisation(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    async with session_scope(orgs="*") as session:
        item = (await session.execute(select(WorkItem).where(WorkItem.tracker_key == "b-1"))).scalar_one()
        run = Run(
            id="b-1-t-implement-1",
            work_item_id=item.id,
            project_id=two_organisations["b"],
            transition_id="t-implement",
            stage_role="implement",
            attempt=1,
            actor="agent",
            backend="claude-code",
            model="platform/standard",
            status="running",
            stage_input={"schema": "choregos/StageInput/v1"},
        )
        session.add(run)
    run_token = mint_run_token(
        "b-1-t-implement-1", project_slug="billing-api", work_item_key="b-1", ttl_minutes=5
    )
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        response = await client.get(
            "/api/v1/internal/runs/b-1-t-implement-1/ticket", headers={"Authorization": f"Bearer {run_token}"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["key"] == "b-1"


@pytest.fixture
async def three_traces(two_organisations: dict[str, str]) -> dict[str, str]:
    """A trace for `a`, one for `b`, one for the platform (no organisation)."""
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    ids: dict[str, str] = {}
    async with session_scope(orgs="*") as session:
        orgs = {org.slug: org.id for org in (await session.execute(select(Organization))).scalars().all()}
        for slug in ("a", "b"):
            trace = AuditLog(
                actor_id=f"u-{slug}",
                actor_kind="user",
                org_id=orgs[slug],
                action="project.update",
                target_type="project",
                target_id=two_organisations[slug],
                payload={},
                ts=utcnow(),
            )
            session.add(trace)
            await session.flush()
            ids[slug] = trace.id
        platform = AuditLog(
            actor_id="u-a",
            actor_kind="user",
            org_id=None,
            action="auth.login",
            target_type="user",
            target_id="u-a",
            payload={},
            ts=utcnow(),
        )
        session.add(platform)
        await session.flush()
        ids["platform"] = platform.id
    return ids


async def test_the_audit_trace_of_an_organisation_is_invisible_to_the_other(
    pg_app: Any, three_traces: dict[str, str]
) -> None:
    """`audit_log` was the last mutation table outside RLS, and without an organisation column."""
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=["a"]) as session:
        seen = (await session.execute(select(AuditLog.id))).scalars().all()
        assert seen == [three_traces["a"]], "a session bounded to `a` sees something other than `a`"
    async with session_scope() as session:  # no scope: the omission must open nothing
        assert (await session.execute(select(AuditLog))).scalars().all() == []
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(AuditLog))).scalars().all()) == 3


async def test_through_the_api_member_of_both_but_audit_read_in_only_one(
    pg_app: Any, three_traces: dict[str, str]
) -> None:
    """The case RLS alone does NOT cover, and the one that leaked.

    A principal who is a member of `a` **and** of `b` has a session bounded to both: the policy
    therefore lets the traces of both through. Only the route can tell "member of `b`" from
    "allowed to read the audit of `b`". Before 2026-09-26 it told nothing apart: `GET /audit`
    returned `select(AuditLog)` without any `where`, and `audit:read` in one organisation gave the
    audit of all the others.

    Removing the filter of `routers/admin.py` turns this test red, and this test alone.
    """
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")  # ORG_ADMIN of `a`, hence `audit:read` on `a`
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == "admin@a.test"))).scalar_one()
            org_b = (await session.execute(select(Organization).where(Organization.slug == "b"))).scalar_one()
            # a mere reader at `b`: the session will see it, the permission will not
            session.add(Membership(user_id=user.id, org_id=org_b.id, project_id=None, role="viewer"))

        me = (await client.get("/api/v1/me")).json()
        assert {m["org"] for m in me["memberships"]} == {"a", "b"}, "the principal must carry both"

        page = await client.get("/api/v1/audit")
        assert page.status_code == 200, page.text
        ids = {line["id"] for line in page.json()["items"]}
        assert three_traces["b"] not in ids, "the audit of `b` leaks to a mere reader of `b`"
        assert three_traces["platform"] not in ids, "a platform event leaks"
        assert three_traces["a"] in ids, "the audit of `a` must stay readable by its administrator"


async def test_one_entry_of_b_is_404_to_a_mere_reader_of_b(pg_app: Any, three_traces: dict[str, str]) -> None:
    """`GET /audit/{id}` has the list's scope (ADR 0276): the trace of `b` is a 404, not a 403, to a member of
    `b` without `audit:read` there, and so is a platform entry. Their own organisation's is 200."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == "admin@a.test"))).scalar_one()
            org_b = (await session.execute(select(Organization).where(Organization.slug == "b"))).scalar_one()
            session.add(Membership(user_id=user.id, org_id=org_b.id, project_id=None, role="viewer"))

        assert (await client.get(f"/api/v1/audit/{three_traces['b']}")).status_code == 404
        assert (await client.get(f"/api/v1/audit/{three_traces['platform']}")).status_code == 404
        mine = await client.get(f"/api/v1/audit/{three_traces['a']}")
        assert mine.status_code == 200, mine.text
        assert mine.json()["org"] == "a"


# ─────────── what attaches to a project: run events, deployments, keys ───────────


@pytest.fixture
async def attached(two_organisations: dict[str, str]) -> None:
    """For each organisation: a run and its event, a release and its deployment, a key."""
    from tranibor_api.db.base import utcnow
    from tranibor_api.db.models import Deployment, GatewayKeyRow, Release, Run, RunEvent, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug, project_row in two_organisations.items():
            (work_item,) = (
                await session.execute(select(WorkItem).where(WorkItem.project_id == project_row))
            ).scalars()
            session.add(
                Run(
                    id=f"run-{slug}",
                    work_item_id=work_item.id,
                    project_id=project_row,
                    stage_role="implement",
                )
            )
            release = Release(project_id=project_row, env="prod")
            session.add(release)
            await session.flush()
            session.add(RunEvent(run_id=f"run-{slug}", seq=1, type="agent/message", payload={}, ts=utcnow()))
            session.add(Deployment(release_id=release.id, env="prod", status="succeeded"))
            session.add(GatewayKeyRow(key_id=f"key-{slug}", run_id=f"run-{slug}", project_id=project_row))


async def test_the_attached_tables_show_only_the_organisation_of_the_session(attached: None) -> None:
    from tranibor_api.db.models import Deployment, GatewayKeyRow, Release, RunEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(RunEvent.run_id))).scalars().all() == ["run-a"]
        assert (await session.execute(select(GatewayKeyRow.key_id))).scalars().all() == ["key-a"]
        deployments = (
            (
                await session.execute(
                    select(Release.project_id).join(Deployment, Deployment.release_id == Release.id)
                )
            )
            .scalars()
            .all()
        )
        assert len(deployments) == 1
        assert len((await session.execute(select(Deployment))).scalars().all()) == 1
    async with session_scope() as session:
        for model in (RunEvent, Deployment, GatewayKeyRow):
            assert (await session.execute(select(model))).scalars().all() == [], model.__tablename__
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(RunEvent))).scalars().all()) == 2


async def test_a_session_of_a_cannot_write_an_event_on_the_run_of_b(attached: None) -> None:
    """`USING` serves as `WITH CHECK` for the INSERT: a row is not attributed to the other organisation."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.base import utcnow
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            session.add(RunEvent(run_id="run-b", seq=2, type="agent/message", payload={}, ts=utcnow()))


#: The tables OUTSIDE RLS, and why. Every other table must be under forced RLS: a table
#: added tomorrow without a policy turns `test_every_table_is_under_rls_or_exempted` red.
EXEMPTED = {
    "alembic_version": "Alembic table",
}


async def test_named_memories_and_their_facts_are_invisible_across_organisations(
    two_organisations: dict[str, str],
) -> None:
    """S40-11: `memory_stores` and the facts of a global memory (no project) are under forced RLS, keyed on
    the organisation; a project fact is keyed the same way since `memory_facts.org_id`."""
    from tranibor_api.db.models import MemoryFact, MemoryStore, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        orgs = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug, org_id in orgs.items():
            store = MemoryStore(
                org_id=org_id,
                slug="lessons",
                display_name=f"{slug} lessons",
                scope="global",
                owner_key="org",
                reach="org",
                projects=[],
                status="active",
            )
            session.add(store)
            await session.flush()
            for project_id, memory_store_id, subject in (
                (None, store.id, f"{slug}-global"),
                (two_organisations[slug], None, f"{slug}-project"),
            ):
                session.add(
                    MemoryFact(
                        org_id=org_id,
                        project_id=project_id,
                        memory_store_id=memory_store_id,
                        kind="decision",
                        subject=subject,
                        content="c",
                    )
                )
    async with session_scope() as session:  # no scope: nothing
        assert (await session.execute(select(MemoryStore))).scalars().all() == []
        assert (await session.execute(select(MemoryFact))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        assert [s.display_name for s in (await session.execute(select(MemoryStore))).scalars()] == [
            "a lessons"
        ]
        subjects = sorted((await session.execute(select(MemoryFact.subject))).scalars())
        assert subjects == ["a-global", "a-project"]
    async with session_scope(orgs=["b"]) as session:
        assert sorted((await session.execute(select(MemoryFact.subject))).scalars()) == [
            "b-global",
            "b-project",
        ]
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(MemoryStore))).scalars().all()) == 2


async def test_a_renamed_organisation_is_still_seen_and_its_old_slug_still_scopes(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """RLS compares CURRENT slugs. After `a` becomes `z`: the new slug sees the rows, and a scope built
    from the OLD slug (a workflow payload written before the rename) is resolved to the new one instead
    of seeing nothing (ADR 0090). An alias never leaks another organisation's rows."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.org_aliases import current_slug, keep_old_slug
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        org.slug = "z"
        await keep_old_slug(session, org, "a", "test")
    async with session_scope(orgs=["z"]) as session:
        assert [p.slug for p in (await session.execute(select(Project))).scalars()] == ["billing-api"]
        assert (await session.execute(select(Organization.slug))).scalars().all() == ["z"]
    async with session_scope(orgs=["a"]) as session:  # the old slug, written down earlier
        assert [p.id for p in (await session.execute(select(Project))).scalars()] == [two_organisations["a"]]
        assert (await session.execute(select(Organization.slug))).scalars().all() == ["z"]
    async with session_scope(orgs=["b"]) as session:
        assert [p.id for p in (await session.execute(select(Project))).scalars()] == [two_organisations["b"]]
    async with session_scope(orgs=["nobody"]) as session:
        assert (await session.execute(select(Project))).scalars().all() == []
    async with session_scope(orgs=["b"]) as session:
        # resolving an alias works under a narrow scope, and leaves that scope as it was
        assert await current_slug(session, "a") == "z"
        assert [p.id for p in (await session.execute(select(Project))).scalars()] == [two_organisations["b"]]


async def test_every_table_is_under_rls_or_exempted(pg_app: Any) -> None:
    from sqlalchemy import text
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                text(
                    "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace"
                )
            )
        ).all()
    tables = {name: (rls, forced) for name, rls, forced in rows}
    assert len(tables) >= 25, f"only {len(tables)} tables: did the migrations run?"
    unprotected = sorted(
        name for name, (rls, forced) in tables.items() if not (rls and forced) and name not in EXEMPTED
    )
    assert not unprotected, f"tables neither under forced RLS nor exempted with their reason: {unprotected}"
    exempted_under_rls = sorted(name for name in EXEMPTED if tables.get(name, (False, False))[0])
    assert not exempted_under_rls, f"exempted but under RLS: remove the exemption: {exempted_under_rls}"


# ───────────────────────── the webhooks, on a REAL PostgreSQL ─────────────────────────


async def test_a_webhook_routes_its_event_under_rls(pg_app: Any, two_organisations: dict[str, str]) -> None:
    """A webhook has no principal: it is authenticated by its signature, and acts FOR the platform.
    Its session must therefore see the projects: the fail-closed RLS hid them all, and every CI, CD
    or tracker event was dropped as "no known project" on PostgreSQL, without the tests (SQLite)
    seeing it."""
    # The Tekton webhook is the `software-delivery` plugin's (ADR 0181, round D, S83-05i).
    pytest.importorskip(
        "tranibor_software_delivery", reason="the Tekton webhook is the software-delivery plugin's"
    )
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        # `billing-api` exists in `a` AND `b`: we give a unique slug so that routing is
        # possible, as the label of a real PipelineRun does.
        (work_item,) = (
            await session.execute(select(WorkItem).where(WorkItem.tracker_key == "a-1"))
        ).scalars()
        from tranibor_api.db.models import Project

        project_row = await session.get(Project, work_item.project_id)
        assert project_row is not None
        project_row.slug = "invoicing-a"
    body = {
        "pipelineRun": {
            "metadata": {
                "name": "run-1",
                "labels": {"tranibor/project": "invoicing-a", "tranibor/work-item": "a-1"},
            }
        }
    }
    headers = {"ce-type": "dev.tekton.event.pipelinerun.successful.v1", "ce-id": "ev-rls-1"}
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        response = await client.post("/api/v1/webhooks/tekton", json=body, headers=headers)
    assert response.status_code == 202, response.text
    assert response.json()["events"] == 1, "the event was routed to no work item"


async def test_a_project_role_does_not_become_an_organisation_role(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """The principal was resolved BEFORE the scope was set; the join on `projects` (under RLS) then
    saw no project, and a PROJECT membership arrived without a project, hence as a role on the whole
    organisation. A developer invited on one project read the others."""
    from tranibor_api.db.models import Membership, Organization, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        a = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        other = Project(
            org_id=a.id, slug="secret", name="Secret", status="active", config={"slug": "secret", "org": "a"}
        )
        session.add(other)
        invited = User(oidc_sub="dev|invited@a.test", email="invited@a.test", display_name="invited")
        session.add(invited)
        await session.flush()
        session.add(
            Membership(user_id=invited.id, org_id=a.id, project_id=two_organisations["a"], role="contributor")
        )
        secret_id = other.id

    # Directly, like `current_principal`: the user read in platform scope, then the
    # resolution, which itself sets `*` before the join, and bounds afterwards. A development
    # login would additionally give "contributor" in the default organisation, and blur the
    # proof.
    from tranibor_api.deps import _principal_from_user

    async with session_scope(orgs="*") as session:
        user = await session.get(User, invited.id)
        assert user is not None
        principal = await _principal_from_user(session, user)
    assert principal.project_roles == {"a/billing-api": "contributor"}, principal.project_roles
    assert principal.org_roles == {}, f"the project role became an organisation role: {principal.org_roles}"
    assert not principal.can(
        __import__("tranibor_api.rbac", fromlist=["Permission"]).Permission.PROJECT_READ, "a", "secret"
    )
    assert secret_id


async def test_creating_a_second_organisation_under_rls(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """`POST /orgs` answered 500 on PostgreSQL: the audit trace of the new organisation was refused
    by RLS, the session being bounded to the caller's existing organisations."""
    from tranibor_api.edition import ENTERPRISE, declare, reset

    declare(ENTERPRISE, features=frozenset({"multi_org"}))
    try:
        async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
            await login(client, "admin@a.test")
            # the admin of `a` does not administer `b`: the core rule (admin of ALL) refuses.
            refusal = await client.post("/api/v1/orgs", json={"slug": "c", "name": "C"})
            assert refusal.status_code == 403
        from tranibor_api.db.models import Membership, Organization, User
        from tranibor_api.db.session import session_scope

        async with session_scope(orgs="*") as session:
            admin = (await session.execute(select(User).where(User.email == "admin@a.test"))).scalar_one()
            b = (await session.execute(select(Organization).where(Organization.slug == "b"))).scalar_one()
            session.add(Membership(user_id=admin.id, org_id=b.id, role="org_admin"))
        async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
            await login(client, "admin@a.test")
            created = await client.post("/api/v1/orgs", json={"slug": "c", "name": "C"})
            assert created.status_code == 201, created.text
    finally:
        reset()


# ───────────────────────── identity under RLS (0.11) ─────────────────────────


async def test_an_organisation_sees_neither_the_name_nor_the_members_of_the_other(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    from tranibor_api.db.models import ApiToken, Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        orgs = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            u = User(oidc_sub=f"dev|m@{slug}", email=f"member@{slug}.test", display_name=slug)
            session.add(u)
            await session.flush()
            session.add(Membership(user_id=u.id, org_id=orgs[slug], role="contributor"))
            session.add(ApiToken(user_id=u.id, name="ci", hash=f"{slug}" * 64, scopes=[]))

    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(Organization.slug))).scalars().all() == ["a"]
        assert {m.org_id for m in (await session.execute(select(Membership))).scalars()} == {orgs["a"]}
        assert (await session.execute(select(User.email))).scalars().all() == ["member@a.test"]
        assert [t.name for t in (await session.execute(select(ApiToken))).scalars()] == ["ci"]
    async with session_scope() as session:
        for model in (Organization, Membership, User, ApiToken):
            assert (await session.execute(select(model))).scalars().all() == [], model.__tablename__


async def test_inviting_a_user_already_a_member_elsewhere_creates_no_duplicate(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """The e-mail is unique across the instance; under the RLS of `users`, a member of `b` is
    invisible from `a`, and the invitation tried a duplicate."""
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        b = (await session.execute(select(Organization).where(Organization.slug == "b"))).scalar_one()
        elsewhere = User(oidc_sub="dev|x@b", email="shared@b.test", display_name="shared")
        session.add(elsewhere)
        await session.flush()
        session.add(Membership(user_id=elsewhere.id, org_id=b.id, role="contributor"))
        elsewhere_id = elsewhere.id
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        response = await client.post(
            "/api/v1/orgs/a/members", json={"email": "shared@b.test", "role": "viewer"}
        )
        assert response.status_code in {200, 201}, response.text
    async with session_scope(orgs="*") as session:
        (alone,) = (await session.execute(select(User).where(User.email == "shared@b.test"))).scalars()
        assert alone.id == elsewhere_id


async def test_a_user_without_a_membership_reads_themselves(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """Empty scope, but `app.current_user`: they read their account and their tokens, nothing else."""
    import time

    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import sign_session

    async with session_scope(orgs="*") as session:
        alone = User(oidc_sub="dev|alone", email="alone@nowhere.test", display_name="alone")
        session.add(alone)
        await session.flush()
        alone_id = alone.id
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        now = int(time.time())
        client.cookies.set("tranibor_session", sign_session({"sub": alone_id, "iat": now, "exp": now + 600}))
        me = await client.get("/api/v1/me")
        assert me.status_code == 200 and me.json()["email"] == "alone@nowhere.test", me.text
        created = await client.post("/api/v1/me/tokens", json={"name": "cli"})
        assert created.status_code == 201, created.text
        assert [t["name"] for t in (await client.get("/api/v1/me/tokens")).json()["items"]] == ["cli"]


async def test_an_agent_and_its_versions_do_not_leave_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """The agent registry (ADR 0033): an agent of `b` does not exist for a session bounded to `a`,
    nor its versions, nor its pin on a project."""
    from tranibor_api.db.models import Agent, AgentVersion, Organization, ProjectAgent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
            agent = Agent(
                org_id=org.id, slug=f"agent-{slug}", kind="internal", display_name=slug, status="active"
            )
            session.add(agent)
            await session.flush()
            session.add(
                AgentVersion(agent_id=agent.id, org_id=org.id, version=1, spec={}, checksum="sha256:x")
            )
            session.add(
                ProjectAgent(project_id=two_organisations[slug], org_id=org.id, agent_id=agent.id, version=1)
            )
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(Agent.slug))).scalars().all() == ["agent-a"]
        assert len((await session.execute(select(AgentVersion))).scalars().all()) == 1
        assert len((await session.execute(select(ProjectAgent))).scalars().all()) == 1
    async with session_scope() as session:
        assert (await session.execute(select(Agent))).scalars().all() == [], "without a scope, nothing"


async def test_a_skill_and_its_versions_do_not_leave_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """The skill library (ADR 0033): a skill of `b` does not exist for `a`."""
    from tranibor_api.db.models import Organization, Skill, SkillVersion
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
            skill = Skill(org_id=org.id, slug=f"skill-{slug}", status="active")
            session.add(skill)
            await session.flush()
            session.add(
                SkillVersion(skill_id=skill.id, org_id=org.id, version=1, files={}, digest="sha256:x")
            )
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(Skill.slug))).scalars().all() == ["skill-a"]
        assert len((await session.execute(select(SkillVersion))).scalars().all()) == 1


async def test_the_skills_of_a_project_or_a_person_stay_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """ADR 0362: the three tables of the skills kept apart from the library."""
    from tranibor_api.db.models import (
        Organization,
        ScopedSkill,
        ScopedSkillVersion,
        SkillShareRequest,
        User,
    )
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
            owner = User(email=f"owner@{slug}.example", display_name=slug)
            session.add(owner)
            await session.flush()
            skill = ScopedSkill(org_id=org.id, scope="personal", owner_id=owner.id, slug=f"mine-{slug}")
            session.add(skill)
            await session.flush()
            session.add(
                ScopedSkillVersion(
                    skill_id=skill.id, org_id=org.id, version=1, files={}, digest="sha256:x", risk="low"
                )
            )
            session.add(SkillShareRequest(org_id=org.id, skill_id=skill.id, version=1, target_scope="org"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(ScopedSkill.slug))).scalars().all() == ["mine-a"]
        for model in (ScopedSkillVersion, SkillShareRequest):
            assert len((await session.execute(select(model))).scalars().all()) == 1, model.__tablename__


async def test_a_knowledge_base_and_its_documents_stay_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """Knowledge bases (ADR 0051): a base of `b`, and its documents, do not exist for `a`."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
            base = KnowledgeBase(
                org_id=org.id, slug=f"kb-{slug}", name=slug, scope="org", projects=[], groups=[]
            )
            session.add(base)
            await session.flush()
            session.add(
                KnowledgeDocument(
                    org_id=org.id,
                    knowledge_base_id=base.id,
                    filename="n.md",
                    title="n",
                    mime="text/markdown",
                    size_bytes=1,
                    digest=f"sha256:{slug}",
                    markdown=f"secret of {slug}",
                )
            )
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(KnowledgeBase.slug))).scalars().all() == ["kb-a"]
        assert (await session.execute(select(KnowledgeDocument.markdown))).scalars().all() == ["secret of a"]
    async with session_scope() as session:
        assert (await session.execute(select(KnowledgeDocument))).scalars().all() == [], (
            "without a scope, nothing"
        )


async def test_org_secrets_are_isolated(two_organisations: dict[str, str]) -> None:
    """Sealed connector secrets (ADR 0058): org `a` reads none of `b`'s, writes none into it, and
    a session without a scope sees nothing — the AAD is a second lock, not the first."""
    import base64
    import os

    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import Organization, OrgSecret
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import SealedDbSecretStore, parse_keyring

    store = SealedDbSecretStore(parse_keyring("k1:" + base64.b64encode(os.urandom(32)).decode()))
    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            await store.put(session, ids[slug], "connector/vendor/token", f"value-of-{slug}", "x@y.z")
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(OrgSecret.org_id))).scalars().all() == [ids["a"]]
        assert await store.get_many(session, ids["a"], ["connector/vendor/token"]) == {
            "connector/vendor/token": "value-of-a"
        }
        assert await store.meta(session, ids["b"], ["connector/vendor/token"]) == {}, (
            "b's row does not exist for a"
        )
        touched = await session.execute(
            update(OrgSecret).where(OrgSecret.org_id == ids["b"]).values(kek_id="zz")
        )
        assert touched.rowcount == 0, "an UPDATE across organisations touches nothing"
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            await store.put(session, ids["b"], "connector/vendor/other", "stolen", "x@y.z")
    async with session_scope() as session:
        assert (await session.execute(select(OrgSecret))).scalars().all() == [], "no scope, nothing"
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(OrgSecret))).scalars().all()
        assert sorted(r.kek_id for r in rows) == ["k1", "k1"]


async def test_github_installations_are_isolated(two_organisations: dict[str, str]) -> None:
    """GitHub App installations (ADR 0073): a claimed row is its organisation's, an unclaimed one is
    the platform's, and an organisation cannot claim into another by writing the row."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import GitHubInstallation, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for number, (account, org) in enumerate([("a-inc", "a"), ("b-inc", "b"), ("free-co", None)], start=1):
            session.add(
                GitHubInstallation(
                    id=number,
                    account_login=account,
                    account_key=account,
                    account_id=number,
                    account_type="Organization",
                    org_id=ids[org] if org else None,
                )
            )
    async with session_scope(orgs=["a"]) as session:
        seen = (await session.execute(select(GitHubInstallation.account_login))).scalars().all()
        assert seen == ["a-inc"], "a sees its own claim, neither b's nor the unclaimed one"
    with pytest.raises(DBAPIError):  # a claim INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(
                GitHubInstallation(
                    id=9,
                    account_login="x",
                    account_key="x",
                    account_id=9,
                    account_type="User",
                    org_id=ids["b"],
                )
            )
    async with session_scope() as session:
        assert (await session.execute(select(GitHubInstallation))).scalars().all() == [], "no scope, nothing"
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(GitHubInstallation))).scalars().all()) == 3


async def test_network_decisions_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """Network decisions (ADR 0070): what org `b`'s runs reached is invisible to `a`, and a session
    scoped to `a` cannot write a decision into `b`."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import NetworkDecision, Organization
    from tranibor_api.db.session import session_scope

    def row(org_id: str, project_id: str, host: str) -> NetworkDecision:
        now = datetime.now(UTC)
        return NetworkDecision(
            org_id=org_id,
            project_id=project_id,
            layer="proxy",
            host=host,
            port=443,
            decision="denied",
            reason="not_allowed",
            first_at=now,
            last_at=now,
        )

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(row(ids[slug], two_organisations[slug], f"host-of-{slug}.example"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(NetworkDecision.host))).scalars().all() == ["host-of-a.example"]
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["b"], two_organisations["b"], "stolen.example"))
    async with session_scope() as session:
        assert (await session.execute(select(NetworkDecision))).scalars().all() == [], "no scope, nothing"


async def test_received_events_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """Received webhook events (S42-06f): org `a` reads none of `b`'s, writes none into it, and a
    session with no scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import Organization, ReceivedEvent
    from tranibor_api.db.session import session_scope

    def row(org_id: str, project_id: str, key: str) -> ReceivedEvent:
        return ReceivedEvent(
            org_id=org_id,
            project_id=project_id,
            work_item_key=key,
            source="jira",
            event_type="tracker.item.labeled",
            outcome="signalled",
            summary=key,
            received_at=datetime.now(UTC),
        )

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(row(ids[slug], two_organisations[slug], f"{slug.upper()}-1"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(ReceivedEvent.work_item_key))).scalars().all() == ["A-1"]
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["b"], two_organisations["b"], "STOLEN-1"))
    async with session_scope() as session:
        assert (await session.execute(select(ReceivedEvent))).scalars().all() == [], "no scope, nothing"


async def test_trigger_tokens_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """HTTP trigger tokens (S56-01): org `a` reads none of `b`'s digests, writes none into it, and a
    session with no scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import Organization, TriggerToken
    from tranibor_api.db.session import session_scope

    def row(org_id: str, project_id: str, name: str) -> TriggerToken:
        return TriggerToken(org_id=org_id, project_id=project_id, name=name, token_sha256="0" * 64)

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(row(ids[slug], two_organisations[slug], f"incident-{slug}"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(TriggerToken.name))).scalars().all() == ["incident-a"]
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["b"], two_organisations["b"], "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(TriggerToken))).scalars().all() == [], "no scope, nothing"


async def test_machine_accounts_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """Machine accounts (ADR 0131): org `a` reads none of `b`'s, writes none into it, and a session
    with no scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import MachineAccount, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        owners = {}
        for slug in ("a", "b"):
            user = User(email=f"m.{slug}@machines.choregos.invalid", display_name=slug, is_service=True)
            session.add(user)
            await session.flush()
            owners[slug] = user.id
            session.add(
                MachineAccount(
                    org_id=ids[slug],
                    project_id=two_organisations[slug],
                    user_id=user.id,
                    slug=f"app-{slug}",
                    display_name=slug,
                )
            )
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(MachineAccount.slug))).scalars().all() == ["app-a"]
    with pytest.raises(DBAPIError):
        async with session_scope(orgs=["a"]) as session:
            session.add(
                MachineAccount(
                    org_id=ids["b"],
                    project_id=two_organisations["b"],
                    user_id=owners["b"],
                    slug="stolen",
                    display_name="stolen",
                )
            )
    async with session_scope() as session:
        assert (await session.execute(select(MachineAccount))).scalars().all() == [], "no scope, nothing"


async def test_org_groups_and_their_members_stay_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """An organisation's groups and who is in them (ADR 0160): org `a` reads none of `b`'s, writes none
    into it, and a session with no scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import Organization, OrgGroup, OrgGroupMember, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        groups = {}
        for slug in ("a", "b"):
            user = User(email=f"captain@{slug}.test", display_name=slug)
            group = OrgGroup(org_id=ids[slug], slug=f"captains-{slug}", name=slug, source="internal")
            session.add_all([user, group])
            await session.flush()
            groups[slug] = group.id
            session.add(OrgGroupMember(org_id=ids[slug], group_id=group.id, user_id=user.id))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(OrgGroup.slug))).scalars().all() == ["captains-a"]
        assert (await session.execute(select(OrgGroupMember.group_id))).scalars().all() == [groups["a"]]
    with pytest.raises(DBAPIError):
        async with session_scope(orgs=["a"]) as session:
            session.add(OrgGroup(org_id=ids["b"], slug="stolen", name="stolen", source="internal"))
    async with session_scope() as session:
        assert (await session.execute(select(OrgGroup))).scalars().all() == [], "no scope, nothing"
        assert (await session.execute(select(OrgGroupMember))).scalars().all() == [], "no scope, nothing"


async def test_assistant_installations_stay_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """Assistant installations and their bindings (ADR 0133): org `a` reads none of `b`'s, writes none into
    it, and a session with no scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import (
        AssistantInstallation,
        AssistantToolBinding,
        Organization,
        OrgConnector,
    )
    from tranibor_api.db.session import session_scope

    def installation(org_id: str, slug: str) -> AssistantInstallation:
        return AssistantInstallation(
            org_id=org_id,
            slug=slug,
            plugin="p",
            plugin_version="1",
            manifest_digest="sha256:0",
            assistant_name="a",
        )

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            row = installation(ids[slug], f"assistant-{slug}")
            connector = OrgConnector(org_id=ids[slug], name=f"c-{slug}", kind="mcp", type="mcp")
            session.add_all([row, connector])
            await session.flush()
            session.add(
                AssistantToolBinding(
                    org_id=ids[slug],
                    installation_id=row.id,
                    need="n",
                    connector_id=connector.id,
                    operations=["o"],
                    identity="service",
                )
            )
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(AssistantInstallation.slug))).scalars().all() == ["assistant-a"]
        assert len((await session.execute(select(AssistantToolBinding))).scalars().all()) == 1
    with pytest.raises(DBAPIError):
        async with session_scope(orgs=["a"]) as session:
            session.add(installation(ids["b"], "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(AssistantInstallation))).scalars().all() == []
        assert (await session.execute(select(AssistantToolBinding))).scalars().all() == []


async def test_task_subscriptions_are_the_subscribers_own_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """Task subscriptions (ADR 0137): the organisation's scope is not enough, only the subscriber (or the
    platform scope, the scheduler) reads a row; org `a` reads none of `b`'s."""
    from tranibor_api.db.models import AssistantInstallation, Organization, TaskSubscription, User
    from tranibor_api.db.session import name_the_user, session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        await session.flush()
        for slug in ("a", "b"):
            row = AssistantInstallation(
                org_id=ids[slug],
                slug=f"assistant-{slug}",
                plugin="p",
                plugin_version="1",
                manifest_digest="sha256:0",
                assistant_name="a",
            )
            session.add(row)
            await session.flush()
            for name, user in users.items():
                session.add(
                    TaskSubscription(
                        org_id=ids[slug],
                        installation_id=row.id,
                        user_id=user.id,
                        task=f"task_{name}",
                        trigger={"kind": "on_demand"},
                        seen_keys=[],
                    )
                )
        ann = users["ann"].id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(TaskSubscription.task))).scalars().all() == ["task_ann"]
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(TaskSubscription))).scalars().all() == [], "no person, no row"
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(TaskSubscription))).scalars().all()) == 4
    async with session_scope() as session:
        assert (await session.execute(select(TaskSubscription))).scalars().all() == []


async def test_org_egress_rules_are_isolated(two_organisations: dict[str, str]) -> None:
    """The egress allowlist (S39-22): org `a` reads none of `b`'s rules, writes none into it, and a
    session without a scope sees nothing."""
    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import Organization, OrgEgressRule
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(OrgEgressRule(org_id=ids[slug], host=f"{slug}.example.test", status="allowed"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(OrgEgressRule.host))).scalars().all() == ["a.example.test"]
        touched = await session.execute(
            update(OrgEgressRule).where(OrgEgressRule.org_id == ids["b"]).values(status="revoked")
        )
        assert touched.rowcount == 0, "an UPDATE across organisations touches nothing"
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(OrgEgressRule(org_id=ids["b"], host="stolen.example.test", status="allowed"))
    async with session_scope() as session:
        assert (await session.execute(select(OrgEgressRule))).scalars().all() == [], "no scope, nothing"


async def test_mcp_server_requests_are_isolated(two_organisations: dict[str, str]) -> None:
    """The MCP server requests (ADR 0267): org `a` reads none of `b`'s, writes none into it, and a session
    without a scope sees nothing."""
    from datetime import UTC, datetime

    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import McpServerRequest, Organization
    from tranibor_api.db.session import session_scope

    def ask(org_id: str, slug: str) -> McpServerRequest:
        return McpServerRequest(
            org_id=org_id,
            target=f"entry:{slug}",
            entry_id=slug,
            title=slug,
            requested_by="lea@example.test",
            requested_at=datetime.now(UTC),
        )

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(ask(ids[slug], slug))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(McpServerRequest.entry_id))).scalars().all() == ["a"]
        touched = await session.execute(
            update(McpServerRequest).where(McpServerRequest.org_id == ids["b"]).values(status="refused")
        )
        assert touched.rowcount == 0, "an UPDATE across organisations touches nothing"
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(ask(ids["b"], "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(McpServerRequest))).scalars().all() == [], "no scope, nothing"


async def test_push_subscriptions_and_their_deliveries_are_the_persons_own(
    two_organisations: dict[str, str],
) -> None:
    """Web Push devices (S89-45, ADR 0194 §1): only the person (and the platform scope, the
    delivery loop) reads
    or writes a row, whatever organisations the session names; a session with no person reads nothing."""
    from datetime import UTC, datetime

    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import PushDelivery, PushSubscription, User
    from tranibor_api.db.session import name_the_user, session_scope

    async with session_scope(orgs="*") as session:
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        await session.flush()
        for name, user in users.items():
            device = PushSubscription(
                user_id=user.id,
                endpoint=f"https://push.example/{name}",
                endpoint_hash=name * 21,
                host="push.example",
                p256dh="k",
                auth="a",
                device_name=name,
                kinds=[],
                confirmed_at=datetime.now(UTC),
            )
            session.add(device)
            await session.flush()
            session.add(PushDelivery(subscription_id=device.id, user_id=user.id, kind="test", reference=name))
        ann, bob = users["ann"].id, users["bob"].id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(PushSubscription.device_name))).scalars().all() == ["ann"]
        assert (await session.execute(select(PushDelivery.reference))).scalars().all() == ["ann"]
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(PushSubscription))).scalars().all() == [], "no person, no row"
    with pytest.raises(DBAPIError):  # a row for bob written by ann's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ann)
            session.add(
                PushSubscription(
                    user_id=bob,
                    endpoint="https://push.example/x",
                    endpoint_hash="x" * 64,
                    host="push.example",
                    p256dh="k",
                    auth="a",
                    device_name="x",
                    kinds=[],
                    confirmed_at=datetime.now(UTC),
                )
            )
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(PushSubscription))).scalars().all()) == 2
    async with session_scope() as session:
        assert (await session.execute(select(PushSubscription))).scalars().all() == []


async def test_what_a_person_chose_for_an_account_they_lent_is_their_own(
    two_organisations: dict[str, str],
) -> None:
    """My AI accounts (S89-93, ADR 0303): only the person, and the platform scope the workers run in, read or
    write a row, whatever organisations the session names; a session with no person reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import LentAccount, Organization, User
    from tranibor_api.db.session import name_the_user, session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == "a"))).scalar_one()
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        await session.flush()
        ann, bob = users["ann"].id, users["bob"].id
        for who in (ann, bob):
            session.add(LentAccount(org_id=org_id, user_id=who, provider="anthropic", project_ids=[]))
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(LentAccount.user_id))).scalars().all() == [ann]
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(LentAccount))).scalars().all() == [], "no person, no row"
    with pytest.raises(DBAPIError):  # a row for bob written by ann's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, ann)
            session.add(LentAccount(org_id=org_id, user_id=bob, provider="other", project_ids=[]))
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(LentAccount))).scalars().all()) == 2


async def test_chat_events_are_isolated(two_organisations: dict[str, str]) -> None:
    """The chat door's journal (S89-64): org `a` reads none of `b`'s rows, writes none into it, and a
    session without a scope sees nothing."""
    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import ChatEventRecord, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    def row(org_id: str, connector: str) -> ChatEventRecord:
        return ChatEventRecord(
            org_id=org_id, connector=connector, source="slack", outcome="no_rule", received_at=utcnow()
        )

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        for slug in ("a", "b"):
            session.add(row(ids[slug], f"slack-{slug}"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(ChatEventRecord.connector))).scalars().all() == ["slack-a"]
        touched = await session.execute(
            update(ChatEventRecord).where(ChatEventRecord.org_id == ids["b"]).values(outcome="routed")
        )
        assert touched.rowcount == 0, "an UPDATE across organisations touches nothing"
    with pytest.raises(DBAPIError):  # a write INTO b from a's session is refused by the policy
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["b"], "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(ChatEventRecord))).scalars().all() == [], "no scope, nothing"


async def test_event_rules_are_the_owners_own_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """A person's event rules (S89-66, ADR 0267 §9): the organisation's scope is not enough, only the owner
    (or the platform scope) reads a rule, and org `a` reads none of `b`'s."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import EventRule, Organization, User
    from tranibor_api.db.session import name_the_user, session_scope

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        await session.flush()
        for slug in ("a", "b"):
            for name, user in users.items():
                session.add(
                    EventRule(org_id=ids[slug], user_id=user.id, name=f"{name}-{slug}", action="notify")
                )
        ann, bob = users["ann"].id, users["bob"].id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(EventRule.name))).scalars().all() == ["ann-a"]
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(EventRule))).scalars().all() == [], "no person, no rule"
    with pytest.raises(DBAPIError):  # Bob cannot write a rule in Ann's name
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, bob)
            session.add(EventRule(org_id=ids["a"], user_id=ann, name="forged", action="task"))
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(EventRule))).scalars().all()) == 4
    async with session_scope() as session:
        assert (await session.execute(select(EventRule))).scalars().all() == []


async def test_event_proposals_are_the_owners_own_in_their_organisation(
    two_organisations: dict[str, str],
) -> None:
    """A proposal an event rule made (S89-67, ADR 0267 §11): the organisation's scope is not enough, only the
    owner (or the platform scope) reads it, and org `a` reads none of `b`'s."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import EventProposal, Organization, Project, User
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_core import utcnow

    def proposal(org_id: str, project_id: str, user_id: str, title: str) -> EventProposal:
        return EventProposal(
            org_id=org_id, user_id=user_id, project_id=project_id, rule_id="r", connector="c", event_id=title,
            source="slack", workflow="w", title=title, expires_at=utcnow(),
        )  # fmt: skip

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        projects = {slug: Project(org_id=ids[slug], slug="p", name="p") for slug in ("a", "b")}
        session.add_all(projects.values())
        await session.flush()
        for slug in ("a", "b"):
            for name, user in users.items():
                session.add(proposal(ids[slug], projects[slug].id, user.id, f"{name}-{slug}"))
        ann, bob = users["ann"].id, users["bob"].id
        project_a = projects["a"].id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(EventProposal.title))).scalars().all() == ["ann-a"]
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(EventProposal))).scalars().all() == [], "no person, no proposal"
    with pytest.raises(DBAPIError):  # Bob cannot file a proposal in Ann's name
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, bob)
            session.add(proposal(ids["a"], project_a, ann, "forged"))
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(EventProposal))).scalars().all()) == 4
    async with session_scope() as session:
        assert (await session.execute(select(EventProposal))).scalars().all() == []


async def test_a_change_set_is_invisible_across_organisations(two_organisations: dict[str, str]) -> None:
    """The pull requests of a work item's change set (S58-12, ADR 0275 §5): org `a` reads none of `b`'s,
    writes none in `b`'s name, and a session without a scope reads nothing."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import ChangeRequest, Organization, WorkItem
    from tranibor_api.db.session import session_scope

    def row(org_id: str, project_id: str, work_item_id: str, repository: str) -> ChangeRequest:
        return ChangeRequest(
            org_id=org_id, project_id=project_id, work_item_id=work_item_id, repository=repository,
            repo_path=f"acme/{repository}", url=f"https://github.com/acme/{repository}.git",
            branch="feat/1",
        )  # fmt: skip

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        keys = {slug: f"{slug}-1" for slug in ("a", "b")}
        items = {
            slug: (await session.execute(select(WorkItem.id).where(WorkItem.tracker_key == key))).scalar_one()
            for slug, key in keys.items()
        }
        for slug in ("a", "b"):
            session.add(row(ids[slug], two_organisations[slug], items[slug], f"api-{slug}"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(ChangeRequest.repository))).scalars().all() == ["api-a"]
    with pytest.raises(DBAPIError, match="row-level security"):
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["b"], two_organisations["b"], items["b"], "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(ChangeRequest))).scalars().all() == [], "no scope, nothing"


async def test_a_personal_space_s_change_set_is_its_owner_s_only(two_organisations: dict[str, str]) -> None:
    """A personal space's work items are its owner's (ADR 0134), and so is their change set: another member
    of the organisation reads none of its pull requests (S58-19). A row is filed under its PROJECT's
    organisation, whatever `org_id` it claims."""
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import ChangeRequest, Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import name_the_user, session_scope

    def row(org_id: str, project_id: str, work_item_id: str, repository: str) -> ChangeRequest:
        return ChangeRequest(
            org_id=org_id, project_id=project_id, work_item_id=work_item_id, repository=repository,
            repo_path=f"acme/{repository}", url=f"https://github.com/acme/{repository}.git",
            branch="feat/1",
        )  # fmt: skip

    async with session_scope(orgs="*") as session:
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        users = {n: User(oidc_sub=f"dev|{n}", email=f"{n}@t.test", display_name=n) for n in ("ann", "bob")}
        session.add_all(users.values())
        await session.flush()
        session.add_all(Membership(org_id=ids["a"], user_id=u.id, role="contributor") for u in users.values())
        space = Project(
            org_id=ids["a"], slug="ann-space", name="Ann", status="active", config={"slug": "ann-space"},
            kind="personal", owner_user_id=users["ann"].id,
        )  # fmt: skip
        session.add(space)
        await session.flush()
        mine = WorkItem(project_id=space.id, tracker_key="mine-1", title="Mine", state="ready")
        session.add(mine)
        await session.flush()
        b_item = (
            await session.execute(select(WorkItem.id).where(WorkItem.tracker_key == "b-1"))
        ).scalar_one()
        session.add(row(ids["a"], space.id, mine.id, "notes"))
        ann, bob = users["ann"].id, users["bob"].id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, bob)
        assert (await session.execute(select(ChangeRequest.repository))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, ann)
        assert (await session.execute(select(ChangeRequest.repository))).scalars().all() == ["notes"]
    with pytest.raises(DBAPIError, match="row-level security"):  # `a`'s org_id on `b`'s project
        async with session_scope(orgs=["a"]) as session:
            session.add(row(ids["a"], two_organisations["b"], b_item, "crossed"))
    with pytest.raises(DBAPIError, match="ck_change_requests_state"):
        async with session_scope(orgs="*") as session:
            stray = row(ids["a"], space.id, mine.id, "other")
            stray.state = "lost"
            session.add(stray)


async def test_knowledge_conflicts_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """The conflict register of a base (S88-08, ADR 0346 §7) does not exist for the other organisation."""
    from datetime import UTC, datetime

    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeConflict, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conflicts import Finding, Side, record

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        base = KnowledgeBase(org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[])
        session.add(base)
        await session.flush()
        ids = []
        for name in ("x.md", "y.md"):
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=name, title=name, mime="text/markdown",
                size_bytes=1, digest=f"sha256:{name}", markdown="# T\n\nText.\n", status="ready",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            ids.append(document.id)
        await record(
            session, base, Side(ids[0], "x.md", "", "Text."), Side(ids[1], "y.md", "", "Text."),
            Finding("contradiction", "s", "r", "m"), datetime.now(UTC),
        )  # fmt: skip
    async with session_scope(orgs=["b"]) as session:
        assert list((await session.execute(select(KnowledgeConflict))).scalars()) == []
    async with session_scope(orgs=["a"]) as session:
        assert len(list((await session.execute(select(KnowledgeConflict))).scalars())) == 1


async def test_knowledge_ocr_pages_stay_in_their_organisation(two_organisations: dict[str, str]) -> None:
    """The text OCR read from a base's pages (ADR 0354 §7) does not exist for the other organisation."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeOcrPage, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        base = KnowledgeBase(org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[])
        session.add(base)
        await session.flush()
        session.add(
            KnowledgeOcrPage(
                org_id=org.id, knowledge_base_id=base.id, digest="sha256:x", page=2, model="local/tesseract",
                model_version="5.3.0", settings_digest="d", text="Scanned contract", cost_usd=0.0,
            )
        )  # fmt: skip
    async with session_scope(orgs=["b"]) as session:
        assert list((await session.execute(select(KnowledgeOcrPage))).scalars()) == []
    async with session_scope(orgs=["a"]) as session:
        pages = (await session.execute(select(KnowledgeOcrPage))).scalars()
        assert [p.text for p in pages] == ["Scanned contract"]


async def test_an_organisation_viewer_controls_their_space_and_nobody_else_reads_it(
    pg_app: Any, two_organisations: dict[str, str]
) -> None:
    """The owner of a space holds a role of their own (ADR 0348 §4, S105-04): an organisation viewer files,
    pauses, stops and decides the work of their space and reads its spend, as the restricted application
    role; another member of `a`, of any role, the administrator included, reads nothing of it (404)."""
    from tranibor_api.db.models import CostLedger, Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.services.spaces import space_of
    from tranibor_core import utcnow

    from .kits.assistant_tasks import WORKFLOW
    from .kits.governed_actions import _action

    viewer, others = (
        "viewer@a.test",
        {"admin@a.test": None, "dev@a.test": "contributor", "ro@a.test": "viewer"},
    )
    clients: dict[str, AsyncClient] = {}
    try:
        for email, role in [(viewer, "viewer"), *others.items()]:
            clients[email] = AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test")
            await login(clients[email], email)
            if role is not None:
                async with session_scope(orgs="*") as session:
                    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
                    for row in (
                        await session.execute(select(Membership).where(Membership.user_id == user.id))
                    ).scalars():
                        row.role = role
        async with session_scope(orgs="*") as session:
            a = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
            owner = (await session.execute(select(User).where(User.email == viewer))).scalar_one()
            space = await space_of(session, a, owner)
            await publish_workflow(session, SYSTEM, space, WORKFLOW, source="template")
            space_id = space.id

        mine = clients[viewer]
        created = await mine.post(
            f"/api/v1/projects/{space_id}/work-items", json={"title": "Notes", "workflow": "morning-brief"}
        )
        assert created.status_code == 201, created.text
        item = created.json()["id"]
        for action in ("pause", "resume", "stop"):
            answer = await mine.post(f"/api/v1/work-items/{item}/actions", json={"action": action})
            assert answer.status_code == 202, (action, answer.text)
        action_id = await _action(space_id, "Send the notes")
        decided = await mine.post(
            f"/api/v1/projects/{space_id}/actions/{action_id}/decision", json={"decision": "approve"}
        )
        assert decided.status_code == 200, decided.text
        async with session_scope(orgs="*") as session:
            session.add(
                CostLedger(
                    project_id=space_id, work_item_id=item, ts=utcnow(), cost_usd=0.75, cost_eur=0.75,
                    tokens_in=1, tokens_out=1, kind="model", model="m", stage_role="brief",
                )
            )  # fmt: skip
        spend = await mine.get("/api/v1/orgs/a/costs", params={"work_item": item})
        assert spend.status_code == 200, spend.text
        assert spend.json()["total"]["cost_usd"] == pytest.approx(0.75)

        for email in others:
            other = clients[email]
            for path in ("/work-items", "/actions", f"/actions/{action_id}", "/policy"):
                answer = await other.get(f"/api/v1/projects/{space_id}{path}")
                assert answer.status_code == 404, (email, path, answer.text)
            assert (await other.get(f"/api/v1/work-items/{item}")).status_code == 404, email
            stop = await other.post(f"/api/v1/work-items/{item}/actions", json={"action": "stop"})
            assert stop.status_code == 404, (email, stop.text)
    finally:
        for client in clients.values():
            await client.aclose()


async def test_usage_stays_in_its_organisation(pg_app: Any, two_organisations: dict[str, str]) -> None:
    """ADR 0383: who was active is a list of people, and a month's figures are the organisation's own. The
    upsert of an action, the pass that closes a month and the two reports run under the forced policy."""
    from sqlalchemy.exc import ProgrammingError
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.models.usage import UsageActivity, UsageMonthRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_activity import record_activity, state_door
    from tranibor_api.services.usage_months import usage_pass

    june = datetime(2026, 6, 1, tzinfo=UTC)
    async with session_scope(orgs="*") as session:
        orgs = {o.slug: o for o in (await session.execute(select(Organization))).scalars()}
        person = User(email="both@a.test", display_name="Both")
        session.add(person)
        await session.flush()
        for org in orgs.values():
            org.created_at = datetime(2025, 1, 1, tzinfo=UTC)
        ids, person_id = {slug: org.id for slug, org in orgs.items()}, person.id
    await usage_pass(june, 25)

    async def acts(session: Any, slug: str, door: str) -> None:
        state_door(session, person_id, door)
        assert await record_activity(session, ids[slug], person_id)

    for _ in range(2):  # the insert, then the conflict: both pass the policy of their own organisation
        async with session_scope(orgs=["a"]) as session:
            await acts(session, "a", "console")
    async with session_scope(orgs=["b"]) as session:
        await acts(session, "b", "mcp")
    with pytest.raises(ProgrammingError):
        async with session_scope(orgs=["a"]) as session:
            await acts(session, "b", "console")

    async with session_scope() as session:
        assert (await session.execute(select(UsageActivity))).scalars().all() == []
        assert (await session.execute(select(UsageMonthRow))).scalars().all() == []
    async with session_scope(orgs=["a"]) as session:
        (row,) = (await session.execute(select(UsageActivity))).scalars()
        assert (row.org_id, row.door, row.actions) == (ids["a"], "console", 2)
        assert {m.org_id for m in (await session.execute(select(UsageMonthRow))).scalars()} == {ids["a"]}

    done = await usage_pass(datetime(2026, 7, 5, tzinfo=UTC), 25)
    assert (done["opened"], done["closed"]) == (2, 2), "a pass with no request sees every organisation"

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as client:
        await login(client, "admin@a.test")
        mine = await client.get("/api/v1/orgs/a/usage", params={"months": 1})
        assert mine.status_code == 200, mine.text
        figures = mine.json()["months"][0]["figures"]
        assert (figures["active_people"], figures["active_by_door"]["console"]) == (1, 1)
        assert (await client.get("/api/v1/orgs/b/usage")).status_code in {403, 404}


# ───────────────────────── the wall by project (S112-11, ADR 0393) ─────────────────────────

NEW_TABLES = (
    "app_installations",
    "app_grants",
    "app_invitations",
    "app_sign_in_codes",
    "app_uploads",
    "app_requests",
    "app_devices",
    "app_phone_messages",
    "app_rollouts",
    "app_rollout_steps",
    "app_exports",
    "work_item_messages",
    "mail_cursors",
)


@pytest.fixture
async def two_customers(pg_app: Any) -> Any:
    """One organisation, two customers' projects, a row of each in every table the wall judges."""
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import session_scope

    from .kits.every_table import seed

    async with session_scope(orgs="*") as session:
        return await seed(session, set(WALLS))


async def _outcome(session: Any, statement: Any) -> str:
    """`refused` by row-level security, `none` when no row was reached, else `reached`: written, or
    stopped by a later check (a unique key, a trigger). The statement is undone either way."""
    savepoint = await session.begin_nested()
    try:
        result = await session.execute(statement)
        found = result.first() is not None if statement.is_select else result.rowcount
        return "reached" if found else "none"
    except DBAPIError as error:
        state = str(getattr(error.orig, "sqlstate", ""))
        if state == "42501":
            return "refused"
        if state.startswith("23") or state == "P0001":
            return "reached"
        raise
    finally:
        await savepoint.rollback()


async def _wall(session: Any, project_id: str) -> None:
    await session.execute(
        text("SELECT set_config('app.current_project', :project, true)"), {"project": project_id}
    )


async def test_a_session_limited_to_a_project_reads_no_other(two_customers: Any) -> None:
    """Table by table: read, insert, update, move and delete, against the same session with no project
    stated, so that what the wall changes is what is measured."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import name_the_outpost, name_the_user, session_scope

    from .kits.every_table import fresh

    world = two_customers
    failures: list[str] = []
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, world.user["mine"])
        for (name, side), rows in sorted(world.rows.items()):
            wall, table = WALLS[name], Base.metadata.tables[name]
            may_read = side in wall.reads_of
            may_write = side in wall.writes_of
            for index, row in enumerate(rows):
                await name_the_outpost(session, row.get("outpost_id"))
                key = and_(*(table.c[column] == value for column, value in world.key(name, row).items()))
                column = next(iter(table.primary_key)).name
                statements = {
                    "read": select(table).where(key),
                    "update": update(table).where(key).values({column: table.c[column]}),
                    "delete": delete(table).where(key),
                    "insert": insert(table).values(**fresh(world, name, row)),
                }
                for act, statement in statements.items():
                    await _wall(session, "")
                    before = await _outcome(session, statement)
                    await _wall(session, world.project["mine"])
                    after = await _outcome(session, statement)
                    allowed = may_read if act == "read" else may_write
                    if act == "insert" and (wall.links == ("id",) or not wall.inserts):
                        allowed = False  # a new row has an id of its own: another project, another person
                    elif act == "insert" and wall.inserts_anything:
                        allowed = True
                    elif act == "delete" and wall.delete == "false":
                        allowed = False
                    where = f"{name}[{index}] {act} {side}"
                    if before != "reached":
                        # Another policy already refuses it: the wall must not open what was closed.
                        if after == "reached":
                            failures.append(f"{where}: the wall opened it")
                        # A `read` table may be the platform's alone: its writes are tried on the
                        # platform's scope (`test_the_organisation_s_tables_are_read_and_never_written`).
                        elif (
                            side == "mine"
                            and wall.verdict != "read"
                            and f"{name} {act}" not in ALREADY_CLOSED
                        ):
                            failures.append(f"{where}: {before} with no wall, nothing is proven")
                    elif (after == "reached") is not allowed:
                        failures.append(f"{where}: {after}")
                if side == "mine" and wall.links and may_write:
                    theirs = world.rows[name, "theirs"][index]
                    moved = {link: theirs[link] for link in wall.links if theirs.get(link) != row.get(link)}
                    await _wall(session, world.project["mine"])
                    if moved and await _outcome(session, update(table).where(key).values(moved)) == "reached":
                        failures.append(f"{name}[{index}]: a row moved to the other project ({moved})")
                    if not moved:
                        failures.append(f"{name}[{index}]: nothing to move it with")
    assert failures == [], "\n".join(failures)


#: What a policy that was there before the wall already refuses a session of an organisation, on its own
#: project's row: the wall then has nothing to add, and nothing to prove (it must still not open it).
ALREADY_CLOSED = frozenset(
    f"{table} {act}"
    for table, acts in {
        # written once, and only a platform process changes or removes them
        "artifact_page_openings": ("update", "delete"),
        "audit_log": ("update", "delete"),
        "work_item_responsibility": ("update", "delete"),
        # read and changed by the platform's own processes
        "object_deletions": ("read", "update", "delete", "insert"),
        "device_authorizations": ("read", "update", "delete", "insert"),
        "passkey_challenges": ("read", "update", "delete", "insert"),
        # written by the outposts' door, never by a person
        "outpost_runs": ("update", "insert"),
    }.items()
    for act in acts
)


async def test_a_row_is_not_attached_to_the_other_projects_parent(two_customers: Any) -> None:
    """A child of this project cannot be attached to a parent of the other one."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import name_the_user, session_scope

    world = two_customers
    failures: list[str] = []
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, world.user["mine"])
        await _wall(session, world.project["mine"])
        for name, wall in sorted(WALLS.items()):
            table = Base.metadata.tables[name]
            for column, parent in wall.references:
                if "mine" not in wall.writes_of or (name, "mine") not in world.rows:
                    continue
                row = world.rows[name, "mine"][0]
                key = and_(*(table.c[c] == v for c, v in world.key(name, row).items()))
                value = world.first(parent, "theirs")["id"]
                if await _outcome(session, update(table).where(key).values({column: value})) == "reached":
                    failures.append(f"{name}.{column} -> {parent}")
    assert failures == []


async def test_what_was_accepted_in_advance_is_written_under_the_wall_and_nothing_is_accepted_there(
    two_customers: Any,
) -> None:
    """ADR 0404: an app still writes a work item a person accepted through an agreement, the project's or the
    one for all of theirs. It never locks an agreement, which is how one accepts: the ceiling counts work
    items this session does not see."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.session import name_the_user, session_scope

    world = two_customers
    items, agreements = Base.metadata.tables["work_items"], Base.metadata.tables["standing_acceptances"]
    item = items.c.id == world.first("work_items", "mine")["id"]
    touched = update(items).where(item).values(title="Changed from the app")
    for side in ("mine", "org"):
        agreement = world.rows["standing_acceptances", side][0]["id"]
        locked = select(agreements).where(agreements.c.id == agreement).with_for_update()
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, world.user["mine"])
            accepted = {
                "responsible_user_id": world.user["mine"],
                "responsible_state": "accepted",
                "responsible_since": func.now(),
                "responsible_source": "door",
                "responsible_agreement_id": agreement,
            }
            await session.execute(update(items).where(item).values(**accepted))
            assert await _outcome(session, locked) == "reached", side
            await _wall(session, world.project["mine"])
            assert await _outcome(session, touched) == "reached", side
            assert await _outcome(session, locked) == "none", side


async def test_another_organisation_reads_and_writes_nothing_of_the_new_tables(two_customers: Any) -> None:
    from tranibor_api.db.base import Base
    from tranibor_api.db.session import session_scope

    from .kits.every_table import fresh

    world = two_customers
    failures: list[str] = []
    async with session_scope(orgs=["b"]) as session:
        for name in NEW_TABLES:
            table = Base.metadata.tables[name]
            if (await session.execute(select(table))).first() is not None:
                failures.append(f"{name}: read")
            row = world.rows[name, "mine"][0]
            for act, statement in {
                "insert": insert(table).values(**fresh(world, name, row)),
                "update": update(table).values(org_id=table.c.org_id),
                "delete": delete(table),
            }.items():
                if await _outcome(session, statement) == "reached":
                    failures.append(f"{name}: {act}")
    assert failures == []


async def test_a_person_reads_their_own_grant_and_device_with_no_organisation(two_customers: Any) -> None:
    from tranibor_api.db.models import AppDevice, AppGrant
    from tranibor_api.db.session import name_the_user, session_scope

    world = two_customers
    async with session_scope() as session:
        await name_the_user(session, world.user["mine"])
        for model in (AppGrant, AppDevice):
            assert [row.user_id for row in (await session.execute(select(model))).scalars()] == [
                world.user["mine"]
            ]
            assert await _outcome(session, delete(model)) == "none"  # read, never written, without the scope


async def _projects_seen(session: Any) -> list[str]:
    from tranibor_api.db.models import Project

    return sorted((await session.execute(select(Project.slug))).scalars().all())


async def test_the_wall_survives_a_released_connection(two_customers: Any) -> None:
    from tranibor_api.db.session import (
        limit_to_project,
        release_connection,
        session_scope,
        without_the_project_wall,
    )

    async with session_scope(orgs=["a"]) as session:
        await limit_to_project(session, two_customers.project["mine"])
        await release_connection(session)
        assert await _projects_seen(session) == ["customer-mine"]
        async with without_the_project_wall(session, "the_organisations_models"):
            assert await _projects_seen(session) == ["customer-mine", "customer-theirs"]
            await release_connection(session)
        assert await _projects_seen(session) == ["customer-mine"]
        with pytest.raises(RuntimeError):
            async with without_the_project_wall(session, "who_administers_the_organisation"):
                raise RuntimeError
        assert await _projects_seen(session) == ["customer-mine"]


async def test_the_wall_is_absent_when_no_project_is_stated(two_customers: Any) -> None:
    from tranibor_api.db.session import limit_to_project, session_scope, without_the_project_wall

    for scope in (["a"], "*"):
        async with session_scope(orgs=scope) as session:
            assert await _projects_seen(session) == ["customer-mine", "customer-theirs"]
            async with without_the_project_wall(session, "the_organisations_models"):
                pass
            assert await _projects_seen(session) == ["customer-mine", "customer-theirs"]
            with pytest.raises(ValueError, match="project"):
                await limit_to_project(session, "")


async def test_the_wall_holds_for_the_session_not_for_the_connection(two_customers: Any) -> None:
    """The setting is the transaction's: a commit states it again in the same session, and the next session
    on that connection has none."""
    from tranibor_api.db.session import limit_to_project, session_scope

    async with session_scope(orgs=["a"]) as session:
        await limit_to_project(session, two_customers.project["mine"])
        await session.commit()
        assert await _projects_seen(session) == ["customer-mine"]
    async with session_scope(orgs=["a"]) as session:
        assert await _projects_seen(session) == ["customer-mine", "customer-theirs"]


async def test_a_walled_session_still_journals_and_queues(two_customers: Any) -> None:
    """What an act writes beside its own rows, through the functions that write it: the journal (never read
    back), and a notice for somebody else."""
    from tranibor_api.audit import record
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import limit_to_project, name_the_user, session_scope
    from tranibor_api.services.personal_notices import KINDS, queue

    world = two_customers
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, world.user["mine"])
        await limit_to_project(session, world.project["mine"])
        await record(session, None, "app.proof", org_id=world.org)
        await session.flush()
        assert await queue(
            session,
            org_id=world.org,
            user_id=world.user["theirs"],
            kind=sorted(KINDS)[0],
            reference="proof",
            payload={},
        )
        assert (await session.execute(select(AuditLog))).scalars().all() == []
    async with session_scope(orgs="*") as session:
        found = await session.execute(select(AuditLog.action).where(AuditLog.action == "app.proof"))
        assert found.scalars().all() == ["app.proof"]


async def test_the_database_freezes_the_names_the_verdicts_say(two_customers: Any) -> None:
    from tranibor_api.db.project_wall import FROZEN
    from tranibor_api.db.session import session_scope

    read = text(
        "SELECT c.relname, a.attname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY(t.tgattr) "
        "WHERE t.tgname = c.relname || '_project_wall_frozen'"
    )
    async with session_scope(orgs="*") as session:
        found = sorted(tuple(row) for row in await session.execute(read))
    assert found == sorted((table, column) for table, columns in FROZEN.items() for column in columns)


async def test_the_database_holds_the_policies_the_verdicts_say(two_customers: Any) -> None:
    """`db/project_wall.py` against `pg_policies`: the migration keeps its own copy of the verdicts, so a
    difference between the two is a wall nobody reviewed."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.project_wall import WALLS, statements
    from tranibor_api.db.session import session_scope

    read = text(
        "SELECT tablename, policyname, permissive, cmd, qual, with_check FROM pg_policies "
        "WHERE schemaname = 'public' AND policyname LIKE '%\\_project\\_wall%' ORDER BY 1, 2"
    )
    async with session_scope(orgs="*") as session:
        migrated = [tuple(row) for row in await session.execute(read)]
        assert {row[2] for row in migrated} == {"RESTRICTIVE"}
        savepoint = await session.begin_nested()
        for row in migrated:
            await session.execute(text(f"DROP POLICY {row[1]} ON {row[0]}"))
        for name in Base.metadata.tables:
            for statement in statements(name):
                await session.execute(text(statement))
        declared = [tuple(row) for row in await session.execute(read)]
        await savepoint.rollback()
        assert migrated == declared
        unforced = await session.execute(
            text(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' "
                "AND NOT (relrowsecurity AND relforcerowsecurity)"
            )
        )
        open_tables = set(unforced.scalars())
        assert sorted(open_tables & set(WALLS)) == []
        assert sorted(open_tables & set(NEW_TABLES)) == []
