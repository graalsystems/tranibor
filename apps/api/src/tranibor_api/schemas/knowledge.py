# SPDX-License-Identifier: Apache-2.0
"""Knowledge bases (ADR 0051): a curated corpus of the organisation, and its documents."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, field_validator, model_validator

from .base import DataClassName, Dto, PageMeta

SLUG = r"^[a-z][a-z0-9-]{1,62}$"
Scope = Literal["org", "projects", "groups"]
ServingMode = Literal["files", "index"]
IndexBackend = Literal["builtin", "external"]
#: A built-in base's search language (S93-04): `knowledge/language.py` maps each to a PostgreSQL configuration
SearchLanguage = Literal["simple", "french", "english", "german", "spanish", "italian", "dutch", "portuguese"]
DocumentStatus = Literal["pending", "converting", "ready", "failed", "index_failed"]


def _scope_names_its_members(scope: str | None, projects: list[str] | None, groups: list[str] | None) -> None:
    if scope == "projects" and not projects:
        raise ValueError("scope `projects` names at least one project")
    if scope == "groups" and not groups:
        raise ValueError("scope `groups` names at least one group")


class KnowledgeIndexConfig(Dto):
    """An `external` base (ADR 0291): where its documents live in the index, and what to narrow to."""

    #: the index's project (its own namespace) that holds the documents
    project: str = Field(min_length=1, max_length=128)
    #: only documents of these sources (`confluence`, `sharepoint`...); empty: all
    sources: list[str] = Field(default_factory=list, max_length=50)
    #: only documents of these containers (a space key, a site or drive id); empty: all
    containers: list[str] = Field(default_factory=list, max_length=200)
    #: the principal every person of the organisation holds in the index (`org:all`), when it uses one
    everyone_principal: str | None = Field(default=None, max_length=200)


class KnowledgeBaseCreate(Dto):
    slug: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    scope: Scope = "org"
    projects: list[str] = Field(default_factory=list, max_length=200)
    groups: list[str] = Field(default_factory=list, max_length=200)
    serving_mode: ServingMode = "files"
    #: people read it only through a grant; a run is served it only for a person who reads it (ADR 0097)
    restricted: bool = False
    #: `external`: a window on an index the organisation runs (ADR 0291), through `index_connector`
    index_backend: IndexBackend = "builtin"
    index_connector: str | None = Field(default=None, max_length=64)
    index_config: KnowledgeIndexConfig | None = None
    #: a built-in base's search language; `simple` finds words as written
    language: SearchLanguage = "simple"

    @model_validator(mode="after")
    def _scope(self) -> KnowledgeBaseCreate:
        _scope_names_its_members(self.scope, self.projects, self.groups)
        return self


class ProjectKnowledgeBaseCreate(Dto):
    """A base created from a project: scoped to it and owned by it, so there is no scope to give."""

    slug: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    serving_mode: ServingMode = "files"
    #: `external`: a window on an index the organisation runs (ADR 0291); only an organisation
    #: administrator may declare it from a project
    index_backend: IndexBackend = "builtin"
    index_connector: str | None = Field(default=None, max_length=64)
    index_config: KnowledgeIndexConfig | None = None
    #: a built-in base's search language; `simple` finds words as written
    language: SearchLanguage = "simple"


class KnowledgeOcrSetting(Dto):
    """A base's OCR of the pages without a text layer (ADR 0354 §5); an absent field keeps its value."""

    enabled: bool | None = None
    #: the OCR model; `null`: the organisation's default (`local/tesseract`)
    model: str | None = Field(default=None, max_length=200)
    max_pages_per_document: int | None = Field(default=None, ge=1, le=2000)
    max_usd_per_month: float | None = Field(default=None, ge=0)


class KnowledgeOcr(Dto):
    """A base's OCR setting as it applies, defaults filled in, and the languages it reads (ADR 0354)."""

    enabled: bool = False
    model: str
    max_pages_per_document: int
    max_usd_per_month: float
    languages: list[str] = Field(default_factory=list)


