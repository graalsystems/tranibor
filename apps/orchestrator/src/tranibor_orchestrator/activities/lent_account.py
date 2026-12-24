# SPDX-License-Identifier: Apache-2.0
"""The pods that use an AI account a person lent, and are no run: the check that asks whether it answers
(S89-96, ADR 0306) and a turn of a discussion it answers (S89-97, ADR 0307).

Both activities are replayable (ADR 0008): the executor starts one pod per check or turn, and one that has
ended starts nothing. Each opens the token of the account it is about, for that pod's Secret alone, waits for
the pod, then removes it and the Secret with it, whatever happened. The pod posts what it has to say itself;
a check or a turn it left without a word is closed as failed.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from temporalio import activity
from tranibor_api.security import mint_run_token
from tranibor_api.services import lent_checks, lent_turns
from tranibor_contracts import wire
from tranibor_contracts.enums import RunCredential
from tranibor_core import ExecRef, StageJobSpec, account_check, lent_turn
from tranibor_core.domain import RUN_CREDENTIAL_ENV, RUN_PLACE_ENV, RUN_PROVIDER_ENV
from tranibor_core.hosted import turn_run_id
from tranibor_core.placement import PLATFORM

from ..config import get_settings
from .base import ProjectBundle, db, project_bundle
from .execution import _runner_namespace, runner_environment

#: Between two looks at the pod.
POLL_SECONDS = 2.0
#: Between two looks while a turn's pod starts: a look is what gives a warm sandbox its work, and its person
#: waits.
FIRST_POLL_SECONDS = 0.5
#: How long those last.
FIRST_LOOKS = 20.0


@activity.defn(name="check_account")
async def check_account(payload: dict[str, Any]) -> dict[str, Any]:
    check_id, project_id = str(payload["check_id"]), str(payload["project_id"])
    async with db() as session:
        opened = await lent_checks.opened(session, check_id, project_id)
        if opened is None:
            await lent_checks.settle(session, check_id, account_check.FAILED, [])
            return {"state": "over"}
        spec, executor = _pod(
            await project_bundle(session, project_id),
            account_check.check_run_id(check_id),
            account_check.CHECK_COMMAND,
            opened.account.provider,
            opened.token,
            account_check.WAIT,
        )
    await run_pod(executor, spec, account_check.WAIT)
    async with db() as session:
        silent = await lent_checks.settle(session, check_id, account_check.FAILED, [])
    return {"state": account_check.FAILED if silent else "answered"}


@activity.defn(name="serve_lent_turn")
async def serve_lent_turn(payload: dict[str, Any]) -> dict[str, Any]:
    conversation_id, number = str(payload["conversation_id"]), int(payload["number"])
    async with db() as session:
        opened = await lent_turns.opened(session, conversation_id, number)
        if opened is None:
            silent = await lent_turns.end_silent(session, conversation_id, number)
            return {"state": "failed" if silent else "over"}
        spec, executor = _pod(
            await project_bundle(session, opened.project_id),
            turn_run_id(conversation_id, number),
            lent_turn.TURN_COMMAND,
            opened.provider,
            opened.token,
            lent_turn.WAIT,
        )

    async def over() -> bool:
        async with db() as session:
            return not await lent_turns.running(session, conversation_id, number)

    await run_pod(executor, spec, lent_turn.WAIT, over, quick=True)
    async with db() as session:
        silent = await lent_turns.end_silent(session, conversation_id, number)
    return {"state": "failed" if silent else "answered"}


def _pod(
    bundle: ProjectBundle, run_id: str, command: str, provider: str, token: str, wait: timedelta
) -> tuple[StageJobSpec, Any]:
    settings = get_settings()
    namespace = _runner_namespace(settings, bundle.slug)
    minutes = int(wait.total_seconds() // 60)
    spec = StageJobSpec(
        run_id=run_id,
        project_slug=bundle.slug,
        namespace=namespace,
        runner_image=settings.runner_image,
        api_url=f"{settings.callback_url}/api/v1/internal",
        run_token=mint_run_token(
            run_id, project_slug=bundle.slug, work_item_key=run_id, ttl_minutes=minutes + 5
        ),
        subscription_token=token,
        subscription_provider=provider,
        timeout_minutes=minutes,
        runtime_class=settings.runner_runtime_class or None,
        env={
            **runner_environment(settings, namespace),
            RUN_PLACE_ENV: PLATFORM,
            RUN_CREDENTIAL_ENV: RunCredential.SUBSCRIPTION.value,
            RUN_PROVIDER_ENV: provider,
        },
        labels=wire.labels_with_former(
            {
                wire.label("project", domain=False): bundle.slug,
                wire.label("run-id", domain=False): run_id,
            }
        ),
        # No `environment`: as a hosted session's pod, it is not judged on its agent's isolation (ADR 0222).
        # The CLI has none of its own tools: no model's word runs anything there, and a turn's calls are the
        # platform's own routes.
        runner_command=[command],
    )
    return spec, bundle.adapters.executor


async def run_pod(
    executor: Any,
    spec: StageJobSpec,
    wait: timedelta,
    over: Callable[[], Awaitable[bool]] | None = None,
    *,
    quick: bool = False,
    seen: Callable[[ExecRef], Awaitable[None]] | None = None,
) -> bool:
    """The pod, from its start to its removal; False when the executor refused it, and nothing was waited for.
    The render check's pod is run the same way (`activities/render_check.py`), and `seen` looks at it too."""
    try:
        ref = await executor.start(spec)
    except Exception as refused:
        activity.logger.warning("lent_account.pod_not_started: %s", str(refused)[:300])
        return False
    try:
        await _wait(executor, ref, wait, over, quick=quick, seen=seen)
    finally:
        with contextlib.suppress(Exception):  # gone already
            await executor.cancel(ref)
    return True


async def _wait(
    executor: Any,
    ref: ExecRef,
    wait: timedelta,
    over: Callable[[], Awaitable[bool]] | None,
    *,
    quick: bool,
    seen: Callable[[ExecRef], Awaitable[None]] | None,
) -> None:
    """Until the pod ends, what it is for is `over`, or `wait`: a warm sandbox is given its work by these
    looks too."""
    began = time.monotonic()
    while (waited := time.monotonic() - began) < wait.total_seconds():
        with contextlib.suppress(Exception):  # one look missed is not an end
            finished = (await executor.status(ref)).finished
            if seen is not None:
                with contextlib.suppress(Exception):  # what it looks for is a note, never the pod's end
                    await seen(ref)
            if finished or (over is not None and await over()):
                return
        activity.heartbeat()
        await asyncio.sleep(FIRST_POLL_SECONDS if quick and waited < FIRST_LOOKS else POLL_SECONDS)


__all__ = ["check_account", "run_pod", "serve_lent_turn"]
