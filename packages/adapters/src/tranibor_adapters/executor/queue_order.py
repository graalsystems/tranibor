# SPDX-License-Identifier: Apache-2.0
"""What the queuing executors (`agent_sandbox`, `k8s_job`) read to order their queue (ADR 0332).

The orchestrator sets a run's class and slot (`tranibor_core.admission_order`) on its specification; the
executor writes them as two labels on the objects its queue is read from (the run's Secret and its claim,
or its Job), so that every worker of the deployment orders the same queue the same way, and a run keeps
the class it started with. A label, not an annotation: an operator can list a namespace's waiting runs
by class (`kubectl get secrets -l tranibor/admission=finding`). Written under the new name only: no
selector of a previous release reads them, and an object without them is an agent's run of class `other`.

The run's project is a third label (ADR 0333): `runner.maxActivePerProject` bounds the agent slots one
project holds at once, so a project that opened fifteen runs does not take every slot of a namespace the
others share. A run whose project holds its share is passed over, and the free slot goes to the next run in
admission order: the share filters the waiting runs, it does not change the order.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from tranibor_contracts import wire
from tranibor_core.admission_order import Slot, admission_rank, slot_of
from tranibor_core.domain import StageJobSpec

#: The run's admission class (`further-along`, `other`, `finding`).
ADMISSION = wire.label("admission", domain=False)
#: The cap the run counts against (`agent`, `job`).
SLOT = wire.label("slot", domain=False)
#: The project the run belongs to (ADR 0333): what its share is counted by.
PROJECT = wire.label("project", domain=False)


def queue_labels(spec: StageJobSpec) -> dict[str, str]:
    """The labels of a run the queue reads, as its specification gives them."""
    return {ADMISSION: str(spec.admission.value), SLOT: str(spec.slot.value), PROJECT: spec.project_slug}


def _labels(obj: Any) -> dict[str, str]:
    return dict(((obj or {}).get("metadata") or {}).get("labels") or {}) if isinstance(obj, dict) else {}


def project_label(obj: Any) -> str:
    """The project an object's label names, under either name; empty when it names none (a Secret written
    before ADR 0333 carried no project)."""
    labels = _labels(obj)
    return labels.get(PROJECT) or labels.get(wire.former_label("project", domain=False)) or ""


def held_by_project(running: Iterable[Any]) -> Counter[str]:
    """How many slots each project holds, from the objects of its runs that hold one."""
    return Counter(project for project in map(project_label, running) if project)


def slot_label(obj: Any) -> Slot:
    """The slot an object's label names; none is an agent's."""
    return slot_of(_labels(obj).get(SLOT))


def admission_key(item: dict[str, Any]) -> tuple[int, str]:
    """THE key the queue is ordered by (ADR 0332): the rank of the run's class, then its queued time, the
    object's `creationTimestamp` (which a replayed start keeps: it rewrites the object, it does not make it
    again). Every ordering of a waiting run goes through it. A rule that bounds what may be admitted (a
    quota) filters the waiting runs before `next_in_line`; it does not change this key."""
    return (
        admission_rank(_labels(item).get(ADMISSION)),
        str((item.get("metadata") or {}).get("creationTimestamp", "")),
    )


def admission_order(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Waiting runs in the order they are admitted: the first class first, the oldest first within one."""
    return sorted(items, key=admission_key)


def next_in_line(
    waiting: list[dict[str, Any]],
    free: int,
    *,
    held: Mapping[str, int] | None = None,
    per_project: int = 0,
) -> set[str]:
    """The names of the waiting runs a free slot goes to: the first `free` in admission order, none when
    no slot is free.

    With `per_project` (ADR 0333), a run whose project already holds `per_project` slots (`held`, plus the
    runs of it chosen before in this same pass) is passed over, and the slot goes to the next one. A run
    whose object names no project is never passed over: its share cannot be counted."""
    chosen: set[str] = set()
    counts = Counter(held or {})
    for item in admission_order(waiting):
        if len(chosen) >= max(free, 0):
            break
        project = project_label(item)
        if per_project and project and counts[project] >= per_project:
            continue
        counts[project] += 1
        chosen.add(str((item.get("metadata") or {}).get("name")))
    return chosen
