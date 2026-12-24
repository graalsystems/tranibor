# SPDX-License-Identifier: Apache-2.0
"""The pod that opens a revision before it is delivered (ADR 0309 §6, S97-04): a pod of the platform that is
no run, started as an account check's is (ADR 0306, `lent_account.py`).

Replayable (ADR 0008): a check that has ended starts nothing, and the executor starts one pod per name. The
pod is the job image `render-check` (`TRANIBOR_JOB_IMAGES`), built FROM the release's runner: the runner's
`render-check` command fetches what to open, runs the checker with no network and posts what it showed. It is
started under the person's own space's executor and runtime class, with a run token for `render-{id}` alone,
no gateway key and no model: no step of it costs a token, and its time is bounded by `WAIT`. Its network is
empty (`services.render_checks.network`). Once it ends, a check it
left without an answer is `not_checked`. While the pod's container waits for its image, the revision's running
check says so: the cause recorded if the time runs out (#3531).
"""

from __future__ import annotations

from typing import Any

from temporalio import activity
from tranibor_api.security import mint_run_token
from tranibor_api.services import render_checks
from tranibor_contracts import wire
from tranibor_core import ExecRef, StageJobSpec
from tranibor_core.images import image_wait_said
from tranibor_core.render_check import (
    CHECK_COMMAND,
    JOB_IMAGE,
    NO_CHECKER,
    NOT_STARTED,
    SILENT,
    WAIT,
    render_run_id,
)

from ..config import get_settings
from .base import ProjectBundle, db, project_bundle
from .execution import _runner_namespace, runner_environment
from .lent_account import run_pod

#: A browser and LibreOffice want more than a step's default.
CPU = "2"
MEMORY = "3Gi"


def _spec(bundle: ProjectBundle, check_id: str, image: str) -> StageJobSpec:
    settings = get_settings()
    namespace = _runner_namespace(settings, bundle.slug)
    run_id = render_run_id(check_id)
    minutes = int(WAIT.total_seconds() // 60)
    return StageJobSpec(
        run_id=run_id,
        project_slug=bundle.slug,
        namespace=namespace,
        runner_image=image,
        api_url=f"{settings.callback_url}/api/v1/internal",
        run_token=mint_run_token(
            run_id, project_slug=bundle.slug, work_item_key=run_id, ttl_minutes=minutes + 5
        ),
        timeout_minutes=minutes,
        runtime_class=settings.runner_runtime_class or None,
        env=runner_environment(settings, namespace),
        labels=wire.labels_with_former(
            {
                wire.label("project", domain=False): bundle.slug,
                wire.label("run-id", domain=False): run_id,
            }
        ),
        cpu=CPU,
        memory=MEMORY,
        # No `environment`: as an account check's pod, it starts no agent and is not judged on its isolation
        # (ADR 0222). No gateway key, no subscription: nothing in it calls a model.
        runner_command=[CHECK_COMMAND],
    )


@activity.defn(name="check_render")
async def check_render(payload: dict[str, Any]) -> dict[str, Any]:
    check_id, project_id = str(payload["check_id"]), str(payload["project_id"])
    image = get_settings().job_images.get(JOB_IMAGE)
    async with db() as session:
        if not await render_checks.running(session, check_id):  # ended, or never began: replayed
            return {"state": "over"}
        if image is None:
            await render_checks.settle(session, check_id, render_checks.not_checked(NO_CHECKER))
            return {"state": "not_checked"}
        bundle = await project_bundle(session, project_id)
        spec, executor = _spec(bundle, check_id, image), bundle.adapters.executor

    async def over() -> bool:
        """The pod posted what it saw: the person is waiting, it need not be waited for to its end."""
        async with db() as session:
            return not await render_checks.running(session, check_id)

    noted: str | None = None

    async def seen(ref: ExecRef) -> None:
        nonlocal noted
        image_wait = getattr(executor, "image_wait", None)
        reason = await image_wait(ref) if image_wait is not None else None
        said = f"the check's container had not started: {image_wait_said(reason)}" if reason else None
        if said != noted:
            async with db() as session:
                await render_checks.note_wait(session, check_id, said)
            noted = said

    started = await run_pod(executor, spec, WAIT, over, quick=True, seen=seen)
    async with db() as session:
        reason = SILENT if started else NOT_STARTED
        silent = await render_checks.settle(session, check_id, render_checks.not_checked(reason))
    return {"state": "not_checked" if silent else "answered"}


__all__ = ["check_render"]
