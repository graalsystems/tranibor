"""Data classes and the rule that binds a model to them (S106-10, ADR 0351)."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core.data_classes import (
    DATA_CLASSES,
    DEFAULT_CLASS,
    DEFAULT_RULES,
    ModelFacts,
    allowed_classes,
    at_least,
    highest,
    refusal,
    satisfies,
    sentence,
    validate_class,
    validate_rules,
)

ZERO_CONTRACT = ModelFacts(
    model_name="claude-x",
    vendor="anthropic",
    provider_name="anthropic",
    retention_days=0,
    assurance="contract",
    hosting="vendor",
    training_use=False,
)


def facts(**kw: Any) -> ModelFacts:
    return ModelFacts(**{"model_name": "m", **kw})


def test_scale_and_order() -> None:
    assert DATA_CLASSES == ("public", "internal", "secret")
    assert DEFAULT_CLASS == "internal"
    assert at_least("public", "secret") == "secret"
    assert highest([]) == "public"
    assert highest(["internal", "public"]) == "internal"
    assert highest(iter(["secret", "internal"])) == "secret"
    assert validate_class("secret") == "secret"
    with pytest.raises(ValueError):
        validate_class("top")


def test_empty_alternative_accepts_a_model_with_no_facts() -> None:
    assert satisfies(ModelFacts(), {})


def test_unknown_fact_fails_the_conditions_that_read_it() -> None:
    rule: dict[str, Any] = {
        "secret": [
            {"vendor": "anthropic", "hosting": ["vendor"], "max_retention_days": 0, "assurance": ["contract"]}
        ]
    }
    newer = facts(vendor="anthropic", hosting="vendor", assurance="contract", retention_days=None)
    assert allowed_classes(newer, rule) == ("public", "internal") or "secret" not in allowed_classes(
        newer, rule
    )
    assert "secret" not in allowed_classes(newer, rule)
    assert "secret" in allowed_classes(ZERO_CONTRACT, rule)
    text = refusal(newer, "secret", "the connector `payroll`", rule)
    assert text and "a guarantee that the provider keeps nothing of the prompts" in text


@pytest.mark.parametrize(
    ("alternative", "entry", "expected"),
    [
        ({"max_retention_days": 0}, facts(retention_days=None), False),
        ({"training_use": False}, facts(training_use=None), False),
        ({"training_use": False}, facts(training_use=True), False),
        ({"training_use": False}, facts(training_use=False), True),
        ({"hosting": ["vendor"]}, facts(hosting=None), False),
        ({"assurance": ["contract"]}, facts(assurance=None), False),
        ({"region": ["eu"]}, facts(region=None), False),
        ({"region": ["eu", "fr"]}, facts(region="eu"), True),
        ({"region": ["eu"]}, facts(region="us"), False),
        ({"tag": "reviewed"}, facts(tags=("reviewed", "x")), True),
        ({"tag": "reviewed"}, facts(tags=("x",)), False),
        ({"tag": "reviewed"}, facts(), False),
        ({"vendor": "anthropic"}, facts(vendor=None), False),
        ({"provider": "openrouter"}, facts(provider_name="openrouter"), True),
        ({"provider": "openrouter"}, facts(provider_name="other"), False),
        ({"model": "claude-*"}, facts(model_name="claude-opus"), True),
        ({"model": "claude-*"}, facts(model_name="Claude-opus"), False),
        ({"model": "claude-*"}, facts(model_name=None), False),
        ({"max_retention_days": 30}, facts(retention_days=0), True),
        ({"max_retention_days": 30}, facts(retention_days=30), True),
        ({"max_retention_days": 30}, facts(retention_days=31), False),
        ({"max_retention_days": 30}, facts(retention_days=None), False),
        ({"assurance": ["declared", "contract"]}, facts(assurance="declared"), True),
        ({"hosting": ["on_premise"]}, facts(hosting="aggregator"), False),
    ],
)
def test_conditions(alternative: dict[str, Any], entry: ModelFacts, expected: bool) -> None:
    assert satisfies(entry, alternative) is expected


def test_same_vendor_through_an_aggregator_is_not_the_vendor() -> None:
    alternative = {"vendor": "anthropic", "hosting": ["vendor"]}
    routed = ModelFacts(
        model_name="openrouter/anthropic/claude-x",
        vendor="anthropic",
        provider_name="openrouter",
        hosting="aggregator",
        assurance="declared",
    )
    assert not satisfies(routed, alternative)
    assert satisfies(ZERO_CONTRACT, alternative)
    text = refusal(routed, "secret", None, {"secret": [alternative]})
    assert text and "to be hosted at the vendor itself" in text


def test_or_across_alternatives_and_inside_one() -> None:
    rules: dict[str, Any] = {"internal": [{"vendor": "a", "max_retention_days": 0}, {"tag": "ok"}]}
    assert "internal" in allowed_classes(facts(vendor="a", retention_days=0), rules)
    assert "internal" in allowed_classes(facts(tags=("ok",)), rules)
    assert "internal" not in allowed_classes(facts(vendor="a", retention_days=5), rules)
    assert "internal" not in allowed_classes(facts(vendor="b", retention_days=0), rules)


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (facts(hosting="on_premise"), ("public", "internal", "secret")),
        (ZERO_CONTRACT, ("public", "internal", "secret")),
        (facts(retention_days=0, assurance="declared", hosting="vendor"), ("public", "internal")),
        (
            ModelFacts(
                model_name="free-model",
                provider_name="openrouter",
                hosting="aggregator",
                assurance="declared",
            ),
            ("public",),
        ),
    ],
)
def test_default_rules(entry: ModelFacts, expected: tuple[str, ...]) -> None:
    assert allowed_classes(entry, DEFAULT_RULES) == expected
    assert validate_rules({k: list(v) for k, v in DEFAULT_RULES.items()}) == []


def test_a_class_without_a_rule_keeps_the_default() -> None:
    assert allowed_classes(facts(), {"internal": [{"tag": "x"}]}) == ("public",)


@pytest.mark.parametrize(
    ("rules", "needles"),
    [
        ({"top": [{}]}, ["top"]),
        ({"secret": [{"colour": "red"}]}, ["secret[0].colour"]),
        ({"secret": []}, ["secret"]),
        ({"secret": [{}, {"hosting": []}]}, ["secret[1].hosting"]),
        ({"secret": [{"region": []}]}, ["secret[0].region"]),
        ({"internal": [{"assurance": []}]}, ["internal[0].assurance"]),
        ({"internal": [{"vendor": 3}]}, ["internal[0].vendor"]),
        ({"internal": [{"max_retention_days": "0"}]}, ["internal[0].max_retention_days"]),
        ({"internal": [{"max_retention_days": True}]}, ["internal[0].max_retention_days"]),
        ({"internal": [{"hosting": "vendor"}]}, ["internal[0].hosting"]),
        ({"secret": [{"training_use": True}]}, ["secret[0].training_use"]),
        ({"secret": [{"max_retention_days": -1}]}, ["secret[0].max_retention_days"]),
        ({"secret": [{"hosting": ["moon"]}]}, ["secret[0].hosting", "moon"]),
        ({"secret": [{"assurance": ["trust"]}]}, ["secret[0].assurance", "trust"]),
        ({"secret": [{"model": "claude->=5"}]}, ["secret[0].model", "not on versions"]),
        ({"public": [{"model": "x<2"}]}, ["public[0].model"]),
        ({"public": ["any"]}, ["public[0]"]),
    ],
)
def test_validate_rules_names_class_index_and_key(rules: dict[str, Any], needles: list[str]) -> None:
    problems = validate_rules(rules)
    assert problems, rules
    joined = " | ".join(problems)
    for needle in needles:
        assert needle in joined


def test_validate_rules_accepts_a_full_alternative() -> None:
    full = {
        "tag": "reviewed",
        "vendor": "a",
        "provider": "p",
        "model": "claude-*",
        "max_retention_days": 0,
        "training_use": False,
        "assurance": ["contract", "declared"],
        "hosting": ["vendor"],
        "region": ["eu"],
    }
    assert validate_rules({"secret": [full]}) == []
    assert validate_rules("nope") != []


def test_refusal_is_a_plain_sentence() -> None:
    entry = ModelFacts(model_name="free-model", provider_name="openrouter", hosting="aggregator")
    text = refusal(entry, "secret", "the connector `payroll`", DEFAULT_RULES)
    assert text == (
        "The model `free-model` may not be used with secret data (required by the connector `payroll`). "
        "It would need a guarantee that the provider keeps nothing of the prompts, or to be hosted on "
        "premises."
    )
    assert refusal(ZERO_CONTRACT, "secret", "x", DEFAULT_RULES) is None
    assert refusal(entry, "public", None, DEFAULT_RULES) is None
    without_source = refusal(entry, "secret", None, DEFAULT_RULES)
    assert without_source and without_source.startswith(
        "The model `free-model` may not be used with secret data. It would need "
    )
    unnamed = refusal(ModelFacts(), "secret", None, DEFAULT_RULES)
    assert unnamed and unnamed.startswith("This model may not be used")


def test_refusal_says_a_need_shared_by_two_alternatives_once() -> None:
    rules: dict[str, Any] = {"secret": [{"tag": "ok", "vendor": "a"}, {"tag": "ok", "region": ["eu"]}]}
    assert refusal(facts(), "secret", None, rules) == (
        "The model `m` may not be used with secret data. It would need the tag `ok`."
    )


def test_refusal_words_for_each_condition() -> None:
    entry = facts(
        vendor="b",
        provider_name="p",
        tags=(),
        retention_days=9,
        training_use=True,
        region="us",
        assurance="declared",
    )
    cases: dict[str, tuple[Any, str]] = {
        "tag": ("reviewed", "the tag `reviewed`"),
        "vendor": ("a", "to come from the vendor a"),
        "provider": ("q", "to be served by the provider q"),
        "model": ("z*", "a name that matches `z*`"),
        "hosting": (["on_premise", "vendor"], "to be hosted on premises or at the vendor itself"),
        "max_retention_days": (7, "keeps the prompts at most 7 days"),
        "training_use": (False, "does not train on the prompts"),
        "region": (["eu"], "to have its prompts processed in eu"),
        "assurance": (["contract"], "a contract covering its data handling"),
    }
    for key, (value, words) in cases.items():
        text = refusal(entry, "secret", None, {"secret": [{key: value}]})
        assert text and words in text, key
        assert "_" not in text and "{" not in text
    unstated = facts()
    for value, words in (
        (["declared"], "a statement from the provider on its data handling"),
        (["declared", "contract"], "an assurance on its data handling"),
    ):
        text = refusal(unstated, "secret", None, {"secret": [{"assurance": value}]})
        assert text and words in text


def test_sentence() -> None:
    assert sentence({}) == "any model"
    full = {"vendor": "anthropic", "hosting": ["vendor"], "max_retention_days": 0, "assurance": ["contract"]}
    expected = (
        "a model of the vendor anthropic, called at the vendor itself, "
        "that keeps nothing after the call, under a contract"
    )
    assert sentence(full) == expected
    assert sentence({"hosting": ["on_premise"]}) == "a model, called on premises"
    text = sentence(
        {
            "tag": "t",
            "provider": "p",
            "model": "m*",
            "max_retention_days": 30,
            "training_use": False,
            "region": ["eu", "fr"],
        }
    )
    assert "30 days" in text and "does not train" in text and "eu or fr" in text
    assert "_" not in text