class KnowledgeOcrEstimate(Dto):
    """What reading a base's backlog by OCR would take, before it is turned on or its model changed."""

    model: str
    #: the documents with pages to read, and those pages; `pages_cached`: already read by this model
    documents: int
    pages: int
    pages_cached: int
    #: pages past the base's cap per document, which would stay unread
    pages_over_cap: int
    cost_usd: float


class KnowledgeOcrPageRead(Dto):
    page: int
    model: str
    version: str


class KnowledgeDocumentOcr(Dto):
    """What OCR did for a PDF with pages without a text layer (ADR 0354 §4)."""

    total_pages: int
    pages: list[KnowledgeOcrPageRead] = Field(default_factory=list)
    unread_pages: list[int] = Field(default_factory=list)
    cost_usd: float = 0.0
    #: the model this document is read with instead of the base's, kept until removed (ADR 0354 §3)
    model_override: str | None = None


class KnowledgeDocumentConvert(Dto):
    """What converting a document again changes (ADR 0354 §3)."""

    #: read its pages without text with this model instead of the base's; `null` goes back to the base's
    ocr_model: str | None = Field(default=None, min_length=1, max_length=200)


class KnowledgeBasePatch(Dto):
    #: a name of blanks is refused, as an empty one is
    name: str | None = Field(default=None, min_length=1, max_length=200)
    #: `null` or blank removes the description; absent leaves it unchanged
    description: str | None = Field(default=None, max_length=2000)
    scope: Scope | None = None
    projects: list[str] | None = Field(default=None, max_length=200)
    groups: list[str] | None = Field(default=None, max_length=200)
    serving_mode: ServingMode | None = None
    #: a `files` base indexed anyway, for its eval and its audit; still served as files (S88-07)
    indexed: bool | None = None
    #: audit again after each sync that changed the base, changed pairs only (S88-14)
    audit_after_sync: bool | None = None
    status: Literal["active", "archived"] | None = None
    #: `agent:manage` only, like the rest of the reach (S42-11)
    restricted: bool | None = None
    #: `agent:manage` only (S63-71): opts the base out of Ask
    hidden_from_ask: bool | None = None
    #: an `external` base: its connector and its index configuration (ADR 0291)
    index_connector: str | None = Field(default=None, max_length=64)
    index_config: KnowledgeIndexConfig | None = None
    #: a built-in base's search language (S93-04); changing it re-tokenises the base's chunks in place
    language: SearchLanguage | None = None
    #: the class of data it holds; `agent:manage` only; null (sent) clears it (ADR 0351)
    data_class: DataClassName | None = None
    #: OCR of its pages without a text layer (ADR 0354); turning it on reads the backlog
    ocr: KnowledgeOcrSetting | None = None

    @field_validator("name")
    @classmethod
    def _name_is_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not value.strip():
            raise ValueError("a knowledge base's name is not blank")
        return value.strip()

    @field_validator("description")
    @classmethod
    def _blank_description_is_none(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


GrantSubject = Literal["user", "group", "project"]
GrantRole = Literal["viewer", "editor", "owner"]


class KnowledgeGrantDto(Dto):
    """A role on one base given to a person, a group or a project (S42-11, ADR 0081)."""

    subject_type: GrantSubject
    #: a member id or an e-mail (`user`), an IdP group name (`group`), a project slug (`project`)
    subject: str = Field(min_length=1, max_length=320)
    display: str | None = None
    role: GrantRole
    #: read-only: an e-mail with no member yet, kept until that person signs in
    pending: bool = False
    created_by: str | None = None
    created_at: datetime | None = None


class KnowledgeGrants(Dto):
    grants: list[KnowledgeGrantDto] = Field(default_factory=list, max_length=200)


class KnowledgeGrantsPut(Dto):
    grants: list[KnowledgeGrantDto] = Field(default_factory=list, max_length=200)


class KnowledgePermissions(Dto):
    """What the caller may do with a base, decided by the server (ADR 0081)."""

    edit: bool
    distill: bool
    share: bool
    archive: bool
    widen: bool
    #: hide the base from Ask: organisation administrators only, never a base or project owner (ADR 0238)
    hide_from_ask: bool = False


class KnowledgeDocumentOkf(Dto):
    """The lifecycle a document's own Open Knowledge Format header declares (ADR 0174)."""

    type: str | None = None
    status: Literal["draft", "stable", "deprecated"] = "stable"
    stale_after: str | None = None
    #: computed when read: now is at or after `stale_after`
    stale: bool = False


class KnowledgeDocumentDto(Dto):
    id: str
    filename: str
    title: str
    mime: str
    size_bytes: int
    digest: str
    source: str
    status: DocumentStatus
    error: str | None = None
    #: converting again cannot repair this failure: the file itself must change (S88-22)
    needs_new_file: bool = False
    #: what a ready conversion left out (S42-09e): a spreadsheet cut at its row cap, sheet by sheet
    warnings: list[str] = Field(default_factory=list)
    created_by: str | None = None
    created_at: datetime | None = None
    converted_at: datetime | None = None
    #: Returned by the reading of ONE document; a listing does not carry it.
    markdown: str | None = None
    #: synced from a source (S33-04): which one, and where to open the original
    source_id: str | None = None
    source_url: str | None = None
    #: `local`, or `seed@<plugin version>` for the copy of an assistant's seed (S63-06)
    origin: str = "local"
    #: what its own OKF header declares (ADR 0174); `None` without one
    okf: KnowledgeDocumentOkf | None = None
    #: a PDF with pages without a text layer: which OCR read, with which model, which stayed unread
    ocr: KnowledgeDocumentOcr | None = None


class KnowledgeDocumentPage(Dto):
    """One page of a base's documents, newest first (ADR 0206)."""

    items: list[KnowledgeDocumentDto]
    meta: PageMeta


class KnowledgeBaseUser(Dto):
    """An agent whose current revision reads the base: a run of it is served the base."""

    agent: str
    display_name: str
    #: the revision that names the base: production (`stable_version`), else the latest
    version: int


class KnowledgeBaseDto(Dto):
    slug: str
    name: str
    description: str | None = None
    scope: Scope
    projects: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)
    serving_mode: ServingMode
    index_backend: IndexBackend = "builtin"
    index_connector: str | None = None
    index_config: KnowledgeIndexConfig | None = None
    language: SearchLanguage = "simple"
    #: OCR of its pages without a text layer (ADR 0354); a built-in base only
    ocr: KnowledgeOcr | None = None
    #: whether its documents are cut and embedded: always for `index`, by choice for `files` (S88-07)
    indexed: bool = False
    status: str
    document_count: int = 0
    #: documents by status: `{"ready": 3, "failed": 1}`
    documents_by_status: dict[str, int] = Field(default_factory=dict)
    created_by: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    #: Returned by the reading of ONE knowledge base; a listing does not carry them.
    documents: list[KnowledgeDocumentDto] | None = None
    #: `index` mode: chunks, documents indexed, and how the search ranks here
    index: dict[str, Any] | None = None
    eval_set: list[dict[str, Any]] = Field(default_factory=list)
    #: the last run of the eval set: `recall` (at `k`), per question, `mode`, `ran_at`;
    #: `indexing` (`in_progress`, `pending`, `converting`) counts the documents still being converted,
    #: not in the index yet, so that the score undercounts
    eval_result: dict[str, Any] | None = None
    #: where its documents are synced from (S33-04); a reading of ONE base carries them
    sources: list[KnowledgeSourceDto] | None = None
    #: how many sources the base is synced from, and the latest sync across them (None: none synced);
    #: a listing carries both, read for its whole page in one query
    sources_count: int = 0
    last_synced_at: datetime | None = None
    #: the sources whose last sync failed, those whose next sync is overdue, and the open conflicts: what a
    #: listing needs to say a base's state (S88-22)
    sources_failing: int = 0
    sources_overdue: int = 0
    conflicts_open: int = 0
    #: the last distillation into a principles skill (S33-05)
    distillation: dict[str, Any] | None = None
    #: the last audit (S88-09): pairs, verdicts, dropped, conflicts, spend, status
    audit: dict[str, Any] | None = None
    #: audit again after each sync that changed the base (S88-14)
    audit_after_sync: bool = False
    #: the project this base was created from (S39-14): its owners curate it and widen its reach
    owner_project: str | None = None
    #: people read it only through a grant; a run is served it only for a person who reads it (ADR 0097)
    restricted: bool = False
    #: an administrator opted it out of Ask (S63-71): no conversation of a house assistant is served it
    hidden_from_ask: bool = False
    #: the class of data it holds, as its owner set it (ADR 0351); null: not set. A restricted base reaches
    #: `secret` whatever this says
    data_class: DataClassName | None = None
    #: what the caller may do, and the server's sentence when it may not edit (S42-11)
    can: KnowledgePermissions | None = None
    cannot_reason: str | None = None
    #: the caller's role through grants or ownership; None for a plain reader through the reach
    my_role: GrantRole | None = None
    #: a reading of ONE base carries them, to a caller who may share it
    grants: list[KnowledgeGrantDto] | None = None
    #: a reading of ONE base carries them: the agents the caller sees whose current revision names
    #: the base in `spec.knowledge` — a run is served a base only through one of them
    used_by: list[KnowledgeBaseUser] | None = None


