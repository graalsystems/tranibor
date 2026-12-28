# SPDX-License-Identifier: Apache-2.0
"""A person's phone: `registerMyAppDevice` and `reportPhoneEvents` (S112-51), `claimPhoneMessages` and
`reportPhoneMessage` (S112-52)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
