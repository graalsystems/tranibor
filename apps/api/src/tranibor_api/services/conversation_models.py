# SPDX-License-Identifier: Apache-2.0
"""The model of a discussion, chosen by its person among those the organisation allows (S63-92, ADR 0327).

What may be chosen is what an agent of the organisation may be given (`GET /orgs/{org}/models/usable`,
ADR 0060): the catalogue's enabled entries for the usage `agent`, plus, in `open` mode, what the gateway
lists that the catalogue does not mention; less what is not a chat model that calls tools (an embedding, a
decision or a realtime model would fail the turn; a decision model is told by `is_decision_model`, as a
gateway may list it as a chat model), and less what the permission rules of the discussion's
levels refuse (the organisation's ceiling, the project's policy, the assistant version's `permissions`,
ADR 0257). A model outside that list is refused `422 model_not_choosable` when it is chosen. The list shows
neither the `aux` tier's alias (side jobs) nor two names on one upstream model, and a tier alias reads as the
model it calls; a name it does not show is still chosen by name.

The choice is kept on the conversation (`model_choice`, null: the version's) and resolved at once into what
the turns call (`model`, which the turn's key is minted for, the gateway is called with and the ledger books);
a change is journaled `conversation.model`.

A discussion about a team project also uses the models granted to that project (S106-45, ADR 0384), for a
person who may start a run there (`granting_project`), read again at every list, choice and turn. The project
is the discussion's subject (ADR 0230), never the space it is held in, and its data floor counts in the
discussion's class (`subject_project`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig
from tranibor_core import GatewayModel
from tranibor_core.data_classes import ModelFacts, allowed_classes
from tranibor_core.data_classes import refusal as refusal_of
from tranibor_core.models import is_decision_model
from tranibor_core.permissions import model_refusal

from ..audit import record as audit
from ..db.models import AgentSessionRecord, ModelCatalogueRow, Organization, Project, User
from ..errors import ApiError, unprocessable
from ..rbac import Permission, Principal
from ..schemas.agent_sessions import ConversationModel, ConversationModelList
from . import data_policy, spaces
from .data_reach import Reach, conversation_reach
from .model_catalogue import load_policy, model_facts, org_settings, price_from

#: The problem code of a model the discussion may not be given.
MODEL_NOT_CHOOSABLE = "model_not_choosable"

Profile = Literal["fast", "balanced", "most_capable"]

#: The organisation's tiers (ADR 0060 §5) as the person reads them.
_TIER_PROFILE: dict[str, Profile] = {
    "cheap": "fast",
    "aux": "fast",
    "standard": "balanced",
    "strong": "most_capable",
}
#: When no tier names a model: words of its name the families share. A guess, said as one, never a refusal.
#: Whole words only (`mini` is inside `gemini`, which says nothing of its cost), and the most capable first:
#: `gpt-5-pro-mini` is not undercut by its `mini`.
_NAME_WORDS: tuple[tuple[str, Profile], ...] = (
    ("opus|ultra|large|strong|pro", "most_capable"),
    ("haiku|mini|nano|flash|lite|small|fast", "fast"),
    ("sonnet|medium|standard", "balanced"),
)
_NAME_PROFILE: tuple[tuple[re.Pattern[str], Profile], ...] = tuple(
    (re.compile(rf"(?<![a-z])(?:{words})(?![a-z])"), profile) for words, profile in _NAME_WORDS
)
DESCRIPTIONS: dict[Profile, str] = {
    "fast": "Fast and light: quick answers, the lowest cost.",
    "balanced": "Balanced: good answers at a fair cost.",
    "most_capable": "Most capable: the hardest questions, slower and costs more.",
}


@dataclass
class _Candidate:
    name: str
    label: str
    provider: str
    facts: dict[str, Any]
    notes: str
    tiers: list[str]
    #: An administrator wrote a display name of its own (not the name again).
    named: bool = False
    #: The organisation's catalogue row, when it has one: the facts a data policy reads.
    row: ModelCatalogueRow | None = None

    @property
    def upstream(self) -> str:
        return str(self.facts.get("upstream_model") or "")


def _tier_word(c: _Candidate) -> str | None:
    """The tier a name is an alias of, its last segment being a tier's word (the product's own aliases,
    `platform/strong` and the others of `tranibor_core.models.PLATFORM_PROFILES`); `None` for a model's own
    name."""
    from tranibor_core.models import TIERS

    word = c.name.rsplit("/", 1)[-1]
    return word if word in TIERS else None


def _side_job_only(c: _Candidate) -> bool:
    """The `aux` tier's alias (ADR 0060 §5): the platform's side jobs' model, not one a person chats with.
    A model's own name the organisation points its `aux` tier at, an alias it also gives a chat tier, or one
    with a display name of its own, is not left out."""
    return _tier_word(c) == "aux" and not c.named and not set(c.tiers) & {"cheap", "standard", "strong"}


def _alias_label(c: _Candidate) -> str:
    """What the person reads: the administrator's display name; else the provider's model when the gateway's
    operator states it (`model_info.provider_model`: the upstream may be another gateway's alias, S63-140),
    so `platform/standard` and `platform/claude-opus` read `Claude Sonnet 5.5` and `Claude Opus 5.5` alike;
    else, for a tier alias, the upstream it calls, never the tier's word."""
    if c.named:
        return c.label
    if stated := str(c.facts.get("provider_model") or "").strip():
        return label_of(stated, None)
    if c.upstream and _tier_word(c) is not None:
        return label_of(c.upstream, None)
    return c.label


def _one_per_upstream(candidates: list[_Candidate], default: str | None) -> list[_Candidate]:
    """Two names that call the same upstream model are one choice: the version's default if it is one of
    them, else the one an administrator named, else the first by name. The others stay choosable by name."""
    groups: dict[str, list[_Candidate]] = {}
    for c in candidates:
        groups.setdefault(c.upstream or f"\0{c.name}", []).append(c)
    kept = {
        min(group, key=lambda c: (c.name != default, not c.named, c.name)).name for group in groups.values()
    }
    return [c for c in candidates if c.name in kept]


def not_choosable(name: str, why: str) -> ApiError:
    detail = f"the model `{name}` cannot be chosen for this discussion: {why}"
    return ApiError(
        422,
        "Model not choosable",
        detail,
        errors=[{"loc": ["body", "model"], "code": MODEL_NOT_CHOOSABLE, "msg": detail}],
        extra={"code": MODEL_NOT_CHOOSABLE},
    )


def label_of(name: str, display_name: str | None) -> str:
    """The catalogue's display name when an administrator wrote one; else the name's last segment in words
    (`platform/claude-sonnet` reads `Claude Sonnet`)."""
    if display_name and display_name != name:
        return display_name
    words = [w for w in re.split(r"[-_\s]+", name.rsplit("/", 1)[-1]) if w]
    out: list[str] = []
    for w in words:
        if w.isdigit() and out and out[-1].replace(".", "").isdigit():
            out[-1] += f".{w}"  # a version: `claude-haiku-4-5` reads `Claude Haiku 4.5`
        else:
            out.append(w if any(c.isdigit() for c in w) or w.isupper() else w.capitalize())
    return " ".join(out)


def profile_of(name: str, tiers: list[str], upstream: str = "") -> Profile | None:
    for tier in ("strong", "standard", "cheap", "aux"):
        if tier in tiers:
            return _TIER_PROFILE[tier]
    text = f"{name} {upstream}".lower()
    for pattern, profile in _NAME_PROFILE:
        if pattern.search(text):
            return profile
    return None


def _chat_with_tools(facts: dict[str, Any]) -> bool:
    """A turn chats and calls tools: a model the gateway says does neither is left out; one it says nothing
    about is kept."""
    return facts.get("mode", "chat") == "chat" and facts.get("supports_tool_calling") is not False


def _tier_model(tier: str, tiers: dict[str, Any]) -> str:
    from tranibor_core.models import PLATFORM_PROFILES

    platform = PLATFORM_PROFILES.get(tier)
    return str(tiers.get(tier) or (platform.litellm_model if platform else ""))


async def subject_project(session: AsyncSession, record: AgentSessionRecord) -> Project | None:
    """The team project the discussion is about (`scope_kind` `project`, ADR 0230), or None. A member's space
    is never one, and a work item's discussion has none."""
    if record.scope_kind != "project" or not record.scope_ref:
        return None
    project = await session.get(Project, record.scope_ref)
    if project is None or project.org_id != record.org_id:
        return None
    return project if spaces.capabilities(project).project_grants else None


async def granting_project(session: AsyncSession, record: AgentSessionRecord) -> str | None:
    """The slug of the project whose grants the discussion may use, or None (S106-45): its subject, when its
    person may start a run there, as for asking for a model (ADR 0384 §6). Their rights are read now, and
    narrowed by the door that opened the discussion (`person_of`)."""
    from .conversation_launches import person_of

    subject = await subject_project(session, record)
    organisation = await session.get(Organization, record.org_id)
    if subject is None or organisation is None:
        return None
    person = await person_of(session, record)
    if person is None or not person.can(Permission.ITEM_CONTROL, organisation.slug, subject.slug):
        return None
    return str(subject.slug)


async def grants_context(session: AsyncSession, record: AgentSessionRecord, project: Project) -> str:
    """The slug the catalogue is read with for this discussion: the project whose grants it may use, else
    the one it is held in (a space, granted nothing)."""
    return await granting_project(session, record) or str(project.slug)


async def _candidates(
    session: AsyncSession, organisation: Organization, granted_to: str | None
) -> list[_Candidate]:
    """What a discussion may name: the enabled entries, and those granted to the project `granted_to`
    (ADR 0384), None outside any."""
    from tranibor_core.models import TIERS

    from .agent_sessions import session_gateway
    from .model_catalogue import facts_of

    settings = org_settings(organisation)
    policy = await load_policy(session, organisation.id, project=granted_to)
    rows = {
        r.model_name: r
        for r in (
            await session.execute(
                select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == organisation.id)
            )
        ).scalars()
    }
    live: dict[str, GatewayModel] = {}
    try:
        gateway = await session_gateway(session, organisation.id)
        live = {m.model_name: m for m in await gateway.list_models()}
    except Exception:  # the catalogue alone still answers
        live = {}
    names = set(rows) | (set(live) if settings["mode"] == "open" else set())
    tiers = settings["tiers"]
    out: list[_Candidate] = []
    for name in sorted(names):
        row, listed = rows.get(name), live.get(name)
        facts = dict(row.gateway_facts) if row is not None and row.gateway_facts else {}
        if listed is not None:
            facts = {**facts, **facts_of(listed)}
        if policy.check(name, facts.get("upstream_model"), usage="agent") is not None:
            continue
        if not _chat_with_tools(facts):
            continue
        usages = (row.usages or ()) if row is not None else ()
        if is_decision_model(name, usages=usages, mode=facts.get("mode")):
            continue  # ADR 0121: it answers a workflow's decision steps, never a discussion
        display = row.display_name if row is not None else None
        out.append(
            _Candidate(
                name=name,
                label=label_of(name, display),
                provider=str(facts.get("provider") or ""),
                facts=facts,
                notes=(row.notes or "").strip() if row is not None else "",
                tiers=[t for t in TIERS if _tier_model(t, tiers) == name],
                named=bool(display) and display != name,
                row=row,
            )
        )
    return out


