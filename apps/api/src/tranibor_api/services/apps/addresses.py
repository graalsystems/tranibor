# SPDX-License-Identifier: Apache-2.0
"""The public address of a page of an app (S112-67, ADR 0175, ADR 0396).

The organisation's verified host when it has one (`tenant_host.declare_org_host_resolver`, kept only if the
forward resolver gives the organisation back), else the instance's own address. For what leaves the platform:
an invitation's link, mailed, shown or drawn as a QR code.

What a browser resolves against the page it is on stays a path and is not built here: the manifest's
`start_url` and `scope` (they must be of the manifest's own origin) and the address a push notification opens
(the origin the subscription and the session's cookie are on). The cookie names no `Domain`: it is its
host's alone."""

from __future__ import annotations

from ...config import Settings
from ...tenant_host import org_base_url


async def app_url(org: str, app: str, page: str = "", settings: Settings | None = None) -> str:
    return f"{await org_base_url(org, settings)}/a/{org}/{app}/{page}"
