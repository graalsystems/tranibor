# SPDX-License-Identifier: Apache-2.0
"""The MCP servers an administrator opens to Ask (S63-118, ADR 0277): what the administrator's page shows."""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field, model_validator

from .base import Dto

#: How Ask calls a connector as the person: their sign-in exchanged, their own consented account, or their own
#: token a plugin's server requires on every call (`member_secret`, ADR 0334 §10).
ReachIdentity = Literal["user_exchange", "user_consent", "member_secret"]
#: Why a connector cannot be opened: it answers under its own identity only (`own_identity_only`), is reached
#: through an outpost (`outpost`) or the MCP gateway (`gateway`), or is not an MCP server (`not_mcp`).
NotOfferable = Literal["own_identity_only", "outpost", "gateway", "not_mcp"]
#: Why an operation that is allowed (a read, or a write Ask proposes) is still not offered: past the cap
#: (`over_cap`), a name the model API refuses (`bad_name`), or a connector whose name a turn's own tools use
#: (`reserved`).
LeftOutReason = Literal["over_cap", "bad_name", "reserved"]


class AskLeftOut(Dto):
    """One operation of an open connector that Ask does not offer."""

    tool: str
    reason: LeftOutReason


class AskConnector(Dto):
    """One connector of the organisation as the "MCP servers Ask can use" table shows it."""

    name: str
    #: The name people read (ADR 0292): the organisation's own, else its server's title, else `name`.
    title: str
    #: Where people open the application behind it (ADR 0292), when there is an address.
    website_url: str | None = None
    description: str | None = None
    #: How Ask would call it, as the person: null when it cannot (see `not_offerable`).
    identity: ReachIdentity | None = None
    not_offerable: NotOfferable | None = None
    #: `all_projects` or `selected_projects`: opening a `selected_projects` connector lifts that for Ask.
    availability: str
    offered: bool
    #: The read operations of the connector (every one, ADR 0282; a drifted or undeclared one aside).
    read_operations: int
    #: Of those, the ones Ask is offered (0 when not offered or not offerable).
    offered_operations: int
    left_out: list[AskLeftOut] = Field(default_factory=list)
    #: The groups the connector's tools are restricted to (ADR 0279); empty: every member. Ask offers a
    #: restricted connector only to the discussions of a member of one of them.
    user_groups: list[str] = Field(default_factory=list)
    #: Whether members' scheduled automations may read it in their owner's name (S108-02, ADR 0356 §2).
    scheduled_reads: bool = True
    #: Of its read operations, those the organisation's policy forbids: Ask and a run by hand still make them,
    #: a scheduled automation does not.
    forbidden_reads: int = 0


class AskConnectorScheduledReads(Dto):
    """The body of `setAskConnectorScheduledReads` (S108-02, ADR 0356 §2)."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool


class AskConnectorList(Dto):
    items: list[AskConnector]
    #: `TRANIBOR_ASK_SOURCE_TOOL_CAP`: the most tools all the open connectors offer to one turn.
    tool_cap: int
    #: Whether the caller may open and withdraw (an organisation administrator).
    can_change: bool
    #: The slug of the house assistant's installation; null when Ask is not installed.
    ask_installation: str | None = None


class AskConnectorOffer(Dto):
    """The optional body of opening a connector to Ask (S63-131, ADR 0286): the administrator's audited
    override of a refusal because the server does not enforce identity."""

    #: Opens the connector although its server lists its tools without a person's token; needs a `reason`.
    accept_open_listing: bool = False
    #: Why the administrator accepts it; recorded in the audit.
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _the_override_says_why(self) -> AskConnectorOffer:
        if self.accept_open_listing and not (self.reason or "").strip():
            raise ValueError("`reason` is required with `accept_open_listing`: say why it is accepted")
        return self
