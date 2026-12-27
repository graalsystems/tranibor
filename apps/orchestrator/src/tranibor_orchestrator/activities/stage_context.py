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
        kinds = kinds_by_role.get(plan.role)

        async def ask_for(wanted: list[str] | None) -> ContextPack:
            # The adapter is typed Any (a plugin's or the bundle's): what it answers is a ContextPack.
            return cast(
                ContextPack,
                await ask(memory.namespace, query, list(item.allowed_paths or []), budget_tokens, wanted),
            )

        async def ask_by_kind() -> ContextPack:
            pack = await ask_for(kinds)
            if kinds and not pack.memories and not pack.incidents:
                # A role's kinds say what it reads first, not all it may read: a memory that holds none of
                # them (an operator's held only findings, ticket summaries and run lessons, so every `plan`
                # stage read nothing) is asked again without them, within the same bound.
                return await ask_for(None)
            return pack

        try:
            return await asyncio.wait_for(ask_by_kind(), timeout=timeout)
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


def held_inputs(declared: list[str], documents: dict[str, Any]) -> list[str]:
    """The step's declared inputs as its runner reads them. `merge_conflict` is listed only while the work
    item holds one (ADR 0315): the runner merges the base branch into the work branch for a step whose
    inputs name it, so a step that declares it merges only when a merge was refused on a conflict, not on
    every pass (a fix of the CI that has nothing to do with the base branch)."""
    from tranibor_core.dsl.flow import MERGE_CONFLICT_DOCUMENT

    return [
        name for name in declared if name != MERGE_CONFLICT_DOCUMENT or documents.get(MERGE_CONFLICT_DOCUMENT)
    ]
