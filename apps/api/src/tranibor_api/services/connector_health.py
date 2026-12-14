# SPDX-License-Identifier: Apache-2.0
"""The health of a project connector: one check, used wherever it must be known (S40-05).

A connector's `status` used to be computed by one route only, the *Test* button. Every save
reset it to `unknown`, so a freshly configured connector read "Unknown" until somebody pressed
a button. The check now runs when a connector is saved and when one of its secrets is set or
cleared, and still on *Test*. It is bounded in time, and a failure is recorded on the
connector, never raised: the configuration is kept and the card says why it fails.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.project_repository import (
    covered_configurations,
    needs_a_repository,
    with_project_repository,
)
from tranibor_core import utcnow

from ..config import get_settings
from ..db.models import Connector, Project
from ..deps import ProjectContext
from ..schemas import ConnectorCheck, ConnectorTestResult
from ..secret_store import resolved_configuration
from .github_app import pin_for_runtime


async def adapter_of(session: AsyncSession, project: Project, row: Connector, used: dict[str, Any]) -> Any:
    """The connector's adapter on one configuration, as a run would build it: a GitHub owner whose
    installation this organisation did not claim is refused, never discovered (ADR 0073)."""
    from tranibor_adapters import build

    from .plugin_tracker import pin_plugin_tracker

    org_id = project.org_id
    pinned = await pin_for_runtime(session, org_id, row.kind, row.type, used)
    # Secrets are RESOLVED here, in this process: a reference it cannot read is a failed
    # test that names it, not an adapter that falls back to its default value.
    config = await resolved_configuration(
        session, org_id, row.kind, row.type, pinned, row.secret_refs, row.secret_ref
    )
    return build(row.kind, row.type, await pin_plugin_tracker(session, org_id, row.kind, row.type, config))


async def _other_repositories(
    session: AsyncSession, ctx: ProjectContext, row: Connector, used: dict[str, Any], limit_s: float
) -> list[ConnectorCheck]:
    """One check per other repository of the project this connector reaches (ADR 0298): a connector that
    answers for the primary alone read "connected" while a run on another repository would fail."""
    from tranibor_core.redaction import redact

    names: list[str] = []
    tests: list[Awaitable[Any]] = []
    checks: list[ConnectorCheck] = []
    for name, config in covered_configurations(row.kind, row.type, used, ctx.project.config).items():
        try:
            tester = getattr(await adapter_of(session, ctx.project, row, config), "test", None)
        except Exception as exc:  # one repository's refusal says nothing of the others
            checks.append(ConnectorCheck(name=name, ok=False, detail=f"{name}: {redact(str(exc))[:500]}"))
            continue
        if tester is not None:
            names.append(name)
            tests.append(asyncio.wait_for(tester(), timeout=limit_s))
    for name, result in zip(names, await asyncio.gather(*tests, return_exceptions=True), strict=True):
        if isinstance(result, TimeoutError):
            checks.append(
                ConnectorCheck(
                    name=name, ok=False, detail=f"{name}: the test did not answer in {limit_s:g} s"
                )
            )
        elif isinstance(result, BaseException):
            checks.append(ConnectorCheck(name=name, ok=False, detail=f"{name}: {redact(str(result))[:500]}"))
        else:
            checks.append(ConnectorCheck(name=name, ok=bool(result.get("ok", True)), detail=name))
    return checks


async def check_connector(session: AsyncSession, ctx: ProjectContext, row: Connector) -> ConnectorTestResult:
    """Build the connector's adapter, run its `test()`, store `status`, `last_check_at`, `last_error`."""
    from tranibor_adapters import fakes_enabled
    from tranibor_adapters.errors import ConfigurationError
    from tranibor_core.redaction import redact, redact_known

    timeout = get_settings().connector_test_timeout_s
    checks: list[ConnectorCheck] = []
    try:
        used = with_project_repository(row.kind, row.type, row.config, ctx.project.config)
        if needs_a_repository(row.kind, row.type, used):
            raise ConfigurationError("no repository: neither this connector nor its project names one")
        adapter = await adapter_of(session, ctx.project, row, used)
        checks.append(ConnectorCheck(name="construction", ok=True, detail=type(adapter).__name__))
        tester = getattr(adapter, "test", None)
        if tester is not None:
            result = await asyncio.wait_for(tester(), timeout=timeout)
            checks.append(
                ConnectorCheck(
                    name="connection", ok=bool(result.get("ok", True)), detail=redact_known(str(result))
                )
            )
        else:
            checks.append(
                ConnectorCheck(
                    name="connection",
                    ok=True,
                    detail="fakes active" if fakes_enabled() else "no specific test for this type",
                )
            )
        checks += await _other_repositories(session, ctx, row, used, timeout)
    except TimeoutError:
        checks.append(
            ConnectorCheck(name="connection", ok=False, detail=f"the test did not answer in {timeout:g} s")
        )
    except Exception as exc:  # a connector error is never a 500
        checks.append(ConnectorCheck(name="connection", ok=False, detail=redact(str(exc))[:500]))

    ok = all(check.ok for check in checks)
    row.status = "ok" if ok else "error"
    row.last_check_at = utcnow()
    row.last_error = None if ok else redact("; ".join(c.detail or "" for c in checks if not c.ok))[:1000]
    return ConnectorTestResult(ok=ok, checks=checks)
