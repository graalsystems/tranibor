# SPDX-License-Identifier: Apache-2.0
"""Who reads a person's artifact: the one function every door goes through (S95-02, ADR 0295 §8).

A person's output (`ArtifactHead`) is its owner's alone: not another member's, and not an administrator's,
whatever their role (§3). Every route and every listing that serves a head, its revisions or their bytes
asks `readable` first, through `services.person_artifacts`; `tests/architecture/
test_person_artifacts_are_read_through_one_function.py` fails for a module that reads them another way.

Sharing by grant (§7, story S95-06) widens this function and nothing else: a route never decides alone.
"""

from __future__ import annotations

from ..db.models import ArtifactHead
from ..rbac import Principal


def readable(principal: Principal, head: ArtifactHead) -> bool:
    """Whether `principal` reads `head`: today its owner, and no one else."""
    return bool(principal.user_id) and head.owner_user_id == principal.user_id
