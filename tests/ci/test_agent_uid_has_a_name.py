# SPDX-License-Identifier: Apache-2.0
"""The agent's uid has a name in the runner image (LEARNING-70, #3246).

The agent's own container runs the runner image as uid 1001 in group 1000 (ADR 0146). The image only
named uid 1000, so every tool that looks its user up failed in the agent's shell: on an operator's
production instance (2026-12-17), `initdb` stopped on "could not look up effective user ID 1001", and a
project's database tests could not run there. Measured on `python:3.12-slim-bookworm` with Debian's
PostgreSQL: as uid 1001, `whoami` and `initdb` fail without the entry and succeed with it.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_adapters.executor.separate_agent import AGENT_UID, RUNNER_GID

ROOT = pathlib.Path(__file__).resolve().parents[2]
RUNNER = ROOT / "docker" / "runner.Dockerfile"
SANDBOX = ROOT / "charts" / "tranibor" / "charts" / "orchestrator" / "templates" / "sandbox.yaml"


def test_the_runner_image_names_the_agents_uid_in_the_runners_group() -> None:
    text = RUNNER.read_text(encoding="utf-8")
    found = re.search(rf"useradd --uid {AGENT_UID} --gid {RUNNER_GID}\b[^\n]* (\w+)\s*(?:\\|$)", text, re.M)
    assert found, f"no useradd names uid {AGENT_UID} in group {RUNNER_GID} in the runner image"


def test_the_chart_runs_the_agent_as_that_uid_by_default() -> None:
    default = re.search(r"\$sandbox\.agentUid \| default (\d+)", SANDBOX.read_text(encoding="utf-8"))
    assert default is not None and int(default.group(1)) == AGENT_UID