class KnowledgeBasePage(Dto):
    """One page of knowledge bases, by slug (ADR 0206)."""

    items: list[KnowledgeBaseDto]
    meta: PageMeta


class KnowledgeHealthItem(Dto):
    id: str
    #: a document's file name, or a source's name
    name: str
    #: why it failed: the document's conversion or indexing, or the source's last sync (S88-22)
    error: str | None = None
    #: where to open the original, for a document synced from a source
    source_url: str | None = None
    #: converting again cannot repair it: the file itself must change (a PDF that holds no text)
    needs_new_file: bool = False


class KnowledgeHealthLine(Dto):
    """One defect the platform can prove, counted, with what it counts (S88-03, ADR 0346 §1)."""

    key: str
    label: str
    #: `blocking`: not served, or no longer followed; `improve`: served, could be better; `info`: a fact
    level: Literal["blocking", "improve", "info"]
    count: int
    #: at most 50; `count` is always whole
    items: list[KnowledgeHealthItem] = Field(default_factory=list)
    #: what the line does not see, when it is an approximation
    note: str | None = None


class KnowledgeHealthEval(Dto):
    questions: int
    ran_at: str | None = None
    recall: float | None = None
    hit_at_1: float | None = None
    section_recall: float | None = None
    #: the last run is older than the newest conversion: it measured another corpus
    outdated: bool | None = None


