# SPDX-License-Identifier: Apache-2.0
"""Model resolution (docs/plan/04 §4.2).

An actor asks for `profile:strong`, `profile:by_size` or a direct LiteLLM identifier.
Resolution consults, in order: the project's profiles, then the platform's,
then validates the result (model listed at the gateway, tool calling, compatible backend, policy).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Final

from tranibor_contracts import ApiFormat, ModelProfile, ModelRef, ProjectConfig, Size
from tranibor_contracts.enums import SubscriptionProvider

from .domain import GatewayModel
from .effort import EffortDecision
from .effort import resolve as resolve_effort
from .errors import ModelResolutionError
from .model_access import admits, not_admitted
from .provider_routes import PROVIDER_ROUTE_PREFIXES, all_route_prefixes

PROFILE_PREFIX = "profile:"
BY_SIZE = "profile:by_size"

PLATFORM_PROFILES: dict[str, ModelProfile] = {
    "strong": ModelProfile(litellm_model="platform/strong", params={"temperature": 0}),
    "standard": ModelProfile(litellm_model="platform/standard", params={"temperature": 0}),
    "cheap": ModelProfile(litellm_model="platform/cheap", params={"temperature": 0}),
    "aux": ModelProfile(litellm_model="platform/aux"),
    "embed": ModelProfile(litellm_model="platform/embed"),
    "local": ModelProfile(litellm_model="platform/local"),
}

#: A run on a person's own subscription (ADR 0264 §3): each platform tier as its provider names it. The
#: vendor's CLI calls the provider directly, with no gateway between, so a `platform/*` alias would mean
#: nothing to it. `embed` and `local` have no subscription model: a run that asks for one is refused.
#: The platform's aliases of one Claude family (`platform/claude-sonnet`, which a project's profile or a
#: workflow step may name, #3208) are the provider's current model of that family, as its tiers are.
SUBSCRIPTION_MODELS: dict[SubscriptionProvider, dict[str, str]] = {
    SubscriptionProvider.ANTHROPIC: {
        "strong": "claude-opus-5-5",
        "standard": "claude-sonnet-5-5",
        "cheap": "claude-haiku-5-5",
        "aux": "claude-haiku-5-5",
        "claude-opus": "claude-opus-5-5",
        "claude-sonnet": "claude-sonnet-5-5",
        "claude-haiku": "claude-haiku-5-5",
    },
}
#: The LiteLLM route of a provider's own ids: `anthropic/claude-opus-5` names `claude-opus-5`.
PROVIDER_ROUTES: dict[SubscriptionProvider, str] = {
    SubscriptionProvider.ANTHROPIC: "anthropic/",
    SubscriptionProvider.GOOGLE: "gemini/",
}
#: The prefix of the platform's tiers (`platform/standard`).
PLATFORM_ROUTE = "platform/"


def subscription_model_id(litellm_model: str, provider: SubscriptionProvider) -> str | None:
    """The provider's own id for a model a profile names, None when the provider serves no such model: a
    platform tier through the subscription map, a model on the provider's LiteLLM route without the route
    (an organisation's tier names one so), and nothing else."""
    if litellm_model.startswith(PLATFORM_ROUTE):
        return SUBSCRIPTION_MODELS.get(provider, {}).get(litellm_model.removeprefix(PLATFORM_ROUTE))
    route = PROVIDER_ROUTES.get(provider, "")
    if route and litellm_model.startswith(route) and len(litellm_model) > len(route):
        return litellm_model.removeprefix(route)
    return None


# `profile:by_size`: S,M → standard; L → strong; XL → strong with max_turns × 1.5
BY_SIZE_MAP: dict[str, tuple[str, float]] = {
    "S": ("standard", 1.0),
    "M": ("standard", 1.0),
    "L": ("strong", 1.0),
    "XL": ("strong", 1.5),
}

#: The types of file a model is given as an image; an SVG is text.
IMAGE_MEDIA_TYPES: Final = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


def reads_images(facts: Mapping[str, Any]) -> bool:
    """Whether what a gateway says of a model (`GatewayModel`'s fields, as the catalogue keeps them) has it
    read images. A model nobody said it of does not: an image is never sent blind."""
    return facts.get("supports_vision") is True or "image" in (facts.get("input_modalities") or [])


# API format expected by each ACP backend.
BACKEND_API_FORMAT: dict[str, ApiFormat] = {
    "claude-code": ApiFormat.ANTHROPIC,
    "codex": ApiFormat.OPENAI,
    "gemini-cli": ApiFormat.GEMINI,
    "goose": ApiFormat.OPENAI,
    "opencode": ApiFormat.OPENAI,
    "copilot-cli": ApiFormat.OPENAI,
    # An agent written in code (ADR 0063): OpenAI-compatible unless its runtime says `anthropic`.
    "code": ApiFormat.OPENAI,
    # A prompt agent (ADR 0080): the runner's tool loop speaks chat completions.
    "prompt": ApiFormat.OPENAI,
    # A hosted agent (ADR 0080): its container's SDKs reach the loopback model, OpenAI-compatible.
    "hosted": ApiFormat.OPENAI,
}

# Hard constraints of a backend on the model family.
BACKEND_MODEL_CONSTRAINTS: dict[str, tuple[str, ...]] = {
    "claude-code": ("claude", "anthropic"),
    "gemini-cli": ("gemini",),
}

# Why a backend is held to its family, said with the refusal.
BACKEND_MODEL_CONSTRAINT_REASONS: dict[str, str] = {
    # gemini-cli speaks Gemini's API only. On another family, LiteLLM's Gemini adapter (1.105.5 to
    # 1.110.1, `google_genai/adapters/transformation.py`) names every tool call `call_<function name>`
    # and ignores the body's ids, so two calls of one tool share an id and Anthropic refuses the turn
    # (S65-04a: 500 "Found multiple tool_result blocks with id: call_read_file", the step ended
    # `invalid_result` after minutes, #1990). Refused before the step starts instead.
    "gemini-cli": "LiteLLM's Gemini adapter gives two calls of one tool the same id, which a "
    "non-Gemini model refuses (#1990)",
}

# The ACP backends the runner image ships, in order of preference, and what each can do.
# `tranibor_runner.backends` is the source; it is restated here because the orchestrator and the
# API must be able to pick a backend without depending on the runner package.
KNOWN_BACKEND_CAPABILITIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("claude-code", ("acp", "mcp", "agents_md", "structured_output")),
    ("codex", ("acp", "mcp", "agents_md")),
    ("gemini-cli", ("acp", "mcp")),
    ("goose", ("acp", "mcp")),
    ("opencode", ("acp", "mcp")),
    ("copilot-cli", ("acp",)),
)

