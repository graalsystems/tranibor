# SPDX-License-Identifier: Apache-2.0
"""Every kind of object `@` names (ADR 0362 §8), in the contract's order: `KINDS[kind]` is the `KIND` of the
module of that name. A kind with no module yet is absent."""

from __future__ import annotations

from importlib import import_module
from typing import get_args

from ...schemas.agent_sessions import MentionKind
from .base import NamedKind


def _load() -> dict[str, NamedKind]:
    found: dict[str, NamedKind] = {}
    for name in get_args(MentionKind):
        try:
            module = import_module(f".{name}", __package__)
        except ModuleNotFoundError as missing:
            if missing.name != f"{__package__}.{name}":
                raise
            continue
        found[name] = module.KIND
    return found


KINDS: dict[str, NamedKind] = _load()
