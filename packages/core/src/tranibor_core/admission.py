# SPDX-License-Identifier: Apache-2.0
"""May a run start? The decision an extension adds without forking the orchestrator.

The core already bounds spending **per run** (the virtual key's ceiling) and concurrency **per
executor** (`maxActive`). It knows nothing of a limit that depends on something other than the run: a
suspended organisation, a monthly ceiling per organisation, a freeze window. These are operating
rules, not workflow rules, and they change from one deployment to another.

An extension declares them here (`declare_admission`); the orchestrator plays them in
`prepare_stage`, **before** it mints the gateway key and creates the run: a refusal therefore costs
nothing and leaves no key behind. It plays them **after** the replay path: a run already prepared is
never refused afterwards, which keeps the activity replayable (ADR 0008) and lets what is running
finish when a rule changes.

What a check reads of a run on its work owner's own subscription (ADR 0264 §3, its note of 2026-12-02):
`credential` is `subscription` (`gateway` for every other run), and `budget_usd` is 0, because the
organisation reserves and pays nothing for it. A ceiling on the organisation's money admits such a run by
its `credential`, never by guessing from a budget of 0, which a free run has too.

A check returns `None` to admit, or raises `AdmissionRefused(reason)`. The refusal stops the stage
without a retry, and the reason is what the work item shows: it must say what to do. A check that
raises ANYTHING ELSE is not a refusal, it is a failure; it goes up as it is and the activity is
retried, rather than passing for a decision.

**A limit is not a refusal** (ADR 0379). An extension that bounds how many agents of an organisation work at
the same time declares the number, not a check: `declare_concurrency_limit(name, limit)`, where `limit`
answers for an organisation's slug. A refusal is final (the work item is marked dead); a run beyond a limit
WAITS and starts when a place frees up. The core counts, orders and serialises
(`tranibor_orchestrator.activities.agent_places`): the extension only says how many. A check that refuses
because "too many run now" destroys work, and must become a limit.

The French names this module had before 0.21 (`declarer_une_admission`, `AdmissionRefusee`...) were
removed in 0.24.0 (S45-49).
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from tranibor_contracts.enums import RunCredential


@dataclass(frozen=True)
class RunRequest:
    """What is known of a run when deciding whether it starts."""

    org: str
    project: str
    work_item: str
    run_id: str
    role: str
    backend: str
    #: What the organisation reserves for the run: 0 for a run on its work owner's own subscription.
    budget_usd: float
    #: Where the run's model credential comes from (`RunCredential`): `gateway`, the organisation's, or
    #: `subscription`, its work owner's own (ADR 0264 §1). A default, so an extension that builds a request
    #: keeps working.
    credential: str = RunCredential.GATEWAY.value


class AdmissionRefused(Exception):  # noqa: N818 - "refused" says what it is: a decision, not an error
    """The run does not start. `str()` is the reason shown on the work item."""


AdmissionCheck = Callable[[RunRequest], Awaitable[None] | None]

#: How many agents of an organisation (its slug) may work at the same time; `None`: this source sets no limit.
LimitSource = Callable[[str], Awaitable[int | None] | int | None]

_CHECKS: dict[str, AdmissionCheck] = {}
_LIMITS: dict[str, LimitSource] = {}


def declare_admission(name: str, check: AdmissionCheck) -> None:
    """Called by an extension when it loads. The core declares none.

    Named, so that the reason of a refusal says WHO refused, and that a second load of the same
    extension replaces instead of doubling.
    """
    if not callable(check):
        raise TypeError(f"admission “{name}”: a callable is expected")
    _CHECKS[name] = check


def declared_admissions() -> tuple[str, ...]:
    return tuple(_CHECKS)


async def check(request: RunRequest) -> None:
    """Plays every declared check; raises `AdmissionRefused` at the first refusal, prefixed by its name."""
    for name, admission in _CHECKS.items():
        try:
            result = admission(request)
            if inspect.isawaitable(result):
                await result
        except AdmissionRefused as refusal:
            raise AdmissionRefused(f"{name} : {refusal}") from refusal


def declare_concurrency_limit(name: str, limit: LimitSource) -> None:
    """Called by an extension when it loads: how many agents of an organisation may work at the same time
    (ADR 0379). The core declares none. Asked again each time a run looks for a place, so a limit raised,
    lowered or removed counts from the next look. Named, so that a second load replaces it."""
    if not callable(limit):
        raise TypeError(f"concurrency limit “{name}”: a callable is expected")
    _LIMITS[name] = limit


async def concurrency_limit(org: str) -> int | None:
    """The organisation's limit: the smallest one declared for it, `None` when none is. A negative answer is
    0 (no agent starts until it is raised). A source that raises is an outage, not a limit: it goes up as it
    is, and the activity that asked is retried."""
    smallest: int | None = None
    for source in _LIMITS.values():
        answer = source(org)
        limit = await answer if inspect.isawaitable(answer) else answer
        if limit is not None:
            bounded = max(0, int(limit))
            smallest = bounded if smallest is None else min(smallest, bounded)
    return smallest


def reset() -> None:
    """For tests: no admission and no limit declared."""
    _CHECKS.clear()
    _LIMITS.clear()