async def _levels(session: AsyncSession, record: AgentSessionRecord) -> tuple[Project | None, Any, list[Any]]:
    """The discussion's project, its agent version's spec and the permission levels that judge a model."""
    from .agents import resolve_agent
    from .permission_rules import levels_for

    project = await session.get(Project, record.project_id)
    if project is None:
        return None, None, []
    resolved = await resolve_agent(
        session, record.org_id, project.id, f"{record.agent_slug}@{record.agent_version}"
    )
    spec = resolved.spec
    permissions = {"permissions": spec.permissions.model_dump(mode="json")} if spec.permissions else None
    return project, spec, await levels_for(session, project, permissions)


async def _opening_default(
    session: AsyncSession, principal: Principal, organisation: Organization
) -> str | None:
    """The model a new discussion about everything would call with nothing chosen: the version of the
    assistant Ask opens (`assistant_resolution`), in the person's space. None when it cannot be resolved or
    the rules refuse it."""
    from . import assistants
    from .agents import AgentUnavailable, resolve_agent
    from .assistant_resolution import resolve_assistant
    from .permission_rules import levels_for
    from .spaces import space_of

    user = await session.get(User, principal.user_id)
    if user is None:
        return None
    try:
        row = await resolve_assistant(session, principal, organisation, "organisation")
        document = await assistants.manifest(session, row)
        if document is None:
            return None
        project = await space_of(session, organisation, user)
        spec = (await resolve_agent(session, organisation.id, project.id, str(document["agent"]))).spec
    except (ApiError, AgentUnavailable):
        return None
    name = await _version_model(session, organisation.id, project, spec)
    permissions = {"permissions": spec.permissions.model_dump(mode="json")} if spec.permissions else None
    if name is None or model_refusal(await levels_for(session, project, permissions), name) is not None:
        return None
    return name


