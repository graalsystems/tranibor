# SPDX-License-Identifier: Apache-2.0
"""The organisation's model catalogue (ADR 0060): load it as a policy, sync it from the gateway,
and say what a switch to `curated` would refuse."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import CatalogueEntry, GatewayModel, ModelPolicy, Spend, utcnow
from tranibor_core.cache_pricing import ResolvedMultipliers, input_cost_usd
from tranibor_core.cache_pricing import resolve as resolve_multipliers
from tranibor_core.data_classes import ASSURANCES, HOSTINGS, ModelFacts, allowed_classes
from tranibor_core.models import (
    DECISION_MODE,
    PLATFORM_PROFILES,
    RERANK_MODE,
    TIERS,
    USAGES,
    is_decision_model,
)
from tranibor_core.provider_routes import is_under_route_prefix

from ..db.models import Agent, AgentVersion, ModelCatalogueRow, Organization, Project
from ..errors import unprocessable
from ..schemas.agents import AgentSpec
from . import model_grants, spaces

MODES = ("open", "curated")
#: The `ref` of a refusal in a member's space: which space is not said (ADR 0348 §3), only the tier.
SPACES_REF = "member spaces"


def org_settings(organisation: Organization) -> dict[str, Any]:
    models = (organisation.settings or {}).get("models") or {}
    return {"mode": models.get("mode", "open"), "tiers": dict(models.get("tiers") or {})}


def save_settings(organisation: Organization, *, mode: str, tiers: dict[str, str | None]) -> None:
    """Reassign the whole JSON: an in-place edit of a JSON column is not seen as a change."""
    organisation.settings = {
        **(organisation.settings or {}),
        "models": {"mode": mode, "tiers": {t: tiers.get(t) or None for t in TIERS}},
    }


async def load_policy(session: AsyncSession, org_id: str, *, project: str | None) -> ModelPolicy:
    """The catalogue as a policy, read for one context: `project` is the slug of the project **row** (never of
    its configuration, which the project writes), `None` outside any project, where a grant opens nothing
    (ADR 0384). It has no default: a caller says which context it is in."""
    organisation = await session.get(Organization, org_id)
    if organisation is None:
        return ModelPolicy()
    settings = org_settings(organisation)
    rows = (
        (await session.execute(select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == org_id)))
        .scalars()
        .all()
    )
    from .model_providers import provider_standing

    standing = await provider_standing(session, org_id, {r.provider_name for r in rows if r.provider_name})
    grants = await model_grants.grants_of(session, org_id)
    return ModelPolicy(
        project=project,
        mode=settings["mode"],
        entries={
            row.model_name: CatalogueEntry(
                enabled=row.enabled,
                allowed_roles=tuple(row.allowed_roles or ()),
                usages=tuple(row.usages or ()),
                disabled_by=(row.updated_by or "") if not row.enabled else "",
                priced=price_from(row, None).usable,
                provider_name=row.provider_name,
                served_through_gateway=_standing(row, standing)[0],
                provider_state=_standing(row, standing)[1],
                served_prefixes=_standing(row, standing)[2],
                granted_projects=tuple(grants.get(row.id, ())),
            )
            for row in rows
        },
        tiers=settings["tiers"],
    )


def _standing(
    row: ModelCatalogueRow, standing: dict[str, tuple[bool, str, tuple[str, ...] | None]]
) -> tuple[bool, str, tuple[str, ...] | None]:
    """(served through the gateway, the provider's state, the route prefixes the gateway lists for it) of an
    entry; an entry that names no provider is the deployment's own gateway's, and one whose provider is gone
    is `missing`."""
    if row.provider_name is None:
        return False, "ok", None
    return standing.get(row.provider_name, (False, "missing", None))


def facts_of(model: GatewayModel) -> dict[str, Any]:
    return {
        "provider": model.provider,
        "upstream_model": model.litellm_model,
        "provider_model": model.provider_model,
        "input_cost_per_1k": model.input_cost_per_1k,
        "output_cost_per_1k": model.output_cost_per_1k,
        "input_audio_cost_per_1k": model.input_audio_cost_per_1k,
        "output_audio_cost_per_1k": model.output_audio_cost_per_1k,
        "cached_input_cost_per_1k": model.cached_input_cost_per_1k,
        "max_input_tokens": model.max_input_tokens,
        "supports_tool_calling": model.supports_tool_calling,
        "supports_vision": model.supports_vision,
        "supports_reasoning": model.supports_reasoning,
        "mode": model.mode,
        "vendor": model.vendor or None,
        "description": model.description or None,
        "input_modalities": list(model.input_modalities),
        "output_modalities": list(model.output_modalities),
        "max_output_tokens": model.max_output_tokens,
        "free": model.free,
        "expires_at": model.expires_at.isoformat() if model.expires_at else None,
        "data_handling": model.data_handling.model_dump(mode="json") if model.data_handling else None,
    }


TAG_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MAX_TAGS = 16
HANDLING_KEYS: tuple[str, ...] = (
    "retention_days",
    "training_use",
    "hosting",
    "region",
    "assurance",
    "terms_ref",
)


def clean_tags(tags: Iterable[Any]) -> list[str]:
    """The administrator's tags, de-duplicated and sorted; 422 naming the first bad label."""
    labels = list(tags)
    bad = next((t for t in labels if not isinstance(t, str) or not TAG_PATTERN.match(t)), None)
    if bad is not None or any(not isinstance(t, str) for t in labels):
        raise unprocessable(
            f"the tag `{bad}` is not a label: lowercase letters, digits and hyphens, 1 to 32 characters, "
            "starting with a letter or a digit",
            [{"loc": ["body", "tags"], "msg": f"`{bad}` is not a valid tag"}],
        )
    unique = sorted(set(labels))
    if len(unique) > MAX_TAGS:
        raise unprocessable(
            f"a model carries at most {MAX_TAGS} tags, {len(unique)} were sent",
            [{"loc": ["body", "tags"], "msg": f"at most {MAX_TAGS} tags"}],
        )
    return unique


def _bad_fact(key: str, why: str) -> Exception:
    return unprocessable(
        f"data_handling_override.{key}: {why}",
        [{"loc": ["body", "data_handling_override", key], "msg": why}],
    )


def clean_handling(override: dict[str, Any]) -> dict[str, Any] | None:
    """What an administrator attests, checked key by key (422 naming the key). A key set to null is a
    fact the administrator does not attest: it is dropped. `None` when nothing is left."""
    kept: dict[str, Any] = {}
    for key, value in override.items():
        if key not in HANDLING_KEYS:
            raise _bad_fact(key, f"unknown fact (one of {', '.join(HANDLING_KEYS)})")
        if value is None:
            continue
        if key == "retention_days":
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise _bad_fact(key, "a number of days, 0 or more")
        elif key == "training_use":
            if not isinstance(value, bool):
                raise _bad_fact(key, "true or false")
        elif key == "hosting":
            if value not in HOSTINGS:
                raise _bad_fact(key, f"one of {', '.join(HOSTINGS)}")
        elif key == "assurance":
            if value not in ASSURANCES:
                raise _bad_fact(key, f"one of {', '.join(ASSURANCES)}")
        else:
            limit = 32 if key == "region" else 500
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise _bad_fact(key, f"a non-empty text of at most {limit} characters")
        kept[key] = value
    return kept or None


def effective_data_handling(row: ModelCatalogueRow) -> tuple[dict[str, Any] | None, str | None]:
    """The facts a model's data handling is judged on, and who stands behind them: the provider's
    declaration (`gateway_facts`) with the administrator's override laid over it key by key. The second
    value is `administrator` when an override exists, `provider` when only the provider declared
    something, `None` when nobody did (ADR 0350)."""
    declared = {
        k: v for k, v in ((row.gateway_facts or {}).get("data_handling") or {}).items() if v is not None
    }
    override = {k: v for k, v in (row.data_handling_override or {}).items() if v is not None}
    if override:
        return {**declared, **override}, "administrator"
    if declared:
        return declared, "provider"
    return None, None


def model_facts(row: ModelCatalogueRow) -> ModelFacts:
    """The facts a data policy reads of a catalogue entry (ADR 0351)."""
    handling = effective_data_handling(row)[0] or {}
    return ModelFacts(
        model_name=row.model_name,
        vendor=str((row.gateway_facts or {}).get("vendor") or "") or None,
        provider_name=row.provider_name,
        tags=tuple(row.tags or ()),
        retention_days=handling.get("retention_days"),
        training_use=handling.get("training_use"),
        hosting=handling.get("hosting"),
        region=handling.get("region"),
        assurance=handling.get("assurance"),
        terms_ref=handling.get("terms_ref"),
    )


def allowed_classes_of(row: ModelCatalogueRow, policy: dict[str, Any]) -> list[str]:
    """The data classes the organisation's rules admit the model for (`policy`: `data_policy.load_policy`)."""
    return list(allowed_classes(model_facts(row), policy["rules"]))


def usages_of(model: GatewayModel) -> tuple[str, ...]:
    """What a model the gateway just listed may serve until an administrator says otherwise: an
    agent, except a decision model (ADR 0121), which only answers decision steps, and a reranking model
    (ADR 0381), which only orders passages — given to an agent, either would be asked to chat and call
    tools it does not have."""
    return {DECISION_MODE: ("decide",), RERANK_MODE: ("rerank",)}.get(model.mode or "", ("agent",))


async def sync(
    session: AsyncSession,
    organisation: Organization,
    models: Iterable[GatewayModel],
    who: str,
    provider_name: str | None = None,
    enable_new: bool = True,
) -> dict[str, Any]:
    """Upsert the models one source listed, by name.

    `provider_name` None is the deployment's gateway: a new model arrives enabled in `open` mode and
    disabled in `curated` mode, and a `gateway` row that names no provider and is no longer listed gets
    `missing_since`. With a declared provider (ADR 0350 §7) a new model is **always** created disabled and
    carries the provider's name, only the rows of that provider are marked missing, and a name held by another
    provider or by the gateway is not taken over: it is returned in `conflicts`. What the admin decided on an
    existing row is kept; a row is never deleted.

    `enable_new=False` is the scheduled refresh: it creates every new model disabled, the deployment's
    gateway's too, because enabling a model stays a person's gesture (ADR 0350 §7). A name that holds a `*`
    is a route the gateway declares, not a model: it is never an entry, whatever the source.

    The deployment's gateway sync also skips every name under a provider's route prefix (`openrouter/…`): a
    gateway expands a wildcard route into the names of its own bundled price map, which are neither the
    provider's catalogue nor its prices (S106-01). Those names belong to the provider's own sync; they are
    neither created, updated nor marked missing here, and are counted in `route_names` of the result.
    """
    mode = org_settings(organisation)["mode"]
    now = utcnow()
    existing = {
        row.model_name: row
        for row in (
            await session.execute(
                select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == organisation.id)
            )
        ).scalars()
    }
    seen: set[str] = set()
    conflicts: list[str] = []
    added = 0
    prices_changed = 0
    route_names = 0
    for model in models:
        if "*" in model.model_name:
            continue
        if provider_name is None and is_under_route_prefix(model.model_name):
            route_names += 1
            continue
        row = existing.get(model.model_name)
        if provider_name is not None and row is not None and row.provider_name != provider_name:
            conflicts.append(model.model_name)
            continue
        seen.add(model.model_name)
        if row is None:
            session.add(
                ModelCatalogueRow(
                    org_id=organisation.id,
                    model_name=model.model_name,
                    provider_name=provider_name,
                    display_name=model.model_name,
                    source="gateway",
                    enabled=enable_new and provider_name is None and mode == "open",
                    allowed_roles=[],
                    usages=list(usages_of(model)),
                    gateway_facts=facts_of(model),
                    last_seen_at=now,
                    notes="",
                    updated_by=who,
                )
            )
            added += 1
        else:
            facts = facts_of(model)
            if _listed_prices(row.gateway_facts) != _listed_prices(facts):
                prices_changed += 1
            row.gateway_facts = facts
            row.last_seen_at = now
            row.missing_since = None
            if row.source == "manual":  # the source lists it now: it is the source's
                row.source = "gateway"
    missing = 0
    for name, row in existing.items():
        if name in seen or row.source != "gateway" or row.missing_since is not None:
            continue
        if row.provider_name != provider_name:
            continue
        if provider_name is None and is_under_route_prefix(name):
            continue  # a row of the old gateway sync under a provider route: left as it is
        row.missing_since = now
        missing += 1
    await session.flush()
    return {
        "added": added,
        "missing": missing,
        "seen": len(seen),
        "conflicts": conflicts,
        "prices_changed": prices_changed,
        "route_names": route_names,
    }


