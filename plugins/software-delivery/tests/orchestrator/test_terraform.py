# SPDX-License-Identifier: Apache-2.0
"""Terraform: the `apply` leaves with the train, after approval, and never without Atlantis (S9-05)."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from tranibor_testkit.orchestrator import Fixture, project_notices

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("train_policy")]
from tranibor_software_delivery.train import activities as train_activities  # noqa: E402

INFRA_PR = "https://github.com/northwind/billing-api-infra/pull/7"


async def _release(setup: Fixture, *, with_infra: bool) -> str:
    from tranibor_api.db.models import Release
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item: dict[str, Any] = {"work_item_key": setup.tracker_key, "title": "a ticket"}
    if with_infra:
        item["infra_pr_url"] = INFRA_PR
    async with session_scope() as session:
        release = Release(
            project_id=setup.project_id,
            env="prod",
            batch_no=1,
            status="promoting",
            items=[item],
            started_at=utcnow(),
        )
        session.add(release)
        await session.flush()
        return release.id


async def _enable_atlantis(project_id: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, project_id)
        assert row is not None
        assert policy_model(row).delivery.release_train.get("prod") is not None, "the stored trains are read"
        doc = copy.deepcopy(row.json_doc)
        doc["delivery"]["release_train"]["prod"]["terraform"] = {
            "via": "atlantis",
            "apply_requires_approval": True,
        }
        row.json_doc = doc


def _seed_pr(setup: Fixture) -> None:
    from tranibor_core.domain import PrRef, PrState

    ref = PrRef(repo="northwind/billing-api-infra", number=7, url=INFRA_PR)
    setup.adapters.scm.prs[("northwind/billing-api-infra", 7)] = PrState(ref=ref, title="infra")


async def test_the_apply_is_triggered_on_the_infra_pr(setup: Fixture) -> None:
    await _enable_atlantis(setup.project_id)
    _seed_pr(setup)
    setup.adapters.scm.atlantis("success")
    release_id = await _release(setup, with_infra=True)

    outcome = await train_activities.apply_terraform(
        {"project_slug": setup.project_slug, "env": "prod", "release_id": release_id}
    )

    assert outcome["ok"] is True
    assert outcome["applied"] == [INFRA_PR]
    assert ("northwind/billing-api-infra", 7, "atlantis apply") in setup.adapters.scm.comments


async def test_a_failed_apply_stops_the_departure(setup: Fixture) -> None:
    await _enable_atlantis(setup.project_id)
    _seed_pr(setup)
    setup.adapters.scm.atlantis("failure")
    release_id = await _release(setup, with_infra=True)

    outcome = await train_activities.apply_terraform(
        {"project_slug": setup.project_slug, "env": "prod", "release_id": release_id}
    )

    assert outcome["ok"] is False
    assert "failure" in outcome["reason"]
    titles = [notice.payload["title"] for notice in await project_notices(setup.project_id)]
    assert any("Terraform" in title for title in titles), titles


async def test_without_an_infra_pr_the_train_comments_nothing(setup: Fixture) -> None:
    await _enable_atlantis(setup.project_id)
    release_id = await _release(setup, with_infra=False)

    outcome = await train_activities.apply_terraform(
        {"project_slug": setup.project_slug, "env": "prod", "release_id": release_id}
    )

    assert outcome["applied"] == []
    assert "no infrastructure pull request" in outcome["skipped"]
    assert setup.adapters.scm.comments == []


async def test_without_atlantis_configured_nothing_happens(setup: Fixture) -> None:
    """`terraform.via: none`: commenting on a PR would be a surprise."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy

    async with session_scope() as session:
        row = await active_policy(session, setup.project_id)
        assert row is not None
        doc = copy.deepcopy(row.json_doc)
        doc["delivery"]["release_train"]["prod"]["terraform"] = {"via": "none"}
        row.json_doc = doc

    _seed_pr(setup)
    release_id = await _release(setup, with_infra=True)

    outcome = await train_activities.apply_terraform(
        {"project_slug": setup.project_slug, "env": "prod", "release_id": release_id}
    )

    assert "Atlantis is not configured" in outcome["skipped"]
    assert setup.adapters.scm.comments == []


async def test_an_unreadable_pr_url_is_refused(setup: Fixture) -> None:
    from tranibor_api.db.models import Release
    from tranibor_api.db.session import session_scope

    await _enable_atlantis(setup.project_id)
    release_id = await _release(setup, with_infra=True)
    async with session_scope() as session:
        release = await session.get(Release, release_id)
        assert release is not None
        release.items = [{"work_item_key": "x", "infra_pr_url": "not-a-url"}]

    outcome = await train_activities.apply_terraform(
        {"project_slug": setup.project_slug, "env": "prod", "release_id": release_id}
    )

    assert outcome["ok"] is False
    assert "unreadable" in outcome["reason"]