# The names alone, in the same order.
KNOWN_BACKEND_NAMES: tuple[str, ...] = tuple(name for name, _ in KNOWN_BACKEND_CAPABILITIES)

#: The one backend enabled when the platform administrator never stored a setting for it.
DEFAULT_ENABLED_BACKEND = "claude-code"


def backend_enabled(name: str, stored: bool | None) -> bool:
    """Whether a coding-agent backend may start a stage (S42-07c).

    `stored` is the `enabled` flag of the platform's `agent_backends` row, `None` when there is
    none (fresh install): then only `claude-code` is on. The API listing, the readiness check and
    the orchestrator all call this, so the console and the enforcement cannot diverge."""
    return stored if stored is not None else name == DEFAULT_ENABLED_BACKEND


#: The backends a runtime fixes, never chosen by rotation (`profile:by_size`, cross-backend review):
#: an agent written in code runs only as the `code` runtime of its version (ADR 0063), a prompt agent
#: only as the runner's tool loop, a hosted agent only as its own container (ADR 0080).
RUNTIME_BACKENDS: tuple[str, ...] = ("code", "prompt", "hosted")


#: What a catalogue entry may serve (ADR 0060): `route` picks a work item's workflow (ADR 0116),
#: `decide` answers a decision step's typed questions (ADR 0121), `ocr` reads a knowledge base's PDF pages
#: that hold no text layer (ADR 0354; a vision model), `rerank` orders a search's passages (ADR 0381).
USAGES: tuple[str, ...] = ("agent", "embed", "distill", "eval", "route", "decide", "ocr", "rerank")
#: The `mode` LiteLLM gives a reranking model in `/model/info`: it scores passages and never chats.
RERANK_MODE = "rerank"
#: The `mode` LiteLLM gives a decision model in `/model/info` (`typesafe/*`, `laya/*`): it answers
#: typed questions on `/v1/systemone` and never chats or calls a tool (ADR 0121).
DECISION_MODE = "evaluation"
#: The platform's decision model (ADR 0121): the alias a decision step names when it names none.
DECISION_ALIAS = "platform/decide"
TIERS: tuple[str, ...] = ("cheap", "standard", "strong", "aux", "embed", "local")