def _listed_prices(facts: dict[str, Any] | None) -> tuple[Any, Any]:
    """The input and output prices a source listed, as stored."""
    held = facts or {}
    return held.get("input_cost_per_1k"), held.get("output_cost_per_1k")


def models_named_by(spec: AgentSpec, policy: ModelPolicy) -> list[str]:
    """The model names a spec's `model` field resolves to for this organisation."""
    requested = spec.model
    if not requested:
        return []
    if requested == "profile:by_size":
        tiers = ["standard", "strong"]
    elif requested.startswith("profile:"):
        tiers = [requested.removeprefix("profile:")]
    else:
        return [requested]
    names = []
    for tier in tiers:
        named = policy.tier_model(tier)
        if named is None and tier in PLATFORM_PROFILES:
            named = PLATFORM_PROFILES[tier].litellm_model
        if named:
            names.append(named)
    return names


def _named_through_a_tier(spec: AgentSpec) -> bool:
    return (spec.model or "").startswith("profile:")


def refusal_for_spec(policy: ModelPolicy, spec: AgentSpec) -> str | None:
    """Why an agent version may not name its model, or `None`. A project may remap a profile
    (checked where the project's profiles are written)."""
    for name in models_named_by(spec, policy):
        entry = policy.entries.get(name)
        if is_decision_model(name, usages=entry.usages if entry else ()):
            return (
                f"the model `{name}` is a decision model (ADR 0121): it answers a workflow's decision steps "
                "and cannot run an agent"
            )
        refusal = policy.check(name, None, usage="agent", default=_named_through_a_tier(spec))
        if refusal is not None:
            return refusal
    return None