class KnowledgeHealth(Dto):
    """A base's health, read from its rows with no model call. No overall score, by design."""

    computed_at: datetime
    documents: int
    ready: int
    indexed: bool
    chunks: int
    eval: KnowledgeHealthEval
    lines: list[KnowledgeHealthLine]


class KnowledgeAuditEstimate(Dto):
    """What an audit would judge and cost now (S88-09), with no model call."""

    passages: int
    pairs: int
    #: candidate pairs the cap left out
    left_out: int
    #: pairs not judged before, each one call
    calls: int
    reused: int
    model: str
    #: none when the model has no price in the catalogue
    price_usd: float | None = None
    #: `embedding` when neighbours come from stored vectors, `words` otherwise
    mode: str


class KnowledgeAuditRequest(Dto):
    #: a cap below the platform's budget
    max_usd: float | None = Field(default=None, gt=0, le=1000)


class KnowledgeConflictSide(Dto):
    #: none once the document left the base
    document_id: str | None = None
    filename: str
    section: str = ""
    #: the side's exact sentence, as it occurs in its document
    quote: str


class KnowledgeConflictDto(Dto):
    """Two passages of one base that cannot both hold (S88-08, ADR 0346 §7)."""

    id: str
    verdict: Literal["contradiction", "outdated"]
    subject: str = ""
    reason: str = ""
    #: the judge's model, or `rule:<name>` for one a mechanism found
    model: str = ""
    state: Literal["open", "dismissed", "accepted", "resolved"]
    a: KnowledgeConflictSide
    b: KnowledgeConflictSide
    first_seen: datetime
    last_seen: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None