def is_decision_model(name: str, *, usages: Iterable[str] = (), mode: str | None = None) -> bool:
    """Whether a model is a decision model (ADR 0121), never offered as a discussion's or an agent's.

    It answers a decision step's typed questions and holds no conversation, so it is one when any of three
    explicit marks says so: the catalogue enables it for `decide` and not for `agent` (a chat model an
    administrator also lets answer decision steps stays an agent model), the gateway lists it in the
    `evaluation` mode, or it is the platform's own decision alias. A gateway that serves the decision model
    through an OpenAI-compatible route may list it as a chat model: the other marks still hold."""
    usages = tuple(usages)
    decide_only = "decide" in usages and "agent" not in usages
    return decide_only or mode == DECISION_MODE or name == DECISION_ALIAS


@dataclass(slots=True)
class CatalogueEntry:
    """What the organisation decided about one model (ADR 0060)."""

    enabled: bool = True
    allowed_roles: tuple[str, ...] = ()
    usages: tuple[str, ...] = ("agent",)
    disabled_by: str = ""
    #: False when nobody priced the model: no override, no provider price, and no declaration of free. An
    #: unknown price is not a free price (ADR 0350), so the model is not offered to a run.
    priced: bool = True
    #: The declared provider the entry names (ADR 0258), `None` for an entry of the deployment's own gateway.
    provider_name: str | None = None
    #: The provider is served through the deployment's gateway (ADR 0350 §1): the gateway holds one wildcard
    #: route for it (`<prefix>/*`) and lists none of its models, so the entry is not in the gateway's list and
    #: is valid all the same. The resolver is told so here, never by asking a database.
    served_through_gateway: bool = False
    #: What the provider's standing is, as the console says it: `ok` (or `untested`), `disabled`, `no_key`,
    #: `error` (its last test failed) or `missing` (it was deleted). Read only for a gateway-served entry.
    provider_state: str = "ok"
    #: The route prefixes the deployment's gateway lists for the provider (`openrouter`, `openrouter-zdr`), as
    #: the platform read them. `None`: not told, and only the first prefix is then taken as served, so a
    #: second route (the zero-retention one) is never assumed (S106-21). Read only for a gateway-served entry.
    served_prefixes: tuple[str, ...] | None = None
    #: The slugs of the projects the entry is granted to (ADR 0384): where it is usable without being enabled.
    granted_projects: tuple[str, ...] = ()


#: What a provider's state says to do, for each one that makes its models unusable (ADR 0258 §5).
PROVIDER_STATE_REFUSALS: dict[str, tuple[str, str]] = {
    "disabled": ("is disabled", "an administrator must enable it in the provider's page"),
    "no_key": ("has no key", "an administrator must type its key in the provider's page"),
    "error": ("failed its last test", "an administrator must fix it and run its test again"),
    "missing": ("no longer exists", "an administrator must declare it again, or choose another model"),
}


