# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295): the DTOs of `openapi.yaml`.

A revision is the contract's `Artifact`, as a work item's is (ADR 0049); these describe its head, as its
owner reads it (`ArtifactHeadDto`) and as a reader of its published version does (`SharedArtifactDto`,
S95-06): two shapes, told apart by `access`, because a reader is shown less.
"""

from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import ConfigDict, Field, field_validator, model_validator
from tranibor_contracts import Artifact

from .base import Dto, PageMeta, absent
from .tickets import ArtifactPage

#: How a content is laid out (ADR 0295 §4), or that it is a page or a diagram (ADR 0301 point 10).
ArtifactLayout = Literal["document", "slides", "sheet", "page", "diagram"]


class ArtifactTicketSource(Dto):
    """The ticket's output an artifact was copied from (S95-11, ADR 0295 §14), as its OWNER is told: a
    reader is told "an output of a ticket" and nothing of this. The ticket is named while the owner reads
    it, asked at every answer; its versions are the ticket's, which the artifact's do not follow."""

    #: The output's name on the ticket.
    output: str
    #: Whether the owner reads the ticket now. When they no longer do, the five fields that name it are
    #: null, what is published stays shared, and nothing more is shared or published from it.
    readable: bool
    work_item_id: str | None = None
    key: str | None = None
    title: str | None = None
    #: The slug of the ticket's project.
    project: str | None = None
    #: The ticket's latest version of this output.
    latest_version: int | None = None
    #: The ticket's version the artifact's latest revision copies, and the one its readers read.
    version: int | None = None
    published_version: int | None = None
    #: Whether its readers read nothing since the ticket was marked by a restricted base (ADR 0114): the
    #: owner confirms the version again, or publishes another.
    suspended: bool = False


ScheduleState = Literal["on", "off", "stopped", "suspended"]
ScheduleAttention = Literal[
    "suspended", "stopped", "agreement_required", "last_run_failed", "agreement_ends", "to_publish"
]


class ArtifactHeadSchedule(Dto):
    """When an artifact is made again on its own, as its owner's list and home show it (S108-04, ADR 0356
    §5)."""

    cron: str
    timezone: str
    #: `off` by its owner, `stopped` by itself (its page says why), `suspended` by an administrator.
    state: ScheduleState
    #: Null unless `on`.
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    #: Of the last run the schedule started; null before the first.
    last_run_state: Literal["running", "succeeded", "failed"] | None = None
    #: When the owner's agreement to its reads ends; null when it needs none or none holds.
    agreement_ends_at: datetime | None = None
    #: The first thing its page has for its owner to do, in the order of `ScheduleAttention`.
    attention: ScheduleAttention | None = None


class ArtifactHeadDto(Dto):
    """A named output a person holds, with what its latest revision is; never a content."""

    id: str
    #: What the caller is to it: these are the owner's fields (S95-06).
    access: Literal["owner"] = "owner"
    #: The slug of the organisation it belongs to, whose `artifacts.sharing` decides what is shared (S95-06).
    #: Its owner's to know: a reader is not told it.
    org: str
    name: str
    title: str | None = None
    #: How the content is laid out: a fact of display, not a type (ADR 0295 §4).
    layout: ArtifactLayout | None = None
    #: The id of the discussion that first wrote it; it may name a discussion that no longer exists. Of a
    #: copy of a ticket's output, `work-item:<id>`: `source` says which.
    origin: str
    #: The ticket's output it was copied from; null for what an assistant wrote (S95-11).
    source: ArtifactTicketSource | None = None
    #: Whether that discussion still exists (S95-04): false once it was erased, which only a kept artifact
    #: outlives. Nothing opens the discussion then.
    origin_exists: bool = False
    #: Whether its owner kept it (S95-04, ADR 0295 §6), and since when: a kept artifact outlives its
    #: discussion; one that is not is erased with it.
    kept: bool = False
    kept_at: datetime | None = None
    #: The latest revision: its number, its type, its media type and its size in bytes.
    version: int | None = None
    type: str | None = None
    media_type: str | None = None
    size: int | None = None
    #: Whether that latest revision is restricted (S95-05, ADR 0295 §10): its discussion had made a
    #: restricted read when it was written. An earlier revision says its own.
    restricted: bool = False
    #: Whether a grant names anyone (S95-06, ADR 0295 §7), and the one version its readers read, with when
    #: it was published: `version` may be later, and is its owner's alone until it is published.
    shared: bool = False
    published_version: int | None = None
    published_at: datetime | None = None
    created_at: datetime
    #: When it was last written.
    updated_at: datetime
    #: Its schedule and what it asks of its owner; null without one (S108-04).
    schedule: ArtifactHeadSchedule | None = None


class ArtifactHeadPage(Dto):
    """One page of the caller's artifacts, the last written first (ADR 0206)."""

    items: list[ArtifactHeadDto]
    meta: PageMeta


