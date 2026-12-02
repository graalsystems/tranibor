# SPDX-License-Identifier: Apache-2.0
"""A call to try against the permission rules (S91-25, ADR 0257 §9)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from .base import Dto


class TriedCall(Dto):
    """What would be called, in the vocabulary of the rules: `mcp` (`target` the server, `name` the tool),
    `connector` (the type and the operation), `shell`, `read`, `write`, `egress` and `model` (`target` the
    command, the path, the host or `<provider>/<id>`)."""

    kind: Literal["mcp", "connector", "shell", "read", "write", "egress", "model"]
    target: str = Field(default="", max_length=500)
    name: str = Field(default="", max_length=200)
    arguments: dict[str, Any] | None = None


class TryRequest(Dto):
    project: str = Field(min_length=1, max_length=200)
    #: The agent and the version whose own rules are the third level; the project's two levels when left out.
    agent: str | None = Field(default=None, max_length=200)
    version: int | None = Field(default=None, ge=1)
    call: TriedCall


class LevelVerdict(Dto):
    level: Literal["ceiling", "project", "agent"]
    effect: Literal["allow", "ask", "deny"]
    #: The rule that decided at this level; empty when the level's `default` did.
    rule: str | None = None


class TryAnswer(Dto):
    effect: Literal["allow", "ask", "deny"]
    rule: str | None = None
    level: Literal["ceiling", "project", "agent"] | None = None
    #: `legacy`: the rule was compiled from a list the policy already had.
    source: Literal["rule", "default", "legacy"]
    trail: list[LevelVerdict]
    #: The answer in one sentence a person reads.
    sentence: str
