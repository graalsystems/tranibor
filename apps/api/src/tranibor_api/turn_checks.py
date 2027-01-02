# SPDX-License-Identifier: Apache-2.0
"""The one point where a usage rule may speak before a discussion's turn starts (S63-188, ADR 0406).

The core owns the point and no rule: an extension declares a check with `declare_turn_check`, which reads the
message a person sends and answers what to do with it. With no check declared nothing here runs.

- It is asked once per message, before a runner, a lent account or the gateway is given the turn.
- The strictest of the verdicts wins: `pass` < `inform` < `confirm` < `stop`.
- A `confirm` stops the turn until the person goes on, with an acknowledgement bound to them, the discussion
  and the message's digest. Only the person's own session may send it back (the route refuses a token).
- A check that has not answered in `DEADLINE_S`, or that fails, lets the message through: a model that is down
  must not stop everyone's work. A check that must refuse when it cannot judge says so itself, in time.
- Nothing about the person is written here: no label, no journal entry, no audit row."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final, Literal

from .errors import ApiError
from .logging import get_logger
from .security import read_session, sign_session

log = get_logger(__name__)

Outcome = Literal["pass", "inform", "confirm", "stop"]
OUTCOMES: Final[tuple[Outcome, ...]] = ("pass", "inform", "confirm", "stop")
#: What every check together may add to a turn.
DEADLINE_S: Final = 2.0
#: How long the person has to go on.
ACK_TTL_S: Final = 600
ACK_PURPOSE: Final = "usage_ack"


@dataclass(frozen=True)
class TurnMessage:
    """What a check is given: the person's words, without the notes the platform adds, and where they are."""

    #: The organisation's slug: a check opens its own database session with it (`session_scope(orgs=[org])`).
    org: str
    org_id: str
    user_id: str | None
    conversation_id: str
    assistant: str
    title: str | None
    text: str


@dataclass(frozen=True)
class TurnVerdict:
    """`rule` and `version` name the rule; `says` is its sentence, as the person reads it."""

    outcome: Outcome
    rule: str = ""
    version: int = 1
    says: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome: {self.outcome!r} (known: {', '.join(OUTCOMES)})")
        if self.outcome != "pass" and not (self.rule and self.says.strip()):
            raise ValueError("a verdict that is not `pass` names its rule and says it in words")

    def shown(self) -> dict[str, Any]:
        return {"rule": self.rule, "version": self.version, "says": self.says}


TurnCheck = Callable[[TurnMessage], "TurnVerdict | Awaitable[TurnVerdict | None] | None"]
#: Told that a person went on past a rule, with the reason they chose, if any. Never who.
WentOn = Callable[[str, str, int, "str | None"], "Awaitable[None] | None"]

_CHECKS: dict[str, tuple[TurnCheck, WentOn | None]] = {}


def declare_turn_check(name: str, function: TurnCheck, *, went_on: WentOn | None = None) -> None:
    """`function(message)`, sync or async, answers a `TurnVerdict` (or `None`: pass). It is given no database
    session: it opens its own, so that one cut at the deadline leaves the turn's alone.
    `went_on(org_id, rule, version, reason)` is told when a person goes on past a rule of this check."""
    _CHECKS[name] = (function, went_on)


def withdraw_turn_checks() -> None:
    """For tests, by `extensions.reset`."""
    _CHECKS.clear()


def has_turn_checks() -> bool:
    return bool(_CHECKS)


async def _ask(name: str, function: TurnCheck, message: TurnMessage) -> tuple[str, TurnVerdict | None]:
    async def answer() -> TurnVerdict | None:
        found = function(message)
        return await found if inspect.isawaitable(found) else found

    try:
        return name, await asyncio.wait_for(answer(), DEADLINE_S)
    except Exception as failure:  # a check that is down stops nobody (ADR 0406 §5)
        log.warning("turn_check.unanswered", check=name, error=type(failure).__name__)
        return name, None


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _ack(message: TurnMessage, check: str, verdict: TurnVerdict) -> str:
    return sign_session(
        {
            "u": message.user_id,
            "c": message.conversation_id,
            "d": _digest(message.text),
            "k": check,
            "r": verdict.rule,
            "v": verdict.version,
            "exp": int(time.time()) + ACK_TTL_S,
        },
        purpose=ACK_PURPOSE,
    )


async def _acknowledged(message: TurnMessage, ack: str, reason: str | None) -> bool:
    claims = read_session(ack, purpose=ACK_PURPOSE)
    if claims is None or (claims.get("u"), claims.get("c"), claims.get("d")) != (
        message.user_id,
        message.conversation_id,
        _digest(message.text),
    ):
        return False
    _, went_on = _CHECKS.get(str(claims.get("k")), (None, None))
    if went_on is not None:
        try:
            told = went_on(message.org_id, str(claims["r"]), int(claims["v"]), reason)
            if inspect.isawaitable(told):
                await asyncio.wait_for(told, DEADLINE_S)
        except Exception as failure:  # a counter is never a reason to stop a turn
            log.warning("turn_check.went_on_failed", error=type(failure).__name__)
    return True


async def check_turn(
    message: TurnMessage, *, ack: str | None = None, reason: str | None = None, where: str = ""
) -> TurnVerdict | None:
    """What to say beside the answer (`inform`), or `None`. Raises the refusal of a `confirm` (409
    `usage_confirm`) or a `stop` (403 `usage_stopped`). A valid `ack` skips the checks: they judged this
    very message less than ten minutes ago and asked for no more than that. `where`: the discussion's address,
    for a client that is not the console."""
    if not _CHECKS or (ack and await _acknowledged(message, ack, reason)):
        return None
    answers = await asyncio.gather(*(_ask(name, one, message) for name, (one, _) in _CHECKS.items()))
    said = [(name, verdict) for name, verdict in answers if verdict is not None]
    if not said:
        return None
    check, verdict = max(said, key=lambda one: OUTCOMES.index(one[1].outcome))
    if verdict.outcome == "pass":
        return None
    if verdict.outcome == "inform":
        return verdict
    if verdict.outcome == "stop":
        raise ApiError(
            403,
            "Use not allowed",
            f"the organisation does not allow this use: {verdict.says}",
            extra={"code": "usage_stopped", "usage": verdict.shown()},
        )
    raise ApiError(
        409,
        "Confirm this use",
        f"the organisation asks the person to confirm this use themselves, by sending the message from the "
        f"console{f' ({where})' if where else ''}: {verdict.says}",
        extra={"code": "usage_confirm", "usage": {**verdict.shown(), "ack": _ack(message, check, verdict)}},
    )
