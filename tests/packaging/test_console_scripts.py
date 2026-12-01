"""The platform's commands are named `tranibor-*`; their former names are gone (ADR 0226 R5).

ADR 0226 R5 installed each command under its former name too, on the same function, for the window of
§1 (0.30.x, 0.31.x); 0.32.0 closed it. A runbook, a Job or a unit that still calls a former name now
finds no such command, as `docs/deployment.md` ("Upgrading to 0.32.0") says.
"""

from __future__ import annotations

import tomllib
from importlib import metadata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
#: The distribution's `pyproject.toml` -> its commands, each with the former name it no longer declares.
COMMANDS = {
    "apps/api": {"tranibor-admin": "choregos-admin", "tranibor-api": "choregos-api"},
    "apps/orchestrator": {"tranibor-orchestrator": "choregos-orchestrator"},
    "packages/runner": {"tranibor-runner": "choregos-runner"},
    "packages/outpost": {"tranibor-outpost": "choregos-outpost"},
    "packages/tools-mcp": {"tranibor-tools": "choregos-tools"},
    "packages/cli": {"tranibor": "choregos"},
}
#: Round R9c's, not R5's: a job step of a template stored before 0.30.0 runs the former name of the
#: plugin's command, which keeps its alias until that round's own window closes.
KEPT = {"plugins/investment-research": {"tranibor-quant": "choregos-quant"}}


def _scripts(directory: str) -> dict[str, str]:
    with (ROOT / directory / "pyproject.toml").open("rb") as handle:
        return dict(tomllib.load(handle)["project"]["scripts"])


@pytest.mark.parametrize("directory", sorted(COMMANDS))
def test_each_command_has_its_tranibor_name_and_no_former_one(directory: str) -> None:
    scripts = _scripts(directory)
    for current, former in COMMANDS[directory].items():
        assert current in scripts, f"{directory} declares no `{current}`"
        assert former not in scripts, f"`{former}` is still declared: its window closed in 0.32.0"
    assert not any(name.startswith("choregos") for name in scripts), scripts


def test_a_later_round_s_alias_is_still_declared() -> None:
    for directory, commands in KEPT.items():
        scripts = _scripts(directory)
        for current, former in commands.items():
            assert scripts.get(former) == scripts[current], f"`{former}` is not an alias of `{current}`"


def test_the_installed_environment_has_the_new_names_only() -> None:
    installed = {entry.name: entry.value for entry in metadata.entry_points(group="console_scripts")}
    for commands in COMMANDS.values():
        for current, former in commands.items():
            assert current in installed, f"`{current}` is not installed: `uv sync`"
            assert former not in installed, f"`{former}` is still installed: `uv sync`"