def route_refusal(model: str, entry: CatalogueEntry) -> str | None:
    """The refusal of a gateway-served entry whose own route prefix the gateway does not list, naming the
    missing route (S106-21): `openrouter-zdr/x` is a promise that only a second route keeps, and the gateway
    may serve the first one only. `None` for a model under no provider route."""
    prefix = model.partition("/")[0]
    if not entry.served_through_gateway or prefix not in all_route_prefixes():
        return None
    listed = entry.served_prefixes
    if listed is None:
        listed = tuple(prefixes[0] for prefixes in PROVIDER_ROUTE_PREFIXES.values())
    if prefix in listed:
        return None
    return (
        f"the model `{model}` is reached through the gateway route `{prefix}/*`, which the deployment's "
        f"gateway does not serve: an operator must add the route (`prefix: {prefix}`) to the gateway's "
        '`providerRoutes` (docs/deployment.md, "Serving a provider through the gateway"), then run the '
        "provider's test again"
    )


def provider_refusal(model: str, entry: CatalogueEntry) -> str | None:
    """The refusal of an entry whose provider, served through the gateway, cannot serve it now, naming the
    provider and saying what to do; `None` otherwise. A `direct` provider is not wired (ADR 0350 §5) and
    keeps today's behaviour. The one rule: the resolver, the usable list and the conversation list all read
    it through `ModelPolicy.check`."""
    if not entry.served_through_gateway:
        return None
    if entry.provider_state not in PROVIDER_STATE_REFUSALS:
        return route_refusal(model, entry)
    why, todo = PROVIDER_STATE_REFUSALS[entry.provider_state]
    return f"the model `{model}` is served by the provider `{entry.provider_name}`, which {why}: {todo}"


@dataclass(slots=True)
class ModelPolicy:
    """The organisation's model catalogue, as the resolver reads it.

    `open` (the default) lets through anything the gateway lists, unless an entry says it is
    disabled; `curated` lets through only what an entry enables. Roles and usages restrict an
    entry that exists; a model without entry is free in `open` and refused in `curated`.

    A policy is read for one context: `project`, the slug of the project row a run is in, `None` outside any
    project. An entry that is not enabled is let through in the projects it is granted to and nowhere else
    (ADR 0384, `model_access.admits`).
    """

    mode: str = "open"
    entries: dict[str, CatalogueEntry] = field(default_factory=dict)
    tiers: dict[str, str | None] = field(default_factory=dict)
    project: str | None = None

    def for_project(self, project: str | None) -> ModelPolicy:
        """The same catalogue read for another context."""
        return replace(self, project=project)

    def admission_refusal(
        self, name: str, provider_model: str | None = None, *, default: bool = False
    ) -> str | None:
        """Why the organisation does not open the model to this policy's context, or `None`: the part of
        `check` that reads `enabled` and the grants. `default` says the model was reached through a tier,
        which only an enabled entry may back: a grant never makes a model a default."""
        for candidate in dict.fromkeys(n for n in (name, provider_model) if n):
            entry = self.entries.get(candidate)
            if entry is not None and (refused := self._closed(candidate, entry, default)) is not None:
                return refused
        return None

    def _closed(self, name: str, entry: CatalogueEntry, default: bool) -> str | None:
        project = None if default else self.project
        if admits(enabled=entry.enabled, granted_projects=entry.granted_projects, project=project):
            return None
        if entry.granted_projects:
            if default:
                return (
                    f"the model `{name}` backs a tier and is enabled for some projects only: a tier names a "
                    "model enabled for the organisation (/admin/models)"
                )
            return not_admitted(name, granted_projects=entry.granted_projects, project=project)
        who = f" by {entry.disabled_by}" if entry.disabled_by else ""
        return f"the model `{name}` is disabled{who} in the organisation's model catalogue"

    def unusable(self, name: str) -> str | None:
        """Why an entry could not run even where it is admitted: its provider, or no price."""
        entry = self.entries.get(name)
        if entry is None:
            return None
        if (refused := provider_refusal(name, entry)) is not None:
            return refused
        if not entry.priced:
            return (
                f"the model `{name}` has no price: an administrator must set a price for it "
                "in the model catalogue (/admin/models) before it can be used"
            )
        return None

    def check_decision(self, name: str) -> str | None:
        """The refusal for a decision step's model (ADR 0121 §3), or `None` when it may serve one.

        Stricter than `check`: even in `open` mode the model needs an entry that enables `decide`. A
        decision model answers typed questions with probabilities and a chat model does not, so a
        decision step is never sent to a model nobody declared able to answer one.
        """
        entry = self.entries.get(name)
        if entry is None:
            return (
                f"the model `{name}` has no entry in the organisation's model catalogue: a decision step "
                "needs one with the `decide` usage (/admin/models)"
            )
        return self.check(name, usage="decide")

    def check(
        self,
        name: str,
        provider_model: str | None = None,
        *,
        role: str | None = None,
        usage: str = "agent",
        default: bool = False,
    ) -> str | None:
        """The text of the refusal, or `None` when the model may be used for this role and usage."""
        # The alias first, then the model behind it: disabling either one refuses.
        for candidate in dict.fromkeys(n for n in (name, provider_model) if n):
            entry = self.entries.get(candidate)
            if entry is None:
                if self.mode == "curated" and candidate == name and not self._covered(name, provider_model):
                    return (
                        f"the model `{candidate}` is not in the organisation's model catalogue "
                        "(curated mode: ask an administrator to enable it in /admin/models)"
                    )
                continue
            if (closed := self._closed(candidate, entry, default)) is not None:
                return closed
            if (unusable := self.unusable(candidate)) is not None:
                return unusable
            if usage not in entry.usages:
                return (
                    f"the model `{candidate}` is not enabled for the usage `{usage}` "
                    f"(enabled for: {', '.join(entry.usages) or 'nothing'})"
                )
            if role is not None and entry.allowed_roles and role not in entry.allowed_roles:
                return (
                    f"the model `{candidate}` is not allowed for the role `{role}` "
                    f"(allowed: {', '.join(entry.allowed_roles)})"
                )
        return None

    def _covered(self, name: str, provider_model: str | None) -> bool:
        """An alias with no entry of its own is covered when the model behind it has one."""
        return bool(provider_model) and provider_model in self.entries and provider_model != name

    def tier_model(self, tier: str) -> str | None:
        return self.tiers.get(tier) or None


