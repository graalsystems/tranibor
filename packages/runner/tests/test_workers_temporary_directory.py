"""Two pytest workers never share an agent's home, although their stages carry one run id (#3117)."""

from __future__ import annotations

from pathlib import Path

import pytest
from tranibor_contracts import StageInput
from tranibor_runner.workspace import agent_home


def test_the_agents_home_is_in_this_workers_directory(
    stage_input: StageInput, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    home = agent_home(stage_input)
    assert home.parent == tmp_path_factory.getbasetemp()
    assert home.parent in tmp_path.parents, "what an agent may write must cover the test's workspace"
