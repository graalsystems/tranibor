# SPDX-License-Identifier: Apache-2.0
"""Backends secondaires : Codex, Gemini CLI, Goose, OpenCode, Copilot CLI (S13-02).

All of them speak ACP; what changes is the way to give them the model and the MCP
configuration. Each must pass the conformance suite before being enabled in production.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlsplit

from tranibor_contracts import ModelRef, StageInput
from tranibor_core.effort import openai_level
from tranibor_core.prompt_cache import anthropic_family

from .base import Backend, LaunchPlan, openai_v1_base_url

#: The id of the gateway in codex's `[model_providers.<id>]`.
CODEX_PROVIDER = "tranibor"


class CodexBackend(Backend):
    name: ClassVar[str] = "codex"
    skills_dir: ClassVar[str | None] = ".agents/skills"
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp", "mcp", "agents_md"})
    native_effort: ClassVar[bool] = True

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        command = list(stage_input.agent.launch.command) or ["codex-acp"]
        effort = self.effort_of(stage_input.model)
        level = openai_level(
            effort or "high", stage_input.model.provider_model or stage_input.model.litellm_model
        )
        # Written in codex's USER configuration (`$HOME/.codex/config.toml`), not in the workspace's:
        # codex-acp 0.16.0 reads a project's `.codex/config.toml` only for a folder it trusts, and
        # over ACP nobody trusts it (#2673, measured: with the provider in the workspace file the
        # prompt went to api.openai.com). The runner's old `[model] base_url` was not codex's schema
        # either: codex ignored `OPENAI_BASE_URL` and the table alike. The gateway is a provider
        # (`model_provider` + `[model_providers.<id>]`), keyed by the run's `OPENAI_API_KEY`.
        lines = [
            # ADR 0255: a top-level key, so before the first table.
            *([f'model_reasoning_effort = "{level}"'] if effort else []),
            f"model = {json.dumps(stage_input.model.litellm_model)}",
        ]
        if stage_input.gateway_key:
            lines += [
                f"model_provider = {json.dumps(CODEX_PROVIDER)}",
                "",
                f"[model_providers.{CODEX_PROVIDER}]",
                'name = "Tranibor gateway"',
                f"base_url = {json.dumps(openai_v1_base_url(stage_input.model.base_url))}",
                'env_key = "OPENAI_API_KEY"',
                'wire_api = "responses"',
            ]
        config = "\n".join(lines) + "\n"
        return LaunchPlan(
            command=command,
            env=dict(stage_input.agent.launch.env),
            files={
                ".mcp.json": self.mcp_config_json(stage_input),
                **stage_input.agent.launch.files,
            },
            home_files={".codex/config.toml": config},
            mcp_servers=self.mcp_servers(stage_input),
        )

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        return {**self.openai_env(model, key), "CODEX_MODEL": model.litellm_model}


#: gemini-cli's own traffic, turned off (#1987): the usage statistics it sends to
#: `play.googleapis.com` (Clearcut), and its update check. Keys read from the settings schema of the
#: pinned 0.60.0 (`privacy.usageStatisticsEnabled`, `general.enableAutoUpdate`,
#: `general.enableAutoUpdateNotification`). Measured in the runner image 0.27.15 over ACP against a fake
#: Gemini API, one prompt: one tunnel to `play.googleapis.com:443` without them (13 to 36 on a real run),
#: none with them, whether they are in the workspace's settings or in the user's.
GEMINI_QUIET_SETTINGS: dict[str, Any] = {
    "privacy": {"usageStatisticsEnabled": False},
    "general": {"enableAutoUpdate": False, "enableAutoUpdateNotification": False},
}


class GeminiCliBackend(Backend):
    name: ClassVar[str] = "gemini-cli"
    skills_dir: ClassVar[str | None] = ".gemini/skills"
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp", "mcp"})
    #: Gemini only (#1990): through LiteLLM's Gemini adapter another family refuses its turns as soon
    #: as it calls one tool twice (`tranibor_core.models.BACKEND_MODEL_CONSTRAINT_REASONS`).
    model_constraint: ClassVar[tuple[str, ...]] = ("gemini",)

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        # `--acp` since gemini-cli 0.39; `--experimental-acp` is deprecated and prints a
        # warning in the stdio stream that ACP uses.
        command = list(stage_input.agent.launch.command) or ["gemini", "--acp"]
        settings = {
            "selectedAuthType": "api-key",
            "model": stage_input.model.litellm_model,
            "mcpServers": json.loads(self.mcp_config_json(stage_input))["mcpServers"],
            **GEMINI_QUIET_SETTINGS,
        }
        return LaunchPlan(
            command=command,
            # gemini-cli ignores the workspace's `.gemini/settings.json`, its `mcpServers` with it, in a
            # folder it does not trust, and over ACP nobody is there to trust it: measured on 0.60.0
            # (S65-04a), not one request reached the step's MCP server; with this variable the server was
            # listed and called. The workspace is the run's own clone. The step's `launch.env` comes last.
            env={"GEMINI_CLI_TRUST_WORKSPACE": "true", **stage_input.agent.launch.env},
            files={
                ".gemini/settings.json": json.dumps(settings, indent=2, ensure_ascii=False),
                **stage_input.agent.launch.files,
            },
            mcp_servers=self.mcp_servers(stage_input),
            # Also in the user's settings, under the run's `$HOME`: a repository that has its own
            # `.gemini/settings.json` keeps it (`materialize` never overwrites), and gemini-cli merges the
            # user's beneath it, so the switches hold unless the repository turns them back on.
            home_files={".gemini/settings.json": json.dumps(GEMINI_QUIET_SETTINGS, indent=2)},
        )

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        self.validate_model(model)
        return {
            "GOOGLE_GEMINI_BASE_URL": model.base_url,
            "GEMINI_API_KEY": key or "",
            "GEMINI_MODEL": model.litellm_model,
            **self.openai_env(model, key),
        }


def goose_gateway_env(base_url: str) -> dict[str, str]:
    """The gateway as goose's openai provider wants it: `OPENAI_HOST` is the origin and
    `OPENAI_BASE_PATH` the whole path of the chat endpoint, `v1/chat/completions` by default.

    The platform names its gateway by its root (`http://litellm:4000`) or by its `/v1`; a host that
    kept the `/v1` made goose call `/v1/v1/chat/completions` (measured on 1.9.0).
    """
    parts = urlsplit(base_url)
    path = parts.path.strip("/")
    if path != "v1" and not path.endswith("/v1"):
        path = f"{path}/v1" if path else "v1"
    return {
        "OPENAI_HOST": f"{parts.scheme}://{parts.netloc}",
        "OPENAI_BASE_PATH": f"{path}/chat/completions",
    }


class GooseBackend(Backend):
    name: ClassVar[str] = "goose"
    skills_dir: ClassVar[str | None] = ".goose/skills"
    waits_for_mcp_at_start: ClassVar[bool] = True
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp", "mcp"})

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        command = list(stage_input.agent.launch.command) or ["goose", "acp"]
        return LaunchPlan(
            command=command,
            env=dict(stage_input.agent.launch.env),
            files={
                ".mcp.json": self.mcp_config_json(stage_input),
                **stage_input.agent.launch.files,
            },
            # goose reads `$HOME/.config/goose/config.yaml`; the run's `$HOME` is outside the workspace,
            # so a file written in the workspace is never read (as for codex, #2673).
            home_files={".config/goose/config.yaml": self.config_yaml(stage_input)},
            mcp_servers=self.mcp_servers(stage_input),
        )

    @staticmethod
    def config_yaml(stage_input: StageInput) -> str:
        """goose's user configuration: the model, and the tools (#2753).

        goose 1.9.0 over ACP enables the extensions of its configuration at start and IGNORES the
        `mcpServers` of `session/new` (measured with the real binary: the session is created, the
        server is never started, the model is offered neither its tools). With no `extensions:`
        block it offers no `developer` tool either (files, shell): the agent could not write
        `result.json`. So both go here: the `developer` builtin, and each platform MCP server as a
        `stdio` or `streamable_http` extension. Values are JSON scalars, which are valid YAML.
        """
        q = json.dumps
        lines = [
            "GOOSE_PROVIDER: openai",
            f"GOOSE_MODEL: {q(stage_input.model.litellm_model)}",
            "GOOSE_MODE: auto",
            "extensions:",
            "  developer:",
            "    enabled: true",
            "    type: builtin",
            "    name: developer",
            "    timeout: 300",
        ]
        for name, server in stage_input.tools.mcp.items():
            if server.url:
                lines += [
                    f"  {q(name)}:",
                    "    enabled: true",
                    "    type: streamable_http",
                    f"    name: {q(name)}",
                    f"    uri: {q(server.url)}",
                    # What the platform declares in `env` stands in for the HTTP server's headers, as
                    # in `mcp_servers`.
                    f"    headers: {q(dict(server.env))}",
                    "    timeout: 300",
                ]
            elif server.command:
                lines += [
                    f"  {q(name)}:",
                    "    enabled: true",
                    "    type: stdio",
                    f"    name: {q(name)}",
                    f"    cmd: {q(server.command[0])}",
                    f"    args: {q(list(server.command[1:]))}",
                    f"    envs: {q(dict(server.env))}",
                    "    timeout: 300",
                ]
        return "\n".join(lines) + "\n"

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        return {
            **self.openai_env(model, key),
            # goose's openai provider ignores `OPENAI_BASE_URL` (#2674, goose 1.9.0): it reads
            # `OPENAI_HOST` and `OPENAI_BASE_PATH`. Without them it calls api.openai.com. As in
            # `openai_env`, no run key means no gateway: the pod's own settings are left alone.
            **(goose_gateway_env(model.base_url) if key else {}),
            "GOOSE_PROVIDER": "openai",
            "GOOSE_MODEL": model.litellm_model,
        }


# opencode fetches its model catalogue (models.opencode.ai) at start, checks for updates and may
# download language servers. The agent uses only the `choregos` provider of its `opencode.json`, so
# none of it is needed; measured on the dev tenant (2026-10-23), a run made 8 calls to
# models.opencode.ai:443, each refused by the per-run egress proxy (ADR 0070) and listed under
# Admin > Network activity. Set in the launch plan, so it holds with or without a gateway key.
#
# S40-25b: the same runs also asked `registry.npmjs.org` for `@opencode-ai/plugin`. Measured on the
# pinned 1.18.31 with a logging registry and no network: for every config directory (the global
# one, and `<workspace>/.opencode` once it exists) opencode starts a background install of that
# package unless the directory is read-only or already holds `node_modules` with the package
# recorded in its lock. (`@ai-sdk/openai-compatible`, the provider's `npm` value, is bundled in
# the binary: no request, no `packages/` cache, nothing to pre-install.) Two things follow:
#   - `OPENCODE_CONFIG_HOME` is an XDG config root the runner image bakes with that package
#     installed (`docker/runner.Dockerfile`), because `$HOME` is the mounted workspace volume;
#   - the workspace gets a stub `.opencode` that already looks installed (`OPENCODE_STUB_FILES`).
# `OPENCODE_DISABLE_DEFAULT_PLUGINS` skips opencode's built-in npm plugins (copilot/codex auth);
# on 1.18.31 they asked for nothing, so the flag is belt and braces for a bump.
OPENCODE_CONFIG_HOME = "/opt/choregos/xdg-config"
#: The loopback port of opencode's own server (its `serve` default); no listener of the pod uses it.
OPENCODE_SERVER_PORT = 4096

OPENCODE_OFFLINE_ENV: dict[str, str] = {
    "OPENCODE_DISABLE_MODELS_FETCH": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_LSP_DOWNLOAD": "1",
    "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1",
    "XDG_CONFIG_HOME": OPENCODE_CONFIG_HOME,
}

# opencode's own check (`Npm.install`): `node_modules` exists, and every dependency named in
# `package.json` plus the one it wants (`@opencode-ai/plugin`) is a root dependency of
# `package-lock.json`. Nothing is imported from it, so the directory only has to exist.
OPENCODE_STUB_FILES: dict[str, str] = {
    ".opencode/package.json": "{}\n",
    ".opencode/package-lock.json": json.dumps(
        {"lockfileVersion": 3, "packages": {"": {"dependencies": {"@opencode-ai/plugin": "*"}}}}
    )
    + "\n",
    ".opencode/node_modules/.keep": "",
}


#: The opencode agent the runner defines, and makes the default, so that the step's instructions are the
#: model's system prompt (#2836).
OPENCODE_AGENT = "tranibor"
#: What the agent's prompt opens with, before the step's playbook. opencode 1.18.31 builds the system
#: message as the agent's `prompt` IN PLACE OF its provider prompt (`session/llm/request.ts`: `agent.prompt
#: ? [agent.prompt] : SystemPrompt.provider(model)`), then appends its environment section (`<env>` with
#: `Working directory: …`, `session/system.ts`), the project's `AGENTS.md`, its MCP servers' instructions and
#: its skills. The provider prompt it replaces is a coding-CLI persona of ~10 000 characters ("You are
#: opencode, an interactive CLI tool…", "minimize output tokens"): under it, with the step in the user turn,
#: local models (qwen3 14B and 30B-A3B) ended their turn after the first tool result; with a short neutral
#: system message the same request called the expected tool, 2 runs out of 2.
OPENCODE_AGENT_HEADER = (
    "You carry one step of a governed workflow, unattended: nobody reads your messages while you work, "
    "and nobody answers questions. The step's instructions follow; the task is the user's message. Use "
    "the tools offered to you and keep going until the task is done, then write the result the task "
    "asks for. Your working directory is the one the environment section below names "
    "(`Working directory`): work in it, and write paths relative to it."
)
#: Stands for the agent's prompt in the dumped configuration, replaced by `_opencode_string`.
_PROMPT_SLOT = "\x00tranibor-agent-prompt\x00"


def _opencode_string(value: str) -> str:
    """`value` as a JSON string opencode reads back as it is.

    opencode substitutes `{env:NAME}` and `{file:path}` in the RAW text of its configuration, before
    parsing it (`config/variable.ts`), and a `{file:…}` that names no file makes the whole configuration
    invalid. The playbook is free text: every `{` of it is written as the JSON escape `\\u007b`, which no
    substitution matches and the parser turns back into `{`.
    """
    return json.dumps(value, ensure_ascii=False).replace("{", "\\u007b")


def opencode_model_key(model: ModelRef) -> str:
    """The key opencode knows the run's model under, in its configuration; the request still names the
    gateway's own (`id`, `OpenCodeBackend._model_entry`).

    opencode 1.18.31 marks the prompt for Anthropic's cache (`cache_control` on the system message and the
    last two of the conversation) only when the model's key or id contains `anthropic` or `claude`
    (`provider/transform.ts`, `message`). An alias such as `platform/standard` contains neither, so every
    turn of a Claude model was billed at the full input price: 0 of 4.7 million tokens cached on a ticket of
    11 runs (2026-12-16). The key alone says the family: the rest of opencode's per-model behaviour reads
    the id, which does not change.
    """
    name = model.litellm_model
    if anthropic_family(name) or not anthropic_family(model.provider_model):
        return name
    return f"anthropic/{name}"


def opencode_agent_prompt(stage_input: StageInput) -> str:
    """The system prompt of the step's opencode agent: the header, then the playbook (the agent's
    instructions). The task stays the user's message."""
    playbook = (stage_input.playbook.prompt or "").strip()
    return f"{OPENCODE_AGENT_HEADER}\n\n{playbook}" if playbook else OPENCODE_AGENT_HEADER