async def preview_curation(session: AsyncSession, organisation: Organization) -> list[dict[str, str]]:
    """What switching to `curated` would refuse today: agent versions and project profiles that name
    a model with no enabled entry."""
    entries = (
        (await session.execute(select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == organisation.id)))
        .scalars()
        .all()
    )
    grants = await model_grants.grants_of(session, organisation.id)
    policy = ModelPolicy(
        mode="curated",
        entries={
            r.model_name: CatalogueEntry(
                enabled=r.enabled,
                allowed_roles=tuple(r.allowed_roles or ()),
                usages=tuple(r.usages or ()),
                disabled_by=r.updated_by or "",
                priced=price_from(r, None).usable,
                granted_projects=tuple(grants.get(r.id, ())),
            )
            for r in entries
        },
        tiers=org_settings(organisation)["tiers"],
    )
    refused: list[dict[str, str]] = []
    latest = (
        await session.execute(
            select(Agent.slug, AgentVersion.version, AgentVersion.spec, Project.slug)
            .join(AgentVersion, AgentVersion.agent_id == Agent.id)
            .outerjoin(Project, Project.id == Agent.project_id)
            .where(Agent.org_id == organisation.id, Agent.status == "active")
            .order_by(Agent.slug, AgentVersion.version.desc())
        )
    ).all()
    done: set[str] = set()
    for slug, _version, raw, home in latest:
        if slug in done:
            continue
        done.add(slug)
        spec = AgentSpec.model_validate(raw)
        for name in models_named_by(spec, policy):
            through_tier = _named_through_a_tier(spec)
            if policy.for_project(home).check(name, None, usage="agent", default=through_tier) is not None:
                refused.append({"kind": "agent", "ref": slug, "model": name})
    projects = (await session.execute(select(Project).where(Project.org_id == organisation.id))).scalars()
    in_spaces: set[tuple[str, str]] = set()
    for project in projects:
        profiles = ((project.config or {}).get("models") or {}).get("profiles") or {}
        for tier, profile in sorted(profiles.items()):
            profile_model = (profile or {}).get("litellm_model") if isinstance(profile, dict) else None
            here = policy.for_project(project.slug)
            if not profile_model or here.check(profile_model, None, usage="agent") is None:
                continue
            if spaces.is_space(project):
                # A member's space is theirs (ADR 0348 §3): the administrator learns that some space would
                # lose a model, never whose.
                in_spaces.add((tier, profile_model))
            else:
                refused.append(
                    {"kind": "project_profile", "ref": f"{project.slug}/{tier}", "model": profile_model}
                )
    refused.extend(
        {"kind": "project_profile", "ref": f"{SPACES_REF}/{tier}", "model": model}
        for tier, model in sorted(in_spaces)
    )
    return refused


