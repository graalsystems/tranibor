"""A model of a provider served through the deployment's gateway resolves like any gateway model (S106-06,
ADR 0350 §1, §4, §10).

The gateway lists one wildcard route for such a provider, never its models: the entry of the catalogue, told
by the platform that its provider is served through the gateway, is what says the model exists. The resolver
stays pure: it reads the entry, never a database.
"""

from __future__ import annotations

import pytest
from tranibor_core import (
    CatalogueEntry,
    GatewayModel,
    ModelPolicy,
    ModelResolutionError,
    ModelResolver,
)

NAME = "openrouter/google/gemma-4-31b-it:free"
#: What the gateway lists: its own aliases and the provider's wildcard, none of the provider's models.
GATEWAY = [
    GatewayModel(model_name="platform/standard", litellm_model="anthropic/claude-sonnet-5"),
    GatewayModel(model_name="openrouter/*", litellm_model="openrouter/*"),
]


def entry(**fields: object) -> CatalogueEntry:
    return CatalogueEntry(provider_name="openrouter", served_through_gateway=True, **fields)  # type: ignore[arg-type]


def resolver(
    entries: dict[str, CatalogueEntry] | None = None, *, carries: bool = True, mode: str = "open"
) -> ModelResolver:
    return ModelResolver(
        gateway_url="http://gateway:4000",
        gateway_models=GATEWAY,
        catalogue=ModelPolicy(mode=mode, entries=entries or {NAME: entry()}),
        gateway_carries_routes=carries,
    )


def test_an_enabled_entry_of_a_gateway_served_provider_is_valid_though_only_a_wildcard_is_listed() -> None:
    resolved = resolver().resolve(NAME, backend="codex")
    assert resolved.litellm_model == NAME
    assert resolved.base_url == "http://gateway:4000"
    assert resolved.validated is True


def test_without_the_platform_saying_so_the_same_entry_is_not_listed_by_the_gateway() -> None:
    plain = CatalogueEntry(provider_name="openrouter")  # served `direct`: today's behaviour, not wired
    with pytest.raises(ModelResolutionError, match="not listed by the gateway"):
        resolver({NAME: plain}).resolve(NAME, backend="codex")


def test_the_reference_carries_the_provider_name() -> None:
    ref = resolver().resolve(NAME, backend="codex").to_ref()
    assert ref.provider_name == "openrouter"
    assert (ref.litellm_model, ref.base_url) == (NAME, "http://gateway:4000")
    assert resolver().resolve("platform/standard", backend="codex").to_ref().provider_name is None


def test_a_disabled_entry_is_refused() -> None:
    with pytest.raises(ModelResolutionError, match=f"`{NAME}` is disabled"):
        resolver({NAME: entry(enabled=False)}).resolve(NAME, backend="codex")


@pytest.mark.parametrize(
    ("state", "said", "todo"),
    [
        ("disabled", "is disabled", "enable it"),
        ("no_key", "has no key", "type its key"),
        ("error", "failed its last test", "run its test again"),
        ("missing", "no longer exists", "declare it again"),
    ],
)
def test_a_provider_that_cannot_serve_makes_its_models_unusable_and_says_what_to_do(
    state: str, said: str, todo: str
) -> None:
    unusable = {NAME: entry(provider_state=state)}
    with pytest.raises(ModelResolutionError) as refused:
        resolver(unusable).resolve(NAME, backend="codex")
    text = str(refused.value)
    assert "`openrouter`" in text and said in text and todo in text
    # The usable list and the conversation list read the same rule, through the policy.
    assert ModelPolicy(entries=unusable).check(NAME) == text


@pytest.mark.parametrize("state", ["ok", "untested"])
def test_a_provider_that_is_up_or_not_yet_tested_serves(state: str) -> None:
    assert ModelPolicy(entries={NAME: entry(provider_state=state)}).check(NAME) is None


def test_a_direct_provider_keeps_todays_behaviour() -> None:
    """Not wired (ADR 0350 §5): a `direct` provider's entry is still refused where it was refused (not in the
    gateway's list), and its standing does not change the policy's answer."""
    direct = CatalogueEntry(provider_name="openrouter", provider_state="disabled")
    assert ModelPolicy(entries={NAME: direct}).check(NAME) is None
    with pytest.raises(ModelResolutionError, match="not listed by the gateway"):
        resolver({NAME: direct}).resolve(NAME, backend="codex")


@pytest.mark.parametrize("backend", ["claude-code", "gemini-cli"])
def test_an_engine_held_to_its_vendor_refuses_it_and_proposes_one_that_can(backend: str) -> None:
    # The name says Claude: it passes a name test, and is still served in the OpenAI protocol.
    claude = "openrouter/anthropic/claude-sonnet-5"
    r = resolver({claude: entry()})
    with pytest.raises(ModelResolutionError) as refused:
        r.resolve(claude, backend=backend, allow_unvalidated=True)  # a hard constraint: never bypassable
    text = str(refused.value)
    assert f"the backend `{backend}` only accepts" in text
    assert "OpenAI protocol" in text and "codex" in text and "goose" in text


def test_a_project_on_a_gateway_of_its_own_holds_no_route_for_the_provider() -> None:
    with pytest.raises(ModelResolutionError, match="this project's gateway is its own"):
        resolver(carries=False).resolve(NAME, backend="codex")
    # Its other models are not concerned.
    assert resolver(carries=False).resolve("platform/standard", backend="codex").validated


def test_curated_mode_still_wants_an_entry_and_the_entry_is_there() -> None:
    assert resolver(mode="curated").resolve(NAME, backend="codex").provider_name == "openrouter"
