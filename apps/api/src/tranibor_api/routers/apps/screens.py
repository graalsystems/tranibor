# SPDX-License-Identifier: Apache-2.0
"""What a person of an app reads: `getMyApp`, `readAppScreen`, `readAppBlock`, `readAppItem`,
`readAppItemFile` (S112-25)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
