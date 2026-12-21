# SPDX-License-Identifier: Apache-2.0
"""Steps that start together from one state and meet in another (ADR 0330): what the interpreter decides.

Pure functions, like the engine's: the interpreter runs the steps, these say which steps a selected transition
starts and where the work item goes once every step has ended.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from tranibor_contracts import RUN_ACTORS, ParallelGroup, SystemActor, Transition, Workflow

from ..gates import ALREADY_FIXED_GATE
from .engine import Decision

if TYPE_CHECKING:
    from .validator import ValidationReport


def parallel_steps(wf: Workflow, transition: Transition) -> tuple[ParallelGroup, list[Transition]] | None:
    """The group `transition` starts with, and its steps in the group's order; `None` for a step alone.

    `None` too when a step the group names is not a transition of the workflow: the validator refuses such
    a workflow, and a stored one that slipped through runs its selected step alone rather than fail."""
    group = wf.parallel_group(transition)
    if group is None:
        return None
    by_id = {t.id: t for t in wf.transitions if t.id is not None and t.from_ == group.from_}
    steps = [by_id[name] for name in group.steps if name in by_id]
    return (group, steps) if len(steps) == len(group.steps) else None


def after_parallel(
    group: ParallelGroup, decided: Sequence[tuple[Transition, Decision]]
) -> tuple[Transition, Decision]:
    """Where the work item goes once every step of `group` has ended, and the step that sends it there.

    Every step passed (its result accepted, its guarantees green): `join`, with each step's reason. Otherwise
    the first step, in the group's order, that did not pass decides, with its own decision: its `on_fail`,
    its `on_changes_requested`, its escalation or its question. The steps that passed are not kept: the next
    time the work item leaves `from`, every step runs again."""
    for transition, decision in decided:
        if not (decision.accepted and decision.next_state == group.join):
            return transition, decision
    reasons = "; ".join(f"{t.key}: {d.reason}" for t, d in decided)
    first = decided[0][0]
    return first, Decision(group.join, reason=f"every step passed ({reasons})"[:300], accepted=True)


def check_parallel(wf: Workflow, report: ValidationReport, source: Any) -> None:
    """A group runs as declared or is refused (ADR 0330): what the document alone can say.

    - `from` and `join` are states, distinct; one group per state, a transition in one group at most.
    - Each step is a transition from `from` to `join`, with an `id`, carried by an agent or a job: a person's
      step or a platform's has nothing to run beside another.
    - A step is never conditional (`when`, `repairs`): the group starts whole or not at all. It publishes
      nothing (`publish`): what a step's result was accepted with is one value per work item today.
    - The steps' outputs have distinct names: two steps writing `verdict` would leave the next step one of
      the two, whichever ended last. Rename one (`security_verdict`).
    - Nothing else leaves `from` by default: a transition without `when` declared beside the steps would be
      taken instead of the group, or never; nor an "already fixed" exit, which follows one step alone.
    """
    states = set(wf.states)
    seen_states: set[str] = set()
    seen_steps: set[str] = set()
    for index, group in enumerate(wf.parallel or ()):
        location: list[str | int] = ["parallel", index]
        for name, label in ((group.from_, "from"), (group.join, "join")):
            if name not in states:
                report.error(
                    "parallel.state_unknown",
                    f"unknown state in `{label}`: {name}",
                    [*location, label],
                    source,
                )
        if group.from_ == group.join:
            report.error(
                "parallel.join_is_from",
                "the steps meet in another state than the one they leave",
                location,
                source,
            )
        if group.from_ in seen_states:
            report.error(
                "parallel.state_twice",
                f"two groups leave `{group.from_}`: merge them into one",
                location,
                source,
            )
        seen_states.add(group.from_)
        _check_steps(wf, group, location, seen_steps, report, source)
        _check_the_state_has_no_other_default(wf, group, location, report, source)


def _check_steps(
    wf: Workflow,
    group: ParallelGroup,
    location: list[str | int],
    seen_steps: set[str],
    report: ValidationReport,
    source: Any,
) -> None:
    by_id = {t.id: t for t in wf.transitions if t.id is not None}
    writers: dict[str, str] = {}
    for s_index, name in enumerate(group.steps):
        where = [*location, "steps", s_index]
        if name in seen_steps:
            report.error("parallel.step_twice", f"`{name}` is a step of two groups", where, source)
        seen_steps.add(name)
        step = by_id.get(name)
        if step is None:
            report.error("parallel.step_unknown", f"no transition has the id `{name}`", where, source)
            continue
        if step.from_ != group.from_ or step.to != group.join:
            report.error(
                "parallel.step_route",
                f"`{name}` goes from `{step.from_}` to `{step.to}`: a step of this group goes from "
                f"`{group.from_}` to `{group.join}`",
                where,
                source,
            )
        if not isinstance(wf.actor_of(step), RUN_ACTORS):
            report.error(
                "parallel.step_actor",
                f"`{name}` is not carried by an agent or a job: only a run can run beside another",
                where,
                source,
            )
        conditional = [field for field in ("when", "repairs", "publish") if getattr(step, field) is not None]
        if conditional:
            report.error(
                "parallel.step_conditional",
                f"`{name}` declares {', '.join(f'`{f}`' for f in conditional)}: a step of a group starts "
                "with the group and publishes nothing of its own",
                where,
                source,
            )
        for output in step.written_outputs():
            if output in writers and writers[output] != name:
                report.error(
                    "parallel.output_clash",
                    f"`{name}` and `{writers[output]}` both write `{output}`: rename one, the next step "
                    "would read whichever ended last",
                    where,
                    source,
                )
            writers.setdefault(output, name)


def _check_the_state_has_no_other_default(
    wf: Workflow, group: ParallelGroup, location: list[str | int], report: ValidationReport, source: Any
) -> None:
    for t in wf.transitions_from(group.from_):
        if t.id in group.steps or t.when is not None or t.repairs is not None:
            continue
        if isinstance(wf.actor_of(t), SystemActor) and any(g.name == ALREADY_FIXED_GATE for g in t.gates):
            report.error(
                "parallel.already_fixed_exit",
                f'`{group.from_}` declares an "already fixed" exit (`{t.key}`): it follows one step alone',
                location,
                source,
            )
            continue
        report.error(
            "parallel.competing_default",
            f"`{t.key}` leaves `{group.from_}` without `when`, beside the group: give it a `when`, or make "
            "it a step of the group",
            location,
            source,
        )
