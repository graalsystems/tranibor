# SPDX-License-Identifier: Apache-2.0
"""The pod that asks a person's lent AI account whether it answers (S89-96, ADR 0306).

`check_account` is replayable (ADR 0008): the executor starts one pod per check id, and a check that has ended
starts nothing. It opens the token of the account the check asks about, for that pod's Secret alone, waits for
the pod, then removes it and the Secret with it, whatever happened. The pod posts the answer itself; a check
it left without one is closed `failed`.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any

from temporalio import activity
from tranibor_api.security import mint_run_token
from tranibor_api.services import lent_checks
from tranibor_contracts import wire
from tranibor_contracts.enums import RunCredential
from tranibor_core import ExecRef, StageJobSpec
from tranibor_core.account_check import CHECK_COMMAND, FAILED, WAIT, check_run_id
from tranibor_core.domain import RUN_CREDENTIAL_ENV, RUN_PLACE_ENV, RUN_PROVIDER_ENV
from tranibor_core.placement import PLATFORM

from ..config import get_settings
from .base import db, project_bundle
from .execution import _runner_namespace, runner_environment

#: Between two looks at the pod.
POLL_SECONDS = 2.0


@activity.defn(name="check_account")
async def check_account(payload: dict[str, Any]) -> dict[str, Any]:
    check_id, project_id = str(payload["check_id"]), str(payload["project_id"])
    started = await _start(check_id, project_id)
    if started is None:
        return {"state": "over"}
    executor, ref = started
    try:
        if ref is not None:
            await _wait(executor, ref)
    finally:
        if ref is not None:
            with contextlib.suppress(Exception):  # gone already
                await executor.cancel(ref)
    async with db() as session:
        silent = await lent_checks.settle(session, check_id, FAILED, [])
    return {"state": FAILED if silent else "answered"}


async def _start(check_id: str, project_id: str) -> tuple[Any, ExecRef | None] | None:
    """The executor and the check's pod on it; no pod when the executor refused it, None when there is nothing
    to ask any more."""
    settings = get_settings()
    async with db() as session:
        opened = await lent_checks.opened(session, check_id, project_id)
        if opened is None:
            await lent_checks.settle(session, check_id, FAILED, [])
            return None
        bundle = await project_bundle(session, project_id)
        run_id = check_run_id(check_id)
        namespace = _runner_namespace(settings, bundle.slug)
        minutes = int(WAIT.total_seconds() // 60)
        spec = StageJobSpec(
            run_id=run_id,
            project_slug=bundle.slug,
            namespace=namespace,
            runner_image=settings.runner_image,
            api_url=f"{settings.callback_url}/api/v1/internal",
            run_token=mint_run_token(
                run_id, project_slug=bundle.slug, work_item_key=run_id, ttl_minutes=minutes + 5
            ),
            subscription_token=opened.token,
            subscription_provider=opened.account.provider,
            timeout_minutes=minutes,
            runtime_class=settings.runner_runtime_class or None,
            env={
                **runner_environment(settings, namespace),
                RUN_PLACE_ENV: PLATFORM,
                RUN_CREDENTIAL_ENV: RunCredential.SUBSCRIPTION.value,
                RUN_PROVIDER_ENV: opened.account.provider,
            },
            labels=wire.labels_with_former(
                {
                    wire.label("project", domain=False): bundle.slug,
                    wire.label("run-id", domain=False): run_id,
                }
            ),
            # No `environment`: as a hosted session's pod, it is not judged on its agent's isolation (ADR
            # 0222). The CLI is given one fixed sentence and no tool: no model's word runs anything there.
            runner_command=[CHECK_COMMAND],
        )
        executor = bundle.adapters.executor
    try:
        return executor, await executor.start(spec)
    except Exception as refused:
        activity.logger.warning("account_check.not_started: %s", str(refused)[:300])
        return executor, None


async def _wait(executor: Any, ref: ExecRef) -> None:
    """Until the pod ends, or `WAIT`: a warm sandbox is given its work by these looks too."""
    deadline = time.monotonic() + WAIT.total_seconds()
    while time.monotonic() < deadline:
        with contextlib.suppress(Exception):  # one look missed is not an end
            if (await executor.status(ref)).finished:
                return
        activity.heartbeat()
        await asyncio.sleep(POLL_SECONDS)


__all__ = ["check_account"]