async def choosable(
    session: AsyncSession,
    organisation: Organization,
    record: AgentSessionRecord | None = None,
    *,
    principal: Principal | None = None,
) -> ConversationModelList:
    """What a discussion of the organisation may be given; with `record`, what that discussion may be given
    (its levels' rules too) and which one its assistant version calls when nothing is chosen. Without it,
    `default` is what a discussion `principal` opens would call, when it is among the models listed."""
    project: Project | None = None
    spec: Any = None
    levels: list[Any] = []
    granted_to: str | None = None
    if record is not None:
        project, spec, levels = await _levels(session, record)
        if project is not None:
            granted_to = await grants_context(session, record, project)
    candidates = await _candidates(session, organisation, granted_to)
    policy = data_policy.load_policy(organisation)
    default: str | None = None
    reach: Reach | None = None
    if record is None and principal is not None:
        default = await _opening_default(session, principal, organisation)
        if default not in {c.name for c in candidates}:
            default = None
    if record is not None:
        candidates = [c for c in candidates if model_refusal(levels, c.name) is None]
        if project is not None and spec is not None:
            default = await _version_model(session, record.org_id, project, spec, granted_to=granted_to)
        # `off` changes nothing a member sees: the reach is not even computed (S106-26).
        if project is not None and spec is not None and policy["mode"] != "off":
            reach = await conversation_reach(
                session,
                organisation,
                project,
                record.agent_slug,
                version=record.agent_version,
                spec=spec,
                installation_id=record.installation_id,
                subject=await subject_project(session, record),
            )
    candidates = [c for c in candidates if c.name == default or not _side_job_only(c)]
    rules = policy["rules"]
    items = []
    for c in _one_per_upstream(candidates, default):
        profile = profile_of(c.name, c.tiers, c.upstream)
        line = c.notes.splitlines()[0][:200] if c.notes else None
        description = line or (DESCRIPTIONS[profile] if profile else None)
        # What the rules say, in `report` and `enforce`: a picker shows "would be refused" truthfully, and
        # this listing is a read, never a decision (no security event). `off`: `reach` is None, nothing said.
        facts = model_facts(c.row) if c.row is not None else ModelFacts(model_name=c.name)
        refusal = refusal_of(facts, reach.data_class, reach.raised_by, rules) if reach is not None else None
        items.append(
            ConversationModel(
                name=c.name,
                label=_alias_label(c),
                description=description,
                profile=profile,
                provider=c.provider,
                vision=bool(c.facts.get("supports_vision")),
                reasoning=c.facts.get("supports_reasoning"),
                default=c.name == default,
                allowed_classes=list(allowed_classes(facts, rules)),
                allowed=None if reach is None else refusal is None,
                refusal=refusal,
            )
        )
    return ConversationModelList(items=items, default=default)


