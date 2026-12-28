# SPDX-License-Identifier: Apache-2.0
"""What a project or an organisation may be told of (ADR 0294 §3): an open list of events.

The core declares its own here; an extension declares its own as it registers. A rule that
names an event nobody declares is refused when it is saved.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

DECISION_NEEDED: Final = "work_item.decision_needed"
DECISION_REMINDER: Final = "work_item.decision_reminder"
FINDING_RECORDED: Final = "finding.recorded"
FINDING_FALSE_POSITIVES: Final = "finding.false_positives"
AGENT_BUDGET: Final = "agent.budget"
ASSISTANT_BUDGET: Final = "assistant.budget"
MEMORY_REPORT: Final = "memory.report"
MODEL_ZERO_SPEND: Final = "model.zero_spend"

#: Whose event it is: a project's goes to its destinations, the organisation's to its own, never a project's.
Scope = Literal["project", "organisation"]


@dataclass(frozen=True, slots=True)
class NoticeEvent:
    name: str
    label: str
    scope: Scope = "project"


_EVENTS: dict[str, NoticeEvent] = {}


def declare_notice_event(name: str, label: str, scope: Scope = "project") -> None:
    """Declare an event; declaring it again replaces its label."""
    _EVENTS[name] = NoticeEvent(name, label, scope)


def notice_events(scope: Scope) -> list[NoticeEvent]:
    return sorted((e for e in _EVENTS.values() if e.scope == scope), key=lambda e: e.name)


def matches(pattern: str, event: str) -> bool:
    """`*` every event, `finding.*` a family, else the event itself."""
    if pattern == "*":
        return True
    return event.startswith(pattern[:-1]) if pattern.endswith(".*") else pattern == event


declare_notice_event(DECISION_NEEDED, "A decision or a task is waiting for someone")
declare_notice_event(DECISION_REMINDER, "A decision is still waiting")
declare_notice_event(FINDING_RECORDED, "An agent recorded a finding")
declare_notice_event(FINDING_FALSE_POSITIVES, "Too many findings are judged irrelevant")
declare_notice_event(AGENT_BUDGET, "An agent nears or reaches its monthly budget", "organisation")
declare_notice_event(ASSISTANT_BUDGET, "An assistant nears or reaches its monthly budget", "organisation")
declare_notice_event(MEMORY_REPORT, "The weekly report on the memory", "organisation")
declare_notice_event(MODEL_ZERO_SPEND, "A paid model's calls were counted at no cost", "organisation")
