# SPDX-License-Identifier: Apache-2.0
"""A revision Ask wrote is opened before it is delivered, and the findings go back to the model (S97-04, ADR
0309 §6).

Behind `FakeRenderChecker` (`TRANIBOR_FAKES=1`), no browser and no LibreOffice: a page and an Office layout
are handed to the checker, what it answers is recorded once on the revision (`checks`), shown in the revision
the console reads, and told to the model, which writes again at most twice in one response; then the revision
is delivered with its findings. A diagram is not checked. The pod's two routes speak as `render-{id}` alone:
what to open (the page as the content host serves it, the Office file a download gives) and what it showed,
written once. Its network is empty. `SandboxRenderChecker` starts the workflow and reads the pod's answer on
the revision.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import base64
import io
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from pptx import Presentation
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.fakes.render_check import FakeRenderChecker, reset_fake_render_checker

from .kits.ask_sources import _again, _ask_turn, _told
from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"
PAGE = "<!doctype html><title>Sales</title><p class='faint'>Figures of the Northwind bakery</p>"
DECK = "# Northwind\n\nWho we are\n\n# Figures\n\n- Bread, 12\n- Cakes, 7\n"
LOW = {
    "kind": "low_contrast",
    "message": "“Figures of the Northwind bakery” has a contrast of 1.98:1, under 4.5:1",
    "target": "p.faint",
    "measured": 1.98,
    "expected": 4.5,
}
OVERFLOW = {"kind": "overflow", "message": "The page is 336 px wider than a 390 px window", "width": 390}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


@pytest.fixture
def checker() -> Iterator[FakeRenderChecker]:
    yield reset_fake_render_checker()
    reset_fake_render_checker()


def _page(content: str = PAGE) -> tuple[str, dict[str, Any]]:
    return "write_artifact", {"name": "Sales", "layout": "page", "content": content}


async def _artifact(client: AsyncClient, conversation: str) -> dict[str, Any]:
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    (artifact,) = [m for m in read.json()["messages"] if m["role"] == "assistant"][-1]["artifacts"]
    return dict(artifact)


async def _checks(client: AsyncClient, artifact: str, version: int) -> dict[str, Any] | None:
    read = await client.get(f"{API}/artifacts/{artifact}/versions/{version}")
    assert read.status_code == 200, read.text
    checks: dict[str, Any] | None = read.json()["checks"]
    return checks


async def _revision(artifact: str, version: int) -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(ArtifactRecord).where(
                ArtifactRecord.head_id == artifact, ArtifactRecord.version == version
            )
        )
        return found.scalar_one()


async def _running(artifact: str, version: int) -> str:
    """The revision's check set running again, as a pod finds it; its pod's name."""
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    row = await _revision(artifact, version)
    async with session_scope(orgs="*") as session:
        (await session.get(ArtifactRecord, row.id)).checks = {"status": "running", "attempt": 0, "turn": 0}
    return f"render-{row.id}"


def _token(run_id: str) -> dict[str, str]:
    from tranibor_api.security import mint_run_token

    token = mint_run_token(run_id, project_slug="personal", work_item_key=run_id, ttl_minutes=5)
    return {"Authorization": f"Bearer {token}"}


# ───────────────────────── told to the model, recorded on the revision ─────────────────────────


async def test_a_page_is_opened_before_delivery_and_what_it_showed_is_recorded_and_told(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, _page())
    (told,) = _told(upstream)
    assert "It was opened before delivery and showed nothing wrong." in told, told

    artifact = await _artifact(client, conversation)
    row = await _revision(artifact["id"], 1)
    (job,) = checker.asked
    assert job.check_id == row.id and job.org_id == row.org_id
    checks = await _checks(client, artifact["id"], 1)
    assert checks is not None
    assert (checks["status"], checks["attempt"], checks["findings"]) == ("passed", 0, [])
    assert checks["checked_at"] and checks["turn"] == 0
    held = await client.get(f"{API}/artifacts/{artifact['id']}")
    assert held.status_code == 200, held.text
    (listed,) = held.json()["versions"]["items"]
    assert listed["checks"] == checks, "the owner's versions say it, for the console's preview"


async def test_findings_go_back_to_the_model_which_writes_again_at_most_twice_then_it_is_delivered(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    for _ in range(4):
        checker.fail_with(LOW, OVERFLOW)
    await _house(client)
    versions = [_page(f"{PAGE}<p>take {n}</p>") for n in range(4)]
    conversation, _ = await _ask_turn(client, upstream, *versions)
    first, second, third, fourth = _told(upstream)
    for told in (first, second, third, fourth):
        assert "low_contrast: “Figures of the Northwind bakery” has a contrast of 1.98:1" in told, told
        assert "(on p.faint)" in told and "overflow: The page is 336 px wider" in told and "(390 px)" in told
    assert "write it again 2 more time(s)" in first
    assert "write it again 1 more time(s)" in second
    for told in (third, fourth):
        assert "It is delivered with them" in told and "Do not write it again" in told, told

    artifact = await _artifact(client, conversation)
    assert artifact["version"] == 4, "a failed revision is delivered, never hidden"
    attempts = []
    for version in range(1, 5):
        checks = await _checks(client, artifact["id"], version)
        assert checks is not None and checks["status"] == "failed"
        assert [f["kind"] for f in checks["findings"]] == ["low_contrast", "overflow"]
        attempts.append(checks["attempt"])
    assert attempts == [0, 1, 2, 2], "the third write is the last the findings ask for"


async def test_rewrites_are_counted_in_one_response_and_a_new_request_starts_again(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    checker.fail_with(LOW)
    checker.fail_with(LOW)
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, _page())
    await _again(client, upstream, conversation, _page(f"{PAGE}<p>again</p>"))
    assert "write it again 2 more time(s)" in _told(upstream)[-1], "the person asked again: a new count"
    artifact = await _artifact(client, conversation)
    assert [(await _checks(client, artifact["id"], v) or {})["turn"] for v in (1, 2)] == [0, 1]


async def test_a_checker_that_fails_or_says_nothing_leaves_the_revision_delivered_and_not_checked(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_core.render_check import NOT_STARTED, SILENT

    checker.queue(None)
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, _page())
    artifact = await _artifact(client, conversation)
    checks = await _checks(client, artifact["id"], 1)
    assert checks is not None and (checks["status"], checks["reason"]) == ("not_checked", SILENT)
    assert f"It was not opened before delivery ({SILENT})." in _told(upstream)[0]

    async def down(_: Any) -> None:
        raise RuntimeError("no node for the sandbox")

    monkeypatch.setattr(checker, "check", down)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", {**_page()[1], "name": "Other"}))
    artifact = await _artifact(client, conversation)
    checks = await _checks(client, artifact["id"], 1)
    assert checks is not None and (checks["status"], checks["reason"]) == ("not_checked", NOT_STARTED)


async def test_an_office_layout_is_checked_and_a_diagram_is_not(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    deck = ("write_artifact", {"name": "Intro", "layout": "slides", "content": DECK})
    flow = ("write_artifact", {"name": "Flow", "layout": "diagram", "content": "flowchart LR\n  A --> B"})
    conversation, _ = await _ask_turn(client, upstream, deck, flow)
    wrote_deck, wrote_flow = _told(upstream)
    assert "showed nothing wrong" in wrote_deck and "opened before delivery" not in wrote_flow
    assert len(checker.asked) == 1, "the diagram is the platform's own page"
    read = await client.get(f"{ME}/{conversation}")
    heads = {a["layout"]: a["id"] for a in read.json()["messages"][-1]["artifacts"]}
    assert (await _checks(client, heads["slides"], 1) or {})["status"] == "passed"
    assert await _checks(client, heads["diagram"], 1) is None


# ───────────────────────── the pod's two routes and its network ─────────────────────────


@pytest.mark.usefixtures("content_host")
async def test_the_pod_reads_the_page_as_the_content_host_serves_it_and_its_answer_is_written_once(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_core.render_check import ORIGIN

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, _page())
    artifact = await _artifact(client, conversation)
    run_id = await _running(artifact["id"], 1)
    url = f"{API}/internal/render-checks/{run_id}"

    refused = await client.get(url, headers=_token("render-another"))
    assert refused.status_code == 403, "a token for another check"
    asked = await client.get(url, headers=_token(run_id))
    assert asked.status_code == 200, asked.text
    page = asked.json()["page"]
    assert asked.json()["exports"] == [] and page["origin"] == ORIGIN
    assert "connect-src 'none'" in page["headers"]["Content-Security-Policy"]
    assert "sandbox allow-scripts" in page["headers"]["Content-Security-Policy"]
    light, dark = (base64.b64decode(page[mode]).decode() for mode in ("light", "dark"))
    assert light.startswith("<!doctype html><style>") and PAGE.removeprefix("<!doctype html>") in light
    assert "color-scheme:light" in light and "color-scheme:dark" in dark, "each mode's own theme"
    assert "--g-primary" in light, "the kit's stylesheet and the theme, as a reader is served them"

    network = await client.get(f"{API}/internal/runs/{run_id}/network", headers=_token(run_id))
    assert network.status_code == 200, network.text
    assert (network.json()["allow"], network.json()["listed"]) == ([], True)

    said = {"status": "failed", "findings": [LOW], "attempt": 2, "turn": 9}
    first = await client.post(url, json=said, headers=_token(run_id))
    assert first.json() == {"status": "recorded"}, first.text
    again = await client.post(url, json={"status": "passed"}, headers=_token(run_id))
    assert again.json() == {"status": "already_over"}
    checks = await _checks(client, artifact["id"], 1)
    assert checks is not None and checks["status"] == "failed"
    assert [{k: v for k, v in f.items() if v is not None} for f in checks["findings"]] == [LOW]
    assert (checks["attempt"], checks["turn"]) == (0, 0), "the platform's own, whatever the pod said"
    assert (await client.get(url, headers=_token(run_id))).status_code == 409, "over: nothing to open"


@pytest.mark.usefixtures("content_host")
async def test_the_pod_is_given_the_title_font_s_faces_at_the_address_the_page_loads_them_from(
    app: FastAPI, client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    """A page wears the organisation's title font from `/libs/theme/` (S102-15): the pod is handed those
    faces, so that the check serves them as the content host does instead of refusing them as foreign
    libraries."""
    from tranibor_api.extensions import reset

    from .test_page_title_font import FACE_PATH, FONT, _files, _provider, _sha
    from .theme_fixtures import sample

    _files(app, {FACE_PATH: FONT})
    _provider(sample())
    try:
        await _house(client)
        conversation, _ = await _ask_turn(client, upstream, _page())
        artifact = await _artifact(client, conversation)
        run_id = await _running(artifact["id"], 1)
        asked = await client.get(f"{API}/internal/render-checks/{run_id}", headers=_token(run_id))
        assert asked.status_code == 200, asked.text
        page = asked.json()["page"]
        ((address, face),) = page["fonts"].items()
        assert address.startswith("theme/") and address.endswith(f"/{_sha(FONT)}.woff2")
        assert base64.b64decode(face) == FONT
        light = base64.b64decode(page["light"]).decode()
        assert f'url("/libs/{address}")' in light, "the very address the page loads the face from"
    finally:
        reset()


async def test_the_pod_reads_an_office_layout_as_the_file_a_download_gives(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    deck = ("write_artifact", {"name": "Intro", "layout": "slides", "content": DECK})
    conversation, _ = await _ask_turn(client, upstream, deck)
    artifact = await _artifact(client, conversation)
    run_id = await _running(artifact["id"], 1)
    asked = await client.get(f"{API}/internal/render-checks/{run_id}", headers=_token(run_id))
    assert asked.status_code == 200, asked.text
    assert asked.json()["page"] is None
    (export,) = asked.json()["exports"]
    assert export["format"] == "pptx"
    deck_file = Presentation(io.BytesIO(base64.b64decode(export["content"])))
    titles = [s.shapes.title.text for s in deck_file.slides if s.shapes.title is not None]
    assert titles[:2] == ["Northwind", "Figures"]
    running = await client.post(
        f"{API}/internal/render-checks/{run_id}", json={"status": "running"}, headers=_token(run_id)
    )
    assert running.json() == {"status": "already_over"}
    assert (await _checks(client, artifact["id"], 1) or {})["status"] == "running", "`running` is no answer"


# ───────────────────────── the sandbox checker ─────────────────────────


async def test_the_sandbox_checker_starts_one_workflow_and_reads_the_pods_answer_on_the_revision(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import render_checks
    from tranibor_api.temporal import get_temporal
    from tranibor_contracts import RenderCheck
    from tranibor_core.render_check import RenderJob

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, _page())
    artifact = await _artifact(client, conversation)
    run_id = await _running(artifact["id"], 1)
    check_id = run_id.removeprefix("render-")
    temporal = get_temporal()
    real = temporal.start_render_check

    async def pod_answers(workflow_id: str, payload: dict[str, Any]) -> str:
        async with session_scope(orgs="*") as session:
            await render_checks.settle(session, check_id, RenderCheck(status="failed", findings=[LOW]))
        return await real(workflow_id, payload)

    monkeypatch.setattr(temporal, "start_render_check", pod_answers)
    monkeypatch.setattr(render_checks, "POLL_SECONDS", 0.01)
    job = RenderJob(check_id=check_id, org_id="o", project_id="p")
    assert await render_checks.SandboxRenderChecker().check(job) is None, "the answer is on the revision"
    assert temporal.started[f"render-check-{check_id}"] == {
        "check_id": check_id,
        "org_id": "o",
        "project_id": "p",
    }
    assert (await _checks(client, artifact["id"], 1) or {})["status"] == "failed"


async def test_the_sandbox_checker_gives_up_when_the_model_may_wait_no_longer(
    monkeypatch: pytest.MonkeyPatch, org: str
) -> None:
    from datetime import timedelta

    from tranibor_api.services import render_checks
    from tranibor_core.render_check import SILENT, RenderJob

    monkeypatch.setattr(render_checks, "ANSWER", timedelta(seconds=0.05))
    monkeypatch.setattr(render_checks, "POLL_SECONDS", 0.01)

    async def still_running(*_: Any) -> bool:
        return True

    monkeypatch.setattr(render_checks, "running", still_running)
    answer = await render_checks.SandboxRenderChecker().check(RenderJob("c1", "o", "p"))
    assert answer is not None and (answer.status, answer.reason) == ("not_checked", SILENT)


def test_the_fake_is_the_checker_of_the_fakes() -> None:
    from tranibor_adapters.fakes.render_check import current_fake_render_checker
    from tranibor_api.services.render_checks import render_checker

    assert render_checker() is current_fake_render_checker()
