# SPDX-License-Identifier: Apache-2.0
"""The backend a stage runs on and the place it runs at, chosen together (ADR 0305).

A helper of `stage`, not a Temporal activity. A person's subscription is used through its vendor's own CLI
and no other (ADR 0264 §5). A step whose workflow and agent name no backend took the project's default, so a
project on another backend kept every run of a person who had lent their account on the organisation's
gateway, and said nothing of it. Such a step now runs on the CLI its work owner's subscription needs, when
that subscription would serve it.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from temporalio.exceptions import ApplicationError
from tranibor_core import backend_enabled
from tranibor_core.models import ModelPolicy
from tranibor_core.placement import (
    VENDOR_CLI_NOT_USED,
    Placement,
    provider_of,
    vendor_clis,
)

from .placement import StepAsks, place_run
from .plan import StagePlan
from .run_network import run_network
from .stage_backend import _backend_row, _fixed_backend, backend_allowed, step_asks


async def place_stage(
    session: Any,
    bundle: Any,
    item: Any,
    plan: StagePlan,
    agent: Any,
    asks: StepAsks,
    *,
    settings: Any,
    catalogue: ModelPolicy | None,
) -> tuple[str, Placement]:
    """The stage's backend, and where its run goes on it. A backend the step or its agent names is kept; the
    project's default yields to the vendor's CLI of a subscription that would serve the run. Otherwise the run
    is placed as it was, and its `why` says what kept it from that subscription."""

    crossed = bundle.engine.cross_backend_review() and not _fixed_backend(agent)
    # The run's deny list: the instance's, the organisation's ceiling and the project's.
    deny = run_network(bundle, None, settings).deny

    async def place(backend: str, *, asking: bool = False) -> Placement:
        step = await step_asks(
            session, bundle, item, plan, backend, asks, crossed=crossed, catalogue=catalogue
        )
        return await place_run(
            session,
            bundle,
            item,
            backend=backend,
            environment=settings.env,
            deny=deny,
            step=step,
            asking=asking,
            unclaimed=plan.runner_unclaimed,
        )

    backend = str(plan.backend or bundle.config.agent.default_backend)
    if _fixed_backend(agent) or asks.remote or asks.hosted or provider_of(backend) is not None:
        return backend, await place(backend)
    missed: list[tuple[str, str]] = []
    for cli in vendor_clis():
        try:
            would = await place(cli, asking=True)
        except ApplicationError:
            continue  # nowhere on this CLI: the step's own backend says where it goes, or why it does not
        if would.subscription:
            kept = await _kept_from(session, bundle, plan, backend, cli)
            if kept is None:
                placed = await place(cli)
                return cli, replace(
                    placed,
                    why=f"{placed.why}; the step and its agent name no backend, so it runs on `{cli}`, the "
                    f"CLI of that subscription, and not on the project's default, `{backend}` (ADR 0305)",
                )
            missed.append((VENDOR_CLI_NOT_USED, f"it serves runs on `{cli}` only, and {kept}"))
        else:
            missed.extend(would.off_the_lent_one)
    placed = await place(backend)
    if not missed:
        return backend, placed
    return backend, replace(
        placed,
        why=f"{placed.why}; not on the work owner's own subscription: "
        + "; ".join(f"`{code}`: {why}" for code, why in missed),
        passed_over=(*placed.passed_over, *(code for code, _ in missed if code not in placed.passed_over)),
    )


async def _kept_from(session: Any, bundle: Any, plan: StagePlan, backend: str, cli: str) -> str | None:
    """What keeps a run that its work owner's subscription would serve off that subscription's CLI, with who
    changes it; None when nothing does."""
    if plan.backend is not None:
        return f"the step or its agent names the backend `{backend}`"
    if not backend_allowed(bundle, cli):
        allowed = ", ".join(f"`{name}`" for name in bundle.config.agent.allowed_backends)
        return f"the project allows {allowed} only (its settings, Agents and models)"
    row = await _backend_row(session, cli)
    if not backend_enabled(cli, row.enabled if row else None):
        return f"the platform administrator disabled `{cli}`"
    return None


def _callback_url(settings: Any, placement: Placement) -> str:
    """Where the run calls back, without the internal API suffix: the runner's run door for a run placed on a
    person's runner (`TRANIBOR_RUNNER_API_URL`), the address the platform's pods call for every other: a run
    on a lent subscription runs in one of them (ADR 0297)."""
    return str(settings.runner_callback_url if placement.outpost_id else settings.callback_url)


__all__ = ["place_stage"]