@dataclass(slots=True)
class ResolvedModel:
    """Model resolved for a stage, ready to enter a `StageInput`."""

    profile: str
    litellm_model: str
    base_url: str
    api_format: ApiFormat
    params: dict[str, object] = field(default_factory=dict)
    turns_factor: float = 1.0
    validated: bool = True
    warnings: list[str] = field(default_factory=list)
    provider_model: str | None = None
    """The real model behind a `platform/*` alias, as the gateway declares it."""
    supports_reasoning: bool | None = None
    """Whether the gateway says the model reasons; `None` when it does not say (ADR 0255)."""
    effort: EffortDecision = field(default_factory=lambda: EffortDecision("auto", "auto"))
    """What the run asked and what it applies (ADR 0255 §4); written into `params` by `to_ref`."""
    provider_name: str | None = None
    """The declared provider whose gateway route serves the model (ADR 0350), for the run's record."""

    def to_ref(self) -> ModelRef:
        return ModelRef(
            litellm_model=self.litellm_model,
            base_url=self.base_url,
            api_format=self.api_format,
            params={**self.params, **self._effort_params()},
            provider_model=self.provider_model,
            provider_name=self.provider_name,
        )

    def _effort_params(self) -> dict[str, object]:
        """`params.effort` is the applied value of the platform's scale, never a provider's parameter.
        Nothing is written for `auto`, so a run that asked for nothing keeps its stage input byte for byte."""
        if self.effort.requested == "auto":
            return {}
        params: dict[str, object] = {"effort": self.effort.applied}
        if self.effort.applied != self.effort.requested:
            params["effort_requested"] = self.effort.requested
        if self.effort.note:
            params["effort_note"] = self.effort.note
        return params