async def _version_model(
    session: AsyncSession, org_id: str, project: Project, spec: Any, *, granted_to: str | None = None
) -> str | None:
    """The model the assistant version calls in this discussion when its person chose none; `granted_to` is
    the project whose grants it may use, else `project`'s own."""
    from .agent_sessions import resolve_model, session_gateway

    try:
        resolved = await resolve_model(
            session,
            org_id,
            await session_gateway(session, org_id),
            spec,
            ProjectConfig.model_validate(project.config or {}),
            project=granted_to or project.slug,
        )
    except ApiError:
        return None
    return str(resolved.litellm_model)


async def still_choosable(
    session: AsyncSession, record: AgentSessionRecord, project: Project, spec: Any
) -> None:
    """Before a turn: a chosen model the organisation disabled or a rule forbade since is refused, before any
    key is minted, rather than called; the person chooses another (or the default).

    In a discussion about a project the version's own model is checked too when the organisation does not
    enable it: only a grant admits it, and the grant, the subject or the right may be gone (S106-45).

    Only what positively refuses the model is judged, from the database: the catalogue's policy for the usage
    `agent` (with what its row knows of the model) and the permission rules of the discussion's levels. The
    gateway is not asked: a turn of a house assistant waits on its installation's lock right after this, and
    a gateway that does not answer for a moment says nothing of what the organisation allows. `spec` is the
    version the turn already resolved."""
    from .permission_rules import levels_for

    name = record.model_choice or record.model
    if record.model_choice is None and record.scope_kind != "project":
        return
    row = (
        await session.execute(
            select(ModelCatalogueRow).where(
                ModelCatalogueRow.org_id == record.org_id, ModelCatalogueRow.model_name == name
            )
        )
    ).scalar_one_or_none()
    if record.model_choice is None and (row is None or row.enabled):
        return
    upstream = (row.gateway_facts or {}).get("upstream_model") if row is not None else None
    granted_to = await grants_context(session, record, project)
    policy = await load_policy(session, record.org_id, project=granted_to)
    if policy.check(name, upstream, usage="agent") is not None:
        raise not_choosable(name, "the organisation no longer allows it: choose another model")
    usages = (row.usages or ()) if row is not None else ()
    if is_decision_model(name, usages=usages, mode=(row.gateway_facts or {}).get("mode") if row else None):
        raise not_choosable(
            name, "it is a decision model, which answers workflows only: choose another model"
        )
    permissions = {"permissions": spec.permissions.model_dump(mode="json")} if spec.permissions else None
    if (refused := model_refusal(await levels_for(session, project, permissions), name)) is not None:
        raise not_choosable(name, refused)


