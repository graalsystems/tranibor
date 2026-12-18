# SPDX-License-Identifier: Apache-2.0
"""The render check (ADR 0309 §6, S97-04): what the API, the workers and the runner share.

A revision a model wrote is opened before it is delivered, never in the API's process: by a pod of the
platform, which is no run (ADR 0306's pattern). The API records the check on the revision (`checks`,
`running`) and starts its workflow; the worker starts one pod of the job image `render-check` (built FROM the
release's runner, ADR 0202's pattern) under the person's own space's executor, runtime class and an empty
network; the pod speaks as `render-{id}` with a run token for that name alone, fetches what to open, runs the
checker and posts what it showed. The model is told the findings, and writes again at most `MAX_REWRITES`
times in one response; then the revision is delivered with its findings.

`RenderChecker` is the seam: `FakeRenderChecker` (`tranibor_adapters.fakes.render_check`) under
`TRANIBOR_FAKES=1`, the API's sandbox checker otherwise.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final, Protocol, runtime_checkable

from tranibor_contracts import MAX_REWRITES, RenderCheck

#: The runner's command in the pod (`tranibor-runner render-check`).
CHECK_COMMAND: Final = "render-check"
#: The name of the job image in `TRANIBOR_JOB_IMAGES`: without it nothing is checked, and the revision says so
#: (`NO_CHECKER`).
JOB_IMAGE: Final = "render-check"
#: The checker program the runner starts in that image (`packages/render-check`).
CHECKER: Final = "tranibor-render-check"
#: A check's pod speaks as `render-{id}`, `{id}` being the revision's own id.
RUN_PREFIX: Final = "render-"
#: How long the pod may take, from its start to its answer: a browser and four renders, or LibreOffice.
WAIT: Final = timedelta(minutes=3)
#: How long the workflow may wait for a worker, beyond which the check is over.
LOST: Final = timedelta(minutes=5)
#: How long the API waits, in the model's tool call, before it delivers the revision as not checked.
ANSWER: Final = timedelta(minutes=2)
#: The origin a page is served from in the sandbox: it names no host of the platform, and resolves nowhere.
ORIGIN: Final = "https://content.render-check.invalid"
#: What `not_checked` says, by cause.
NO_CHECKER: Final = "this deployment has no render checker (`TRANIBOR_JOB_IMAGES` names no `render-check`)"
SILENT: Final = "the sandbox said nothing in its time"
NOT_STARTED: Final = "the sandbox could not be started"
#: The findings the model is told, at most: the rest it reads in the count.
TOLD: Final = 12


def render_run_id(check_id: str) -> str:
    return f"{RUN_PREFIX}{check_id}"


def parse_render_run_id(run_id: str | None) -> str | None:
    """The revision's id a check's pod speaks for, or None for any other name."""
    if not run_id or not run_id.startswith(RUN_PREFIX):
        return None
    check_id = run_id.removeprefix(RUN_PREFIX)
    return check_id if check_id and len(check_id) <= 64 and check_id.replace("-", "").isalnum() else None


@dataclass(frozen=True)
class RenderJob:
    """One revision to open: its id, its organisation, and the space whose executor and network rules
    apply."""

    check_id: str
    org_id: str
    project_id: str


@runtime_checkable
class RenderChecker(Protocol):
    """Opens a revision in a sandbox. A document when the checker has it at once (the fake); None when the
    sandbox posted it on the revision itself, where the caller reads it."""

    async def check(self, job: RenderJob) -> RenderCheck | None:
        """Opens it and waits, at most `ANSWER`, for what it showed: a tool's call that the model waits on."""
        ...

    async def start(self, job: RenderJob) -> RenderCheck | None:
        """Begins the check and returns at once (a make's delivery, S97-08, which reads the revision later): a
        document when the checker has it at once, None when the sandbox will post it on the revision."""
        ...


def _where(finding: object) -> str:
    parts = []
    for name in ("mode", "width", "format", "slide"):
        value = getattr(finding, name, None)
        if value is not None:
            parts.append(
                f"slide {value}" if name == "slide" else (f"{value} px" if name == "width" else str(value))
            )
    target = getattr(finding, "target", None)
    if target:
        parts.append(f"on {target}")
    return f" ({', '.join(parts)})" if parts else ""


def for_the_model(check: RenderCheck) -> str:
    """What the model reads after its write: nothing when it passed, the findings and what to do otherwise."""
    if check.status == "passed":
        return "It was opened before delivery and showed nothing wrong."
    if check.status == "not_checked":
        return f"It was not opened before delivery ({check.reason or 'no reason given'})."
    if check.status == "running":
        return "Its check before delivery has not answered yet: it is delivered as it is."
    lines = [f"- {f.kind}: {f.message}{_where(f)}" for f in check.findings[:TOLD]]
    if len(check.findings) > TOLD:
        lines.append(f"- and {len(check.findings) - TOLD} more")
    said = "\n".join(lines)
    left = MAX_REWRITES - check.attempt
    if left > 0:
        return (
            "It was opened before delivery, in light and dark mode at a desktop and a phone width, and "
            f"showed {len(check.findings)} finding(s):\n{said}\nCorrect them with edit_artifact or "
            f"write_artifact (you may write it again {left} more time(s) for this); the person sees these "
            "findings too."
        )
    return (
        f"It was opened before delivery and still showed {len(check.findings)} finding(s):\n{said}\nIt is "
        "delivered with them, as they are shown to the person. Do not write it again for them now: tell the "
        "person in a sentence what is still wrong."
    )


__all__ = [
    "ANSWER",
    "CHECKER",
    "CHECK_COMMAND",
    "JOB_IMAGE",
    "LOST",
    "NOT_STARTED",
    "NO_CHECKER",
    "ORIGIN",
    "RUN_PREFIX",
    "SILENT",
    "WAIT",
    "RenderChecker",
    "RenderJob",
    "for_the_model",
    "parse_render_run_id",
    "render_run_id",
]
