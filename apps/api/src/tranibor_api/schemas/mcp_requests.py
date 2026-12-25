# SPDX-License-Identifier: Apache-2.0
"""A member's request for an MCP server or a plugin, and an administrator's answer (ADR 0267)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from .base import Dto, PageMeta

McpRequestStatus = Literal["requested", "approved", "refused"]


def normalised_address(raw: str) -> str:
    """The https address of a server, as it is kept: a lowercase host, no credentials, no query, no fragment
    (a token may ride in either). Raises `ValueError` for anything else."""
    try:
        parts = urlsplit(raw.strip())
        host = (parts.hostname or "").lower().rstrip(".")
        port = parts.port
    except ValueError as error:
        raise ValueError("not an address") from error
    if parts.scheme != "https" or not host:
        raise ValueError("the server's address is an https address")
    if parts.username or parts.password:
        raise ValueError("the server's address carries no credentials")
    netloc = f"{host}:{port}" if port and port != 443 else host
    return f"https://{netloc}{parts.path.rstrip('/') if parts.path != '/' else ''}"


class McpRequestCreate(Dto):
    """One server (an entry of the library, or an address the library does not list), or one plugin."""

    entry_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,62}$")
    url: str | None = Field(default=None, max_length=500)
    #: a plugin one of the deployment's sources offers (S100-12)
    plugin: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    reason: str = Field(default="", max_length=500)

    @field_validator("url")
    @classmethod
    def _address(cls, value: str | None) -> str | None:
        return None if value is None else normalised_address(value)

    @model_validator(mode="after")
    def _one_target(self) -> McpRequestCreate:
        if sum(target is not None for target in (self.entry_id, self.url, self.plugin)) != 1:
            raise ValueError("name one server (an entry of the library, or an address) or one plugin")
        return self


class McpRequestDecision(Dto):
    note: str | None = Field(default=None, max_length=500)
    #: the connector the administrator made of the server, when approving after the install
    connector: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,62}$")


class McpRequest(Dto):
    id: str
    entry_id: str | None = None
    url: str | None = None
    plugin: str | None = None
    title: str
    status: McpRequestStatus
    reason: str = ""
    requested_by: str
    requested_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None
    connector: str | None = None


class McpRequestPage(Dto):
    items: list[McpRequest]
    meta: PageMeta
    #: whether the caller may approve and refuse; an administrator sees every request, a member their own
    can_decide: bool = False