class ModelResolver:
    """Resolves and validates the models for a given project."""

    def __init__(
        self,
        *,
        gateway_url: str,
        platform_profiles: dict[str, ModelProfile] | None = None,
        gateway_models: list[GatewayModel] | None = None,
        validated_backends: dict[str, list[str]] | None = None,
        catalogue: ModelPolicy | None = None,
        gateway_carries_routes: bool = True,
    ) -> None:
        self.gateway_url = gateway_url
        self.catalogue = catalogue
        #: Whether `gateway_url` is the deployment's gateway, which holds the routes of the providers served
        #: through it (ADR 0350). A project or an organisation that brings its own gateway says `False`.
        self.gateway_carries_routes = gateway_carries_routes
        self.platform_profiles = {**PLATFORM_PROFILES, **(platform_profiles or {})}
        self.gateway_models = gateway_models or []
        # model → backends validated by EvalMatrix
        self.validated_backends = validated_backends or {}

    def resolve(
        self,
        requested: str,
        *,
        project: ProjectConfig | None = None,
        size: Size | str | None = None,
        backend: str = "claude-code",
        allow_unvalidated: bool | None = None,
        role: str | None = None,
        usage: str = "agent",
        effort: str | None = None,
    ) -> ResolvedModel:
        """Resolves `profile:x`, `profile:by_size` or a direct LiteLLM identifier. `effort` (ADR 0255) is
        the run's resolved reasoning effort: kept on the result as asked, or as `auto` with the reason
        when the gateway says the model does not reason."""
        profile_name, turns_factor = self._profile_name(requested, size)
        profile = self._lookup(profile_name, project)
        if profile is None:
            raise ModelResolutionError(
                f"unknown model profile: `{profile_name}` "
                f"(project: {sorted((project.models.profiles if project else {}) or {})}; "
                f"platform: {sorted(self.platform_profiles)})"
            )
        api_format = BACKEND_API_FORMAT.get(backend, ApiFormat.OPENAI)
        resolved = ResolvedModel(
            profile=profile_name,
            litellm_model=profile.litellm_model,
            base_url=self.gateway_url,
            api_format=api_format,
            params=dict(profile.params),
            turns_factor=turns_factor * profile.max_turns_factor,
        )
        permissive = allow_unvalidated
        if permissive is None:
            permissive = project.models.allow_unvalidated if project else False
        self._validate(resolved, backend=backend, allow_unvalidated=permissive)
        self._check_catalogue(resolved, role=role, usage=usage, default=self._is_tier(profile_name, project))
        resolved.effort = resolve_effort(effort, supports_reasoning=resolved.supports_reasoning)
        return resolved

    def model_behind(self, name: str, project: ProjectConfig | None = None) -> str | None:
        """The model the profile `name` names for `project`, without judging whether it may be used."""
        profile = self._lookup(name, project)
        return profile.litellm_model if profile is not None else None

    # ───────────────────────── interne ─────────────────────────

    def _profile_name(self, requested: str, size: Size | str | None) -> tuple[str, float]:
        if requested == BY_SIZE:
            name, factor = BY_SIZE_MAP.get(str(size or Size.M), ("standard", 1.0))
            return name, factor
        if requested.startswith(PROFILE_PREFIX):
            return requested.removeprefix(PROFILE_PREFIX), 1.0
        return requested, 1.0  # identifiant LiteLLM direct

    def _lookup(self, name: str, project: ProjectConfig | None) -> ModelProfile | None:
        if project is not None:
            profile = project.models.profiles.get(name)
            if profile is not None:
                return profile
        tier_model = self.catalogue.tier_model(name) if self.catalogue is not None else None
        if tier_model is not None:  # the organisation's tier: between the project and the platform
            return ModelProfile(
                litellm_model=tier_model,
                **self._platform_defaults(name),  # params of the platform tier
            )
        profile = self.platform_profiles.get(name)
        if profile is not None:
            return profile
        if "/" in name:  # identifiant LiteLLM direct, ex. anthropic/claude-sonnet-5
            return ModelProfile(litellm_model=name)
        return None

    def _is_tier(self, name: str, project: ProjectConfig | None) -> bool:
        """Whether `_lookup` answers `name` with the organisation's tier or the platform's: a default, which a
        grant never widens (ADR 0384)."""
        if project is not None and name in project.models.profiles:
            return False
        tier = self.catalogue.tier_model(name) if self.catalogue is not None else None
        return tier is not None or name in self.platform_profiles

    def _platform_defaults(self, name: str) -> dict[str, Any]:
        platform = self.platform_profiles.get(name)
        return (
            {"params": dict(platform.params), "max_turns_factor": platform.max_turns_factor}
            if platform
            else {}
        )

    def _check_catalogue(
        self, resolved: ResolvedModel, *, role: str | None, usage: str, default: bool
    ) -> None:
        """The organisation's catalogue: never bypassed by `allow_unvalidated`, which is about the
        eval matrix and the gateway, not about what the organisation allows."""
        if self.catalogue is None:
            return
        refusal = self.catalogue.check(
            resolved.litellm_model, resolved.provider_model, role=role, usage=usage, default=default
        )
        if refusal is not None:
            raise ModelResolutionError(refusal)

    def _route_entry(self, model: str) -> CatalogueEntry | None:
        """The catalogue entry of a model whose provider is served through the gateway, if it is one."""
        entry = self.catalogue.entries.get(model) if self.catalogue is not None else None
        return entry if entry is not None and entry.served_through_gateway else None

    def _validate(self, resolved: ResolvedModel, *, backend: str, allow_unvalidated: bool) -> None:
        model = resolved.litellm_model
        route = self._route_entry(model)
        if route is not None:
            # The gateway lists a wildcard for this provider, not its models: the entry is what says the
            # model exists. Whether it is enabled and its provider healthy is `_check_catalogue`'s.
            resolved.provider_name = route.provider_name
            if not self.gateway_carries_routes:
                raise ModelResolutionError(
                    f"the model `{model}` is served by the provider `{route.provider_name}` through the "
                    "deployment's gateway, and this project's gateway is its own, which holds no route for it"
                )
            self._refuse_engine_without_openai(model, route, backend)
            self._check_matrix(resolved, backend, allow_unvalidated)
            return
        listed = {m.model_name for m in self.gateway_models} | {m.litellm_model for m in self.gateway_models}
        if self.gateway_models and model not in listed:
            self._reject(
                resolved,
                f"the model `{model}` is not listed by the gateway ({len(self.gateway_models)} models known)",
                allow_unvalidated,
            )
        effective = model
        for gateway_model in self.gateway_models:
            if model in {gateway_model.model_name, gateway_model.litellm_model}:
                effective = gateway_model.litellm_model  # a `platform/*` alias hides the real model
                resolved.provider_model = effective
                resolved.supports_reasoning = gateway_model.supports_reasoning
                if not gateway_model.supports_tool_calling:
                    self._reject(
                        resolved, f"the model `{model}` does not support tool calling", allow_unvalidated
                    )
                break
        constraints = BACKEND_MODEL_CONSTRAINTS.get(backend)
        if constraints and effective.startswith("platform/"):
            # An alias that the gateway's catalogue did not resolve hides the real model: the
            # constraint cannot be checked here. Refusing it would make every alias
            # unusable with this backend; we flag it, and the gateway stays the sole judge.
            resolved.warnings.append(
                f"the backend `{backend}` only accepts {' / '.join(constraints)} models; "
                f"`{model}` is an unresolved alias, the constraint could not be checked"
            )
        elif constraints and not any(token in effective.lower() for token in constraints):
            self._reject(
                resolved,
                f"the backend `{backend}` only accepts {' / '.join(constraints)} models "
                f"(got `{model}` → `{effective}`)" + _because(backend),
                allow_unvalidated=False,  # hard constraint: never bypassable
            )
        self._check_matrix(resolved, backend, allow_unvalidated)

    @staticmethod
    def _refuse_engine_without_openai(model: str, route: CatalogueEntry, backend: str) -> None:
        """A model of a provider served through the gateway is spoken to in the OpenAI protocol (ADR 0350
        §10): an engine held to its own vendor's models cannot, whatever the model's name says (an aggregator
        lists a Claude model under its own route). Hard, never bypassable; it names the engines that can."""
        constraints = BACKEND_MODEL_CONSTRAINTS.get(backend)
        if not constraints:
            return
        able = [
            name
            for name in KNOWN_BACKEND_NAMES
            if name not in BACKEND_MODEL_CONSTRAINTS and BACKEND_API_FORMAT.get(name) == ApiFormat.OPENAI
        ]
        raise ModelResolutionError(
            f"the backend `{backend}` only accepts {' / '.join(constraints)} models "
            f"(got `{model}`, served by the provider `{route.provider_name}` in the OpenAI protocol): "
            f"choose a backend that speaks it ({', '.join(able)})" + _because(backend)
        )

    def _check_matrix(self, resolved: ResolvedModel, backend: str, allow_unvalidated: bool) -> None:
        model = resolved.litellm_model
        validated = self.validated_backends.get(model)
        if validated is not None and backend not in validated:
            self._reject(
                resolved,
                f"combination not validated by the eval matrix: {backend} × {model} "
                f"(validated: {', '.join(validated) or 'none'})",
                allow_unvalidated,
            )

    @staticmethod
    def _reject(resolved: ResolvedModel, message: str, allow_unvalidated: bool) -> None:
        if allow_unvalidated:
            resolved.validated = False
            resolved.warnings.append(message)
            return
        raise ModelResolutionError(message)


