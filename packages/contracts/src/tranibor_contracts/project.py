# SPDX-License-Identifier: Apache-2.0
"""Configuration of a project (schemas/project.schema.json)."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AnyUrl, Field, field_validator, model_validator

from . import delivery as _delivery
from .delivery import ProjectDelivery
from .enums import Severity
from .sandbox import SANDBOX_SERVICE_PATTERN, one_version_per_service
from .workflow import Slug, Strict


class ModelProfile(Strict):
    litellm_model: str
    params: dict[str, Any] = Field(default_factory=dict)
    max_turns_factor: float = Field(default=1.0, gt=0)


class DodConfig(Strict):
    """What the RUNNER measures itself, as opposed to what the agent tells.

    `repo.test_command` and its neighbours live under `repo`, so a project without a repository (a
    trade that processes case files, qualifies profiles, maintains a platform) could measure NO
    proof. `evidence_facts` then read facts the agent had written, and a narrated fact is not
    worth a measured one (ADR 0010, "the gates are mechanisms").

    `facts` maps a fact name to a command: **exit code 0 = true**, anything else = false. The
    runner executes it after the stage and the measured fact overwrites the agent's, exactly as
    the tests overwrite `tests_passed`. A command that does not exist therefore returns `false`,
    never "unknown": it is the same choice as for a guarantee without matter.

        dod:
          facts:
            finding_resolved: 'out=$(ops/collectors/20-k3s.sh) && ! echo "$out" | grep -q FINDING-KEY'
            identity_document: "test -f case/identity.pdf"

    `finding_resolved` is true when the collector ran and no line of its output names the key:
    `! … | grep -q KEY`. Not `grep -qv KEY`, which succeeds as soon as ONE line lacks the key, so
    almost always. The collector runs first on its own: a bare `! collector | grep -q KEY` would
    read a collector that fails, or does not exist, as a resolved finding.
    """

    facts: dict[str, str] = Field(default_factory=dict)


class AgentConfig(Strict):
    default_backend: str = "claude-code"
    allowed_backends: list[str] = Field(default_factory=list)


class ModelsConfig(Strict):
    profiles: dict[str, ModelProfile] = Field(default_factory=dict)
    allow_unvalidated: bool = False

    @field_validator("profiles", mode="before")
    @classmethod
    def _accept_shorthand(cls, value: Any) -> Any:
        """`standard: anthropic/claude-sonnet-5` is equivalent to `{litellm_model: …}`."""
        if not isinstance(value, dict):
            return value
        return {k: ({"litellm_model": v} if isinstance(v, str) else v) for k, v in value.items()}


class NoticeDestination(Strict):
    """A place several people read (ADR 0294 §3): one of the organisation's connectors and where it posts, or
    a project's own webhook, whose host the organisation already allows (§4)."""

    name: Slug
    #: The name of an organisation connector available to the project.
    connector: str | None = Field(default=None, min_length=1, max_length=64)
    #: A URL that takes the signed document of `notice-webhook.schema.json`, in place of a connector.
    webhook: str | None = Field(default=None, pattern=r"^https://[^\s]+$", max_length=500)
    #: What the connector's type asks to know where to post: `{channel}`, `{to}`, or nothing.
    target: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _one_carrier(self) -> Self:
        if (self.connector is None) == (self.webhook is None):
            raise ValueError(f"destination {self.name}: give a connector or a webhook, one of the two")
        if self.webhook is not None and self.target:
            raise ValueError(f"destination {self.name}: a webhook takes no target")
        return self


#: An event (`finding.recorded`), all of a family (`finding.*`), or every event (`*`).
EventPattern = Annotated[str, Field(pattern=r"^(\*|[a-z][a-z_]{0,30}\.(\*|[a-z][a-z_]{0,30}))$")]


class NoticeRule(Strict):
    """Every rule that matches applies; a destination named by two is told once."""

    events: list[EventPattern] = Field(min_length=1, max_length=20)
    #: Narrows `finding.recorded` to this severity and above; an event without a severity is not concerned.
    min_severity: Severity | None = None
    to: list[Slug] = Field(min_length=1, max_length=20)


