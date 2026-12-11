# SPDX-License-Identifier: Apache-2.0
"""Who calls the governed web tools: a run, or a turn of a discussion (S63-73, ADR 0070, ADR 0083, ADR 0238).

`web_fetch` and `web_search` used to take a `Run`. A discussion's turn has no run, yet it reads the same
web under the same rules: the host against the network, robots.txt, the rate, the redaction of what is
written, the guard on what comes back. `WebCaller` is the one description of "who is calling" those
services read:

- its **network**: a run's is `network.run_network` (agent ∩ project ∩ organisation, plus the repository
  host it clones); a discussion's is `network.discussion_network`: the hosts the organisation's ceiling
  allows (ADR 0238 §4, amended 2026-12-11; the personal space's own network when the ceiling sets no list),
  narrowed by the ask agent's declared network, every deny list winning, with no repository host (nothing
  is cloned);
- who the call is **journaled** for (`network_decisions`: the run, or none, and the agent's slug) and which
  ledger lines are **its own** for the per-caller rate (the run's lines, or the conversation's).

It does not book anything. The ledger line of a call stays the caller's door's one: the internal tool
route for a run, `conversation_booking.book_call` for a discussion, so that a call is exactly one line
whichever caller made it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement
from tranibor_core.network import EffectiveNetwork

from ..db.models import AgentSessionRecord, CostLedger, Project, Run
from .network import agent_version_network, discussion_network, run_network

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from ..schemas.network import RunNetwork


@dataclass(frozen=True, slots=True)
class WebCaller:
    """A run, or a conversation's turn, calling `web_fetch` or `web_search`. Exactly one of `run` and
    `record` is set: build it with `for_run` or `for_turn`."""

    project: Project
    run: Run | None = None
    record: AgentSessionRecord | None = None

    def __post_init__(self) -> None:
        if (self.run is None) == (self.record is None):
            raise ValueError("a WebCaller is a run or a conversation's turn, never both and never neither")

    @classmethod
    def for_run(cls, run: Run, project: Project) -> WebCaller:
        return cls(project, run=run)

    @classmethod
    def for_turn(cls, record: AgentSessionRecord, project: Project) -> WebCaller:
        return cls(project, record=record)

    @property
    def run_id(self) -> str | None:
        """What `network_decisions` keys on: the run; a discussion's turn has none."""
        return self.run.id if self.run is not None else None

    @property
    def agent_slug(self) -> str | None:
        owner = self.run if self.run is not None else self.record
        return owner.agent_slug if owner is not None else None

    @property
    def mine(self) -> ColumnElement[bool]:
        """The ledger lines this caller made: those of its run, or of its conversation."""
        if self.run is not None:
            return CostLedger.run_id == self.run.id
        assert self.record is not None
        return CostLedger.session_id == self.record.id

    async def network(self, session: AsyncSession) -> RunNetwork | EffectiveNetwork:
        """The network this caller may use (see the module); both kinds carry `allow`, `deny`, `implied` and
        the three rates."""
        if self.run is not None:
            return await run_network(session, self.run)
        assert self.record is not None
        return await discussion_network(
            session,
            self.project,
            await agent_version_network(
                session, self.project.org_id, self.record.agent_slug, self.record.agent_version
            ),
        )


__all__ = ["WebCaller"]
