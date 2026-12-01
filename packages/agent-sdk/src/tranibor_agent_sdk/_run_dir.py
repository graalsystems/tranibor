# SPDX-License-Identifier: Apache-2.0
"""Where the runner keeps the step's files in the workspace: `.tranibor/` (ADR 0226, R9a).

The SDK reads and writes there only, and writes the result with `tranibor/StageResult/v1`. The former
`.choregos/` and `choregos/StageResult/v1`, which a runner before 0.30.0 required, were dropped in 0.32.0:
a runner of 0.32.0 reads neither, and an agent of this SDK needs a runner of 0.30.0 or later.
"""

from __future__ import annotations

from pathlib import Path

from tranibor_contracts.wire import RUN_DIRECTORY, schema_id


def run_directory(workspace: Path) -> Path:
    """`<workspace>/.tranibor`."""
    return workspace / RUN_DIRECTORY


#: The result's `schema`.
RESULT_SCHEMA = schema_id("StageResult")
