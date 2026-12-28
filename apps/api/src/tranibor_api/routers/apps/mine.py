# SPDX-License-Identifier: Apache-2.0
"""The person's own sessions in an app: `endMyAppSession` and `signOutOfApp` (S112-22), and `readMyAppAccount`
(S112-45)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
