# SPDX-License-Identifier: Apache-2.0
"""The context pack of a stage: the memory it reads, bounded by role (moved out of `stage.py`)."""

from __future__ import annotations

import asyncio
import inspect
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


#: The least a stage waits for one attempt at its memory. The policy's `memory.read_timeout_ms` (300 ms by
#: default) x 10 gave 3 s, and on 2027-01-02 stages of several projects of one deployment started without
#: memory on "no answer within 3 s" while the same memories answered minutes later: runs that start together
#: read together, and Ecphoria
#: answers them one after another (dev, six reads at once: 0.9 to 2.3 s each, twelve: up to 3.8 s, against
#: 0.2 to 0.8 s alone, the embedding itself staying under 0.7 s). A stage that starts a few seconds later
#: costs little; one that runs without what its project learnt costs the run. Ask keeps its short bound.
STAGE_READ_FLOOR_S = 10.0

#: How many times a stage asks a memory that did not answer before it goes on without it.
STAGE_READ_ATTEMPTS = 2

#: The pause before the second attempt, so that it does not queue behind the same burst of reads.
STAGE_READ_RETRY_PAUSE_S = 1.0


def stage_read_bound(read_timeout_ms: int) -> float:
    """The seconds one attempt at a stage's memory read may take: the policy's `memory.read_timeout_ms` x 10,
    and never less than `STAGE_READ_FLOOR_S`."""
    return max(read_timeout_ms / 1000 * 10, STAGE_READ_FLOOR_S)


def _why(failure: BaseException, timeout: float) -> str:
    if isinstance(failure, TimeoutError):
        return (
            f"no answer within {timeout:g} s (the stage's bound: the policy's memory.read_timeout_ms x 10, "
            f"at least {STAGE_READ_FLOOR_S:g} s)"
        )
    return f"{type(failure).__name__}: {failure}"[:300]


def _takes_timeout(ask: Any) -> bool:
    """Whether the adapter's read takes the stage's bound for its own wait (Ecphoria's
    `checked_context_pack`): its client otherwise gives up at its own `read_timeout_ms` (2 s) before the
    stage's bound is reached."""
    try:
        return "timeout_s" in inspect.signature(ask).parameters
    except (TypeError, ValueError):
        return False


async def _context_pack(
    bundle: Any,
    item: Any,
    plan: StagePlan,
    resolved: Any,
    org_adapter: Any = None,
    reads: MemoryReads | None = None,
) -> ContextPack:
    """Memory bounded by role; a failure yields an empty pack rather than blocking the stage.

    Each memory is asked up to `STAGE_READ_ATTEMPTS` times, each attempt within `stage_read_bound`.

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
    timeout = stage_read_bound(bundle.policy.memory.read_timeout_ms)

    async def read(memory: StageMemory) -> ContextPack:
        adapter = (
            (org_adapter or bundle.adapters.memory) if memory.scope == "global" else bundle.adapters.memory
        )
        # An adapter that can say why a read failed is asked that way; any other still fails by raising.
        ask = getattr(adapter, "checked_context_pack", None) or adapter.context_pack
        kinds = kinds_by_role.get(plan.role)
        own_wait = {"timeout_s": timeout} if _takes_timeout(ask) else {}

        async def ask_for(wanted: list[str] | None) -> ContextPack:
            # The adapter is typed Any (a plugin's or the bundle's): what it answers is a ContextPack.
            return cast(
                ContextPack,
                await ask(
                    memory.namespace, query, list(item.allowed_paths or []), budget_tokens, wanted, **own_wait
                ),
            )

        async def ask_by_kind() -> ContextPack:
            pack = await ask_for(kinds)
            if kinds and not pack.memories and not pack.incidents:
                # A role's kinds say what it reads first, not all it may read: a memory that holds none of
                # them (an operator's held only findings, ticket summaries and run lessons, so every `plan`
                # stage read nothing) is asked again without them, within the same bound.
                return await ask_for(None)
            return pack

        why: list[str] = []
        for attempt in range(STAGE_READ_ATTEMPTS):
            if attempt:
                await asyncio.sleep(STAGE_READ_RETRY_PAUSE_S)
            try:
                return await asyncio.wait_for(ask_by_kind(), timeout=timeout)
            except Exception as failure:
                why.append(_why(failure, timeout))
        # Only a read that failed every attempt is recorded: a second attempt that answered fed the stage.
        if reads is not None:
            reads.failures.append(why[0] if len(set(why)) == 1 else " then ".join(why))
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