class ArtifactHeadDetail(ArtifactHeadDto):
    """A head and one page of its revisions, the newest first."""

    versions: ArtifactPage


class ArtifactOwner(Dto):
    """Who holds a shared artifact, as its reader is told: a name, never an address. `display_name` is
    null for an owner who has none."""

    id: str
    display_name: str | None = None


class SharedArtifactDto(Dto):
    """An artifact shared with the caller (S95-06, ADR 0295 §9): its published version and who holds it.
    Nothing else of the head: not its discussion, not its other versions, not whether it has any, not who
    else reads it, not whether it is kept."""

    id: str
    access: Literal["reader"] = "reader"
    #: The title and the layout it had when its version was published (or its name): a version its owner
    #: wrote since and has not published changes neither.
    title: str
    layout: ArtifactLayout | None = None
    owner: ArtifactOwner
    #: The one version the caller reads, and when it was published.
    published_version: int
    published_at: datetime | None = None
    #: When that version was made (ADR 0356 §6): how old what it shows is, whenever it was published.
    made_at: datetime | None = None
    type: str
    media_type: str
    size: int
    restricted: bool = False


class SharedArtifactPage(Dto):
    """One page of the artifacts shared with the caller, the last published first (ADR 0206)."""

    items: list[SharedArtifactDto]
    meta: PageMeta


class SharedArtifactDetail(SharedArtifactDto):
    """A shared artifact and its published revision, as a reader reads it: what it is, its digest, what it
    was made from (`provenance`), and no producer but `assistant`."""

    revision: Artifact


SubjectType = Literal["user", "group", "project", "org"]
#: A grant's role (ADR 0295 §7, amended by ADR 0314 §3): a viewer reads; an editor also writes the shared
#: records.
GrantRole = Literal["viewer", "editor"]
Sharing = Literal["all", "not_restricted", "off"]


class ArtifactGrantDto(Dto):
    """One subject an artifact is shared with (ADR 0295 §7), as its owner reads it."""

    id: str
    subject_type: SubjectType
    #: A member's id, a group's name, a project's slug, or the organisation's id.
    subject: str
    #: The name a person reads for it.
    display: str
    role: GrantRole = "viewer"
    created_by: str | None = None
    created_at: datetime


class ArtifactGrants(Dto):
    """Who an artifact is shared with, the version they read and what the organisation lets be shared."""

    sharing: Sharing
    published_version: int | None = None
    published_at: datetime | None = None
    grants: list[ArtifactGrantDto] = Field(default_factory=list)


class ArtifactGrantCreate(Dto):
    """One share: a subject, and for a restricted version the second confirmation, which is given for a
    version the caller names."""

    subject_type: SubjectType
    #: A member's id or address, a group's name, a project's slug; not needed for `org`.
    subject: str | None = Field(default=None, max_length=320)
    #: The version a first share publishes; the latest when absent. Required with `confirm_restricted`.
    version: int | None = Field(default=None, ge=1)
    confirm_restricted: bool = False
    #: The grant's role (S97-09c): a new grant is a viewer without one, and a grant that exists keeps its own.
    role: GrantRole | None = None

    @field_validator("subject")
    @classmethod
    def _no_control_character(cls, subject: str | None) -> str | None:
        """A name a person typed holds no control character: a NUL is refused here, not by the database."""
        if subject is not None and any(unicodedata.category(char) == "Cc" for char in subject):
            raise ValueError("a subject holds no control character")
        return subject


