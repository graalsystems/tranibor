# SPDX-License-Identifier: Apache-2.0
"""Every kind of object `@` names (ADR 0362 §8), in the contract's order: `KINDS[kind]` is the `KIND` of the
module of that name. A kind without its module does not start."""

from __future__ import annotations

from importlib import import_module
from typing import get_args

from ...schemas.agent_sessions import MentionKind
from .base import NamedKind

KINDS: dict[str, NamedKind] = {
    name: import_module(f".{name}", __package__).KIND for name in get_args(MentionKind)
}
