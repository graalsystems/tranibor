# SPDX-License-Identifier: Apache-2.0
"""Who opens one customer's app: `listAppPeople`, `inviteToApp`, `revokeAppInvitation`, `removeAppPerson`
(S112-23)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
