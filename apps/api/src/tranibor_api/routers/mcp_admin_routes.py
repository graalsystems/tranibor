# SPDX-License-Identifier: Apache-2.0
"""Hands the REST route functions to the MCP door's administration tools (ADR 0271) and to its project and
work item tools (ADR 0311).

The tools call the routes' own functions so the rights, validation, second-administrator gate and audit stay
the routes'. Nothing outside `routers/` imports a router (ADR 0099), so this module, which is one, registers
them with the door when the application starts."""

from __future__ import annotations

from ..mcp.admin_tools import register_routes
from . import (
    admin,
    mcp_catalogue,
    mcp_requests,
    org_connectors,
    plugin_sources,
    plugins,
    projects,
    work_item_handoff,
    work_item_responsibility,
    workflows,
    workitems,
)
from .agents import catalogue as agents_catalogue
from .agents import registry as agents_registry
from .agents import versions as agents_versions

register_routes(
    {
        "admin": admin,
        "agents_catalogue": agents_catalogue,
        "agents_registry": agents_registry,
        "agents_versions": agents_versions,
        "mcp_catalogue": mcp_catalogue,
        "mcp_requests": mcp_requests,
        "org_connectors": org_connectors,
        "plugin_sources": plugin_sources,
        "plugins": plugins,
        "projects": projects,
        "work_item_handoff": work_item_handoff,
        "work_item_responsibility": work_item_responsibility,
        "workflows": workflows,
        "workitems": workitems,
    }
)
