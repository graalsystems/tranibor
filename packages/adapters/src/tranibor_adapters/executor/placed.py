# SPDX-License-Identifier: Apache-2.0
"""A run placed on a person's runner is offered there, beside the platform's executor (ADR 0262 §6).

A personal installation has one executor, the outpost's (ADR 0242 §6). A hosted deployment that serves
personal runners (`TRANIBOR_PERSONAL_RUNNERS`) has two places: the platform's own executor, which starts
every run placed on the platform, and each person's runner, which claims the runs placed on it.
`PlacedRunExecutor` holds both and sends each run where placement put it:

- a run placed on its work owner's runner, on their own subscription, goes to the outpost executor, which
  offers it and starts nothing; the orchestrator states it on the run's spec (`placed_on_a_runner`, from the
  run's recorded placement, `activities.placement.start_facts`);
- every other run goes to the platform's executor, which may itself route (`RoutingExecutor`, ADR 0072).

The choice is made once, at `start`, and never the other way round: a run placed on a runner is never
started on the platform, and a run placed on the platform is never offered to a runner. `start_run` checks it
before anything is minted (`tranibor_core.placement.refusal_at_start`, on `capabilities_to_start`), and each
executor refuses on its own what it cannot honour. Everything after is routed by `ref.kind`, which the
orchestrator persists per run (`runs.executor_kind`): status, logs, cancel, renew, suspend, resume and the
result's fetch reach the executor that started the run.

What the wrapper says of itself (`kind`, `capabilities`) is the platform executor's: it is the deployment's
default, and what a run on a runner can do is asked per run (`capabilities_for`, `capabilities_to_start`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from tranibor_core import ExecRef, ExecStatus, StageJobSpec

from ..base import Executor


class PlacedRunExecutor:
    def __init__(self, platform: Executor, runner: Executor) -> None:
        #: The platform's own executor: every run placed on the platform, and the deployment's default.
        self.platform = platform
        #: The outpost executor: the runs placed on a person's runner, and no other.
        self.runner = runner
        #: What the default executor can do. A run on a runner does less: ask `capabilities_for`.
        self.capabilities: frozenset[str] = frozenset(platform.capabilities)

    @property
    def kind(self) -> Any:
        return getattr(self.platform, "kind", None)

    def _taker(self, spec: StageJobSpec) -> Executor:
        """The executor that takes this run: its placement's, read from the spec."""
        return self.runner if spec.placed_on_a_runner else self.platform

    def _delegate(self, ref: ExecRef) -> Executor:
        return self.runner if str(ref.kind) == str(getattr(self.runner, "kind", "")) else self.platform

    def capabilities_for(self, ref: ExecRef) -> frozenset[str]:
        """What the executor that runs THIS run can do."""
        delegate = self._delegate(ref)
        capabilities_for = getattr(delegate, "capabilities_for", None)
        if capabilities_for is not None:
            return frozenset(capabilities_for(ref))
        return frozenset(delegate.capabilities)

    def capabilities_to_start(self, spec: StageJobSpec) -> frozenset[str]:
        """What the executor that would take THIS run can do, before it starts: a run placed on a runner is
        claimed there (`claim`), so the orchestrator mints it no token and no key (ADR 0262 §4)."""
        taker = self._taker(spec)
        capabilities_to_start = getattr(taker, "capabilities_to_start", None)
        if capabilities_to_start is not None:
            return frozenset(capabilities_to_start(spec))
        return frozenset(taker.capabilities)

    async def start(self, spec: StageJobSpec) -> ExecRef:
        return await self._taker(spec).start(spec)

    async def status(self, ref: ExecRef) -> ExecStatus:
        return await self._delegate(ref).status(ref)

    async def image_wait(self, ref: ExecRef) -> str | None:
        """`KubernetesJobExecutor.image_wait` of the run's executor; None for one that cannot tell."""
        image_wait = getattr(self._delegate(ref), "image_wait", None)
        return await image_wait(ref) if image_wait is not None else None

    def logs(self, ref: ExecRef) -> AsyncIterator[str]:
        return self._delegate(ref).logs(ref)

    async def cancel(self, ref: ExecRef) -> None:
        await self._delegate(ref).cancel(ref)

    async def renew(self, ref: ExecRef, run_token: str, *, gateway_key: str | None = None) -> None:
        renew = getattr(self._delegate(ref), "renew", None)
        if renew is not None:
            await renew(ref, run_token, gateway_key=gateway_key)

    async def suspend(self, ref: ExecRef, until: datetime) -> bool:
        suspend = getattr(self._delegate(ref), "suspend", None)
        return bool(await suspend(ref, until)) if suspend is not None else False

    async def resume(
        self, ref: ExecRef, run_token: str, until: datetime, *, gateway_key: str | None = None
    ) -> bool:
        resume = getattr(self._delegate(ref), "resume", None)
        if resume is None:
            return False
        return bool(await resume(ref, run_token, until, gateway_key=gateway_key))

    async def fetch_result(self, ref: ExecRef) -> Any:
        """The result the run's own executor published, None when it publishes none (a runner posts its
        result to the run's journal and nowhere else)."""
        fetch = getattr(self._delegate(ref), "fetch_result", None)
        return await fetch(ref) if fetch is not None else None


__all__ = ["PlacedRunExecutor"]