class OpenCodeBackend(Backend):
    name: ClassVar[str] = "opencode"
    skills_dir: ClassVar[str | None] = ".opencode/skills"
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp", "mcp"})
    native_effort: ClassVar[bool] = True
    #: The file that carries the playbook as the agent's system prompt (`LaunchPlan.instructions_file`).
    CONFIG_FILE: ClassVar[str] = "opencode.json"

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        # `opencode acp` serves its sessions from an HTTP server of its own, on loopback, and connects to
        # it: on a random port by default, which the confinement's port rule refuses (ADR 0094), and
        # `session/new` failed with "OpenCode service failure" (S65-04a, 1.18.31 under Landlock ABI 7).
        # The default command names the port, and the plan declares it.
        custom = list(stage_input.agent.launch.command)
        command = custom or ["opencode", "acp", "--port", str(OPENCODE_SERVER_PORT)]
        config = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {
                "choregos": {
                    "npm": "@ai-sdk/openai-compatible",
                    "options": {
                        "baseURL": stage_input.model.base_url,
                        # The NAME of the variable, never the key: this file is written in
                        # the agent's workspace, so potentially read in a diff.
                        # `{env:…}` is the form opencode resolves at run time.
                        #
                        # Without this line, the `choregos` provider has NO key and the
                        # gateway answers "Authentication Error, No api key passed in":
                        # the environment's `OPENAI_API_KEY` only serves the built-in `openai`
                        # provider, not a provider declared by the configuration. Measured on
                        # 2026-09-27 in the dev tenant: `opencode run` fails without it and
                        # returns `pong` with it, on the same model and the same gateway.
                        "apiKey": "{env:OPENAI_API_KEY}",
                    },
                    "models": {opencode_model_key(stage_input.model): self._model_entry(stage_input.model)},
                }
            },
            "model": f"choregos/{opencode_model_key(stage_input.model)}",
            "mcp": self._mcp_for_opencode(stage_input),
            # #2836: the step's instructions are the system prompt of an agent of the runner's, which the
            # ACP session runs. `opencode acp` 1.18.31 gives a session the first PRIMARY, visible agent of
            # its list (`acp/service.ts`, `defaultModeID`), and the list puts `default_agent` first: an
            # agent defined in the configuration is `mode: "all"` unless it says otherwise, so `primary`
            # is what makes it the session's, not `build`.
            "default_agent": OPENCODE_AGENT,
            "agent": {
                OPENCODE_AGENT: {
                    "description": "Carries one step of a Tranibor workflow.",
                    "mode": "primary",
                    "prompt": _PROMPT_SLOT,
                }
            },
        }
        if bash_deny := self._bash_deny(stage_input):
            config["permission"] = {"bash": bash_deny}
        written = json.dumps(config, indent=2, ensure_ascii=False).replace(
            json.dumps(_PROMPT_SLOT), _opencode_string(opencode_agent_prompt(stage_input))
        )
        files = {
            self.CONFIG_FILE: written,
            **OPENCODE_STUB_FILES,
            **stage_input.agent.launch.files,
        }
        return LaunchPlan(
            command=command,
            # The agent's own `launch.env` comes last, so it can still override these.
            env={**OPENCODE_OFFLINE_ENV, **stage_input.agent.launch.env},
            files=files,
            mcp_servers=self.mcp_servers(stage_input),
            local_ports=() if custom else (OPENCODE_SERVER_PORT,),
            # An agent whose own `launch.files` replace the configuration does not carry the playbook:
            # the runner then keeps it in the first prompt.
            instructions_file=self.CONFIG_FILE if files[self.CONFIG_FILE] == written else None,
        )

    def _model_entry(self, model: ModelRef) -> dict[str, Any]:
        entry: dict[str, Any] = {"name": model.litellm_model}
        if opencode_model_key(model) != model.litellm_model:
            entry["id"] = model.litellm_model  # what the gateway is asked for
        if effort := self.effort_of(model):
            # ADR 0255: opencode's per-model option for the OpenAI-compatible provider.
            entry["options"] = {
                "reasoningEffort": openai_level(effort, model.provider_model or model.litellm_model)
            }
        return entry

    @staticmethod
    def _bash_deny(stage_input: StageInput) -> dict[str, str]:
        """The policy's `deny_commands` as opencode's `permission.bash` rules (ADR 0146).

        Keys checked against `https://opencode.ai/config.json` on 2026-11-14: `permission` is an
        object whose `bash` is a map of command pattern to `ask|allow|deny`. A pattern is a
        wildcard over the whole command line, so a bare `kubectl` does not match `kubectl get po`:
        each entry is denied alone AND as a prefix (`kubectl *`). Without this file opencode
        consulted none of the policy: the runner's own deny list is only reached on the ACP
        permission path, which opencode rarely takes. Still a filter, not a wall: a shell can
        spell the same command another way. The wall is the container (ADR 0146).
        """
        rules: dict[str, str] = {"*": "allow"}  # the last matching rule wins: denials come after
        for command in stage_input.permissions.deny_commands:
            rules[command] = "deny"
            rules[f"{command} *"] = "deny"
        return rules if len(rules) > 1 else {}

    @staticmethod
    def _mcp_for_opencode(stage_input: StageInput) -> dict[str, Any]:
        """The MCP servers in the format of **opencode**, which is not the common format.

        `mcp_config_json` returns the `mcpServers` form that Claude Code, Codex and Gemini read:
        `{"type": "http", "url": …}`. Opencode expects something else, and does not put up with
        it: it refuses the WHOLE configuration and stops:

            Configuration is invalid at /tmp/ws/opencode.json
            ↳ Expected { readonly "type": "local", … } | { readonly "type": "remote", … },
              got {"type":"http","url":"http://localhost:7777/mcp"} mcp.choregos
            ↳ Missing key mcp.choregos.enabled

        Found on 2026-09-27 by running `opencode acp` by hand in the dev tenant, with the
        configuration this backend writes. That is why no agent had ever run on this tenant:
        the refusal went to the error output, which the runner did not read, and the step died
        on an `initialize` `TimeoutError`.

        The deeper lesson: an agent configuration is not a common format. Reusing it from one
        backend to another was a saving, and it cost a silence.
        """
        servers: dict[str, Any] = {}
        for name, server in stage_input.tools.mcp.items():
            if server.url:
                servers[name] = {"type": "remote", "url": server.url, "enabled": True}
                if server.env:
                    servers[name]["headers"] = dict(server.env)
            elif server.command:
                servers[name] = {
                    "type": "local",
                    "command": list(server.command),
                    "enabled": True,
                }
                if server.env:
                    servers[name]["environment"] = dict(server.env)
        return servers

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        return self.openai_env(model, key)


class CopilotCliBackend(Backend):
    name: ClassVar[str] = "copilot-cli"
    skills_dir: ClassVar[str | None] = ".github/skills"
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp"})

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        command = list(stage_input.agent.launch.command) or ["copilot", "--acp"]
        return LaunchPlan(
            command=command,
            env=dict(stage_input.agent.launch.env),
            files=dict(stage_input.agent.launch.files),
            mcp_servers=self.mcp_servers(stage_input),
        )

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        return self.openai_env(model, key)
