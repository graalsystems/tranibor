# SPDX-License-Identifier: Apache-2.0
"""The id of a project's tracker catch-up loop (`TrackerReconciliation`), the one place that builds it."""

from __future__ import annotations


def reconciliation_loop_id(project_slug: str, org_id: str = "") -> str:
    """`reconcile-<org id>-<slug>`; without the organisation, the id before it (`reconcile-<slug>`).

    A slug alone may name a project in several organisations (a person's personal space in each of
    two organisations): one id per slug would start one loop for both, and the second never runs.
    The old form is what loops already running carry; the worker retires them at its next start.
    """
    return f"reconcile-{org_id}-{project_slug}" if org_id else f"reconcile-{project_slug}"