async def listed_cost(gateway: Any, model: str, spend: Spend) -> float:
    """Tokens counted outside the gateway's spend logs (a turn's loop, a run's runner) at the gateway's
    listed prices: a cache read at a tenth, a write at 1.25x (ADR 0289); 0 when the gateway does not list
    the model."""
    try:
        listed = next(
            (m for m in await gateway.list_models() if model in {m.model_name, m.litellm_model}), None
        )
    except Exception:
        return 0.0
    if listed is None:
        return 0.0
    price_in = listed.input_cost_per_1k or 0.0
    fresh = max(spend.tokens_in - spend.tokens_cached - spend.tokens_cache_write, 0)
    return round(
        (fresh + spend.tokens_cached * 0.1 + spend.tokens_cache_write * 1.25) / 1000 * price_in
        + spend.tokens_out / 1000 * (listed.output_cost_per_1k or 0.0),
        6,
    )


async def priced_spend(
    session: AsyncSession, org_id: str, models: Iterable[str], spend: Spend, *, measured: bool
) -> tuple[Spend, dict[str, Any]]:
    """The spend with the organisation's price override applied, and how it was priced.

    An override replaces the gateway's figure (tokens x the organisation's price per 1k) when the
    gateway reported tokens; the gateway's own figure is returned in `gateway_cost_usd`. A gateway
    that cannot read a spend back (`measured` false) reports no tokens: the line is `unmeasured` and
    the override changes nothing.
    """
    info: dict[str, Any] = {"priced_by": "gateway" if measured else "none"}
    if not measured:
        info["unmeasured"] = True
        return spend, info
    names = [n for n in models if n]
    rows = (
        (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name.in_(names)
                )
            )
        )
        .scalars()
        .all()
    )
    row = next(
        (
            r
            for n in names
            for r in rows
            if r.model_name == n
            and r.input_per_1k_override is not None
            and r.output_per_1k_override is not None
        ),
        None,
    )
    if row is None or not (spend.tokens_in or spend.tokens_out):
        return spend, info
    price_in = row.input_per_1k_override or 0.0
    price_out = row.output_per_1k_override or 0.0
    # Each kind of input token at its own rate (S4-12, ADR 0200): a cache read and a cache write cost
    # a multiple of the input price, not the input price.
    resolved = cache_multipliers_of(row)
    cost = round(
        input_cost_usd(
            price_per_1k=price_in,
            tokens_in=spend.tokens_in,
            tokens_cached=spend.tokens_cached,
            tokens_cache_write=spend.tokens_cache_write,
            tokens_cache_write_1h=spend.tokens_cache_write_1h,
            multipliers=resolved.multipliers,
        )
        + spend.tokens_out / 1000 * price_out,
        6,
    )
    info.update({"priced_by": "override", "gateway_cost_usd": spend.cost_usd})
    if spend.tokens_cached or spend.tokens_cache_write:
        info["cache_multipliers"] = {
            "read": resolved.multipliers.read,
            "write_5m": resolved.multipliers.write_5m,
            "write_1h": resolved.multipliers.write_1h,
            "source": resolved.source,
        }
    return spend.model_copy(update={"cost_usd": cost}), info


