# SPDX-License-Identifier: Apache-2.0
"""The context pack of a stage: the memory it reads, bounded by role (moved out of `stage.py`)."""

from __future__ import annotations

import asyncio
from typing import Any, cast

from tranibor_contracts import ContextPack, StageMemory
from tranibor_core.memory_bindings import merge_context_packs

from .plan import StagePlan


async def _context_pack(
    bundle: Any, item: Any, plan: StagePlan, resolved: Any, org_adapter: Any = None
) -> ContextPack:
    """Memory bounded by role; a failure yields an empty pack rather than blocking the stage.

    Every memory the run reads is queried concurrently (a failing one contributes nothing, the others
    still do) and the packs are merged by precedence (S40-11); a run with the single legacy memory
    gets its pack unmerged, as before.
    """
    engine = bundle.engine
    budget_tokens = engine.memory_budget(plan.role)
    if budget_tokens <= 0 or not resolved.memories:
        return ContextPack.empty(item.title)
    kinds_by_role = {
        "refine": ["decision", "incident", "ticket_summary"],
        "plan": ["decision", "convention"],
        "implement": ["convention", "run_lesson", "hotspot"],
        "review": ["incident", "hotspot", "decision"],
        "verify": ["flaky_test", "run_lesson"],
    }
    query = f"{item.title}\n{(item.documents or {}).get('spec_markdown', '')}"[:2000]
    timeout = bundle.policy.memory.read_timeout_ms / 1000 * 10

    async def read(memory: StageMemory) -> ContextPack:
        adapter = (
            (org_adapter or bundle.adapters.memory) if memory.scope == "global" else bundle.adapters.memory
        )
        try:
            # The adapter is typed Any (a plugin's or the bundle's): what it answers is a ContextPack.
            return cast(
                ContextPack,
                await asyncio.wait_for(
                    adapter.context_pack(
                        memory.namespace,
                        query,
                        list(item.allowed_paths or []),
                        budget_tokens,
                        kinds_by_role.get(plan.role),
                    ),
                    timeout=timeout,
                ),
            )
        except (TimeoutError, Exception):
            return ContextPack.empty(query)

    packs = await asyncio.gather(*(read(memory) for memory in resolved.memories))
    if len(packs) == 1 and resolved.legacy_scope is not None:
        return packs[0]
    return merge_context_packs(
        [(m.label, pack) for m, pack in zip(resolved.memories, packs, strict=True)], budget_tokens, query
    )