class ArtifactPublish(Dto):
    """The version the readers read from now on: one of the artifact's own (`version`), or, for a copy of a
    ticket's output, one of the TICKET's (`source_version`, S95-11), copied first. One of the two."""

    version: int | None = Field(default=None, ge=1)
    source_version: int | None = Field(default=None, ge=1)
    confirm_restricted: bool = False

    @model_validator(mode="after")
    def _one_version(self) -> Self:
        if (self.version is None) == (self.source_version is None):
            raise ValueError("give one of `version` and `source_version`")
        return self


class MyArtifactShare(Dto):
    """The caller's OWN share of a ticket's output (S95-11, ADR 0295 §14): never that another person shares
    it, nor with whom."""

    #: The output's name, as the ticket's artifacts carry it.
    output: str
    #: The caller's artifact: everything after the first share goes through `/artifacts/{artifact_id}`.
    artifact_id: str
    #: The ticket's version its readers read; null when none is published.
    published_version: int | None = None
    #: Whether its readers read nothing since the ticket was marked by a restricted base (ADR 0114).
    suspended: bool = False


class WorkItemArtifactPage(Dto):
    """One page of the revisions of a work item's artifacts, by name then version (ADR 0206), and which of
    the outputs on it the caller shares (S95-11)."""

    items: list[Artifact]
    my_shares: list[MyArtifactShare] = Field(default_factory=list)
    #: The slug of the work item's organisation: whose members and projects an output is shared with.
    org: str
    meta: PageMeta


class SharedOutput(Dto):
    """What sharing a ticket's output made (S95-11): the caller's artifact, and who reads it."""

    artifact: ArtifactHeadDto
    grants: ArtifactGrants


class PageRecordsCollection(Dto):
    """A collection the revision in the frame declares: the only ones the console relays."""

    name: str
    scope: Literal["shared", "private"]


class PageRecords(Dto):
    """Whether the console answers the page's request for a channel to its records, and what it relays
    (S97-09d, ADR 0314 §4): `open`, the collections the revision declares and what the reader writes; `none`,
    a revision that declares no records; `off`, the organisation's `artifacts.records` is off;
    `owner_not_opened`, the owner has not opened this revision yet (S97-09e, ADR 0314 §6)."""

    state: Literal["open", "none", "off", "owner_not_opened"]
    collections: list[PageRecordsCollection] = Field(default_factory=list)
    role: Literal["owner", "editor", "viewer"]
    writes_shared: bool


class PageAddress(Dto):
    """Where the console frames one revision that runs (ADR 0301 point 6), and until when: the address opens
    that revision for this person and this browser session, in a frame only. A person's page also says
    whether it reaches its records (`records`); a work item's output never does. `inert`: the page was refused
    only for its sources and opens without its scripts (S102-14, ADR 0338 §5), which the console says above
    it."""

    url: str
    expires_at: datetime
    records: PageRecords | None = None
    inert: bool = False


class ArtifactMadeAgain(Dto):
    """The make that runs an artifact's recipe again (S97-11, ADR 0309 §5): its work item, in the owner's
    personal space, and the run's cost cap. Its delivery writes the artifact's next version."""

    work_item_id: str
    key: str
    budget_usd: float | None = None


class ArtifactAgain(Dto):
    """Which revision of the recipe runs by hand (ADR 0334 §6): `version`, else the newest a make wrote. What
    it makes is the newest version: an earlier revision run again is made current again. `after` is the run it
    runs again after, from that run's page (S102-08)."""

    version: int | None = Field(default=None, ge=1)
    after: str | None = Field(default=None, min_length=1, max_length=36)


class ArtifactRecipeReach(Dto):
    """One operation a revision of the recipe names, and what a run its schedule started does with it
    (ADR 0334 §3, §4): reads it (`reaches`), proposes it in its batch (`proposes`, a write), cannot read it
    with nobody behind the call (`needs_you`), or no run calls it now (`not_offered`); `sentence` says why."""

    connector: str
    operation: str
    access: Literal["read", "write"]
    on_schedule: Literal["reaches", "proposes", "needs_you", "not_offered", "not_on_schedule"]
    sentence: str


class ArtifactRecipeRevision(Dto):
    """A revision of the recipe: the versions in a row one script made (`version` the first, `last_version`
    the newest), its request, its script's digest, whether it has a form, and its tools."""

    version: int
    last_version: int
    versions: int
    script_digest: str
    question: str
    made_at: datetime
    parameters: bool
    tools: list[ArtifactRecipeReach] = Field(default_factory=list)