def cache_multipliers_of(row: ModelCatalogueRow) -> ResolvedMultipliers:
    """The cache multipliers of a catalogue entry: its own, else the gateway's cached-input price
    (reads), else the provider family's default (`tranibor_core.cache_pricing`)."""
    facts = row.gateway_facts or {}
    return resolve_multipliers(
        model_name=row.model_name,
        provider=str(facts.get("provider") or ""),
        upstream_model=str(facts.get("upstream_model") or ""),
        read=row.cache_read_multiplier,
        write_5m=row.cache_write_5m_multiplier,
        write_1h=row.cache_write_1h_multiplier,
        input_cost_per_1k=facts.get("input_cost_per_1k"),
        cached_input_cost_per_1k=facts.get("cached_input_cost_per_1k"),
    )


def usable_names(policy: ModelPolicy, names: Iterable[str], role: str | None, usage: str) -> list[str]:
    return [n for n in names if policy.check(n, None, role=role, usage=usage) is None]


__all__ = ["MODES", "TIERS", "USAGES"]


@dataclass(frozen=True)
class Price:
    """What a model costs per 1 000 tokens, and who says so: the organisation's override, the
    gateway's facts, or nobody (`none`: the spend cannot be told)."""

    input_per_1k: float | None
    output_per_1k: float | None
    priced_by: Literal["gateway", "override", "none"]
    #: The provider itself declared the model free (both prices zero, said so by the adapter): a price of
    #: zero, not a missing one (S106-09).
    free: bool = False

    @property
    def usable(self) -> bool:
        """Priced or free: a model whose cost is unknown is not offered to a run (ADR 0350)."""
        return self.priced_by != "none" or self.free


