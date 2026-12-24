# SPDX-License-Identifier: Apache-2.0
"""A revision Ask wrote is opened before it is delivered, in a sandbox, never here (ADR 0309 §6, S97-04).

`check_revision` is called by `write_artifact` and `edit_artifact` once the revision is written: it marks the
revision's `checks` as `running`, hands it to the render checker outside the request's transaction, and
reads back what it showed. A page (`html`) is opened as a page; a Markdown revision whose layout is a deck,
a document or a sheet is checked as the Office file a download gives. A diagram is the platform's own page
and is not checked; neither is a work item's output.

The checker is `FakeRenderChecker` under `TRANIBOR_FAKES=1`, else `SandboxRenderChecker`: it starts the
`RenderCheck` workflow, whose worker starts one pod of the job image `render-check` in the person's own space
(ADR 0306's pattern: a pod of the platform that is no run). The pod reads what to open (`input_of`) and posts
what it showed (`settle`), both with a run token for `render-{id}` alone. A check the pod left without an
answer, or that took longer than the model may wait, is `not_checked`: the revision is delivered all the same.

What is recorded is written once, outside the revision's digest: `attempt` counts the rewrites already asked
in the same response (`turn`), so that the model writes again at most twice before the revision is delivered
with its findings.

A make (S97-08, `make_jobs`) writes its revisions from the conversation delivery, not from a model's call: it
`mark`s each one a check opens (its page, and an Office file it wrote, opened as it is), commits, and
`launch`es their sandboxes at its next pass, without waiting; `attempt` is then counted by request, from the
revision before.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import MAX_REWRITES, RenderCheck
from tranibor_core.render_check import (
    ANSWER,
    NOT_STARTED,
    ORIGIN,
    SILENT,
    RenderChecker,
    RenderJob,
    parse_render_run_id,
)

from ..config import get_settings
from ..content import headers as content_headers
from ..db.models import AgentSessionRecord, ArtifactRecord, Organization, User
from ..db.session import ALL_ORGS, outside_the_transaction, session_scope
from ..errors import ApiError, not_found
from ..logging import get_logger
from ..schemas.network import RunNetwork
from .person_artifacts import Checked, checked_revision, revision_before

logger = get_logger(__name__)

#: The revisions a check opens: a page, and the Office file a Markdown layout is downloaded as.
PAGE: Final = "html"
OFFICE: Final = frozenset({"pptx", "docx", "xlsx"})
RUNNING: Final = "running"
#: Between two looks at the revision while the sandbox works.
POLL_SECONDS: Final = 1.0


def _now() -> str:
    return datetime.now(UTC).isoformat()


def not_checked(reason: str) -> RenderCheck:
    return RenderCheck(status="not_checked", reason=reason[:300])


def _office_format(checked: Checked) -> str | None:
    from .artifact_exports import format_for

    if checked.revision.type != "markdown":
        return None
    format_ = format_for(checked.layout)
    return format_ if format_ in OFFICE else None


def _opened(checked: Checked | None) -> bool:
    """Whether a revision is one a check opens: a person's page, a Markdown revision laid out in Office, or an
    Office file a make wrote (S97-08)."""
    return checked is not None and (
        checked.revision.type in (PAGE, *OFFICE) or _office_format(checked) is not None
    )


async def checked(session: AsyncSession, row: ArtifactRecord) -> bool:
    """Whether a revision is one a check opens; a work item's output is not."""
    return _opened(await checked_revision(session, row.id))


async def _attempt(session: AsyncSession, row: ArtifactRecord, turn: int) -> int:
    """How many rewrites the findings had already asked for in this response: the revision before this one,
    when it failed in the same response, plus one; at most `MAX_REWRITES`."""
    before = await revision_before(session, row)
    said = (before.checks or {}) if before is not None else {}
    if said.get("status") != "failed" or said.get("turn") != turn:
        return 0
    return min(int(said.get("attempt") or 0) + 1, MAX_REWRITES)


async def _space(session: AsyncSession, org_id: str, user_id: str) -> str | None:
    """The person's own space: the project whose executor and network rules the check's pod takes."""
    from .spaces import space_of

    organisation = await session.get(Organization, org_id)
    user = await session.get(User, user_id)
    if organisation is None or user is None:
        return None
    return (await space_of(session, organisation, user)).id


def render_checker() -> RenderChecker:
    """The fake under `TRANIBOR_FAKES=1`, the sandbox otherwise."""
    if get_settings().fakes:
        from tranibor_adapters.fakes.render_check import current_fake_render_checker

        return current_fake_render_checker()
    return SandboxRenderChecker()


