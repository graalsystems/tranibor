# SPDX-License-Identifier: Apache-2.0
"""A recipe that runs on a schedule is a row of what runs in its owner's name, and its pause holds at the loop
(ADR 0348 §8, S105-07).

An artifact a make really wrote, scheduled by its owner: the row shows its schedule as a sentence and its next
run; paused from My space, `make_again.run_due` does not make it again at its next window; resumed, it does,
and the run is the row's last run and is listed among its runs. The data is invented."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _made_once, _next_seven, _pass
from .kits.make_jobs import checker, store  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SPACE = f"{API}/orgs/northwind/me/space"


async def test_a_paused_recipe_is_not_made_again_at_its_window_and_is_once_resumed(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, _, artifact = await _made_once(client)
    scheduled = await client.put(
        f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "timezone": "UTC"}
    )
    assert scheduled.status_code == 200, scheduled.text
    row = f"recipe:{artifact}"

    listed = await client.get(f"{SPACE}/automations")
    assert listed.status_code == 200, listed.text
    (shown,) = listed.json()["items"]
    assert shown["id"] == row and shown["kind"] == "recipe" and shown["state"] == "active"
    assert shown["trigger"] == "Every day at 7:00 (UTC)" and shown["next_run_at"] is not None

    paused = await client.post(f"{SPACE}/automations/{row}/pause")
    assert paused.status_code == 200 and paused.json()["state"] == "paused", paused.text
    seven = _next_seven()
    assert await _pass(seven) == {}, "its window came while it was paused: nothing is made"

    resumed = await client.post(f"{SPACE}/automations/{row}/resume")
    assert resumed.status_code == 200 and resumed.json()["state"] == "active", resumed.text
    assert list(await _pass(seven + timedelta(days=1))) == [artifact], "the next window makes it again"

    (after,) = (await client.get(f"{SPACE}/automations")).json()["items"]
    assert after["last_run"] is not None and after["last_run"]["outcome"] == "running"
    runs = await client.get(f"{SPACE}/runs", params={"automation": row})
    assert [item["id"] for item in runs.json()["items"]] == [after["last_run"]["work_item_id"]]
