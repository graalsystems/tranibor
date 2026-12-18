# SPDX-License-Identifier: Apache-2.0
"""What the queuing executors (`agent_sandbox`, `k8s_job`) read to order their queue (ADR 0321).

The orchestrator sets a run's class and slot (`tranibor_core.admission_order`) on its specification; the
executor writes them as two labels on the objects its queue is read from (the run's Secret and its claim,
or its Job), so that every worker of the deployment orders the same queue the same way, and a run keeps
the class it started with. A label, not an annotation: an operator can list a namespace's waiting runs
by class (`kubectl get secrets -l tranibor/admission=finding`). Written under the new name only: no
selector of a previous release reads them, and an object without them is an agent's run of class `other`.
"""

from __future__ import annotations

from typing import Any

from tranibor_contracts import wire
from tranibor_core.admission_order import Slot, admission_rank, slot_of
from tranibor_core.domain import StageJobSpec

#: The run's admission class (`further-along`, `other`, `finding`).
ADMISSION = wire.label("admission", domain=False)
#: The cap the run counts against (`agent`, `job`).
SLOT = wire.label("slot", domain=False)


def queue_labels(spec: StageJobSpec) -> dict[str, str]:
    """The two labels of a run, as its specification gives them."""
    return {ADMISSION: str(spec.admission.value), SLOT: str(spec.slot.value)}


def _labels(obj: Any) -> dict[str, str]:
    return dict(((obj or {}).get("metadata") or {}).get("labels") or {}) if isinstance(obj, dict) else {}


def slot_label(obj: Any) -> Slot:
    """The slot an object's label names; none is an agent's."""
    return slot_of(_labels(obj).get(SLOT))


def admission_order(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Waiting runs in the order they are admitted: the first class first, the oldest first within one.
    Sorting is stable, and the queued time is the object's `creationTimestamp`, which a replayed start keeps
    (it rewrites the object, it does not make it again)."""
    return sorted(
        items,
        key=lambda item: (
            admission_rank(_labels(item).get(ADMISSION)),
            str((item.get("metadata") or {}).get("creationTimestamp", "")),
        ),
    )
