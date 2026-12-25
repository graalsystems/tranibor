# SPDX-License-Identifier: Apache-2.0
"""Who a model is open to (ADR 0384): the one rule, the state a context is told, and the policy and resolver
that read it."""

from __future__ import annotations

import pytest
from tranibor_contracts import ProjectConfig
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_core.errors import ModelResolutionError
from tranibor_core.model_access import Availability, access_of, admits
from tranibor_core.models import CatalogueEntry, ModelPolicy, ModelResolver, SubscriptionResolver

NAME = "anthropic/claude-large"


@pytest.mark.parametrize(
    ("enabled", "granted", "project", "expected"),
    [
        (True, (), None, True),
        (True, (), "alpha", True),
        (False, (), "alpha", False),
        (False, ("alpha",), "alpha", True),
        (False, ("beta",), "alpha", False),
        (False, ("alpha",), None, False),
    ],
)
def test_admits_is_enabled_or_granted_to_this_project(
    enabled: bool, granted: tuple[str, ...], project: str | None, expected: bool
) -> None:
    assert admits(enabled=enabled, granted_projects=granted, project=project) is expected


A = Availability


@pytest.mark.parametrize(
    ("case", "availability", "requestable", "granted"),
    [
        ({"enabled": True}, A.USABLE, False, False),
        ({"granted_projects": ("alpha",)}, A.USABLE, False, True),
        ({"granted_projects": ("beta",)}, A.ON_REQUEST, True, False),
        ({}, A.ON_REQUEST, True, False),
        ({"project": None, "granted_projects": ("alpha",)}, A.ON_REQUEST, False, False),
        ({"grantable": False}, A.ON_REQUEST, False, False),
        ({"data_refusal": "no", "enforced": True}, A.REFUSED_BY_DATA, False, False),
        ({"enabled": True, "data_refusal": "no", "enforced": True}, A.REFUSED_BY_DATA, False, False),
        ({"data_refusal": "no", "enforced": False}, A.ON_REQUEST, True, False),
        ({"enabled": True, "unusable": "no price"}, A.UNAVAILABLE, False, False),
        ({"unusable": "off", "data_refusal": "no", "enforced": True}, A.UNAVAILABLE, False, False),
    ],
)
def test_the_state_of_a_model_for_a_context(
    case: dict[str, object], availability: Availability, requestable: bool, granted: bool
) -> None:
    asked = {"enabled": False, "granted_projects": (), "project": "alpha", **case}
    got = access_of(NAME, **asked)  # type: ignore[arg-type]
    assert (got.availability, got.requestable, got.granted) == (availability, requestable, granted)
    assert (got.reason is None) is (availability is A.USABLE)


def policy(project: str | None, *granted: str, enabled: bool = False, **more: object) -> ModelPolicy:
    entry = CatalogueEntry(enabled=enabled, granted_projects=granted, disabled_by="ada", **more)  # type: ignore[arg-type]
    return ModelPolicy(entries={NAME: entry}, project=project)


@pytest.mark.parametrize(
    ("project", "granted", "enabled", "said"),
    [
        ("alpha", (), True, None),
        (None, (), True, None),
        ("alpha", ("alpha",), False, None),
        ("alpha", ("beta",), False, "enabled for other projects only"),
        (None, ("beta",), False, "enabled for some projects only"),
        ("alpha", (), False, "is disabled by ada"),
    ],
)
def test_the_policy_refuses_outside_the_granted_projects(
    project: str | None, granted: tuple[str, ...], enabled: bool, said: str | None
) -> None:
    held = policy(project, *granted, enabled=enabled)
    for refusal in (held.check(NAME), held.admission_refusal(NAME)):
        assert refusal is None if said is None else said in (refusal or "")
    if said and "only" in said:
        assert "ask for it" in (held.check(NAME) or "")


def test_a_grant_passes_no_other_bound() -> None:
    assert "no price" in (policy("alpha", "alpha", priced=False).check(NAME) or "")
    assert "usage `embed`" in (policy("alpha", "alpha").check(NAME, usage="embed") or "")


def test_the_alias_and_the_model_behind_it_are_both_admitted_or_refused() -> None:
    held = policy("alpha", "beta")
    assert "other projects" in (held.check("alias", NAME) or "")
    assert held.for_project("beta").check("alias", NAME) is None


def config(**profiles: str) -> ProjectConfig:
    """A configuration whose own `slug` names the granted project: the grant never reads it."""
    return ProjectConfig.model_validate(
        {
            "slug": "alpha",
            "org": "northwind",
            "models": {"profiles": {k: {"litellm_model": v} for k, v in profiles.items()}},
        }
    )


@pytest.mark.parametrize("project", ["beta", None])
def test_the_resolver_reads_the_policys_context_never_the_configurations_slug(project: str | None) -> None:
    resolver = ModelResolver(gateway_url="", catalogue=policy(project, "alpha"))
    with pytest.raises(ModelResolutionError, match="projects only"):
        resolver.resolve(NAME, project=config())


def test_a_named_model_and_a_project_profile_use_the_grant() -> None:
    resolver = ModelResolver(gateway_url="", catalogue=policy("alpha", "alpha"))
    assert resolver.resolve(NAME, project=config()).litellm_model == NAME
    assert resolver.resolve("profile:standard", project=config(standard=NAME)).litellm_model == NAME


def test_a_tier_never_uses_a_grant() -> None:
    """The organisation's tier and the platform's profile are defaults: an enabled model only (ADR 0384)."""
    held = policy("alpha", "alpha")
    held.tiers = {"standard": NAME}
    with pytest.raises(ModelResolutionError, match="backs a tier"):
        ModelResolver(gateway_url="", catalogue=held).resolve("profile:standard", project=config())
    platform = ModelPolicy(
        entries={"platform/strong": CatalogueEntry(enabled=False, granted_projects=("alpha",))},
        project="alpha",
    )
    with pytest.raises(ModelResolutionError, match="backs a tier"):
        ModelResolver(gateway_url="", catalogue=platform).resolve("profile:strong", project=config())


def test_a_subscription_run_reads_the_grant_the_same_way() -> None:
    name = "anthropic/claude-sonnet-5"
    entry = CatalogueEntry(enabled=False, granted_projects=("alpha",))
    held = ModelPolicy(entries={name: entry}, project="alpha")
    run = SubscriptionResolver(SubscriptionProvider.ANTHROPIC, catalogue=held)
    run.resolve(name, project=config())
    run.catalogue = held.for_project("beta")
    with pytest.raises(ModelResolutionError, match="other projects"):
        run.resolve(name, project=config())
    held.tiers = {"standard": name}
    run.catalogue = held
    with pytest.raises(ModelResolutionError, match="backs a tier"):
        run.resolve("profile:standard", project=ProjectConfig(slug="alpha", org="northwind"))
