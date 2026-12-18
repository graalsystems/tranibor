# SPDX-License-Identifier: Apache-2.0
"""What a subscription run used, read from its vendor's CLI and written in the run's journal (ADR 0304 §1).

The pinned `claude-agent-acp` relays, for a session opened with `emitRawSDKMessages`, the CLI's own messages
of the types it was asked for, in the notification `_claude/sdkMessage`. Two are read: `result`, which ends a
turn and holds the session's tokens by model and the turn's model round trips (`num_turns`, ADR 0326), a turn
that failed included; `rate_limit_event`, what the vendor said of the plan. ACP's `usage_update` carries the
second too, but drops it before the turn's first answer, and counts no failed turn. Nothing of a message is
journaled but the numbers `tranibor_core.subscription_usage` reads out of it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Final

from tranibor_core.subscription_usage import (
    MODEL_USAGE_EVENT,
    PLAN_USAGE_EVENT,
    TurnTally,
    plan_usage,
    turn_requests,
)

#: The adapter's notification.
SDK_MESSAGE: Final = "_claude/sdkMessage"
RESULT: Final = "result"
RATE_LIMIT: Final = "rate_limit_event"
#: The CLI's messages the session asks for, and no other: the rest is already ACP's.
READ_MESSAGES: Final[tuple[str, ...]] = (RESULT, RATE_LIMIT)

Record = Callable[[str, dict[str, Any]], Awaitable[None]]


class SubscriptionMeter:
    def __init__(self, record: Record) -> None:
        self._record = record
        self.tally = TurnTally()
        self._told: dict[str, dict[str, Any]] = {}

    async def __call__(self, method: str, params: dict[str, Any]) -> None:
        """One notification of the agent that is not ACP's own; anything but the two messages is ignored."""
        message = params.get("message") if method == SDK_MESSAGE else None
        if not isinstance(message, dict):
            return
        if message.get("type") == RESULT:
            models, requests = self.tally.turn(message), turn_requests(message)
            if models or requests:
                # The round trips the CLI counted for the turn (`num_turns`, ADR 0326) beside its tokens: a
                # subscription run has no gateway to count its model calls.
                said: dict[str, Any] = {"models": models}
                if requests is not None:
                    said["requests"] = requests
                await self._record(MODEL_USAGE_EVENT, said)
        elif message.get("type") == RATE_LIMIT:
            windows = plan_usage(message.get("rate_limit_info"))
            if windows and windows != self._told:  # the same thing again says nothing
                self._told = windows
                await self._record(PLAN_USAGE_EVENT, {"windows": windows})


__all__ = ["READ_MESSAGES", "SDK_MESSAGE", "SubscriptionMeter"]
