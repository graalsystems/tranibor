# SPDX-License-Identifier: Apache-2.0
"""A turn of a person's discussion on the AI account they lent, in a runner of the platform (ADR 0307).

The turn is the one a personal runner serves (`turn-{conversation}-{n}`, ADR 0262 §11), with the platform's
runner in the place of the person's machine. The API, the executor's worker and the runner read the same names
here.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Final

#: The runner's command that serves a turn.
TURN_COMMAND: Final = "serve-turn"
#: What a turn on a lent account is booked under, in the ledger: the vendor's CLI. A turn on a person's own
#: runner is booked `prompt`, and its tokens are not known here.
TURN_BACKEND: Final = "claude-code"

#: How long a turn may take, its pod's start left out.
TURN_MINUTES: Final = 10
#: How long the executor's worker waits for the pod to end, its start included.
WAIT: Final = timedelta(minutes=TURN_MINUTES + 2)
#: After this long, a turn whose worker said nothing is lost.
LOST: Final = WAIT + timedelta(minutes=1)
#: How long a pod has to take its turn. Past it the executor has no room for it, or cannot start it.
START: Final = timedelta(seconds=60)

#: How a turn that did not answer ended, in the words the console has a message for: the plan is at its limit;
#: the vendor refused the token; anything else, the pod's own failure included.
LIMITED: Final = "lent_account_limited"
SIGNED_OUT: Final = "lent_account_signed_out"
FAILED: Final = "lent_account_failed"

__all__ = [
    "FAILED",
    "LIMITED",
    "LOST",
    "SIGNED_OUT",
    "START",
    "TURN_BACKEND",
    "TURN_COMMAND",
    "TURN_MINUTES",
    "WAIT",
]
