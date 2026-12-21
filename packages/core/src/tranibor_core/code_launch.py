# SPDX-License-Identifier: Apache-2.0
"""How a code session launches a person's coding CLI (ADR 0344 §3, §4, §7, S104-04).

`plan_launch` is pure: from what the platform handed the CLI when the session opened (the tool, the
credential, the model, the model door, the session's key, its MCP token) it returns the command to run,
the environment to add, the variables to remove, and the files to write. It reads nothing and writes
nothing; `tranibor code` does both.

Where the secrets go:
- The model key never appears in `command`. For claude-code it is in `env`; for opencode it is in `env` too,
  and the configuration names the variable (`{env:OPENAI_API_KEY}`), never the value.
- The MCP token is in a file under the session's directory (`files`, written by the CLI with mode 0600,
  outside the repository, removed when the tool exits: ADR 0344 §7).
- A subscription session carries no key and no model variable: the person's own sign-in is used, and the
  platform's variables are removed from the tool's environment (ADR 0344 §3).

The CLI cannot import the runner (`tools/cli_binary/build.py`, `FORBIDDEN_MODULES`), so the few constants
this module needs are copies of the runner's. `packages/runner/tests/test_code_launch_pins.py` pins them
equal.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Final, Literal

from tranibor_core.prompt_cache import anthropic_family

Tool = Literal["claude-code", "opencode"]
Credential = Literal["gateway", "subscription"]

#: Where the platform writes the session's context, relative to the repository (S104-03).
CONTEXT_FILE: Final = ".tranibor/code-session.md"
#: The MCP server's name in the tool's configuration.
MCP_SERVER_NAME: Final = "tranibor"
#: opencode's provider id for the model door (the runner's is `choregos`).
OPENCODE_PROVIDER: Final = "tranibor"

#: Copies of the runner's `ClaudeCodeBackend.model_env` pins: every alias Claude Code may pick resolves to
#: the session's model.
CLAUDE_MODEL_PINS: Final[tuple[str, ...]] = (
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "CLAUDE_CODE_SUBAGENT_MODEL",
)
#: Copy of the runner's `CLAUDE_CODE_QUIET_ENV`.
CLAUDE_QUIET_ENV: Final[Mapping[str, str]] = {
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "DISABLE_TELEMETRY": "1",
    "DISABLE_ERROR_REPORTING": "1",
    "DISABLE_AUTOUPDATER": "1",
}
#: The variables of the platform's model door in a Claude Code environment (the runner's `anthropic_env`).
CLAUDE_GATEWAY_VARIABLES: Final[tuple[str, ...]] = (
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
)
#: opencode reads the model door's key from this variable (the runner's `openai_env`).
OPENCODE_KEY_VARIABLE: Final = "OPENAI_API_KEY"
#: opencode's own variable for the path of a configuration file (not verified offline, see the S104-04
#: report).
OPENCODE_CONFIG_VARIABLE: Final = "OPENCODE_CONFIG"

FIRST_PROMPT: Final = (
    f"Read {CONTEXT_FILE} first: it describes this session and the task. Then wait for the person's "
    "instructions before you change anything."
)


class CodeLaunchError(ValueError):
    """The session cannot be launched as asked; the message says why, for the person."""


@dataclass(frozen=True, slots=True)
class CodeLaunchInput:
    tool: Tool
    credential: Credential
    #: The directory of the session's configuration files, absolute, outside the repository.
    session_dir: str
    mcp_url: str
    mcp_token: str
    #: The gateway model's id; required on the gateway, optional on a subscription (the person's pick).
    model: str | None = None
    #: The real model behind a platform alias, when known: it says the family (prompt caching, opencode).
    provider_model: str | None = None
    model_door_url: str | None = None
    model_key: str | None = field(default=None, repr=False)

    def __repr__(self) -> str:  # the token and the key never reach a log
        return (
            f"CodeLaunchInput(tool={self.tool!r}, credential={self.credential!r}, model={self.model!r}, "
            f"session_dir={self.session_dir!r})"
        )


@dataclass(frozen=True, slots=True)
class CodeLaunch:
    command: list[str]
    #: Variables to add to the tool's environment.
    env: dict[str, str]
    #: Variables to remove from it (the person's shell may carry them).
    unset: list[str]
    #: Absolute path under the session's directory -> contents; the CLI writes them with mode 0600.
    files: dict[str, str]

    def __repr__(self) -> str:
        return f"CodeLaunch(command={self.command!r}, unset={self.unset!r}, files={sorted(self.files)!r})"


def _file(session_dir: str, name: str) -> str:
    return f"{session_dir.rstrip('/')}/{name}"


def _require(value: str | None, what: str) -> str:
    if not value:
        raise CodeLaunchError(f"a gateway session needs {what}")
    return value


def _check(inp: CodeLaunchInput) -> None:
    if not inp.session_dir.startswith("/"):
        raise CodeLaunchError("the session's directory must be an absolute path")
    if not inp.mcp_url or not inp.mcp_token:
        raise CodeLaunchError("a session needs the MCP URL and token the platform minted")
    if inp.credential == "subscription" and inp.tool != "claude-code":
        raise CodeLaunchError(
            "a subscription is the vendor's own sign-in on the person's machine: only claude-code can use it"
        )
    if inp.credential == "gateway":
        _require(inp.model, "a model")
        _require(inp.model_door_url, "the model door's URL")
        _require(inp.model_key, "the session's key")


def plan_launch(inp: CodeLaunchInput) -> CodeLaunch:
    """The launch of a code session. Raises `CodeLaunchError` when the combination cannot be launched."""
    _check(inp)
    return _claude_code(inp) if inp.tool == "claude-code" else _opencode(inp)


def _claude_code(inp: CodeLaunchInput) -> CodeLaunch:
    mcp_file = _file(inp.session_dir, "mcp.json")
    settings_file = _file(inp.session_dir, "settings.json")
    mcp = {
        "mcpServers": {
            MCP_SERVER_NAME: {
                "type": "http",
                "url": inp.mcp_url,
                "headers": {"Authorization": f"Bearer {inp.mcp_token}"},
            }
        }
    }
    settings: dict[str, object] = {"model": inp.model} if inp.model else {}
    files = {
        mcp_file: json.dumps(mcp, indent=2),
        settings_file: json.dumps(settings, indent=2),
    }
    command = ["claude", "--mcp-config", mcp_file, "--settings", settings_file, FIRST_PROMPT]
    env: dict[str, str] = dict(CLAUDE_QUIET_ENV)
    if inp.credential == "subscription":
        # The person's own sign-in: no model variable, and the platform's are removed.
        unset = [*CLAUDE_GATEWAY_VARIABLES, *CLAUDE_MODEL_PINS]
        return CodeLaunch(command=command, env=env, unset=unset, files=files)
    model = _require(inp.model, "a model")
    env |= dict.fromkeys(CLAUDE_MODEL_PINS, model)
    env |= {
        "ANTHROPIC_BASE_URL": _require(inp.model_door_url, "the model door's URL"),
        "ANTHROPIC_AUTH_TOKEN": _require(inp.model_key, "the session's key"),
        "ANTHROPIC_MODEL": model,
    }
    # `ANTHROPIC_API_KEY` would win over the token for some builds: the person's own is removed.
    return CodeLaunch(command=command, env=env, unset=["ANTHROPIC_API_KEY"], files=files)


def opencode_model_key(model: str, provider_model: str | None) -> str:
    """The key opencode knows the model under: it marks the prompt for Anthropic's cache only when the key
    carries `anthropic` or `claude` (S4-14, tranibor#3203); the request still names the gateway's own id."""
    if anthropic_family(model, ()) or not anthropic_family(provider_model, ()):
        return model
    return f"anthropic/{model}"


def _opencode(inp: CodeLaunchInput) -> CodeLaunch:
    model = _require(inp.model, "a model")
    key = opencode_model_key(model, inp.provider_model)
    entry: dict[str, object] = {"name": model}
    if key != model:
        entry["id"] = model
    config = {
        "$schema": "https://opencode.ai/config.json",
        "provider": {
            OPENCODE_PROVIDER: {
                "npm": "@ai-sdk/openai-compatible",
                "options": {
                    "baseURL": f"{_require(inp.model_door_url, 'the model door').rstrip('/')}/v1",
                    # The NAME of the variable: the key itself is only in the environment.
                    "apiKey": f"{{env:{OPENCODE_KEY_VARIABLE}}}",
                },
                "models": {key: entry},
            }
        },
        "model": f"{OPENCODE_PROVIDER}/{key}",
        "mcp": {
            MCP_SERVER_NAME: {
                "type": "remote",
                "url": inp.mcp_url,
                "enabled": True,
                "headers": {"Authorization": f"Bearer {inp.mcp_token}"},
            }
        },
    }
    config_file = _file(inp.session_dir, "opencode.json")
    return CodeLaunch(
        command=["opencode", "--prompt", FIRST_PROMPT],
        env={
            OPENCODE_CONFIG_VARIABLE: config_file,
            OPENCODE_KEY_VARIABLE: _require(inp.model_key, "the session's key"),
        },
        unset=["OPENAI_BASE_URL", "OPENAI_MODEL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"],
        files={config_file: json.dumps(config, indent=2)},
    )
