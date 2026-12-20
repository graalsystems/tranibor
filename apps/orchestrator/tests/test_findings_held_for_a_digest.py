# SPDX-License-Identifier: Apache-2.0
"""ADR 0343: a finding below the policy's bar is held, not filed, and the held ones are filed together.

On 2026-12-20 the `learning` project of an operator's production instance counted 152 work items filed from
its agents' findings out of 194; 94 were cancelled. Each one, however small (a line of documentation, a
metric label, an alert nobody asked for), took a specification, code, two reviews and two approvals. A policy
may now hold the small ones and file them as one work item once enough are held.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

SMALL = [
    ("ADR 0005 does not list partial delete failures", "docs/adr/0005-packages.md stops at NoSuchKey."),
    ("No alert on learning_housekeeping_failures_total", "deploy/app/templates/vmrule.yaml: no such rule."),
    ("Every worker exception is labelled storage_error", "backend/learning/jobs/worker.py:212 storage"),
]


async def _hold(setup: Fixture, **findings: Any) -> None:
    """The scene's policy holds `low` findings (of `types`, when given), `digest_size` at a time."""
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
        doc.setdefault("findings", {}).update({"hold_severities": ["low"], "digest_size": 3, **findings})
        row.json_doc = doc


async def _file(
    setup: Fixture, title: str, evidence: str, kind: str = "tech-debt", severity: str = "low"
) -> dict[str, Any]:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import findings as findings_activities

    async with session_scope() as session:
        row = Finding(
            project_id=setup.project_id,
            origin_work_item_id=setup.work_item_id,
            title=title,
            type=kind,
            severity=severity,
            evidence=evidence,
            suggested_fix="Say it in one line.",
            estimate="S",
            status="pending",
        )
        session.add(row)
        await session.flush()
        finding_id = str(row.id)
    outcome = await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": finding_id}
    )
    return {**outcome, "finding_id": finding_id}


async def _finding(finding_id: str) -> Any:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(Finding, finding_id)


async def test_a_low_finding_is_held_without_a_work_item(setup: Fixture) -> None:
    await _hold(setup)
    items = len(setup.adapters.tracker.items)

    outcome = await _file(setup, *SMALL[0])

    assert outcome["status"] == "held", outcome
    assert outcome["held"] == 1
    assert len(setup.adapters.tracker.items) == items, "a held finding opens no work item"
    row = await _finding(outcome["finding_id"])
    assert row.status == "held"
    assert row.created_work_item_id is None


async def test_the_held_findings_are_filed_as_one_digest_once_enough_are_held(setup: Fixture) -> None:
    await _hold(setup)
    first = await _file(setup, *SMALL[0], kind="docs")
    second = await _file(setup, *SMALL[1])

    third = await _file(setup, *SMALL[2])

    assert first["status"] == second["status"] == "held"
    assert third["status"] == "created", third
    assert third["digest"] == 3
    digest = setup.adapters.tracker.items[third["work_item_key"]]
    assert digest.title == "3 small findings held for one pass"
    assert {"finding", "finding-digest", "type:docs", "type:tech-debt"} <= set(digest.labels)
    for title, evidence in SMALL:
        assert title in digest.body and evidence in digest.body
    assert digest.body.index(SMALL[0][0]) < digest.body.index(SMALL[2][0]), "in the order they were found"
    for outcome in (first, second, third):
        row = await _finding(outcome["finding_id"])
        assert row.status == "created"
        assert row.created_work_item_id == third["work_item_id"]


async def test_a_repeat_of_a_held_finding_is_one_more_occurrence(setup: Fixture) -> None:
    await _hold(setup)
    first = await _file(setup, *SMALL[0])

    again = await _file(setup, *SMALL[0])

    assert again["status"] == "duplicate", again
    assert again["duplicate_of"] == first["finding_id"]
    assert (await _finding(first["finding_id"])).occurrences == 2
    assert (await _finding(first["finding_id"])).status == "held", "still one held, not two"


async def test_a_security_finding_or_a_higher_severity_is_filed_as_before(setup: Fixture) -> None:
    await _hold(setup)

    security = await _file(setup, "Pending saves survive logout", "localStorage keeps them.", kind="security")
    medium = await _file(setup, *SMALL[1], severity="medium")

    assert security["status"] == "created", security
    assert medium["status"] == "created", medium


async def test_hold_types_narrow_what_is_held(setup: Fixture) -> None:
    await _hold(setup, hold_types=["docs"])

    docs = await _file(setup, *SMALL[0], kind="docs")
    debt = await _file(setup, *SMALL[1])

    assert docs["status"] == "held", docs
    assert debt["status"] == "created", debt


async def test_without_the_setting_every_finding_is_filed(setup: Fixture) -> None:
    outcome = await _file(setup, *SMALL[0])

    assert outcome["status"] == "created", outcome


async def test_a_restricted_work_item_s_finding_is_never_held(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _hold(setup)
    async with session_scope() as session:
        origin = await session.get(WorkItem, setup.work_item_id)
        assert origin is not None
        origin.restricted_knowledge = ["hr-files"]

    outcome = await _file(setup, *SMALL[0])

    assert outcome["status"] == "created", "a digest would show its evidence to the whole project"


async def test_a_retry_of_a_held_finding_files_nothing(setup: Fixture) -> None:
    from tranibor_orchestrator.activities import findings as findings_activities

    await _hold(setup)
    held = await _file(setup, *SMALL[0])
    items = len(setup.adapters.tracker.items)

    again = await findings_activities.triage_finding(
        {"project_slug": setup.project_slug, "finding_id": held["finding_id"]}
    )

    assert again == {"status": "held", "reused": True}
    assert len(setup.adapters.tracker.items) == items
