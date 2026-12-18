# SPDX-License-Identifier: Apache-2.0
"""The order a namespace's queued runs are admitted in, and which cap a run counts against (ADR 0332).

`maxActive` bounds the runs that hold a runner slot at once (ADR 0013). Until ADR 0332 the runs beyond it
were admitted in arrival order alone: on 2026-12-17 a ticket's last steps (its release notes, then the
wait for their approval) queued behind the triage and the plan of six findings the agents had opened
themselves, fifteen runs of one project for three slots. The orchestrator now gives every run, when it
starts it, one of three classes, and the executor admits the first class first, first come first served
within a class:

1. `further-along` — a run of a work item a person already approved something of (an `approval` or a
   `task` request decided and approved, in its current pass), or that already had a run succeed in its
   current pass (it is past its first step). Finishing work comes before starting work.
2. `other` — every other run: the first step of a work item, a replay of a failed first step.
3. `finding` — a run of a work item an agent opened as a finding (`initiated_by` is `finding:<id>`, or a
   finding names it as the work item it created), that no person approved anything of yet: a finding a
   person approved is real work again, and is `further-along`.

The class is a fact of the moment the run started, carried on the run's objects in the cluster (a label);
it never changes afterwards, and it never takes a slot from a run already admitted: there is no preemption.

`slot` says which cap a run counts against. A `job` step (ADR 0056: a command, no model) has its own,
`TRANIBOR_RUNNER_MAX_ACTIVE_JOBS`: it never waits behind the agents and never takes one of their slots.
"""

from __future__ import annotations

from enum import StrEnum


class AdmissionClass(StrEnum):
    """The class a queued run is admitted by, first to last (ADR 0332)."""

    FURTHER_ALONG = "further-along"
    OTHER = "other"
    FINDING = "finding"


class Slot(StrEnum):
    """Which cap a run counts against: the agents' (`maxActive`) or the jobs' (`maxActiveJobs`)."""

    AGENT = "agent"
    JOB = "job"


#: The rank of each class, the lowest admitted first.
_RANK = {AdmissionClass.FURTHER_ALONG: 0, AdmissionClass.OTHER: 1, AdmissionClass.FINDING: 2}


def admission_class(
    *, approved_by_a_person: bool, past_a_step: bool, opened_as_finding: bool
) -> AdmissionClass:
    """The class of a run, from three facts of its work item's current pass (the module says why)."""
    if approved_by_a_person:
        return AdmissionClass.FURTHER_ALONG
    if opened_as_finding:
        return AdmissionClass.FINDING
    return AdmissionClass.FURTHER_ALONG if past_a_step else AdmissionClass.OTHER


def admission_rank(value: str | None) -> int:
    """The rank of a class as a label carries it; a run without one (written by a release before ADR 0332,
    or by hand) and an unknown value rank as `other`, never ahead of a run that has a class."""
    try:
        return _RANK[AdmissionClass(value or AdmissionClass.OTHER)]
    except ValueError:
        return _RANK[AdmissionClass.OTHER]


def slot_of(value: str | None) -> Slot:
    """The slot a label names; a run without one is an agent's (every run was, before ADR 0332)."""
    return Slot.JOB if value == Slot.JOB else Slot.AGENT
