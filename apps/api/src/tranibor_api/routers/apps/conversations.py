# SPDX-License-Identifier: Apache-2.0
"""The assistant in an app: `startAppConversation`, `readAppConversation`, `sendAppMessage` (S112-46)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
