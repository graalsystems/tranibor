# SPDX-License-Identifier: Apache-2.0
"""What a person says of an AI account they lent: where it serves, and what happens when it stops (ADR 0303).

The account is theirs, so the choice is too: it is made in their account, per organisation and provider, and
read by placement (`tranibor_core.placement`) for the runs they are the work owner of, never for another
person's. A person who lent an account and chose nothing serves their own space only, the narrowest choice.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, get_args

from .subscription_stop import SUBSCRIPTION_LIMIT, SUBSCRIPTION_LOGIN_REQUIRED

#: Where it serves: the person's own space; the projects they named, and their own space; every run of
#: theirs. The organisation's switch still decides whether it may serve a project at all (ADR 0303 §3).
Serves = Literal["personal", "projects", "all"]
PERSONAL: Final = "personal"
PROJECTS: Final = "projects"
ALL: Final = "all"

#: What follows a run it stopped (signed out, at its limit): its person is asked, or the stage runs again on
#: the organisation's gateway.
OnStop = Literal["ask", "organisation"]
ASK: Final = "ask"
ORGANISATION: Final = "organisation"

#: How long an account at its usage limit is left alone, where its person chose the organisation's gateway
#: instead: the vendor gives a reset time in words only, so it is tried again after this long.
REST: Final = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class LentChoice:
    serves: Serves = "personal"
    #: The projects named, by id; read when `serves` is `projects`.
    project_ids: frozenset[str] = field(default_factory=frozenset)
    on_stop: OnStop = "ask"
    #: The last stop of a run on it, and when; none since it was lent or replaced.
    stopped_reason: str | None = None
    stopped_at: datetime | None = None

    def covers(self, project_id: str, *, shared: bool) -> bool:
        """Whether the person chose it for a run of theirs in this project. Their own space always is."""
        if not shared or self.serves == ALL:
            return True
        return self.serves == PROJECTS and project_id in self.project_ids

    def resting(self, now: datetime) -> bool:
        """Whether a run goes to the organisation's gateway because the account stopped one: signed out, until
        it is lent again; at its limit, for `REST`. Never where its person asked to be asked."""
        if self.on_stop != ORGANISATION or self.stopped_at is None:
            return False
        if self.stopped_reason == SUBSCRIPTION_LOGIN_REQUIRED:
            return True
        return self.stopped_reason == SUBSCRIPTION_LIMIT and now < self.stopped_at + REST


@dataclass(frozen=True, slots=True)
class LentAccounts:
    """What one person lent, by provider, as it is read for one run of theirs: its project and its moment."""

    choices: Mapping[str, LentChoice]
    project_id: str = ""
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


SERVES: Final[tuple[str, ...]] = get_args(Serves)
ON_STOP: Final[tuple[str, ...]] = get_args(OnStop)

__all__ = [
    "ALL",
    "ASK",
    "ON_STOP",
    "ORGANISATION",
    "PERSONAL",
    "PROJECTS",
    "REST",
    "SERVES",
    "LentAccounts",
    "LentChoice",
    "OnStop",
    "Serves",
]
