# SPDX-License-Identifier: Apache-2.0
"""What is set for a project, as its steps read it (S112-75, ADR 0393).

The values are `provision_state.inputs`, the ones the project's template declares and no other. They are read
when a step needs them, in an activity or a request, never carried in a workflow's state. A value a partner
or a customer typed is data wherever it goes.

No secret is among them: an input of type `secret-ref` is left out, and so is a setting an app's installed
version marks as secret. When that version cannot be read, nothing is given: nobody could tell which are.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins.apps import secret_properties

from ..db.models import AppInstallation, Project
from ..errors import ApiError
from ..logging import get_logger
from . import confidential
from .plugin_files import app_at
from .templates import template_manifest

log = get_logger("tranibor.step_settings")

#: A template's input of this type names a secret: never given to a step.
_SECRET_TYPE = "secret-ref"  # noqa: S105 - the name of a type


async def settings_for_steps(session: AsyncSession, project: Project) -> dict[str, Any]:
    """The settings of `project`, by name, in the order its template declares them; empty when it declares
    none, or nothing is set."""
    given = (project.provision_state or {}).get("inputs") or {}
    if not given or not project.template_ref:
        return {}
    try:
        manifest, _ = await template_manifest(session, project.template_ref, project.org_id)
    except ApiError as gone:  # the template left: what it declared is not known
        log.warning("step_settings.no_template", project=project.slug, reason=str(gone)[:200])
        return {}
    names = [
        str(declared.get("name"))
        for declared in manifest.get("inputs") or []
        if isinstance(declared, dict) and declared.get("type") != _SECRET_TYPE
    ]
    names = [name for name in names if given.get(name) not in (None, "")]
    if not names:
        return {}
    installed = (
        await session.execute(
            select(AppInstallation)
            .where(AppInstallation.project_id == project.id)
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).scalars()
    hidden: set[str] = set()
    for row in installed:
        files = await app_at(session, row.org_id, row.plugin_digest, row.app_name)
        if files is None:
            return {}
        hidden |= secret_properties(files.document.get("settings") or {})
    return {name: given[name] for name in names if name not in hidden}
