# SPDX-License-Identifier: Apache-2.0
"""The outputs a workflow publishes to an audience when a step is accepted (S95-12, ADR 0295 §14).

`publish: {report: {to: [project, {group: finance-readers}]}}` on a transition. What is said here is what the
document alone can say: the output exists, its type can be shared, a group's name is one. Whether the group
exists, whether the organisation shares, whether the author could share with that audience by hand are the
project's to answer (`tranibor_api.services.workflow_publications`), at publication and again at each step.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from tranibor_contracts import (
    CHECKED_TYPES,
    RESERVED_ARTIFACT_NAMES,
    AgentActor,
    HumanActor,
    JobActor,
    Transition,
    Workflow,
    resolve_display,
)

from .groups import group_for, placeholder_error

if TYPE_CHECKING:
    from .validator import ValidationReport

#: Types no copy is made of (S95-11): a value a ticket is judged by, the branch's diff.
NOT_SHARED_TYPES = CHECKED_TYPES | {"diff"}


@dataclass(frozen=True, slots=True)
class Audience:
    """Whom an output is published to, in the words of a share (ADR 0295 §8): `kind` is a grant's subject
    type, `group` the name of the group for that one alone."""

    kind: Literal["project", "org", "group"]
    group: str | None = None

    def __str__(self) -> str:
        return {"project": "the project", "org": "the organisation"}.get(self.kind, f"the group {self.group}")


def audiences_of(transition: Transition, name: str, project_slug: str | None) -> list[Audience]:
    """The audiences `transition` publishes the output `name` to, in their order, each once; a group's
    `{project}` is the project's slug (S59-01)."""
    found: list[Audience] = []
    declared = (transition.publish or {}).get(name)
    for to in declared.to if declared is not None else []:
        if to == "project":
            audience = Audience("project")
        elif to == "organisation":
            audience = Audience("org")
        else:
            audience = Audience("group", group_for(to.group, project_slug))
        if audience not in found:
            found.append(audience)
    return found


def _runs(wf: Workflow, transition: Transition) -> bool:
    return isinstance(wf.actor_of(transition), AgentActor | JobActor)


def _type_of(wf: Workflow, name: str) -> str | None:
    """The type the workflow, or the platform for a name it knows, gives the output; `None` for an inline
    document (markdown or JSON)."""
    for transition in wf.transitions:
        if name in transition.output_types:
            return transition.output_types[name]
    display = resolve_display(name, (wf.artifacts or {}).get(name))
    return display.type if display is not None else None


def check_publications(wf: Workflow, report: ValidationReport, source: Any) -> None:
    """Each `publish:` entry names an output its step shares: one an agent's or a job's step declares, or,
    on a person's step, one the workflow produces; of a type a copy is made of; to a group with a name."""
    produced = {name for t in wf.transitions if _runs(wf, t) for name in t.outputs}
    for index, t in enumerate(wf.transitions):
        by_person = isinstance(wf.actor_of(t), HumanActor)
        offered = produced if by_person else set(t.outputs) if _runs(wf, t) else set()
        for name, publication in (t.publish or {}).items():
            location: list[str | int] = ["transitions", index, "publish", name]
            if name not in offered:
                where = "no step of this workflow declares" if by_person else "`outputs:` does not declare"
                report.error(
                    "publish.undeclared",
                    f"transition `{t.key}` publishes `{name}`, which {where}: an agent's or a job's step "
                    "publishes its own outputs, a person's step the outputs produced before it",
                    location,
                    source,
                )
            type_ = _type_of(wf, name)
            if name in RESERVED_ARTIFACT_NAMES or type_ in NOT_SHARED_TYPES:
                report.error(
                    "publish.type",
                    f"`{name}` is not shared: a value a ticket is judged by, its diff and the files handed "
                    "to it are read on the ticket",
                    location,
                    source,
                )
            for rank, to in enumerate(publication.to):
                if isinstance(to, str):
                    continue
                wrong = "a group has a name" if not to.group.strip() else placeholder_error(to.group)
                if wrong is not None:
                    report.error("publish.group", wrong, [*location, "to", rank, "group"], source)
        if t.publish and not by_person and _left_by_a_person(wf, t):
            report.warn(
                "publish.before_approval",
                f"transition `{t.key}` publishes before a person decides on `{t.to}`: to publish what they "
                "approved, write `publish:` on that person's transition",
                ["transitions", index, "publish"],
                source,
            )


def _left_by_a_person(wf: Workflow, transition: Transition) -> bool:
    return any(isinstance(wf.actor_of(t), HumanActor) for t in wf.transitions_from(transition.to))


__all__ = ["NOT_SHARED_TYPES", "Audience", "audiences_of", "check_publications"]