async def data_class_refusal_of(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    spec: Any,
    model_name: str,
    *,
    site: str,
) -> str | None:
    """The data policy's verdict on `model_name` for this discussion (ADR 0351, S106-13): the class of what
    its assistant can reach in its project and installation, read again at every call; None in `off`."""
    from .data_class_check import data_class_refusal
    from .data_reach import conversation_reach

    organisation = await session.get(Organization, record.org_id)
    if organisation is None:
        return None

    async def reach() -> Any:
        return await conversation_reach(
            session,
            organisation,
            project,
            record.agent_slug,
            version=record.agent_version,
            spec=spec,
            installation_id=record.installation_id,
            subject=await subject_project(session, record),
        )

    return await data_class_refusal(
        session,
        organisation,
        model_name=model_name,
        reach=reach,
        where={
            "site": site,
            "project": project.slug,
            "project_id": project.id,
            "subject": record.id,
            "conversation_id": record.id,
            "agent": record.agent_slug,
            "agent_version": record.agent_version,
        },
    )


async def refuse_by_data_class(
    session: AsyncSession, record: AgentSessionRecord, project: Project, spec: Any
) -> None:
    """Before a turn's key: the model the turn calls answers to the data its assistant can reach NOW, so a
    connector reclassified since the last turn changes the verdict at this one. A model the person chose is
    refused as `422 model_not_choosable`; the version's own, as an unprocessable configuration."""
    refused = await data_class_refusal_of(
        session, record, project, spec, record.model, site="conversation.turn"
    )
    if refused is None:
        return
    if record.model_choice is not None:
        raise not_choosable(record.model_choice, refused)
    raise unprocessable(refused, [{"loc": ["agent", "model"], "msg": refused}])