async def check_revision(
    session: AsyncSession, record: AgentSessionRecord, row: ArtifactRecord
) -> RenderCheck | None:
    """Opens a revision the model just wrote, in a sandbox, and records what it showed; None for a revision no
    check opens. A revision already checked (the same content written again) answers what it showed then."""
    if not _opened(await checked_revision(session, row.id)):
        return None
    if row.checks is not None and row.checks.get("status") != RUNNING:
        return RenderCheck.model_validate(row.checks)
    turn = int(record.responses or 0)
    attempt = await _attempt(session, row, turn)
    project_id = await _space(session, row.org_id, record.user_id)
    row.checks = {"status": RUNNING, "attempt": attempt, "turn": turn}
    await session.flush()
    answer: RenderCheck | None
    if project_id is None:
        answer = not_checked(NOT_STARTED)
    else:
        job = RenderJob(check_id=row.id, org_id=row.org_id, project_id=project_id)
        # The revision and its `running` mark are committed here, so that the pod finds them; no connection of
        # the request is held while the sandbox works.
        async with outside_the_transaction(session):
            try:
                answer = await render_checker().check(job)
            except Exception as failed:  # a checker that fails costs the check, never the revision
                logger.warning("render_check.failed", artifact=row.id, error=str(failed)[:300])
                answer = not_checked(NOT_STARTED)
    if answer is not None:
        await settle(session, row.id, answer)
    await session.refresh(row, attribute_names=["checks"])
    if (row.checks or {}).get("status") == RUNNING:
        await settle(session, row.id, not_checked(SILENT))
        await session.refresh(row, attribute_names=["checks"])
    return RenderCheck.model_validate(row.checks)


async def mark(session: AsyncSession, row: ArtifactRecord, *, attempt: int) -> bool:
    """Marks a revision a make wrote (S97-08) as `running`, without starting its sandbox: the delivery commits
    first, so that the pod finds it, and `launch` starts it at its next pass. False for a revision no check
    opens, or one already marked. `attempt` is the make's: rewrites are counted by request, not by response.
    """
    if row.checks is not None or not _opened(await checked_revision(session, row.id)):
        return False
    row.checks = {"status": RUNNING, "attempt": min(max(attempt, 0), MAX_REWRITES)}
    await session.flush()
    return True


async def launch(session: AsyncSession, row: ArtifactRecord, user_id: str) -> None:
    """Starts the sandbox of a revision `mark` marked, and returns at once; a checker that answers at once
    (the fake) is settled here, one that cannot start is `not_checked`. The pod's answer is read on the
    revision."""
    if (row.checks or {}).get("status") != RUNNING:
        return
    project_id = await _space(session, row.org_id, user_id)
    answer: RenderCheck | None
    if project_id is None:
        answer = not_checked(NOT_STARTED)
    else:
        try:
            answer = await render_checker().start(
                RenderJob(check_id=row.id, org_id=row.org_id, project_id=project_id)
            )
        except Exception as failed:  # a checker that fails costs the check, never the revision
            logger.warning("render_check.failed", artifact=row.id, error=str(failed)[:300])
            answer = not_checked(NOT_STARTED)
    if answer is not None:
        await settle(session, row.id, answer)
        await session.refresh(row, attribute_names=["checks"])


async def settle(session: AsyncSession, check_id: str, answer: RenderCheck) -> bool:
    """Writes what a revision showed, once; False when its check had ended, or never began.

    `attempt` and `turn` are the platform's, set when the check began; `checked_at` is now. `running` is not
    an answer."""
    if answer.status == RUNNING:
        return False
    found = await checked_revision(session, check_id, lock=True)
    if found is None or (found.revision.checks or {}).get("status") != RUNNING:
        return False
    row = found.revision
    began = dict(row.checks or {})
    document = answer.model_dump(mode="json", exclude_none=True)
    # "Said nothing" is what the waiter knows; the workers, who saw the pod, may have noted why (#3531).
    if answer.reason == SILENT and began.get("reason"):
        document["reason"] = began["reason"]
    document.update(attempt=began.get("attempt", 0), turn=began.get("turn"), checked_at=_now())
    if document["status"] != "not_checked":
        document.pop("reason", None)
    row.checks = RenderCheck.model_validate(document).model_dump(mode="json", exclude_none=True)
    await session.flush()
    return True


