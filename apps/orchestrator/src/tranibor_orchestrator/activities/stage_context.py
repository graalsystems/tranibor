# SPDX-License-Identifier: Apache-2.0
"""The context pack of a stage: the memory it reads, bounded by role (moved out of `stage.py`)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, cast

from tranibor_contracts import ContextPack, StageMemory
from tranibor_core.memory_bindings import merge_context_packs

from .plan import StagePlan


@dataclass
class MemoryReads:
    """What the stage's memory reads did (#3544): whether a read was made, and why each failed one failed.
    A failed read still gives an empty pack, so without this nothing told it from a memory with nothing to
    recall."""

    attempted: bool = False
    failures: list[str] = field(default_factory=list)


def _why(failure: BaseException, timeout: float) -> str:
    if isinstance(failure, TimeoutError):
        return f"no answer within {timeout:g} s (the stage's bound: the policy's memory.read_timeout_ms x 10)"
    return f"{type(failure).__name__}: {failure}"[:300]


async def _context_pack(
    bundle: Any,
    item: Any,
    plan: StagePlan,
    resolved: Any,
    org_adapter: Any = None,
    reads: MemoryReads | None = None,
) -> ContextPack:
    """Memory bounded by role; a failure yields an empty pack rather than blocking the stage.

    Every memory the run reads is queried concurrently (a failing one contributes nothing, the others
    still do) and the packs are merged by precedence (S40-11); a run with the single legacy memory
    gets its pack unmerged, as before. `reads`, when given, collects whether a read was made and why each
    failed one failed (#3544).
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
        # An adapter that can say why a read failed is asked that way; any other still fails by raising.
        ask = getattr(adapter, "checked_context_pack", None) or adapter.context_pack
        try:
            # The adapter is typed Any (a plugin's or the bundle's): what it answers is a ContextPack.
            return cast(
                ContextPack,
                await asyncio.wait_for(
                    ask(
                        memory.namespace,
                        query,
                        list(item.allowed_paths or []),
                        budget_tokens,
                        kinds_by_role.get(plan.role),
                    ),
                    timeout=timeout,
                ),
            )
        except Exception as failure:
            if reads is not None:
                reads.failures.append(_why(failure, timeout))
            return ContextPack.empty(query)

    if reads is not None:
        reads.attempted = True

    packs = await asyncio.gather(*(read(memory) for memory in resolved.memories))
    if len(packs) == 1 and resolved.legacy_scope is not None:
        return packs[0]
    return merge_context_packs(
        [(m.label, pack) for m, pack in zip(resolved.memories, packs, strict=True)], budget_tokens, query
    )