async def _admitted(
    session: AsyncSession,
    record: AgentSessionRecord,
    project: Project,
    spec: Any,
    levels: list[Any],
    listed: set[str],
    name: str | None,
    *,
    site: str,
) -> str:
    """The model `name` (None: the assistant version's) resolves to in this discussion, when the catalogue
    lists it, the rules of its levels allow it and it answers to the data the assistant can reach. The
    catalogue is read with the discussion's grants (ADR 0384), for a choice and a reduction alike."""
    from .agent_sessions import resolve_model, session_gateway

    if name is not None:
        if name not in listed:
            raise not_choosable(name, "the organisation does not allow it for an assistant")
        if (refused := model_refusal(levels, name)) is not None:
            raise not_choosable(name, refused)
    granted_to = await grants_context(session, record, project)
    try:
        resolved = await resolve_model(
            session,
            record.org_id,
            await session_gateway(session, record.org_id),
            spec,
            ProjectConfig.model_validate(project.config or {}),
            project=granted_to,
            chosen=name,
        )
    except ApiError as refusal:
        if name is None:
            raise
        raise not_choosable(name, refusal.detail) from refusal
    model = str(resolved.litellm_model)
    if (
        refused_class := await data_class_refusal_of(session, record, project, spec, model, site=site)
    ) is not None:
        raise not_choosable(name or model, refused_class)
    return model


def _costs_less(cheap: _Candidate, current: _Candidate) -> bool:
    """Whether `cheap` is known to cost less: neither price higher and one lower. A price nobody states
    says nothing, and nothing is changed for it."""
    a, b = price_from(cheap.row, cheap.facts), price_from(current.row, current.facts)
    if not (a.usable and b.usable):
        return False
    pairs = [(a.input_per_1k or 0.0, b.input_per_1k or 0.0), (a.output_per_1k or 0.0, b.output_per_1k or 0.0)]
    return all(x <= y for x, y in pairs) and any(x < y for x, y in pairs)


async def cheaper_model(
    session: AsyncSession, record: AgentSessionRecord, project: Project, spec: Any
) -> str | None:
    """The organisation's cheap tier for this discussion (ADR 0389), admitted as a person's choice of it
    would be, when it costs less than `record.model`; None to keep `record.model`."""
    organisation = await session.get(Organization, record.org_id)
    if organisation is None:
        return None
    granted_to = await grants_context(session, record, project)
    candidates = {c.name: c for c in await _candidates(session, organisation, granted_to)}
    name = _tier_model("cheap", org_settings(organisation)["tiers"])
    cheap, current = candidates.get(name), candidates.get(record.model)
    if name == record.model or cheap is None or current is None or not _costs_less(cheap, current):
        return None
    _, _, levels = await _levels(session, record)
    try:
        return await _admitted(
            session, record, project, spec, levels, set(candidates), name, site="conversation.reduce"
        )
    except ApiError:
        return None


async def choose(
    session: AsyncSession, principal: Principal, record: AgentSessionRecord, name: str | None
) -> None:
    """Sets the discussion's model from its next turn on: `name` among `choosable`, or `None` for the
    assistant version's. Refused `422 model_not_choosable` otherwise; journaled when it changes."""
    from .agent_sessions import journal

    if name == record.model_choice:
        return
    organisation = await session.get(Organization, record.org_id)
    project, spec, levels = await _levels(session, record)
    if organisation is None or project is None or spec is None:
        raise not_choosable(name or "default", "the discussion has no project")
    listed: set[str] = set()
    if name is not None:
        granted_to = await grants_context(session, record, project)
        listed = {c.name for c in await _candidates(session, organisation, granted_to)}
    model = await _admitted(session, record, project, spec, levels, listed, name, site="conversation.choose")
    before = record.model
    record.model_choice = name
    record.model, record.reduced_from = model, None
    await journal(
        session, record, "conversation.model", {"chosen": name, "model": record.model, "before": before}
    )
    await audit(
        session,
        principal,
        "conversation.model",
        org_id=record.org_id,
        target_type="conversation",
        target_id=record.id,
        chosen=name,
        model=record.model,
    )