class NoticeRouting(Strict):
    """Where notices go: a project's, or the organisation's for its own events."""

    destinations: list[NoticeDestination] = Field(default_factory=list, max_length=20)
    rules: list[NoticeRule] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def _rules_name_destinations(self) -> Self:
        names = [destination.name for destination in self.destinations]
        if twice := sorted({name for name in names if names.count(name) > 1}):
            raise ValueError(f"destination named twice: {', '.join(twice)}")
        if unknown := sorted({name for rule in self.rules for name in rule.to} - set(names)):
            raise ValueError(f"a rule names an unknown destination: {', '.join(unknown)}")
        return self


class NotifyConfig(NoticeRouting):
    #: Read when `destinations` is empty: the project's own `notify` connector, as one destination that takes
    #: every event (ADR 0294 §3).
    slack_channel: str | None = None
    emails: list[str] = Field(default_factory=list)


class ScheduleConfig(Strict):
    """A work item the platform opens by itself, on a cron (S38-11).

    The key of the work item is made of the schedule's name and the start of its window
    (`RESEARCH-weekly-20261019T0600Z`): two firings of the same window find the same key and open
    one work item, whatever retried them. The cron is five fields, minute resolution, read in `time_zone`,
    or in UTC without one.

        schedules:
          - name: weekly
            cron: "0 6 * * mon"
            title: Weekly campaign
            fields: { symbols: [SPY.US, QQQ.US], start: "2018-01-01", end: "{window}" }

    With an external tracker the issue is created there, and the work item carries the issue's key: the
    window is then remembered beside the project's received events, never in the key.
    """

    name: Slug
    cron: str
    #: The IANA time zone the cron is read in (S112-28); `None`: UTC. Not written when `None`.
    time_zone: str | None = Field(default=None, exclude_if=lambda value: value is None)
    title: str = Field(min_length=1, max_length=500)
    #: What is asked, in Markdown; `{window}` becomes the window's date, as in a field.
    body: str = Field(default="", max_length=20_000)
    fields: dict[str, Any] = Field(default_factory=dict)
    #: The work item's labels, beside `schedule:<name>`: the routing reads them, and an external tracker's
    #: issue carries them.
    labels: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(
        default_factory=list, max_length=20
    )
    workflow: str | None = None
    #: Open nothing while the last work item this schedule opened is still open: the window is recorded
    #: `already_open`.
    skip_while_open: bool = False

    @field_validator("cron")
    @classmethod
    def _five_fields(cls, value: str) -> str:
        if len(value.split()) != 5:
            raise ValueError("a cron has five fields: minute hour day-of-month month day-of-week")
        return value

    @field_validator("time_zone")
    @classmethod
    def _known_zone(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError, OSError) as error:
                raise ValueError(f"`{value}` is not an IANA time zone, such as `Europe/Paris`") from error
        return value

    @field_validator("labels")
    @classmethod
    def _not_the_start_label(cls, value: list[str]) -> list[str]:
        if "agent-ready" in value:
            raise ValueError("`agent-ready` starts an item from the tracker: a schedule starts its own")
        return value


#: A JSON pointer into a trigger's payload (RFC 6901): `/incident/number`, `/labels/0`.
JSON_POINTER = r"^(/([^~/]|~[01])*)+$"
#: A `{/pointer}` placeholder in a trigger's text: what the payload holds there, or nothing.
TRIGGER_PLACEHOLDER = r"\{(/[^{}]*)\}"


class StartRule(Strict):
    """A tracker item that starts its work item without the `agent-ready` label (S56-03, ADR 0113).

    Read when a tracker event names an item the project does not hold yet: the first rule whose
    every condition holds opens the work item and starts it, as `agent-ready` does. A rule without a
    condition is refused — it would start every item of the tracker.

        start_rules:
          - item_type: incident
            states: [New, "1"]          # the item's state in its tracker
            labels_any: [payroll]
    """

    labels_any: list[str] = Field(default_factory=list)
    labels_all: list[str] = Field(default_factory=list)
    item_type: str | None = None
    states: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _not_everything(self) -> StartRule:
        if not (self.labels_any or self.labels_all or self.item_type or self.states):
            raise ValueError("a start rule without a condition would start every item of the tracker")
        return self

    def matches(self, labels: set[str], item_type: str | None, state: str | None) -> bool:
        """Every condition holds; the type and the state compare without case, and a value the item
        does not carry never matches. The webhook and every tracker's backup poll ask this."""
        if self.labels_any and not labels & set(self.labels_any):
            return False
        if not set(self.labels_all) <= labels:
            return False
        if self.item_type and (item_type or "").lower() != self.item_type.lower():
            return False
        return not self.states or (state or "").lower() in {s.lower() for s in self.states}

    @property
    def labels_only(self) -> bool:
        """A rule a tracker that searches by labels alone (GitHub, GitLab) can ask for."""
        return not (self.item_type or self.states)

    def label_sets(self) -> list[list[str]]:
        """The label searches (each an AND of labels) whose union is this rule's items."""
        if not self.labels_any:
            return [list(self.labels_all)]
        sets = [list(dict.fromkeys([*self.labels_all, label])) for label in self.labels_any]
        return [list(found) for found in dict.fromkeys(tuple(each) for each in sets)]


