# SPDX-License-Identifier: Apache-2.0
"""A work item marked by the restricted knowledge bases its runs were served (ADR 0114).

Shared by the API and the orchestrator (ADR 0099): the mark itself, and what leaves the platform in
place of a marked work item's content. Who may read a marked work item is the API's business
(`tranibor_api.knowledge.marked`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

#: What leaves the platform in place of a marked work item's content (ADR 0114, point 6 and choice A).
WITHHELD = "withheld: this work item read a restricted knowledge base; read it in the console"
#: The title shown for a marked work item an agent named (a fan-out child, a finding's).
RESTRICTED_TITLE = "Restricted work item"


def is_marked(item: Any) -> bool:
    """Whether the work item's runs were served a restricted base."""
    return bool(item is not None and getattr(item, "restricted_knowledge", None))


def mark(item: Any, slugs: Iterable[str]) -> bool:
    """Adds these bases to the work item's mark, which is only ever added to; whether anything was."""
    before = set(item.restricted_knowledge or [])
    after = before | set(slugs)
    if after == before:
        return False
    item.restricted_knowledge = sorted(after)
    return True


def withholds_in_public(item: Any) -> bool:
    """Whether the work item's pull request in a public (or unreadable) repository is the withheld body
    whatever the project chose (ADR 0402): the restricted mark, or the person's `withhold_in_public`.
    `is_marked` alone still decides for a private repository."""
    return bool(is_marked(item) or getattr(item, "withhold_in_public", False) is True)


#: What a pull request body is, by kind (ADR 0402): `short` (key, summary, release notes, link), `full`
#: (specification, plan, reviews) or `withheld` (key, notice, link).
BodyKind = Literal["short", "full", "withheld"]


def pull_request_body_kind(*, exposed: bool, setting: str, item: Any) -> BodyKind:
    """Which body a work item's pull request carries (ADR 0402), the one rule the activity that writes it and
    the notice the approver reads both apply. `exposed`: its repository is public or its visibility cannot be
    read. A private repository gets the withheld body for a restricted work item and the full one otherwise;
    an exposed one gets the withheld body for either mark whatever the project chose, else the project's
    `setting` (`short` by default, `full` when chosen)."""
    if not exposed:
        return "withheld" if is_marked(item) else "full"
    if withholds_in_public(item):
        return "withheld"
    return "full" if setting == "full" else "short"
