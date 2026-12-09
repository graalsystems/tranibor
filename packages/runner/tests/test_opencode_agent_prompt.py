"""#2836: under opencode, the step's instructions are the model's system prompt, the task its user message.

opencode 1.18.31 sends its own provider prompt as the system message unless the session's agent has a
`prompt`: a coding-CLI persona of ~10 000 characters ("You are opencode, an interactive CLI tool…",
"minimize output tokens"). With the playbook and the task in the user turn under it, local models (qwen3
14B and 30B-A3B behind LiteLLM) ended their turn after the first tool result; the same captured request
with a short neutral system message called the expected tool, 2 runs out of 2.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import AgentRef, LaunchSpec, StageInput
from tranibor_runner.backends import get_backend
from tranibor_runner.backends.others import OPENCODE_AGENT, OPENCODE_AGENT_HEADER
from tranibor_runner.exits import Exit

from .conftest import git, valid_result
from .test_runner_flow import execute
from .test_units import _minimal_stage_input

PLAYBOOK = "You are the compute operator. Call `list_runtimes`, then `create_job` with what it returned."


def _plan(tmp_path: Path, playbook: str | None = PLAYBOOK, **launch: Any) -> Any:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.playbook.prompt = playbook
    for name, value in launch.items():
        setattr(stage_input.agent.launch, name, value)
    return get_backend("opencode").launch_plan(stage_input, tmp_path)


def test_the_playbook_is_the_prompt_of_the_default_primary_agent(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    config = json.loads(plan.files["opencode.json"])

    assert config["default_agent"] == OPENCODE_AGENT, "else the ACP session runs `build` and its prompt"
    agent = config["agent"][OPENCODE_AGENT]
    assert agent["mode"] == "primary", "`opencode acp` gives a session the first PRIMARY agent: `all` is not"
    assert agent["prompt"] == f"{OPENCODE_AGENT_HEADER}\n\n{PLAYBOOK}"
    assert "Working directory" in agent["prompt"], "the model is told where it works"
    assert plan.instructions_file == "opencode.json"


def test_without_a_playbook_the_agent_still_replaces_the_coding_persona(tmp_path: Path) -> None:
    agent = json.loads(_plan(tmp_path, playbook=None).files["opencode.json"])["agent"][OPENCODE_AGENT]
    assert agent["prompt"] == OPENCODE_AGENT_HEADER


def test_a_brace_in_the_playbook_is_never_substituted_by_opencode(tmp_path: Path) -> None:
    """opencode replaces `{env:…}` and `{file:…}` in the raw text of its configuration: a playbook that
    holds one would read the run's key or a file into the prompt, or break the configuration."""
    playbook = "Never print {env:OPENAI_API_KEY} nor {file:~/.ssh/id_rsa}; a dict is {'a': 1}."
    raw = _plan(tmp_path, playbook=playbook).files["opencode.json"]

    assert raw.count("{env:") == 1, "only the provider's own `apiKey` reference"
    assert "{env:OPENAI_API_KEY}" in next(iter(json.loads(raw)["provider"].values()))["options"]["apiKey"]
    assert "{file:" not in raw
    assert json.loads(raw)["agent"][OPENCODE_AGENT]["prompt"].endswith(playbook), "read back as written"


def test_an_agents_own_configuration_does_not_claim_to_carry_the_playbook(tmp_path: Path) -> None:
    plan = _plan(tmp_path, files={"opencode.json": "{}"})
    assert plan.files["opencode.json"] == "{}"
    assert plan.instructions_file is None


@pytest.mark.parametrize("backend", ["claude-code", "codex", "goose", "gemini-cli", "copilot-cli"])
def test_the_other_backends_keep_the_playbook_in_the_prompt(tmp_path: Path, backend: str) -> None:
    stage_input = _minimal_stage_input(tmp_path)
    stage_input.model.provider_model = {"claude-code": "anthropic/claude", "gemini-cli": "gemini/x"}.get(
        backend
    )
    assert get_backend(backend).launch_plan(stage_input, tmp_path).instructions_file is None


# ───────── the runner: what the first prompt holds ─────────


def _opencode(stage_input: StageInput, prompts: Path) -> StageInput:
    stage_input.agent = AgentRef(
        backend="opencode", launch=LaunchSpec(command=list(stage_input.agent.launch.command))
    )
    stage_input.playbook.prompt = PLAYBOOK
    stage_input.agent.launch.env["FAKE_AGENT_PROMPTS"] = str(prompts)
    return stage_input


async def _first_prompt(stage_input: StageInput, runner_settings: Any, prompts: Path) -> str:
    outcome, _ = await execute(
        stage_input, runner_settings, {"turns": [{"messages": ["done"], "result": valid_result()}]}
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    return str(json.loads(prompts.read_text(encoding="utf-8"))[0])


async def test_the_opencode_agent_reads_the_task_without_the_playbook(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path
) -> None:
    prompts = tmp_path / "prompts.json"
    first = await _first_prompt(_opencode(stage_input, prompts), runner_settings, prompts)

    assert PLAYBOOK not in first, "the playbook is the system prompt: not a second time in the user turn"
    assert stage_input.work_item.title in first, "the task is the user's message"
    config = json.loads((runner_settings.workspace / "opencode.json").read_text(encoding="utf-8"))
    assert config["agent"][OPENCODE_AGENT]["prompt"].endswith(PLAYBOOK)


async def test_a_repositorys_own_opencode_json_keeps_the_playbook_in_the_prompt(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, toy_repo: Path
) -> None:
    """The runner never overwrites a repository's file: its `opencode.json` carries no playbook, so the
    playbook stays where it was, in the first prompt."""
    seed = tmp_path / "seed"
    (seed / "opencode.json").write_text('{"$schema": "https://opencode.ai/config.json"}\n', encoding="utf-8")
    git("add", "opencode.json", cwd=seed)
    git("commit", "-m", "its own opencode", cwd=seed)
    git("push", "origin", "main", cwd=seed)
    prompts = tmp_path / "prompts.json"

    first = await _first_prompt(_opencode(stage_input, prompts), runner_settings, prompts)

    assert PLAYBOOK in first
    assert "agent" not in json.loads(
        (runner_settings.workspace / "opencode.json").read_text(encoding="utf-8")
    )


async def test_another_backend_still_reads_the_playbook_first(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path
) -> None:
    prompts = tmp_path / "prompts.json"
    stage_input.playbook.prompt = PLAYBOOK
    stage_input.agent.launch.env["FAKE_AGENT_PROMPTS"] = str(prompts)
    first = await _first_prompt(stage_input, runner_settings, prompts)  # codex, the fixture's backend
    assert first.startswith(PLAYBOOK)
