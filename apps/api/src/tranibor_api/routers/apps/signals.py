# SPDX-License-Identifier: Apache-2.0
"""What tells an open app that something changed: `streamAppEvents` and the three operations of
`/me/apps/{org}/{app}/push-subscriptions` (S112-27)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
