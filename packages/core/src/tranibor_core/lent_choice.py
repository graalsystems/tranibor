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
from .subscription_usage import WindowUse, fullest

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
#: instead, when the vendor did not say which window is full and when it is reset.
REST: Final = timedelta(hours=1)
#: The most a person may keep of each of the plan's windows for themselves, in percent.
MAX_RESERVE: Final = 90


@dataclass(frozen=True, slots=True)
class LentChoice:
    serves: Serves = "personal"
    #: The projects named, by id; read when `serves` is `projects`.
    project_ids: frozenset[str] = field(default_factory=frozenset)
    on_stop: OnStop = "ask"
    #: Whether the person's own discussions with the house assistant are answered on it too (ADR 0307).
    ask: bool = False
    #: The last stop of a run on it, and when; none since it was lent or replaced.
    stopped_reason: str | None = None
    stopped_at: datetime | None = None
    #: What the person keeps of each of the plan's windows for themselves, in percent (ADR 0304 §3).
    reserve_percent: int = 0
    #: How full the plan's windows were when the vendor last said so, by name.
    windows: Mapping[str, WindowUse] = field(default_factory=dict)

    def covers(self, project_id: str, *, shared: bool) -> bool:
        """Whether the person chose it for a run of theirs in this project. Their own space always is."""
        if not shared or self.serves == ALL:
            return True
        return self.serves == PROJECTS and project_id in self.project_ids

    def resting(self, now: datetime) -> bool:
        """Whether a run goes to the organisation's gateway because the account stopped one: signed out, until
        it is lent again; at its limit, until the full window is reset, for `REST` when none is known. Never
        where its person asked to be asked."""
        if self.on_stop != ORGANISATION or self.stopped_at is None:
            return False
        if self.stopped_reason == SUBSCRIPTION_LOGIN_REQUIRED:
            return True
        if self.stopped_reason != SUBSCRIPTION_LIMIT:
            return False
        window = fullest(self.windows, now)
        if window is not None and window.used >= 1:
            return True
        return now < self.stopped_at + REST

    def reserved(self, now: datetime) -> WindowUse | None:
        """The window in which the runs reached what its person keeps for themselves: no run of theirs starts
        on the account until it is reset (ADR 0304 §3). None when they keep nothing, or nothing is known."""
        window = fullest(self.windows, now)
        if self.reserve_percent <= 0 or window is None:
            return None
        return window if round(window.used * 100, 2) >= 100 - self.reserve_percent else None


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
    "MAX_RESERVE",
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
