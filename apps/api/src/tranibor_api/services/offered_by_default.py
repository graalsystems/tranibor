# SPDX-License-Identifier: Apache-2.0
"""A work item its project's rule offered to someone who has not accepted it (ADR 0403).

They were named by a rule and did nothing on it. So the item is still free to take, they are not excluded from
approving what it proposes (ADR 0247 §10), and a notice goes to whoever started the work before them.
"""

from __future__ import annotations

from typing import Final

from sqlalchemy import and_

from ..db.models import WorkItem

#: The source of a holder the project's rule named (`RESPONSIBLE_SOURCES`).
SOURCE: Final = "default"
#: The clause on `work_items`; `only_by_default` says the same of a row already read.
ONLY_BY_DEFAULT: Final = and_(WorkItem.responsible_state == "offered", WorkItem.responsible_source == SOURCE)


def only_by_default(item: WorkItem) -> bool:
    return item.responsible_state == "offered" and item.responsible_source == SOURCE