async def note_wait(session: AsyncSession, check_id: str, reason: str | None) -> None:
    """What a running check's pod waits for, or None once it no longer does: the cause `settle` records if the
    pod says nothing in its time. Nothing is written on a check that ended."""
    found = await checked_revision(session, check_id, lock=True)
    if found is None or (found.revision.checks or {}).get("status") != RUNNING:
        return
    began = {key: value for key, value in (found.revision.checks or {}).items() if key != "reason"}
    found.revision.checks = began if reason is None else {**began, "reason": reason[:300]}
    await session.flush()


async def running_or_gone(session: AsyncSession, run_id: str) -> Checked:
    """The revision a check's pod speaks for, while its check runs; 409 once it has ended."""
    check_id = parse_render_run_id(run_id)
    found = await checked_revision(session, check_id) if check_id else None
    if found is None:
        raise not_found("Render check", run_id)
    if (found.revision.checks or {}).get("status") != RUNNING:
        raise ApiError(409, "Check over", "this render check has ended")
    return found


async def running(session: AsyncSession, check_id: str) -> bool:
    """Whether a check still waits for its pod's answer: the orchestrator's look, which starts or waits only
    then."""
    found = await checked_revision(session, check_id)
    return found is not None and (found.revision.checks or {}).get("status") == RUNNING


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


async def input_of(session: AsyncSession, run_id: str) -> dict[str, Any]:
    """What the pod opens: a page's documents as the content host would serve them in each mode, with the
    page's headers for the sandbox's own origin and the title font's faces; or the Office file a download of
    the revision gives."""
    from ..object_store import object_store
    from . import artifact_exports, artifact_pages
    from .artifacts import content_or_conflict

    found = await running_or_gone(session, run_id)
    row = found.revision
    data = await content_or_conflict(object_store(), row)
    if row.type == PAGE:
        return {
            "page": {
                "origin": ORIGIN,
                "headers": content_headers.page_headers(ORIGIN, ORIGIN),
                "light": _b64(await artifact_pages.served(data, row.org_id, "light")),
                "dark": _b64(await artifact_pages.served(data, row.org_id, "dark")),
                # The title font's faces, which the content host serves under `/libs/theme/`.
                "fonts": {
                    path: _b64(face) for path, face in (await artifact_pages.theme_files(row.org_id)).items()
                },
            },
            "exports": [],
        }
    if row.type in OFFICE:  # a file a make wrote (S97-08): opened as it is
        return {"page": None, "exports": [{"format": row.type, "content": _b64(data)}]}
    format_ = _office_format(found)
    if format_ is None:
        raise not_found("Render check", run_id)
    exported = await artifact_exports.export(
        data.decode("utf-8"),
        row.digest,
        format_,
        title=found.title,
        accent=await artifact_exports.accent_of(session, row.org_id),
        template=await artifact_exports.template_of(session, row.org_id, format_),
    )
    return {"page": None, "exports": [{"format": format_, "content": _b64(exported)}]}


async def network(session: AsyncSession, run_id: str) -> RunNetwork:
    """None: a check's pod reaches the platform's internal API and nothing else, its browser not even that."""
    row = (await running_or_gone(session, run_id)).revision
    organisation = await session.get(Organization, row.org_id)
    if organisation is None:
        raise not_found("Render check", run_id)
    return RunNetwork(
        run_id=run_id,
        allow=[],
        deny=[],
        implied=[],
        builtin_web_tools=False,
        listed=True,
        org=organisation.slug,
        project=f"render-check-{row.id}",
    )


class SandboxRenderChecker:
    """The check in a pod of the platform: the `RenderCheck` workflow is started, and the revision is read
    again until its pod answered or the model's wait is over. The pod's answer is on the revision."""

    async def start(self, job: RenderJob) -> RenderCheck | None:
        """Starts the `RenderCheck` workflow, once per revision; its pod posts what it showed on it."""
        from tranibor_core.temporal_connection import organisation_scope

        from ..temporal import get_temporal, render_check_id

        payload = {"check_id": job.check_id, "org_id": job.org_id, "project_id": job.project_id}
        with organisation_scope(job.org_id):
            await get_temporal().start_render_check(render_check_id(job.check_id), payload)
        return None

    async def check(self, job: RenderJob) -> RenderCheck | None:
        await self.start(job)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + ANSWER.total_seconds()
        while loop.time() < deadline:
            await asyncio.sleep(POLL_SECONDS)
            async with session_scope(orgs=ALL_ORGS) as session:
                if not await running(session, job.check_id):
                    return None
        return not_checked(SILENT)


__all__ = [
    "SandboxRenderChecker",
    "check_revision",
    "checked",
    "input_of",
    "launch",
    "mark",
    "network",
    "not_checked",
    "note_wait",
    "render_checker",
    "running",
    "running_or_gone",
    "settle",
]
