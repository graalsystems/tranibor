# SPDX-License-Identifier: Apache-2.0
"""What the instance serves as files at its root: the CLI (S62-08) and the person's runner (S89-26b).

One router for `create_app`, which mounts it once; each module's own router stays what its tests import."""

from __future__ import annotations

from fastapi import APIRouter

from . import cli_downloads, outpost_downloads

router = APIRouter()
router.include_router(cli_downloads.router)
router.include_router(outpost_downloads.router)
