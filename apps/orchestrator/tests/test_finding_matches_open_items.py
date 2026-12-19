# SPDX-License-Identifier: Apache-2.0
"""#3251: a finding the project already has open is one more occurrence, not a new work item, and a triage
sees the open work items.

Four work items were opened within an hour for one dependency advisory, each worded differently by the
security review that filed it, and each triaged "no duplicate found": nothing compared a finding to the open
work items by what it is about, and the triage could not see them. The match is `finding_match`'s (the same
title, dependency at the same version, or file and rule); these tests play it on `triage_finding` and on
`prepare_stage`.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

FIRST = ("react-router 7.18.4 has two high advisories", "GHSA-q4m8: open redirect. GHSA-x9v2: XSS in links.")
SAME_DEPENDENCY = (
    "Outdated routing library: react-router@7.18.4",
    "The web client ships a vulnerable release; upgrade to 7.18.8 to close the CVE pair found by the scan.",
)


async def _file(setup: Fixture, title: str, evidence: str, kind: str = "security") -> dict[str, Any]:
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


def _comments(setup: Fixture) -> list[str]:
    return [c.body for item in setup.adapters.tracker.items.values() for c in item.comments]


async def test_a_second_finding_of_the_same_dependency_adds_evidence_and_opens_no_item(
    setup: Fixture,
) -> None:
    first = await _file(setup, *FIRST)
    assert first["status"] == "created", first
    items = len(setup.adapters.tracker.items)

    second = await _file(setup, *SAME_DEPENDENCY)

    assert second["status"] == "duplicate", second
    assert second["duplicate_of_work_item"] == first["work_item_key"]
    assert second["match"] == "dependency:react-router@7.18.4"
    assert len(setup.adapters.tracker.items) == items, "no work item is opened for the repeat"
    comment = next(c for c in _comments(setup) if "finding-duplicate" in c)
    assert SAME_DEPENDENCY[1] in comment, "the repeat's evidence is added to the open item"
    assert "the same dependency at the same version (react-router 7.18.4)" in comment


async def test_a_finding_of_another_version_or_type_is_filed(setup: Fixture) -> None:
    await _file(setup, *FIRST)
    other_version = await _file(
        setup, "react-router 7.18.9 has an advisory", "Another release, another scan."
    )
    other_type = await _file(setup, *SAME_DEPENDENCY, kind="docs")
    assert other_version["status"] == "created", other_version
    assert other_type["status"] == "created", "a finding of another type is not the same finding"


async def test_a_closed_work_item_is_not_a_repeat(setup: Fixture) -> None:
    """A finding about something fixed is a regression: it is filed again."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    first = await _file(setup, *FIRST)
    async with session_scope() as session:
        item = await session.get(WorkItem, first["work_item_id"])
        assert item is not None
        item.closed_at = utcnow()

    again = await _file(setup, *SAME_DEPENDENCY)

    assert again["status"] == "created", again


async def test_a_work_item_nobody_filed_from_a_finding_is_matched_by_its_title(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import NewItem

    key = await setup.adapters.tracker.create_item(
        NewItem(title="Upgrade the router: advisories", body="", labels=[])
    )
    async with session_scope() as session:
        session.add(
            WorkItem(
                project_id=setup.project_id,
                tracker_key=key,
                title="Upgrade the router: advisories",
                state="inbox",
            )
        )

    repeat = await _file(setup, "[security] Upgrade the router - advisories!", "Found by the scan.")
    distinct = await _file(setup, "react-router 7.18.4 has two high advisories", "Found by the scan.")

    assert repeat["status"] == "duplicate" and repeat["duplicate_of_work_item"] == key
    assert repeat["duplicate_of"] is None, "no finding filed it"
    assert distinct["status"] == "created", "dependency and file keys are read on findings only"


async def test_a_triage_sees_the_open_work_items_and_another_step_does_not(setup: Fixture) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage import prepare_stage

    async with session_scope() as session:
        session.add_all(
            [
                WorkItem(project_id=setup.project_id, tracker_key=f"{setup.project_slug}#901",
                         title="Upgrade react-router to 7.18.8", state="planned"),
                WorkItem(project_id=setup.project_id, tracker_key=f"{setup.project_slug}#902",
                         title="Secret HR matter", state="inbox", restricted_knowledge=["hr"]),
            ]
        )  # fmt: skip

    async def related(role: str) -> list[dict[str, Any]]:
        prepared = await prepare_stage(
            {
                "project_id": setup.project_id,
                "work_item_id": setup.work_item_id,
                "transition_id": f"t-{role}",
                "role": role,
                "from_state": "inbox",
                "to_state": "done",
                "actor": "dev",
                "attempt": 1,
            }
        )
        async with session_scope() as session:
            run = await session.get(Run, prepared["run_id"])
            assert run is not None
            return list((run.context_pack or {}).get("related_items", []))

    triage = await related("triage")
    assert [(r["key"], r["title"], r["state"]) for r in triage] == [
        (f"{setup.project_slug}#901", "Upgrade react-router to 7.18.8", "planned")
    ], "the open items, never a marked one, never the work item's own"
    assert await related("implement") == []
