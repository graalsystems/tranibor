# SPDX-License-Identifier: Apache-2.0
"""Hands the REST route functions to the MCP door's administration tools (ADR 0271) and to its project and
work item tools (ADR 0311).

The tools call the routes' own functions so the rights, validation, second-administrator gate and audit stay
the routes'. Nothing outside `routers/` imports a router (ADR 0099), so this module, which is one, registers
them with the door when the application starts."""

from __future__ import annotations

from ..mcp.admin_tools import register_routes
from . import admin, org_connectors, plugins, work_item_handoff, workflows, workitems

register_routes(
    {
        "admin": admin,
        "org_connectors": org_connectors,
        "plugins": plugins,
        "work_item_handoff": work_item_handoff,
        "workflows": workflows,
        "workitems": workitems,
    }
)
