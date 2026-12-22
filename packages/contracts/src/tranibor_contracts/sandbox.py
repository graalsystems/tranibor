# SPDX-License-Identifier: Apache-2.0
"""The services a step's sandbox may start beside it (ADR 0312 §2): what a project's configuration and a
workflow's agent actor may declare. Apart from both, which import it.
"""

from __future__ import annotations

#: A service of the platform's catalogue and its version (ADR 0312 §2): what a project's steps, or one step,
#: may ask to be started beside them. The catalogue holds PostgreSQL 13 to 18 (a major version) and a headless
#: Chromium from Playwright 1.50 on (Playwright's release, amendment of 2026-12-22;
#: `tranibor_core.sandbox_services`).
SANDBOX_SERVICE_PATTERN = r"^(postgres:(1[3-8])|playwright:1\.(5[0-9]|[6-9][0-9])\.(0|[1-9][0-9]?))$"


def one_version_per_service(services: list[str] | None) -> list[str] | None:
    """`ValueError` when a declaration names a service twice: one version per service."""
    if services is not None:
        names = [service.split(":", 1)[0] for service in services]
        if len(names) != len(set(names)):
            raise ValueError("sandbox.services: one version per service")
    return services
