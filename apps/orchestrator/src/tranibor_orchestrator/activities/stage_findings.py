# SPDX-License-Identifier: Apache-2.0
"""The finding types a stage is told it may file (ADR 0217, amendment of 2026-12-20).

Helpers of `stage`; none of them is a Temporal activity.
"""

from __future__ import annotations

from typing import Any

import structlog
from tranibor_contracts import FindingTypeOffer
from tranibor_core.finding_types import offered

from .base import work_item_workflow

logger = structlog.get_logger(__name__)


async def offered_finding_types(session: Any, item: Any) -> list[FindingTypeOffer]:
    """What `allowed` gives for the work item's workflow, when that workflow declares types of its own;
    empty otherwise, and the stage input is then what it was before the field. A workflow that cannot be
    read costs the step nothing: it is told no type, and `report_finding` offers its default list (the
    API still judges what is filed)."""
    try:
        workflow = await work_item_workflow(session, item)
    except Exception:
        logger.exception("finding types not told: the workflow could not be read", work_item=item.tracker_key)
        return []
    return offered(workflow)


__all__ = ["offered_finding_types"]
