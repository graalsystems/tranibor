# SPDX-License-Identifier: Apache-2.0
"""An MCP server's own interface in a discussion (ADR 0353): the DTOs of `…/interfaces/{id}`."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field

from .base import Dto
from .conversation_actions import ConversationAction


class ConversationInterfaceOpened(Dto):
    """Where the console frames the interface, and what it feeds it: never kept, asked for at each opening."""

    url: str
    expires_at: datetime
    #: The tool that was called, as MCP describes it: `name`, `title`, `description`, `inputSchema`.
    tool: dict[str, Any]
    arguments: dict[str, Any]
    #: The `CallToolResult`, whole, its secrets masked.
    result: dict[str, Any]
    #: The domains its server asks for that no administrator approved: the interface does not reach them.
    missing_domains: list[str] = Field(default_factory=list)
    #: The ones it reaches.
    open_domains: list[str] = Field(default_factory=list)
    #: Whether the server wants a border around it.
    border: bool = True


class ConversationInterfaceCall(Dto):
    """A `tools/call` the interface makes on its own server."""

    name: str = Field(min_length=1, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ConversationInterfaceAnswer(Dto):
    """What that call became: the server's `CallToolResult`, or the proposal the person decides (a write)."""

    result: dict[str, Any] | None = None
    action: ConversationAction | None = None
