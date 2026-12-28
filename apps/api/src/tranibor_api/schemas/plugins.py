# SPDX-License-Identifier: Apache-2.0
"""Installed plugins (ADR 0093): the DTOs of `/orgs/{org}/plugins`, as the contract declares them."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto, absent

PLUGIN_NAME = r"^[a-z0-9][a-z0-9-]{0,62}$"


class PluginContents(Dto):
    agents: list[str] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    templates: list[str] = Field(default_factory=list)
    evals: list[str] = Field(default_factory=list)
    procedures: list[str] = Field(default_factory=list)
    servers: list[str] = Field(default_factory=list)
    apps: list[str] = Field(default_factory=list)


class PluginRef(Dto):
    """A plugin at a version: what an install or upgrade installed beside the plugin asked for (S102-20)."""

    name: str
    version: str


class PluginGateReason(Dto):
    """One reason a second administrator must approve, structured so the console says it in its language."""

    kind: Literal["server", "skill_risk", "git_source", "app_page", "other"]
    name: str
    detail: str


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
    #: on the answer of an install only: the plugins it requires that the same gesture installed first
    also_installed: list[PluginRef] | None = Field(default=None, exclude_if=absent)


class PluginList(Dto):
    items: list[InstalledPlugin]


class PluginInstall(Dto):
    source: str = Field(pattern=PLUGIN_NAME)
    name: str = Field(pattern=PLUGIN_NAME)
    version: str = Field(min_length=1, max_length=128)
    #: install the plugins it requires that the organisation lacks, from the same source, first (S102-20)
    with_required: bool = False


class PluginUpgrade(Dto):
    version: str | None = Field(default=None, min_length=1, max_length=128)
    with_required: bool = False
    #: The house assistant `ask` only (ADR 0352): `true` holds the version the organisation is on after this
    #: upgrade, so the core no longer moves it; `false` releases the hold. Absent: no change to the hold.
    hold: bool | None = None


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
    also_installed: list[PluginRef] | None = Field(default=None, exclude_if=absent)


class PluginInstallPending(Dto):
    """The 202 of an install or upgrade that waits for a second administrator (ADR 0050)."""

    status: Literal["pending_approval"] = "pending_approval"
    approval_id: str
    reason: str
    reasons: list[PluginGateReason] | None = Field(default=None, exclude_if=absent)
    also_installed: list[PluginRef] | None = Field(default=None, exclude_if=absent)


class PluginApprovalDto(Dto):
    id: str
    action: Literal["install", "upgrade"]
    source: str
    name: str
    version: str
    digest: str
    reason: str
    reasons: list[PluginGateReason] | None = Field(default=None, exclude_if=absent)
    default: bool
    requested_by: str | None
    status: Literal["pending", "approved"]
    decided_by: str | None
    created_at: datetime
    decided_at: datetime | None


class PluginApprovalList(Dto):
    items: list[PluginApprovalDto]
    #: What lets the caller approve a request they made themselves (ADR 0050, ADR 0322); `None` when another
    #: administrator approves it.
    approve_own: Literal["deployment", "sole_admin"] | None = None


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
    #: A project id: the instance is reserved to it, born `selected_projects`, nothing turned on (ADR 0393).
    exclusive_project: str | None = None
    #: The connector name the reserved project's workflows use for it; only with `exclusive_project`.
    serves_as: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,47}$")
    #: Absent: `selected_projects`, a named instance is born closed.
    availability: Literal["all_projects", "selected_projects"] | None = None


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
