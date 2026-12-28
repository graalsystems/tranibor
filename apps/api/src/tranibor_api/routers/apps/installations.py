# SPDX-License-Identifier: Apache-2.0
"""An organisation's customers, for its administrator: `listInstallableApps` and the operations of
`/orgs/{org}/apps` and `/orgs/{org}/apps/{app}` (S112-24)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
