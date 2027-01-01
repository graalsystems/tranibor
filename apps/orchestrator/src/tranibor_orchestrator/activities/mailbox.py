# SPDX-License-Identifier: Apache-2.0
"""The mail pass of a project's reconciliation loop (S112-63). What it does is `services/mail_requests.py`."""

from __future__ import annotations

from typing import Any

from temporalio import activity

from .base import db, project_bundle, project_key, read_mail


@activity.defn(name="poll_mailboxes")
async def poll_mailboxes(payload: dict[str, Any]) -> dict[str, Any]:
    """Read each mailbox a trigger of the project is bound to, since its cursor."""
    async with db() as session:
        project_id = (await project_bundle(session, await project_key(session, payload))).project.id
    return await read_mail(project_id)
