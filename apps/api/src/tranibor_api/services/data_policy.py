# SPDX-License-Identifier: Apache-2.0
"""An organisation's data policy (ADR 0351): its mode, the class of a source that declares none, and for each
class the rule that says which models may see it. It lives in `Organization.settings["data_policy"]`; an
organisation that never wrote one has `off` and the core's default rules."""

from __future__ import annotations

import copy
from typing import Any

from tranibor_core.data_classes import (
    DATA_CLASSES,
    DEFAULT_CLASS,
    DEFAULT_RULES,
    validate_class,
    validate_rules,
)

from ..db.models import Organization

MODES: tuple[str, ...] = ("off", "report", "enforce")
DEFAULT_MODE = "off"


def default_rules() -> dict[str, list[dict[str, Any]]]:
    """The core's default rules as plain JSON, a fresh copy each time."""
    return {klass: [dict(alt) for alt in DEFAULT_RULES[klass]] for klass in DATA_CLASSES}


def load_policy(organisation: Organization) -> dict[str, Any]:
    """`{"mode", "default_class", "rules"}`: what the organisation stored, with the defaults for what it
    did not (no policy at all, or a stored one that lacks a class)."""
    stored = (organisation.settings or {}).get("data_policy") or {}
    stored_rules = stored.get("rules") or {}
    rules = default_rules()
    for klass in DATA_CLASSES:
        if klass in stored_rules:
            rules[klass] = copy.deepcopy(stored_rules[klass])
    return {
        "mode": stored.get("mode", DEFAULT_MODE),
        "default_class": stored.get("default_class", DEFAULT_CLASS),
        "rules": rules,
    }


def save_policy(organisation: Organization, policy: dict[str, Any]) -> None:
    """Store the policy whole. Reassigns the JSON: an in-place edit of a JSON column is not seen."""
    organisation.settings = {
        **(organisation.settings or {}),
        "data_policy": {
            "mode": policy["mode"],
            "default_class": policy["default_class"],
            "rules": copy.deepcopy(policy["rules"]),
        },
    }


def problems(policy: dict[str, Any]) -> list[str]:
    """Why a policy cannot be stored: one sentence per fault; empty when it can."""
    found: list[str] = []
    if policy.get("mode") not in MODES:
        found.append(f"mode: `{policy.get('mode')}` is not one of {', '.join(MODES)}")
    try:
        validate_class(policy.get("default_class"))
    except ValueError as error:
        found.append(f"default_class: {error}")
    rules = policy.get("rules")
    if isinstance(rules, dict):
        found.extend(
            f"{klass}: missing; every class needs a rule" for klass in DATA_CLASSES if klass not in rules
        )
    found.extend(validate_rules(rules))
    return found