class SubscriptionResolver(ModelResolver):
    """Resolves the model of a run on a person's own subscription (ADR 0264 §3): the same profiles (the
    project's, the organisation's tiers, the platform's), each mapped to the provider's own id
    (`subscription_model_id`). No gateway is asked or named: the vendor's CLI calls its provider directly
    (`base_url` is empty). The organisation's catalogue still decides, on the alias it knows and on the
    provider's model under its route."""

    def __init__(
        self,
        provider: SubscriptionProvider,
        *,
        platform_profiles: dict[str, ModelProfile] | None = None,
        catalogue: ModelPolicy | None = None,
    ) -> None:
        super().__init__(gateway_url="", platform_profiles=platform_profiles, catalogue=catalogue)
        self.provider = SubscriptionProvider(provider)

    def resolve(
        self,
        requested: str,
        *,
        project: ProjectConfig | None = None,
        size: Size | str | None = None,
        backend: str = "claude-code",
        allow_unvalidated: bool | None = None,
        role: str | None = None,
        usage: str = "agent",
        effort: str | None = None,
    ) -> ResolvedModel:
        profile_name, turns_factor = self._profile_name(requested, size)
        profile = self._lookup(profile_name, project)
        if profile is None:
            raise ModelResolutionError(
                f"unknown model profile: `{profile_name}` "
                f"(project: {sorted((project.models.profiles if project else {}) or {})}; "
                f"platform: {sorted(self.platform_profiles)})"
            )
        provider = self.provider.value
        provider_id = subscription_model_id(profile.litellm_model, self.provider)
        if provider_id is None:
            raise ModelResolutionError(
                f"the model `{profile.litellm_model}` (profile `{profile_name}`) is not one `{provider}` "
                f"serves: a run on a person's `{provider}` subscription uses that provider's models only "
                "(ADR 0264 §3)"
            )
        resolved = ResolvedModel(
            profile=profile_name,
            litellm_model=provider_id,
            base_url="",
            api_format=BACKEND_API_FORMAT.get(backend, ApiFormat.ANTHROPIC),
            params=dict(profile.params),
            turns_factor=turns_factor * profile.max_turns_factor,
            provider_model=provider_id,
        )
        if self.catalogue is not None:
            under_route = f"{PROVIDER_ROUTES.get(self.provider, '')}{provider_id}"
            refusal = self.catalogue.check(
                profile.litellm_model,
                under_route,
                role=role,
                usage=usage,
                default=self._is_tier(profile_name, project),
            )
            if refusal is not None:
                raise ModelResolutionError(refusal)
        resolved.effort = resolve_effort(effort, supports_reasoning=resolved.supports_reasoning)
        return resolved


def _because(backend: str) -> str:
    reason = BACKEND_MODEL_CONSTRAINT_REASONS.get(backend)
    return f": {reason}" if reason else ""


def estimate_tokens(text: str) -> int:
    """Rough estimate (≈ 4 characters per token) used to bound the context packs."""
    return max(1, (len(text) + 3) // 4)
