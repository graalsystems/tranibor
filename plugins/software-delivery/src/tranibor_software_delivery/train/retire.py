# SPDX-License-Identifier: Apache-2.0
"""The release trains still running are ended when the worker starts (ADR 0302, S58-30c).

Nothing boards a train any more, nor can a person make one depart, approve it or abort it: the routes are
gone. Left alone, a train would collect for ever, and one that waits for an approval would wait out its
delay and ask again. Each running `ReleaseTrain` receives the signal its former *Abort* button sent:

- a train that collects, frozen or not, or that follows an environment in `auto_sync`, ends;
- one that has not been approved yet (its staging, its soak, its approval) puts its release back to
  `collecting` and ends there: nothing reaches the environment;
- one that deploys finishes its departure (promotion, verification, rollback if it must) and warns its work
  items, then ends.

A departure long enough to relay (continue-as-new) starts its next run without the signal: the next start of
a worker ends it. Sending the signal twice changes nothing.
"""

from __future__ import annotations

from typing import Any

from tranibor_api.logging import get_logger

logger = get_logger("tranibor.train")

#: The running trains, of every organisation: the query Temporal's visibility answers.
RUNNING = "WorkflowType = 'ReleaseTrain' AND ExecutionStatus = 'Running'"
#: Who the train's history names as the author of the abort.
REASON = {"by": "the platform", "reason": "the release train was removed (ADR 0302)"}


async def end_running_trains(client: Any) -> list[str]:
    """Send `abort` to every running train and return their ids, the ones that took it.

    A train that cannot be reached is logged and left: the worker starts whatever its trains answer."""
    from tranibor_core.temporal_connection import organisation_of_workflow, organisation_scope

    ended: list[str] = []
    async for execution in client.list_workflows(RUNNING):
        train = str(execution.id)
        try:
            # The signal's payload under the key of the organisation the train belongs to (ADR 0225).
            with organisation_scope(await organisation_of_workflow(client, train)):
                await client.get_workflow_handle(train).signal("abort", REASON)
        except Exception as error:
            logger.warning("release train left running", train=train, error=str(error)[:300])
            continue
        ended.append(train)
    if ended:
        logger.info("release trains ended", trains=ended)
    return ended
