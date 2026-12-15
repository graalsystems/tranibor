# SPDX-License-Identifier: Apache-2.0
"""Installed plugins (ADR 0093): the DTOs of `/orgs/{org}/plugins`, as the contract declares them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto

PLUGIN_NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"


class PluginContents(Dto):
    agents: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    templates: list[str] = Field(default_factory=list)
    evals: list[str] = Field(default_factory=list)
    procedures: list[str] = Field(default_factory=list)
    servers: list[str] = Field(default_factory=list)


class InstalledPlugin(Dto):
    name: str
    version: str
    source: str
    digest: str
    publisher: str
    license: str
    description: str
    default: bool
    contents: PluginContents
    installed_by: str | None
    installed_at: datetime
    latest: str | None


class PluginList(Dto):
    items: list[InstalledPlugin]


class PluginInstall(Dto):
    source: str = Field(pattern=PLUGIN_NAME)
    name: str = Field(pattern=PLUGIN_NAME)
    version: str = Field(min_length=1, max_length=128)


class PluginUpgrade(Dto):
    version: str | None = Field(default=None, min_length=1, max_length=128)


class PluginHeldAgent(Dto):
    """An agent whose new revision is saved and not in production: its conversation suites refuse it."""

    agent: str
    version: int
    reason: str


class PluginUpgradeResult(Dto):
    plugin: InstalledPlugin
    previous_version: str
    offered: list[str]
    held: list[PluginHeldAgent]


class PluginInstallPending(Dto):
    """The 202 of an install or upgrade that waits for a second administrator (ADR 0050)."""

    status: Literal["pending_approval"] = "pending_approval"
    approval_id: str
    reason: str


class PluginApprovalDto(Dto):
    id: str
    action: Literal["install", "upgrade"]
    source: str
    name: str
    version: str
    digest: str
    reason: str
    default: bool
    requested_by: str | None
    status: Literal["pending", "approved"]
    decided_by: str | None
    created_at: datetime
    decided_at: datetime | None


class PluginApprovalList(Dto):
    items: list[PluginApprovalDto]


class PluginKept(Dto):
    agents: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


class PluginUninstallResult(Dto):
    """What an uninstall removed and what it kept as the organisation's own (ADR 0040, ADR 0093)."""

    name: str
    version: str
    removed: PluginKept
    kept: PluginKept


class PluginServerInstanceCreate(Dto):
    """`POST /orgs/{org}/plugins/{name}/servers/{server}/instances` (ADR 0224 §3)."""

    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,47}$")


class PluginServerInstance(Dto):
    """One instance of a plugin's server: an organisation connector, and its state for the console."""

    name: str
    server: str
    default: bool
    state: Literal["unconfigured", "starting", "ready", "failing"]
    status: str
    last_error: str | None


class PluginServerInstanceList(Dto):
    items: list[PluginServerInstance]


class PluginProfileTool(Dto):
    name: str
    access: str
    description: str | None = None


class PluginProfileImplementation(Dto):
    """A server that says it implements the profile, with the instances the organisation runs of it."""

    plugin: str
    server: str
    instances: list[PluginServerInstance]


class PluginProfile(Dto):
    """A profile an installed plugin declares (ADR 0224): its contract of tools and who implements it."""

    name: str
    plugin: str
    profile: str
    version: int
    description: str
    tools: list[PluginProfileTool]
    implementations: list[PluginProfileImplementation]


class PluginProfileList(Dto):
    items: list[PluginProfile]
