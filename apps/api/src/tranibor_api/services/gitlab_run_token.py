# SPDX-License-Identifier: Apache-2.0
"""A GitLab run's git token: a project access token minted for the run, revoked when it ends (#1289).

`POST /internal/runs/{id}/git-token` minted GitHub installation tokens only, so a run on a GitLab repository
cloned without a credential and could not push. When the run's repository is the project of the project's
GitLab `scm` connector (same instance, same project path), the connector's adapter mints the token
(`mint_token`, `write_repository` only, expiring the next day: GitLab counts in days) and names it after the
run. The run's journal gets a `credential.git_token_minted` line saying which connector minted it, never the
token, and the orchestrator revokes it when the run ends (`activities/run_key.py`).

A repository that is not the connector's gets no token, as before: the connector's own credential
(Maintainer, `api`) never leaves the platform, and no token opens a repository the project did not
declare.

The GitLab `scm` type is the `software-delivery` plugin's (ADR 0181, round D). A deployment without its
extension keeps the connectors stored before, but has no adapter to mint with: the run gets no token, as on
any forge the platform cannot mint for, rather than a 500 from the adapter registry.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import spec_of
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.tracker.gitlab_instance import normalize_base_url
from tranibor_core import utcnow
from tranibor_core.run_journal import GIT_TOKEN_MINTED

from ..db.models import Connector, Project, Run, RunEvent
from ..logging import get_logger
from ..schemas.tickets import GitToken
from .connector_health import adapter_of

logger = get_logger(__name__)

#: The project connector that mints a GitLab run's token.
SCM, GITLAB = "scm", "gitlab"
#: What the runner needs, and all it gets: clone and push its branch.
RUN_SCOPES = ["write_repository"]
TTL_S = 3600


def project_path(url: str, base_url: str | None) -> str | None:
    """`group/project` of an https clone URL on the GitLab instance at `base_url`, `None` elsewhere."""
    try:
        base = urlsplit(normalize_base_url(base_url))
    except ConfigurationError:
        return None
    run = urlsplit(url.strip())
    if run.scheme != "https" or base.scheme != "https":
        return None
    if (run.hostname or "").lower() != (base.hostname or "").lower() or run.port != base.port:
        return None
    path = run.path
    prefix = base.path.rstrip("/")
    if prefix:
        if not path.startswith(f"{prefix}/"):
            return None
        path = path.removeprefix(prefix)
    path = path.strip("/").removesuffix(".git")
    return path or None


def _serves(row: Connector, path: str) -> bool:
    """Whether the connector's project is the run's repository: its path, or a numeric id on that instance."""
    configured = str((row.config or {}).get("project") or "").strip().strip("/")
    return configured.isdigit() or configured.lower() == path.lower()


async def gitlab_run_token(session: AsyncSession, run: Run, project: Project, url: str) -> GitToken | None:
    """The run's GitLab token, or `None` when no GitLab connector of the project serves its repository, or
    when this deployment has no GitLab adapter (the `software-delivery` plugin's extension not installed)."""
    if spec_of(SCM, GITLAB) is None:
        return None
    rows = (
        (
            await session.execute(
                select(Connector).where(
                    Connector.project_id == project.id, Connector.kind == SCM, Connector.type == GITLAB
                )
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        path = project_path(url, (row.config or {}).get("base_url"))
        if path is None or not _serves(row, path):
            continue
        scm = await adapter_of(session, project, row, dict(row.config or {}))
        token = await scm.mint_token(path, TTL_S, RUN_SCOPES, run_id=run.id)
        await _journal(session, run.id, {"forge": GITLAB, "repository": path, "connector_id": row.id})
        logger.info("git token minted", run_id=run.id, forge=GITLAB, repository=path)
        return GitToken(token=str(token), repository=path)
    return None


async def _journal(session: AsyncSession, run_id: str, payload: dict[str, Any]) -> None:
    """The platform's line, numbered below every line already there: the run numbers its own from 1."""
    lowest = (
        await session.execute(
            select(func.min(RunEvent.seq)).where(RunEvent.run_id == run_id, RunEvent.seq < 0)
        )
    ).scalar()
    session.add(
        RunEvent(run_id=run_id, seq=int(lowest or 0) - 1, type=GIT_TOKEN_MINTED, payload=payload, ts=utcnow())
    )