class KnowledgeConflictPage(Dto):
    items: list[KnowledgeConflictDto]
    #: per state: open, dismissed, accepted, resolved
    counts: dict[str, int]
    #: among closed conflicts, the share not dismissed; none before 20 are closed (S88-12)
    precision: float | None = None


class KnowledgeConflictDecision(Dto):
    state: Literal["dismissed", "accepted"]
    #: why: a dismissal says what the judge got wrong, an acceptance why both stand
    reason: str = Field(min_length=3, max_length=2000)


class KnowledgeEvalCase(Dto):
    question: str = Field(min_length=1, max_length=2000)
    #: the documents expected among the first results, by file name or by a title only one document bears
    expected: list[str] = Field(min_length=1, max_length=20)
    #: the section expected to answer, by its headings (`Encryption > In transit`, or only `In transit`)
    section: str | None = Field(default=None, max_length=500)


class KnowledgeEvalSet(Dto):
    cases: list[KnowledgeEvalCase] = Field(default_factory=list, max_length=200)


class KnowledgeReadRequest(Dto):
    #: one `index` base of the run
    knowledge_base: str
    #: as a search hit gives it
    document_id: str
    #: a number in the document's outline (`2.3`) or a heading path; absent, the document from the top
    section: str | None = Field(default=None, max_length=500)


class KnowledgeReading(Dto):
    found: bool
    knowledge_base: str
    document_id: str
    document: str
    filename: str
    version: str
    section: str | None = None
    heading_path: list[str] = Field(default_factory=list)
    text: str
    characters: int
    cut: bool
    outline: str


class KnowledgeSearchRequest(Dto):
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=5, ge=1, le=20)
    #: one base of the run (internal search); absent, all of them
    knowledge_base: str | None = None


class KnowledgeReadBy(Dto):
    """Where a passage's text came from when it was not the file's: a page read by OCR."""

    page: int
    model: str
    version: str


class KnowledgeCitation(Dto):
    knowledge_base: str
    document_id: str
    document: str
    filename: str
    heading_path: list[str] = Field(default_factory=list)
    excerpt: str
    score: float
    #: an `external` base: where the document lives at its source
    source_url: str | None = None
    #: the lifecycle its document's OKF header declares (ADR 0174); `stable` without one
    status: Literal["draft", "stable", "deprecated"] = "stable"
    #: computed when searched: now is past the document's `stale_after`
    stale: bool = False
    #: the open conflicts this passage is part of, when the deployment serves them (S88-13): the other
    #: side's `filename`, `section` and the `subject`
    disputed: list[dict[str, str]] = Field(default_factory=list)
    #: a passage of a page OCR read (ADR 0354 §4): the page, the model and its version
    read_by: KnowledgeReadBy | None = None


class KnowledgeSearchResult(Dto):
    #: hybrid (full-text + pgvector) | full-text (no pgvector, or no embedder) | in-process (SQLite) |
    #: external (only external bases answered)
    mode: str
    hits: list[KnowledgeCitation] = Field(default_factory=list)
    #: the `external` bases whose index did not answer: their passages are missing, which proves nothing
    unavailable: list[str] = Field(default_factory=list)
    #: the hits were ranked by their words alone (#2854): the query could not be embedded, or a base holds
    #: vectors of another embedding model and waits for a reindex
    lexical_only: bool = False
    #: a reranking model ordered the hits (ADR 0381)
    reranked: bool = False


SourceKind = Literal["sharepoint", "confluence", "web", "git", "mcp"]
#: interval: every `interval_minutes`; cron: `refresh_cron` in `refresh_timezone`; manual: on demand only
RefreshMode = Literal["interval", "cron", "manual"]


