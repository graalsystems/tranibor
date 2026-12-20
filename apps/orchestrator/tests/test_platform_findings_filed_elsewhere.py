# SPDX-License-Identifier: Apache-2.0
"""ADR 0342: a `platform` finding is filed in the project the policy names, not where it was found.

On 2026-12-18 the `learning` project received some fifteen work items written by its agents about one defect
of the platform they ran on (a workspace provisioned without a checkout), none about its own code: they
filled the board a person reads and asked decisions nobody in the project could take.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

WORKSPACE = (
    "Runner provisions the workspace without a checkout",
    "git status: 120 tracked files deleted; `cd backend`: can't cd to backend",
)


async def _platform_project(setup: Fixture, slug: str = "platform-ops") -> str:
    """A second project of the scene's organisation, named by the scene's policy as the platform's."""
    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import ensure_defaults

    async with session_scope() as session:
        home = await session.get(Project, setup.project_id)
        assert home is not None
        other = Project(
            org_id=home.org_id,
            slug=slug,
            name="Platform",
            status="active",
            config={"slug": slug, "org": "northwind"},
        )
        session.add(other)
        await session.flush()
        await ensure_defaults(session, other)
        row = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == setup.project_id, PolicyDef.is_active)
            )
        ).scalar_one()
        doc = json.loads(json.dumps(row.json_doc))
        doc.setdefault("findings", {})["platform_project"] = slug
        row.json_doc = doc
        return str(other.id)


async def _file(setup: Fixture, title: str, evidence: str, kind: str = "platform") -> dict[str, Any]:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    async with session_scope() as session:
        row = Finding(
            project_id=setup.project_id,
            origin_work_item_id=setup.work_item_id,
            title=title,
            type=kind,
            severity="high",
            evidence=evidence,
            estimate="S",
            status="pending",
        )
        session.add(row)
        await session.flush()
        finding_id = str(row.id)
    return await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": finding_id}
    )


async def _item(item_id: str) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, item_id)


def _comments(setup: Fixture, key: str) -> list[str]:
    return [comment.body for comment in setup.adapters.tracker.items[key].comments]


async def test_a_platform_finding_is_filed_in_the_named_project_and_never_started(setup: Fixture) -> None:
    platform = await _platform_project(setup)

    outcome = await _file(setup, *WORKSPACE)

    assert outcome["status"] == "created", outcome
    assert outcome["filed_in"] == "northwind:platform-ops"
    assert outcome["agent_ready"] is False, "the platform's people start it, not this project's triage"
    item = await _item(outcome["work_item_id"])
    assert item.project_id == platform
    filed = setup.adapters.tracker.items[outcome["work_item_key"]]
    assert "found-in:billing-api" in filed.labels
    assert "- Project: `northwind:billing-api`" in filed.body
    told = _comments(setup, setup.tracker_key)
    assert any("Platform finding filed in `northwind:platform-ops`" in body for body in told), told


async def test_its_repeat_is_one_more_occurrence_in_the_named_project(setup: Fixture) -> None:
    await _platform_project(setup)
    first = await _file(setup, *WORKSPACE)

    again = await _file(setup, "runner provisions the workspace without a checkout!", "Third step in a row.")

    assert again["status"] == "duplicate", again
    assert again["duplicate_of_work_item"] == first["work_item_key"]


async def test_another_type_stays_in_the_project_it_was_found_in(setup: Fixture) -> None:
    await _platform_project(setup)

    outcome = await _file(setup, "Totals ignore the credit notes", "src/orders/total.py:12", kind="security")

    assert outcome["status"] == "created", outcome
    assert "filed_in" not in outcome
    assert (await _item(outcome["work_item_id"])).project_id == setup.project_id


async def test_without_a_named_project_a_platform_finding_stays_where_it_was_found(setup: Fixture) -> None:
    outcome = await _file(setup, *WORKSPACE)

    assert outcome["status"] == "created", outcome
    assert (await _item(outcome["work_item_id"])).project_id == setup.project_id


async def test_a_name_no_project_of_the_organisation_holds_keeps_it_here(setup: Fixture) -> None:
    await _platform_project(setup, slug="platform-ops")
    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == setup.project_id, PolicyDef.is_active)
            )
        ).scalar_one()
        doc = json.loads(json.dumps(row.json_doc))
        doc["findings"]["platform_project"] = "nowhere"
        row.json_doc = doc

    outcome = await _file(setup, *WORKSPACE)

    assert (await _item(outcome["work_item_id"])).project_id == setup.project_id


async def test_a_restricted_work_item_s_platform_finding_stays_with_its_readers(setup: Fixture) -> None:
    """Its content is the run's, which only the readers of the restricted bases may see (ADR 0114)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _platform_project(setup)
    async with session_scope() as session:
        origin = await session.get(WorkItem, setup.work_item_id)
        assert origin is not None
        origin.restricted_knowledge = ["hr"]

    outcome = await _file(setup, *WORKSPACE)

    assert (await _item(outcome["work_item_id"])).project_id == setup.project_id


async def test_a_retry_of_a_platform_finding_answers_with_its_item_and_starts_nothing(setup: Fixture) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    await _platform_project(setup)
    first = await _file(setup, *WORKSPACE)
    async with session_scope() as session:
        row = (
            await session.execute(
                select(Finding).where(Finding.created_work_item_id == first["work_item_id"])
            )
        ).scalar_one()
        finding_id = str(row.id)

    again = await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": finding_id}
    )

    assert again["reused"] is True and again["work_item_id"] == first["work_item_id"]
    assert again["agent_ready"] is False
