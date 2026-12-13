# SPDX-License-Identifier: Apache-2.0
"""The events the core announces to a project or an organisation (ADR 0294 §3). An open list: a plugin
names its own, as the release train does."""

from __future__ import annotations

from typing import Final

DECISION_NEEDED: Final = "work_item.decision_needed"
DECISION_REMINDER: Final = "work_item.decision_reminder"
FINDING_RECORDED: Final = "finding.recorded"
FINDING_FALSE_POSITIVES: Final = "finding.false_positives"
AGENT_BUDGET: Final = "agent.budget"
MEMORY_REPORT: Final = "memory.report"
