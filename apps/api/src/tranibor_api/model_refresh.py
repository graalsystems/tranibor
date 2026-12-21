# SPDX-License-Identifier: Apache-2.0
"""The daily refresh of the model catalogues (ADR 0350 §7, S106-08).

    python -m tranibor_api.model_refresh

For each organisation, re-reads the models of the deployment's gateway and of the declared providers an
administrator already synced, and records what was added, what is gone and what was repriced. It **enables
nothing**: a new model of a provider arrives disabled, and what an administrator decided on a row is kept.
A provider nobody synced is not read.

Prints one JSON line per item and a last line with the counts. Exits 1 when at least one item failed (after
having tried them all), 0 otherwise: a skipped item is not a failure.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from .config import get_settings
from .db.session import session_scope
from .logging import configure_logging
from .services.model_refresh import refresh_catalogues


async def _main() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    async with session_scope(orgs="*") as session:
        items: list[dict[str, Any]] = await refresh_catalogues(session)
    failed = sum(1 for item in items if "error" in item)
    skipped = sum(1 for item in items if "skipped" in item)
    for item in items:
        print(json.dumps(item, sort_keys=True))
    print(
        json.dumps(
            {
                "items": len(items),
                "failed": failed,
                "skipped": skipped,
                "refreshed": len(items) - failed - skipped,
            },
            sort_keys=True,
        )
    )
    return 1 if failed else 0


def main() -> int:
    return asyncio.run(_main())


if __name__ == "__main__":
    sys.exit(main())