class TriggerConfig(Strict):
    """An HTTP door that opens a work item when another system calls it (S56-01, ADR 0113).

    The caller posts JSON to `/webhooks/triggers/{org}/{project}/{name}` with the trigger's own
    token; the platform maps the payload onto a work item and starts it in `workflow`, or in the
    workflow the project's routing picks from its labels (`trigger:<name>` and those below). Text
    takes `{/pointer}` placeholders; a field takes a pointer and keeps the value's JSON type. Needs
    the internal tracker, as `schedules` does.

        triggers:
          - name: incident
            title: "{/number} — {/short_description}"
            key: /sys_id                 # one work item per key: a second call finds the first
            labels: ["{/category}", "p{/priority}"]
            fields: { incident: /number, ci: /cmdb_ci }
            workflow: incident-triage    # optional; the project's routing otherwise
            when: { /state: ["1", "2"] } # optional: other payloads are acknowledged and ignored
            auth: signature              # optional: an HMAC of the body instead of the bearer token
            responsible: ada@example.org # optional: a member the work item is offered to (ADR 0247 §7)
            connector: slack-main        # optional: fed by a chat connector's events, no URL (ADR 0273 §15)

    `when` (S56-05) maps a pointer to the text, or one of the texts, it must hold; every pointer must
    match. `auth: signature` (S56-04) takes `X-Tranibor-Signature: sha256=<HMAC-SHA256 of the body>`
    (hex or base64) keyed by the signing secret shown with the token, and no bearer token; the former
    name of the header is not read since 0.34.0 (ADR 0226).
    """

    name: Slug
    title: str = Field(min_length=1, max_length=500)
    body: str = Field(default="", max_length=2000)
    key: str | None = Field(default=None, pattern=JSON_POINTER)
    labels: list[str] = Field(default_factory=list, max_length=20)
    fields: dict[str, str] = Field(default_factory=dict)
    workflow: str | None = None
    when: dict[str, str | list[str]] = Field(default_factory=dict)
    auth: Literal["token", "signature"] = "token"
    #: A member's e-mail: the work item is born offered to them (ADR 0247 §7), never accepted.
    responsible: str | None = Field(default=None, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    #: The connector whose events feed this trigger, instead of a URL and a token: a `chat` connector of the
    #: organisation (ADR 0273 §15), each work item offered to the member the event's proven account names,
    #: or a connector of a server that reads a mailbox (ADR 0395).
    connector: Slug | None = None
    #: What a delivery does when its key has a work item still open (S112-64): `append` joins it to that work
    #: item. The default is not written, so a configuration saved before reads as it did.
    when_open: Literal["ignore", "append"] = Field(
        default="ignore", exclude_if=lambda value: value == "ignore"
    )

    @model_validator(mode="after")
    def _chat_bound(self) -> TriggerConfig:
        if self.connector is not None and (self.responsible is not None or self.auth != "token"):
            raise ValueError(
                f"trigger `{self.name}`: a trigger bound to a connector has no URL, so no token or "
                "signature, and a chat connector's events name the member it is offered to: "
                "`responsible` and `auth` do not apply"
            )
        return self

    @field_validator("when")
    @classmethod
    def _when_pointers(cls, value: dict[str, str | list[str]]) -> dict[str, str | list[str]]:
        for pointer, expected in value.items():
            if not re.fullmatch(JSON_POINTER, pointer):
                raise ValueError(f"when: `{pointer}` is not a JSON pointer (`/a/b`)")
            if isinstance(expected, list) and not expected:
                raise ValueError(f"when: `{pointer}` lists no value, so nothing would ever match")
        return value

    @field_validator("fields")
    @classmethod
    def _pointers(cls, value: dict[str, str]) -> dict[str, str]:
        for name, pointer in value.items():
            if not re.fullmatch(JSON_POINTER, pointer):
                raise ValueError(f"field `{name}`: `{pointer}` is not a JSON pointer (`/a/b`)")
        return value

    @field_validator("title", "body")
    @classmethod
    def _placeholders(cls, value: str) -> str:
        return _checked_placeholders(value)

    @field_validator("labels")
    @classmethod
    def _label_placeholders(cls, value: list[str]) -> list[str]:
        return [_checked_placeholders(label) for label in value]


def _checked_placeholders(text: str) -> str:
    """Refuses a `{/…}` placeholder that is not a JSON pointer: it would render as nothing, silently."""
    for pointer in re.findall(TRIGGER_PLACEHOLDER, text):
        if not re.fullmatch(JSON_POINTER, pointer):
            raise ValueError(f"`{{{pointer}}}` is not a JSON pointer placeholder (`{{/a/b}}`)")
    return text


#: What a project's A2A skills take in file parts by default, and the most it may set (ADR 0078 §6).
A2A_MAX_FILE_BYTES_DEFAULT = 10 * 1024 * 1024
A2A_MAX_FILE_BYTES_CEILING = 50 * 1024 * 1024


class A2aConfig(Strict):
    """What the A2A door takes for this project's skills (ADR 0078 §6).

    `max_file_bytes` bounds the file parts of one message: each one, and all of them together,
    once decoded. A file part becomes an input artefact of the work item.
    """

    max_file_bytes: int = Field(default=A2A_MAX_FILE_BYTES_DEFAULT, ge=1, le=A2A_MAX_FILE_BYTES_CEILING)


class SandboxConfig(Strict):
    """What a project's steps need in their sandbox (ADR 0312 §2).

    `services` names services of the platform's catalogue, each with its version, started beside every
    step of the project as sidecars of its pod, reachable on the pod's loopback, and named to the step by
    plain variables (`TEST_DATABASE_URL` for PostgreSQL, `BROWSER_CDP_URL` for the browser). The deployment
    decides which ones it offers and where their images come from; one it does not offer is not started, and
    the step's evidence then says which tests it could not run. A service only one step needs is declared on
    that step's actor in its workflow instead (`services:`, amendment of 2026-12-22).

        sandbox:
          services: ["postgres:16"]
    """

    services: list[Annotated[str, Field(pattern=SANDBOX_SERVICE_PATTERN)]] = Field(
        default_factory=list, max_length=4
    )

    @model_validator(mode="after")
    def _one_version_per_service(self) -> Self:
        one_version_per_service(self.services)
        return self


#: How long an offer waits before the work item goes to the project's tech lead (ADR 0403).
ACCEPT_WITHIN_HOURS_DEFAULT = 24
ACCEPT_WITHIN_HOURS_CEILING = 720


class ResponsibilityConfig(Strict):
    """Who answers for the project's open work items when nobody is named (ADR 0403).

    An open work item of a shared project always has a responsible person. `rule` says who is offered one
    that names nobody: the project's tech lead, or its maintainers (`project_owner` and `approver`) in turn.
    What is refused, released, left by someone who leaves, or not accepted in time goes to the tech lead.

        responsibility:
          tech_lead: ada@example.org   # optional: the longest-standing project_owner otherwise
          rule: maintainers_in_turn    # tech_lead by default
          accept_within_hours: 48      # 24 by default
          standing_acceptance: mine    # maintainers by default
    """

    #: The e-mail of a `project_owner` of the project, or of an `org_admin`. Absent, or naming someone who no
    #: longer is one: the longest-standing `project_owner`, else the longest-standing `org_admin`.
    tech_lead: str | None = Field(default=None, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    rule: Literal["tech_lead", "maintainers_in_turn"] = "tech_lead"
    accept_within_hours: int = Field(
        default=ACCEPT_WITHIN_HOURS_DEFAULT, ge=1, le=ACCEPT_WITHIN_HOURS_CEILING
    )
    #: Whose work items a person may accept in advance here (ADR 0404), whatever they agreed to: `none`, their
    #: own (`mine`), those a maintainer opened (`maintainers`) or those any member opened (`members`).
    standing_acceptance: Literal["none", "mine", "maintainers", "members"] = "maintainers"


class ProjectConfig(Strict):
    slug: Slug
    org: Slug
    display_name: str | None = None
    template_ref: str | None = Field(default=None, pattern=r"^[a-z0-9-]+@[0-9]+\.[0-9]+\.[0-9]+$")
    envs: list[str] = Field(default_factory=lambda: ["dev", "staging", "prod"])
    agent: AgentConfig = Field(default_factory=AgentConfig)
    models: ModelsConfig = Field(default_factory=ModelsConfig)
    cluster: str | None = None
    #: The lowest class of data this project's agents are taken to reach (a floor; a source of a higher class
    #: raises it). Absent: none.
    data_class: Literal["public", "internal", "secret"] | None = None
    notify: NotifyConfig = Field(default_factory=NotifyConfig)
    #: What the runner measures itself. At the root, not under `repo`: a project without a
    #: repository must be able to prove something.
    dod: DodConfig = Field(default_factory=DodConfig)
    #: The catalogue tools this project may call, by name. Empty = none, and that is the
    #: default: a deployed catalogue does not open to every project by accident. `["*"]`
    #: opens the whole catalogue, which is decided, not suffered.
    #:
    #: It used to be an entry of `labels`, a catch-all of tags, while we checked that the
    #: catalogue was useful. A list of permissions is not a tag.
    tools: list[str] = Field(default_factory=list)
    #: The organisation groups this project belongs to. They decide what the **deployment**
    #: opens to it: a catalogue tool marked `groups: [hr]` is only obtained by a project in
    #: the `hr` group, even if it declares it in `tools`. The project chooses what it uses;
    #: it does not choose what it is entitled to.
    groups: list[str] = Field(default_factory=list)
    #: Work items the platform opens by itself (S38-11). Needs the internal tracker: an external
    #: tracker is where its requests are created.
    schedules: list[ScheduleConfig] = Field(default_factory=list)
    #: HTTP doors that open a work item when another system calls them (S56-01, ADR 0113). Needs the
    #: internal tracker, for the same reason.
    triggers: list[TriggerConfig] = Field(default_factory=list)
    #: Tracker items that start without `agent-ready` (S56-03, ADR 0113): a ServiceNow incident in
    #: the desk's queue, a Jira bug of a given type. Empty: only `agent-ready` starts, as before.
    start_rules: list[StartRule] = Field(default_factory=list)
    #: The projects of the organisation whose workflows may file work items here, by their slug
    #: (`work_item.file`, ADR 0197). Empty: none may.
    accepts_items_from: list[Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]] = Field(
        default_factory=list, max_length=50
    )
    #: What the A2A door takes for this project's skills (ADR 0078 §6).
    a2a: A2aConfig = Field(default_factory=A2aConfig)
    #: The services the project's steps need beside them, a database for its integration tests (ADR 0312 §2).
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    #: Who answers for an open work item when nobody is named (ADR 0403). Not written while it is the default:
    #: a release that does not know the key refuses the whole configuration.
    responsibility: ResponsibilityConfig = Field(
        default_factory=ResponsibilityConfig, exclude_if=lambda value: value == ResponsibilityConfig()
    )
    labels: dict[str, str] = Field(default_factory=dict)
    #: The `software-delivery` plugin's section (ADR 0181 C2): the repositories and the GitOps. **Absent**
    #: for a project without software: a trade that processes case files, qualifies profiles or drafts
    #: letters has no repository (limit no. 1 of ADR 0012).
    delivery: ProjectDelivery | None = None

    @model_validator(mode="before")
    @classmethod
    def _sections_only(cls, data: Any) -> Any:
        """A former field at the root is refused, naming the section that holds it."""
        return _delivery.refuse_former_project(data)

    @property
    def delivery_section(self) -> ProjectDelivery:
        """The `delivery` section, empty for a project without one: what a reader asks."""
        return self.delivery or ProjectDelivery()

    @field_validator("triggers")
    @classmethod
    def _one_trigger_per_name(cls, value: list[TriggerConfig]) -> list[TriggerConfig]:
        names = [t.name for t in value]
        if twice := sorted({n for n in names if names.count(n) > 1}):
            raise ValueError(f"two triggers named {', '.join(f'`{n}`' for n in twice)}: a URL names one")
        return value


__all__ = [
    "A2A_MAX_FILE_BYTES_CEILING",
    "A2A_MAX_FILE_BYTES_DEFAULT",
    "A2aConfig",
    "AgentConfig",
    "AnyUrl",
    "ModelProfile",
    "ModelsConfig",
    "NoticeDestination",
    "NoticeRouting",
    "NoticeRule",
    "NotifyConfig",
    "ProjectConfig",
    "ScheduleConfig",
    "StartRule",
    "TriggerConfig",
]