class ArtifactRecipe(Dto):
    """An artifact's recipe as its owner manages it (S102-06, ADR 0334 §1, §6): its revisions, newest first,
    the version a run by hand runs (`current_version`), the one the schedule runs (`scheduled_version`, null
    without a schedule), its last batch of writes (`last_batch_id`, read under `/me/write-batches`), and
    whether its organisation runs recipes that name tools (`automations`)."""

    artifact_id: str
    current_version: int
    scheduled_version: int | None = None
    revisions: list[ArtifactRecipeRevision]
    last_batch_id: str | None = None
    #: The organisation's `automations` (S102-10, ADR 0334 §8): `off`, a revision that names tools is neither
    #: run nor scheduled (403 `automations_off`); a recipe without tools runs whatever it says.
    automations: Literal["on", "off"] = "off"


class AutomationRun(Dto):
    """One run of an artifact's recipe, as its owner's page lists it (S102-08, ADR 0334 §9): how it started
    (`discussion`, `by_hand`, `schedule`, `again` from an earlier run's page, `replay`, or `rehearsal`: its
    owner's test of the schedule, S102-27), the revision it ran
    (`version`), the version it made, the values its parameters had, its state and duration, how many reads it
    made, how many writes it proposed and left out (already done), its batch's state, and what went wrong."""

    work_item_id: str
    key: str
    started: Literal["discussion", "by_hand", "schedule", "again", "replay", "rehearsal"]
    started_at: datetime
    ended_at: datetime | None = None
    duration_s: float | None = None
    state: Literal["running", "succeeded", "failed"]
    version: int | None = None
    made_version: int | None = None
    script_digest: str
    params: dict[str, Any] | None = None
    reads: int
    proposed: int
    left_out: int
    batch_id: str | None = None
    batch_state: Literal["recording", "waiting", "confirmed", "refused", "expired", "void"] | None = None
    failure: str | None = None
    #: A replay's (`started` is `replay`, ADR 0341 §3): the run whose recorded answers it read.
    replay_of: str | None = None


class AutomationRunList(Dto):
    """An artifact's runs, newest first (at most 50)."""

    items: list[AutomationRun]


class AutomationRunCall(Dto):
    """The calls a run made of one operation, as one identity (`person`: in a person's mode; `member_secret`:
    the connector's identity carrying the member's own secret; `connector`: the connector's own; null: nothing
    left, a write proposed or a call refused before it left): how many, what became of them, and when. Never
    what they carried."""

    connector: str
    operation: str
    access: Literal["read", "write"]
    identity: Literal["person", "member_secret", "connector"] | None = None
    count: int
    succeeded: int
    refused: int
    failed: int
    first_at: datetime
    last_at: datetime


class AutomationRunFigure(Dto):
    """One figure a run's script computed and wrote in `out/figures.json` (ADR 0341 §1, S102-16), masked: its
    value, its unit, and the inputs it was computed from (a call's position in the trace, or a sentence)."""

    name: str
    value: float | int | str
    unit: str | None = None
    sources: list[int | str] = Field(default_factory=list, alias="from")

    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)


class AutomationRunTrace(Dto):
    """What a run's trace holds (ADR 0341 §1): how many calls, their size, and the bounds it keeps them to."""

    calls: int
    bytes: int
    max_call_bytes: int
    max_run_bytes: int


class AutomationRunFigureChange(Dto):
    """One figure of a replay beside the run it replayed (ADR 0341 §3): before, after, and their difference
    when both are numbers; `null` where a run did not write it."""

    name: str
    before: float | int | str | None = None
    after: float | int | str | None = None
    unit: str | None = None
    difference: float | int | None = None
    changed: bool


class ArtifactReplay(Dto):
    """What a replay runs, and on which run's recorded answers (ADR 0341 §3): `action`, a revision the house
    assistant proposed in the artifact's discussion, else the current revision; `run`, else the newest run
    that ended."""

    run: str | None = Field(default=None, min_length=1, max_length=36)
    action: str | None = Field(default=None, min_length=1, max_length=64)


