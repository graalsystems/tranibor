# SPDX-License-Identifier: Apache-2.0
"""The pass that moves an app's customers (S112-43). What it does is `services/apps/rollouts.py`, which
reads the rows and writes them: doing an activity again changes nothing that was done."""

from __future__ import annotations

from typing import Any

from temporalio import activity

from .base import rollout_passes


@activity.defn(name="plan_app_rollout_wave")
async def plan_app_rollout_wave(payload: dict[str, Any]) -> dict[str, Any]:
    """`running` with the steps to move, `waiting`, `stopped` or `done`."""
    return await rollout_passes.next_wave(payload["org"], payload["rollout_id"])


@activity.defn(name="move_app_customer")
async def move_app_customer(payload: dict[str, Any]) -> str:
    """One customer, in one transaction; its step says how it ended."""
    return await rollout_passes.move_customer(payload["org"], payload["rollout_id"], payload["step_id"])