def price_from(row: ModelCatalogueRow | None, facts: dict[str, Any] | None) -> Price:
    """The one rule of price resolution (ADR 0060): an override (both prices) wins, then the gateway's
    facts (the catalogue row's, else the gateway's live ones), else none. Three states (S106-09): priced
    (an override, or a provider price above zero), free (the provider declares it: `facts["free"] is True`)
    and unpriced (`none`: no price at all, or prices of zero nobody declared free). An unknown price is
    not a free price (ADR 0350)."""
    if row is not None and row.input_per_1k_override is not None and row.output_per_1k_override is not None:
        return Price(row.input_per_1k_override, row.output_per_1k_override, "override")
    if facts is None and row is not None:
        facts = row.gateway_facts or None
    if facts and (facts.get("input_cost_per_1k") is not None or facts.get("output_cost_per_1k") is not None):
        price_in, price_out = facts.get("input_cost_per_1k"), facts.get("output_cost_per_1k")
        if (price_in or 0) > 0 or (price_out or 0) > 0:
            return Price(price_in, price_out, "gateway")
        if facts.get("free") is True:
            return Price(0.0, 0.0, "gateway", free=True)
    return Price(None, None, "none")


async def provider_model_of(session: AsyncSession, org_id: str, model: str) -> str | None:
    """The provider's model behind a gateway name, as the gateway's operator states it
    (`model_info.provider_model`, kept in the catalogue); `None` when it is not stated. The gateway's own
    logs may name another gateway's alias (`anthropic/house-claude-opus`), which no person recognises."""
    facts = (
        await session.execute(
            select(ModelCatalogueRow.gateway_facts).where(
                ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
            )
        )
    ).scalar_one_or_none()
    return str((facts or {}).get("provider_model") or "").strip() or None


async def max_input_tokens_of(session: AsyncSession, org_id: str, model: str) -> int | None:
    """The model's input window as the organisation's catalogue last read it from the gateway, `None`
    when the catalogue does not know the model or its window (ADR 0141 §3: free space unknown)."""
    facts = (
        (
            await session.execute(
                select(ModelCatalogueRow.gateway_facts).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
                )
            )
        )
        .scalars()
        .first()
    )
    window = (facts or {}).get("max_input_tokens")
    return window if isinstance(window, int) and window > 0 else None


async def price_of(session: AsyncSession, org_id: str, model: str) -> Price:
    """The price of `model` for an organisation: its catalogue row, else (open mode) the gateway's."""
    row = (
        await session.execute(
            select(ModelCatalogueRow).where(
                ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
            )
        )
    ).scalar_one_or_none()
    price = price_from(row, None)
    if price.usable:
        return price
    organisation = await session.get(Organization, org_id)
    if organisation is None or org_settings(organisation)["mode"] != "open":
        return price
    try:
        from .gateway import org_gateway

        gateway = await org_gateway(session, org_id)
        for listed in await gateway.list_models():
            if listed.model_name == model:
                return price_from(
                    row,
                    {
                        "input_cost_per_1k": listed.input_cost_per_1k,
                        "output_cost_per_1k": listed.output_cost_per_1k,
                        "free": listed.free,
                    },
                )
    except Exception:  # an unreachable gateway leaves the model unpriced, it does not stop an estimate
        return price
    return price
