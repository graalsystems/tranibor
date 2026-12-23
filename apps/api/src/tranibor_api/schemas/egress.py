# SPDX-License-Identifier: Apache-2.0
"""The organisation's egress allowlist, its requests and its checks (S39-22, ADR 0066)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from .base import Dto

Family = Literal["api", "workers", "runners"]
RuleStatus = Literal["requested", "allowed", "refused", "revoked"]


class EgressUse(Dto):
    """What names a host today: a connector, or a knowledge base's source."""

    kind: Literal["connector", "knowledge_source"]
    name: str
    #: the connector's name, or the knowledge base's slug: the page to open
    ref: str


class EgressRule(Dto):
    id: str
    host: str
    ports: list[int]
    used_by: list[Family]
    status: RuleStatus
    reason: str = ""
    #: `mcp-catalogue:<id>@<version>`, `org-connector:<name>`, `skill-import:<repo>`, `manual`, `migration`
    origin: str = "manual"
    requested_by: str | None = None
    requested_at: datetime | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None
    #: why the organisation's own network bounds (ADR 0070) refuse this host whatever its status:
    #: `denied:<pattern>` or `not_allowed`. A deny added after the host was opened closes it, and the
    #: list said "allowed". Read by the overview; `None` elsewhere.
    refused_by_bounds: str | None = None
    #: What names this host today, for whoever decides: what stops when it is revoked. Read by the
    #: overview; empty elsewhere.
    uses: list[EgressUse] = Field(default_factory=list[EgressUse])
    #: opened for a connector or a knowledge source, and no connector nor source names it any more
    unused: bool = False
    #: the one use in `uses` is the only known one: without it, nothing would name this host
    sole_use: bool = False
    #: When the platform last called this host under this rule, the agents' runs included; to a few minutes.
    #: For whoever decides, read by the overview; `None` elsewhere, or when no call was recorded.
    last_called_at: datetime | None = None
    #: since when the calls are recorded: no call before it means nothing
    calls_recorded_since: datetime | None = None


class EgressTarget(Dto):
    """A host to check: a URL (its host and port are read), or a host and port."""

    url: str | None = Field(default=None, max_length=2000)
    host: str | None = Field(default=None, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    used_by: list[Family] = Field(default_factory=lambda: list[Family](["api"]), min_length=1)


class EgressOrigin(Dto):
    """What the server derives the hosts from, so the console never asks a person for one."""

    kind: Literal["org-connector", "skill-import", "knowledge-source", "mcp-catalogue", "remote-agent"]
    #: `org-connector`: `type` and `config`; `skill-import`: `repo_url`; `knowledge-source`: `kind`
    #: and `config`
    type: str | None = None
    config: dict[str, object] = Field(default_factory=dict)
    repo_url: str | None = None
    name: str | None = None


class Approver(Dto):
    display_name: str
    email: str


class PlatformChange(Dto):
    #: whether the platform's network may need a change for this host
    needed: bool
    format: Literal["cilium-fqdn", "kubernetes-networkpolicy", "text"] = "text"
    snippet: str | None = None
    issue_url: str | None = None
    owner: str | None = None


class EgressVerdict(Dto):
    host: str
    port: int
    used_by: Family
    #: this organisation's list: `allowed`, `requested` (waiting for a decision) or `absent`
    org: Literal["allowed", "requested", "absent"]
    #: the platform's network as the deployment declares it: `open`, `outside` or `unknown`
    ceiling: Literal["open", "outside", "unknown"]
    can_allow: bool
    approvers: list[Approver] = Field(default_factory=list)
    platform_change: PlatformChange
    requested_by: str | None = None
    requested_at: datetime | None = None


class EgressCheck(Dto):
    targets: Annotated[list[EgressTarget], Field(max_length=50)] = Field(default_factory=list)
    origin: EgressOrigin | None = None
    reason: str = Field(default="", max_length=500)


class EgressCheckResult(Dto):
    verdicts: list[EgressVerdict]
    #: every verdict is `allowed` and not outside the ceiling
    ok: bool


class EgressRequired(Dto):
    """The 409 body of every governed "add" while a host is missing."""

    code: Literal["egress_required"] = "egress_required"
    verdicts: list[EgressVerdict]


class EgressRuleCreate(Dto):
    host: str = Field(min_length=1, max_length=255)
    ports: list[int] = Field(default_factory=lambda: [443], min_length=1, max_length=10)
    used_by: list[Family] = Field(default_factory=lambda: list[Family](["api"]), min_length=1)
    reason: str = Field(default="", max_length=500)
    origin: str = Field(default="manual", max_length=200)


class EgressRequestCreate(EgressRuleCreate):
    pass


Port = Annotated[int, Field(ge=1, le=65535)]


class EgressRuleUpdate(Dto):
    """What changes on an allowed rule (OR-1204-16); an absent field keeps its value. The host does
    not change: another host is another rule."""

    ports: list[Port] | None = Field(default=None, min_length=1, max_length=10)
    used_by: list[Family] | None = Field(default=None, min_length=1)
    reason: str | None = Field(default=None, max_length=500)


class EgressDecision(Dto):
    note: str | None = Field(default=None, max_length=500)
    #: What the person saw when they approved: a request widened since is a 409, never an approval of
    #: more than was read. Absent: the request is approved as it stands.
    ports: list[Port] | None = Field(default=None, min_length=1, max_length=10)
    used_by: list[Family] | None = Field(default=None, min_length=1)


class EgressOverview(Dto):
    mode: Literal["enforce", "warn", "off"]
    #: family -> host patterns the deployment declares open; an absent family is unknown
    ceiling: dict[str, list[str]]
    rules: list[EgressRule]
    requests: list[EgressRule]
    #: whether the caller may decide (allow, refuse, revoke)
    can_decide: bool = False