class KnowledgeSourceCreate(Dto):
    kind: SourceKind
    name: str = Field(min_length=1, max_length=200)
    #: `sharepoint`, `confluence`: the organisation connector (capability `documents`) holding the
    #: credentials;
    #: `git`, `web`: optional, for a private repository or a site behind a login (`documents/web`)
    connector: str | None = None
    #: `sharepoint`: `site_id` or `drive_id`, optional `folder`; `confluence`: `space_key`, optional
    #: `page_id` (that page and its descendants), `include_root`, `include_attachments`, `labels`;
    #: `web`: `url`, `max_depth`, `max_pages`, `exclude`, `include_documents`, `headers` (plain ones, never a
    #: credential); `git`: `url`, `ref`, `paths`, and `github_app: true` to read a github.com repository
    #: through the deployment's GitHub App (no `connector`; an organisation administrator, and an
    #: installation the organisation claimed on the repository's owner)
    config: dict[str, Any] = Field(default_factory=dict)
    interval_minutes: int = Field(default=60, ge=5, le=7 * 24 * 60)
    refresh_mode: RefreshMode = "interval"
    #: five fields (minute hour day month weekday), at least 5 minutes between two fires
    refresh_cron: str | None = Field(default=None, max_length=100)
    #: an IANA name, for example `Europe/Paris`
    refresh_timezone: str = Field(default="UTC", max_length=64)
    #: Open the source's hosts in the organisation's egress allowlist in the same call (S39-22):
    #: without it a missing host is a 409 `egress_required`. Needs `tools:grant`.
    allow_egress: bool = False


class KnowledgeSourcePatch(Dto):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    config: dict[str, Any] | None = None
    interval_minutes: int | None = Field(default=None, ge=5, le=7 * 24 * 60)
    refresh_mode: RefreshMode | None = None
    refresh_cron: str | None = Field(default=None, max_length=100)
    refresh_timezone: str | None = Field(default=None, max_length=64)
    allow_egress: bool = False


class KnowledgeSourceDto(Dto):
    id: str
    kind: SourceKind
    name: str
    connector: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    interval_minutes: int
    refresh_mode: RefreshMode = "interval"
    refresh_cron: str | None = None
    refresh_timezone: str = "UTC"
    #: an estimate: the worker may be down at that moment; absent in manual mode
    next_sync_at: datetime | None = None
    sync_requested_at: datetime | None = None
    status: str
    last_synced_at: datetime | None = None
    last_error: str | None = None
    last_summary: dict[str, Any] | None = None
    document_count: int = 0


class KnowledgeDistillRequest(Dto):
    """Optional body of `POST …/distill` (S42-10): documents left out and a spending cap."""

    exclude: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=20)
    max_usd: float | None = Field(default=None, ge=0)


class DistillBiggest(Dto):
    filename: str
    characters: int


class KnowledgeDistillEstimate(Dto):
    """What distilling a base would read and cost, before any model call."""

    characters: int
    tokens_estimate: int
    documents: int
    parts: int
    calls: int
    model: str
    input_cost_usd: float | None = None
    output_cost_usd: float | None = None
    priced_by: Literal["gateway", "override", "none"]
    budget_usd: float | None = None
    within_budget: bool
    refused_reason: str | None = None
    biggest: list[DistillBiggest]


class AskKnowledgeBase(Dto):
    """One base as the "What Ask can read" screen shows it (S63-71)."""

    slug: str
    name: str
    scope: Scope
    serving_mode: ServingMode
    restricted: bool = False
    hidden_from_ask: bool = False
    #: the reach: the groups and projects the scope names (empty for `org`)
    groups: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    #: the people and groups holding a role through a grant, with their display name
    grants: list[KnowledgeGrantDto] = Field(default_factory=list)
    #: whether Ask searches it for the people who may read it: not when hidden, nor when the house assistant
    #: does not declare `knowledge: [{reach: person}]` (S63-89)
    searched_by_ask: bool = True


class AskKnowledge(Dto):
    """Every base Ask may search for the people who read it, and who those people are."""

    max_bases_per_search: int
    bases: list[AskKnowledgeBase]
    #: the slug of the house assistant's installation, whose readiness says why a base is not searched
    #: (S63-89); None when Ask is not installed
    ask_installation: str | None = None