class AutomationRunDetail(AutomationRun):
    """One run, on its own page: its calls by operation, the last 200 lines its script printed when it
    failed, masked; and its trace (ADR 0341 §1): the last 200 lines it printed whatever its end, its figures
    (or why they were refused) and what its trace of calls holds."""

    calls: list[AutomationRunCall]
    output: list[str] = Field(default_factory=list)
    printed: list[str] = Field(default_factory=list)
    figures: list[AutomationRunFigure] = Field(default_factory=list)
    figures_refused: str | None = None
    trace: AutomationRunTrace
    #: A replay's (ADR 0341 §3, S102-18): its figures beside those of the run it replayed.
    comparison: list[AutomationRunFigureChange] = Field(default_factory=list)


class AutomationRunTraceCall(Dto):
    """One call a run made, as its trace keeps it (ADR 0341 §1): masked, its result whole or, when it was cut,
    its beginning (`head`, a call over its bound) or nothing (the run's bound reached), and why."""

    position: int
    connector: str
    operation: str
    access: Literal["read", "write"]
    status_code: int
    arguments: dict[str, Any]
    result: Any = None
    head: str | None = None
    bytes: int
    cut: Literal["call", "run"] | None = None
    cut_sentence: str | None = None
    at: str


class AutomationRunTraceCallPage(Dto):
    """One page of a run's calls, in the order they were made."""

    items: list[AutomationRunTraceCall]
    meta: PageMeta


class ArtifactRecipeParams(Dto):
    """The form of an artifact's recipe (S102-05, ADR 0334 §5): what its parameters are, in the closed
    subset of `tranibor_core.recipe_parameters` (`null` for a recipe without a form), the values the next run
    takes, and the digest of the script they leave untouched."""

    artifact_id: str
    parameters: dict[str, Any] | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    script_digest: str
    version: int


class ArtifactRecipeParamsSet(Dto):
    """The values the owner sets for the next run of an artifact's recipe: one per parameter."""

    params: dict[str, Any]


class ArtifactRecipeOption(Dto):
    value: str
    label: str


class ArtifactRecipeOptions(Dto):
    """The values offered to one column of a recipe's table (S102-05): what a read of the operation its
    `options_from` names gave, called as the owner; at most 500, `truncated` when more were left out."""

    parameter: str
    column: str
    connector: str
    operation: str
    options: list[ArtifactRecipeOption]
    truncated: bool = False


class ArtifactScheduleSet(Dto):
    """When an artifact a make wrote is made again (S97-11): a five-field cron read in `timezone` (an IANA
    name), at most once an hour; `0 7 * * *` every day at seven, `0 7 * * 1` every Monday. `version` is the
    revision whose recipe it runs (ADR 0334 §6): named, the schedule moves to it; absent, it keeps the one it
    was set on, and a new schedule takes the newest revision a make wrote. `follow_latest` (S102-26): true,
    each run takes the newest revision a make wrote, `version` absent; false, it runs one revision; absent, a
    schedule keeps its way."""

    cron: str = Field(min_length=9, max_length=128)
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    enabled: bool = True
    version: int | None = Field(default=None, ge=1)
    follow_latest: bool | None = None

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.follow_latest and self.version is not None:
            raise ValueError("a schedule that follows the newest revision names no `version`")
        return self


class AutomationSuspension(Dto):
    """Why and when an administrator suspended a scheduled automation (S108-03, ADR 0356 §4). `by` is for an
    administrator: its owner is not told it."""

    at: datetime
    reason: str
    by: str | None = Field(default=None, exclude_if=absent)


class ArtifactSchedule(Dto):
    """An artifact's schedule, as its owner reads it: when it fires next, what it last started, why its last
    window started nothing (`last_refusal`), and why it stopped by itself (`stopped`, with `enabled`
    false)."""

    artifact_id: str
    cron: str
    timezone: str
    enabled: bool
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_work_item_id: str | None = None
    last_refusal: str | None = None
    stopped: str | None = None
    #: The revision whose recipe it runs; null when it follows the newest one (`follows_latest`).
    version: int | None = None
    #: S102-26: each run takes the newest revision a make wrote.
    follows_latest: bool = False
    created_at: datetime
    updated_at: datetime
    #: An administrator suspended it (S108-03): nothing runs, and its owner neither sets nor removes it.
    suspended: AutomationSuspension | None = None
