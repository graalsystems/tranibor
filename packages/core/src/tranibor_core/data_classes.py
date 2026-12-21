# SPDX-License-Identifier: Apache-2.0
"""Data classes, and the rule that binds a model to them (ADR 0351).

A source of data has a class on a fixed scale, `public < internal < secret`. For each class an organisation
writes a rule: a list of **alternatives** (OR), each a **conjunction** (AND) of conditions on the *facts* of a
model's catalogue entry (ADR 0350): its vendor, its provider, its tags, and what it declares of data handling.
A rule never names a version.

An unknown fact (`None`) satisfies no condition that reads it, the vocabulary of ADR 0324: a model whose entry
does not say how long the provider keeps the prompts is not admitted under a retention cap.

This module is pure: it reads facts and rules and returns a verdict or a sentence. It stores nothing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

DATA_CLASSES: tuple[str, ...] = ("public", "internal", "secret")
DEFAULT_CLASS = "internal"

ASSURANCES: tuple[str, ...] = ("contract", "declared")
HOSTINGS: tuple[str, ...] = ("on_premise", "vendor", "aggregator")

#: A rule for each class: a list of alternatives. An alternative is a mapping of optional conditions.
Alternative = Mapping[str, Any]
Rules = Mapping[str, Sequence[Alternative]]

#: The conditions, in the order a refusal and a sentence report them.
KEYS: tuple[str, ...] = (
    "tag",
    "vendor",
    "provider",
    "model",
    "hosting",
    "max_retention_days",
    "training_use",
    "assurance",
    "region",
)

DEFAULT_RULES: Rules = {
    "public": [{}],
    "internal": [{"max_retention_days": 0}, {"hosting": ["on_premise"]}],
    "secret": [{"max_retention_days": 0, "assurance": ["contract"]}, {"hosting": ["on_premise"]}],
}


@dataclass(frozen=True)
class ModelFacts:
    """What a check reads of a catalogue entry. Every field is optional; `None` is unknown."""

    model_name: str | None = None
    vendor: str | None = None
    provider_name: str | None = None
    tags: tuple[str, ...] = ()
    retention_days: int | None = None
    training_use: bool | None = None
    hosting: str | None = None
    region: str | None = None
    assurance: str | None = None
    terms_ref: str | None = None


# --- the scale ---------------------------------------------------------------------------------------------


def is_data_class(name: object) -> bool:
    return isinstance(name, str) and name in DATA_CLASSES


def validate_class(name: object) -> str:
    """The class name, or `ValueError` naming the scale."""
    if not isinstance(name, str) or name not in DATA_CLASSES:
        raise ValueError(f"`{name}` is not a data class: one of {', '.join(DATA_CLASSES)}")
    return name


def at_least(klass: str, floor: str) -> str:
    """The higher of two classes."""
    return DATA_CLASSES[
        max(DATA_CLASSES.index(validate_class(klass)), DATA_CLASSES.index(validate_class(floor)))
    ]


def highest(classes: Iterable[str]) -> str:
    """The highest class among `classes`; `public` when there is none."""
    result = DATA_CLASSES[0]
    for klass in classes:
        result = at_least(result, klass)
    return result


# --- writing a rule ----------------------------------------------------------------------------------------


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _enum_list(where: str, value: object, allowed: tuple[str, ...]) -> list[str]:
    if not isinstance(value, list):
        return [f"{where}: a list of {', '.join(allowed)}"]
    if not value:
        return [f"{where}: the list is empty, so no model could satisfy it"]
    return [
        f"{where}: `{item}` is not one of {', '.join(allowed)}"
        for item in value
        if not isinstance(item, str) or item not in allowed
    ]


def _text(where: str, value: object, what: str = "a non-empty text") -> list[str]:
    return [] if isinstance(value, str) and value.strip() else [f"{where}: {what}"]


def _glob(where: str, value: object) -> list[str]:
    if problem := _text(where, value, "a glob on the model's name"):
        return problem
    if any(c in str(value) for c in "<>="):
        return [
            f"{where}: rules are written on facts, not on versions; "
            "a comparison (`>`, `<`, `=`) is not a glob on a name"
        ]
    return []


def _days_limit(where: str, value: object) -> list[str]:
    if not isinstance(value, int) or isinstance(value, bool):
        return [f"{where}: a number of days"]
    return [f"{where}: a number of days, 0 or more"] if value < 0 else []


def _no_training(where: str, value: object) -> list[str]:
    if value is False:
        return []
    return [f"{where}: only `false` is accepted: a rule can require that the provider does not train"]


def _regions(where: str, value: object) -> list[str]:
    if not isinstance(value, list):
        return [f"{where}: a list of regions"]
    if not value:
        return [f"{where}: the list is empty, so no model could satisfy it"]
    if any(not isinstance(item, str) or not item.strip() for item in value):
        return [f"{where}: every region is a non-empty text"]
    return []


_VALIDATORS: dict[str, Callable[[str, object], list[str]]] = {
    "tag": _text,
    "vendor": _text,
    "provider": _text,
    "model": _glob,
    "max_retention_days": _days_limit,
    "training_use": _no_training,
    "assurance": lambda where, value: _enum_list(where, value, ASSURANCES),
    "hosting": lambda where, value: _enum_list(where, value, HOSTINGS),
    "region": _regions,
}


def validate_rules(rules: object) -> list[str]:
    """Why `rules` cannot be stored: one sentence per fault, naming the class, the index of the alternative
    and the key. An empty list means the rules are valid."""
    if not isinstance(rules, Mapping):
        return ["the rules are a mapping from a data class to a list of alternatives"]
    problems: list[str] = []
    for klass, alternatives in rules.items():
        if not is_data_class(klass):
            problems.append(f"{klass}: not a data class (one of {', '.join(DATA_CLASSES)})")
            continue
        if not isinstance(alternatives, list) or not alternatives:
            problems.append(f"{klass}: a non-empty list of alternatives (`{{}}` accepts every model)")
            continue
        for index, alternative in enumerate(alternatives):
            if not isinstance(alternative, Mapping):
                problems.append(f"{klass}[{index}]: an alternative is a mapping of conditions")
                continue
            for key, value in alternative.items():
                where = f"{klass}[{index}].{key}"
                if key not in KEYS:
                    problems.append(f"{where}: unknown condition (one of {', '.join(KEYS)})")
                    continue
                problems.extend(_VALIDATORS[key](where, value))
    return problems


# --- deciding ----------------------------------------------------------------------------------------------


def _unmet_vendor(facts: ModelFacts, value: Any) -> str | None:
    if facts.vendor is None:
        return "its vendor is not known"
    return None if facts.vendor == value else f"its vendor is {facts.vendor}, not {value}"


def _unmet_provider(facts: ModelFacts, value: Any) -> str | None:
    if facts.provider_name is None:
        return "its provider is not known"
    return None if facts.provider_name == value else f"its provider is {facts.provider_name}, not {value}"


def _unmet_model(facts: ModelFacts, value: Any) -> str | None:
    if facts.model_name is None:
        return "its name is not known"
    return None if fnmatchcase(facts.model_name, value) else f"its name does not match `{value}`"


def _unmet_hosting(facts: ModelFacts, value: Any) -> str | None:
    if facts.hosting is None:
        return "it is not known where it is hosted"
    if facts.hosting in value:
        return None
    if facts.hosting == "aggregator" and "vendor" in value:
        return "the provider is an aggregator, not the vendor itself"
    where = _HOSTING_WORDS.get(facts.hosting, facts.hosting)
    return f"it is hosted {where}, not {_or_list(value, _HOSTING_WORDS)}"


def _unmet_retention(facts: ModelFacts, value: Any) -> str | None:
    if facts.retention_days is None:
        return "it is not known how long the provider keeps the prompts"
    if facts.retention_days <= value:
        return None
    kept = f"the provider keeps the prompts for {_days(facts.retention_days)}"
    return kept if value == 0 else f"{kept}, more than {_days(value)}"


def _unmet_training(facts: ModelFacts, value: Any) -> str | None:
    if facts.training_use is None:
        return "it is not known whether the provider trains on the prompts"
    return None if facts.training_use is False else "the provider trains on the prompts"


def _unmet_assurance(facts: ModelFacts, value: Any) -> str | None:
    if facts.assurance is None:
        return "no assurance on its data handling is stated"
    if facts.assurance in value:
        return None
    have = _ASSURANCE_WORDS.get(facts.assurance, facts.assurance)
    return f"its data handling is {have}, not {_or_list(value, _ASSURANCE_WORDS)}"


def _unmet_region(facts: ModelFacts, value: Any) -> str | None:
    if facts.region is None:
        return "it is not known where the prompts are processed"
    if facts.region in value:
        return None
    return f"the prompts are processed in {facts.region}, not in {_or_list(value)}"


def _unmet_tag(facts: ModelFacts, value: Any) -> str | None:
    return None if value in facts.tags else f"it does not carry the tag `{value}`"


_CHECKS: dict[str, Callable[[ModelFacts, Any], str | None]] = {
    "tag": _unmet_tag,
    "vendor": _unmet_vendor,
    "provider": _unmet_provider,
    "model": _unmet_model,
    "hosting": _unmet_hosting,
    "max_retention_days": _unmet_retention,
    "training_use": _unmet_training,
    "assurance": _unmet_assurance,
    "region": _unmet_region,
}


def _days(n: int) -> str:
    return f"{n} day" if n == 1 else f"{n} days"


_HOSTING_WORDS = {
    "on_premise": "on premises",
    "vendor": "at the vendor itself",
    "aggregator": "through an aggregator",
}
_ASSURANCE_WORDS = {"contract": "under a contract", "declared": "only declared by the provider"}


def _or_list(items: Sequence[str], words: Mapping[str, str] | None = None) -> str:
    shown = [(words or {}).get(i, i) for i in items]
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " or " + shown[-1]


def first_unmet(facts: ModelFacts, alternative: Alternative) -> str | None:
    """The first condition of the alternative the model does not meet, in words; None when all hold."""
    for key in KEYS:
        if key in alternative:
            reason = _CHECKS[key](facts, alternative[key])
            if reason is not None:
                return reason
    for key in alternative:  # a key outside the grammar can never hold
        if key not in KEYS:
            return f"it cannot be checked against `{key}`"
    return None


def satisfies(facts: ModelFacts, alternative: Alternative) -> bool:
    """True when every condition of the alternative holds. `{}` holds for any model; an unknown fact fails
    every condition that reads it."""
    return first_unmet(facts, alternative) is None


def _alternatives(rules: Rules, klass: str) -> Sequence[Alternative]:
    # A class the organisation did not write a rule for keeps the core's default.
    return rules.get(klass, DEFAULT_RULES[klass])


def allowed_classes(facts: ModelFacts, rules: Rules = DEFAULT_RULES) -> tuple[str, ...]:
    """The classes the model may serve, in scale order."""
    return tuple(k for k in DATA_CLASSES if any(satisfies(facts, alt) for alt in _alternatives(rules, k)))


def sentence(alternative: Alternative) -> str:
    """The alternative in plain words, for the console and the report."""
    if not alternative:
        return "any model"
    subject = "a model"
    if "vendor" in alternative:
        subject += f" of the vendor {alternative['vendor']}"
    if "provider" in alternative:
        subject += f" served by the provider {alternative['provider']}"
    if "tag" in alternative:
        subject += f" tagged `{alternative['tag']}`"
    if "model" in alternative:
        subject += f" whose name matches `{alternative['model']}`"
    parts: list[str] = []
    if "hosting" in alternative:
        parts.append(f"called {_or_list(alternative['hosting'], _HOSTING_WORDS)}")
    if "max_retention_days" in alternative:
        days = alternative["max_retention_days"]
        parts.append(
            "that keeps nothing after the call"
            if days == 0
            else f"that keeps the prompts at most {_days(days)}"
        )
    if "training_use" in alternative:
        parts.append("that does not train on the prompts")
    if "assurance" in alternative:
        parts.append(_or_list(alternative["assurance"], _ASSURANCE_WORDS))
    if "region" in alternative:
        parts.append(f"processing in {_or_list(alternative['region'])}")
    return ", ".join([subject, *parts])


def refusal(facts: ModelFacts, klass: str, source: str | None, rules: Rules = DEFAULT_RULES) -> str | None:
    """None when the model may serve `klass`; else one sentence naming the model, the class, the source that
    raises it and, for each alternative of the rule, what the model lacks."""
    validate_class(klass)
    alternatives = _alternatives(rules, klass)
    reasons: list[str] = []
    for alternative in alternatives:
        reason = first_unmet(facts, alternative)
        if reason is None:
            return None
        reasons.append(reason)
    name = facts.model_name or "this model"
    raised = f", which {source} brings in" if source else ""
    if len(reasons) == 1:
        lack = reasons[0]
    else:
        lack = "; ".join(f"either {r}" if i == 0 else f"or {r}" for i, r in enumerate(reasons))
    return f"the model `{name}` may not see {klass} data{raised}: {lack}."
