# SPDX-License-Identifier: Apache-2.0
"""A scriptable render checker (ADR 0005, ADR 0309 §6): the fake of `RenderChecker`.

No browser and no LibreOffice: the test or the demo queues the documents the next checks answer, and a check
with nothing queued passed. It records which revisions it was asked to open. `TRANIBOR_FAKES=1` uses the one
`current_fake_render_checker()` returns.
"""

from __future__ import annotations

from tranibor_contracts import RenderCheck
from tranibor_core.render_check import RenderJob


class FakeRenderChecker:
    def __init__(self) -> None:
        self.asked: list[RenderJob] = []
        self._answers: list[RenderCheck | None] = []

    def queue(self, *answers: RenderCheck | None) -> None:
        """The next checks' answers, in order. None plays a sandbox that posted nothing."""
        self._answers.extend(answers)

    def fail_with(self, *findings: dict[str, object]) -> None:
        """The next check fails with these findings (each a `RenderFinding` as JSON)."""
        self.queue(RenderCheck.model_validate({"status": "failed", "findings": list(findings)}))

    async def check(self, job: RenderJob) -> RenderCheck | None:
        self.asked.append(job)
        if self._answers:
            return self._answers.pop(0)
        return RenderCheck(status="passed")

    async def start(self, job: RenderJob) -> RenderCheck | None:
        """The same answer at once: a fake has no sandbox to wait for."""
        return await self.check(job)


_CURRENT: list[FakeRenderChecker] = []


def current_fake_render_checker() -> FakeRenderChecker:
    """The fake of `TRANIBOR_FAKES=1`: one, scripted by the tests and the demo."""
    if not _CURRENT:
        _CURRENT.append(FakeRenderChecker())
    return _CURRENT[0]


def reset_fake_render_checker() -> FakeRenderChecker:
    """A new one, for a test that scripts it from nothing."""
    _CURRENT.clear()
    return current_fake_render_checker()


__all__ = ["FakeRenderChecker", "current_fake_render_checker", "reset_fake_render_checker"]
