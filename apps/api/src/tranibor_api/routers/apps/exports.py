# SPDX-License-Identifier: Apache-2.0
"""A customer's data taken out: `exportAppCustomer`, `getAppExport`, `downloadAppExport` (S112-45)."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["apps"])
