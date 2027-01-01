# SPDX-License-Identifier: Apache-2.0
"""Project settings the contract declares before anything honours them: refused rather than ignored
(ADR 0001). The story that serves one removes its refusal."""

from __future__ import annotations

from tranibor_contracts import ProjectConfig

from ..errors import unprocessable


def refuse_unserved(config: ProjectConfig) -> None:
    if any(trigger.when_open == "append" for trigger in config.triggers):
        raise unprocessable("`triggers.when_open: append` is not served yet (S112-64)")
    if any(schedule.time_zone is not None for schedule in config.schedules):
        raise unprocessable("`schedules.time_zone` is not served yet (S112-28)")
