"""The platform's commands are named `tranibor-*`, and keep their former `choregos-*` names (ADR 0226 R5).

Each distribution declares the new command and, for the window of ADR 0226 §1, the former one, both on
the same function; the images call the new one (`docker/*.Dockerfile`, checked in their own tests) and
an operator's script or unit that still calls the former one keeps working until the window closes.
"""

from __future__ import annotations

import os
import tomllib
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
#: The distribution's `pyproject.toml` -> the commands it must declare, each with its former name.
COMMANDS = {
    "apps/api": {"tranibor-admin": "choregos-admin", "tranibor-api": "choregos-api"},
    "apps/orchestrator": {"tranibor-orchestrator": "choregos-orchestrator"},
    "packages/runner": {"tranibor-runner": "choregos-runner"},
    "packages/outpost": {"tranibor-outpost": "choregos-outpost"},
    "packages/tools-mcp": {"tranibor-tools": "choregos-tools"},
    "packages/cli": {"tranibor": "choregos"},
    # Round R9c: a job step of a template stored before 0.30.0 runs `choregos-quant`.
    "plugins/investment-research": {"tranibor-quant": "choregos-quant"},
}
#: The nightly's `core-without-plugins` builds its environment without the first-party plugins
#: (`uv sync --no-install-package ...`, ADR 0181 round D): their commands are absent there, by design.
CORE_ALONE = os.environ.get("TRANIBOR_TEST_CORE_ALONE") == "1"


def _scripts(directory: str) -> dict[str, str]:
    with (ROOT / directory / "pyproject.toml").open("rb") as handle:
        return dict(tomllib.load(handle)["project"]["scripts"])


@pytest.mark.parametrize("directory", sorted(COMMANDS))
def test_each_command_has_its_tranibor_name_and_keeps_its_former_one(directory: str) -> None:
    scripts = _scripts(directory)
    for current, former in COMMANDS[directory].items():
        assert current in scripts, f"{directory} declares no `{current}`"
        assert scripts.get(former) == scripts[current], f"`{former}` is not an alias of `{current}`"


def test_the_installed_environment_has_both_names() -> None:
    installed = {entry.name: entry.value for entry in metadata.entry_points(group="console_scripts")}
    for directory, commands in COMMANDS.items():
        for current, former in commands.items():
            if CORE_ALONE and directory.startswith("plugins/"):
                # The core alone: a plugin's command installed here means the job installed the plugin.
                assert current not in installed and former not in installed, f"`{current}` is installed"
                continue
            assert current in installed, f"`{current}` is not installed: `uv sync`"
            assert installed.get(former) == installed[current]
