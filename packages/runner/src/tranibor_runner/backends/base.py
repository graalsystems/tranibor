# SPDX-License-Identifier: Apache-2.0
"""ACP backends: how to start an agent, and how to give it its model.

A backend contains **no** business logic: it translates a `StageInput` into a
command line, environment variables and configuration files.
"""

from __future__ import annotations

import json
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from tranibor_contracts import ApiFormat, ModelRef, StageInput
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_core.effort import LEVELS
from tranibor_core.models import BACKEND_MODEL_CONSTRAINT_REASONS

from .. import safe_files


@dataclass(slots=True)
class LaunchPlan:
    """What the runner must do to start the agent."""

    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    files: dict[str, str] = field(default_factory=dict)
    mcp_servers: list[dict[str, Any]] = field(default_factory=list)
    #: Files for the agent's `$HOME`, outside the repository: what is written there never lands
    #: in the run's diff (ADR 0055: rtk's configuration).
    home_files: dict[str, str] = field(default_factory=dict)
    #: Loopback ports the agent connects to in its own process tree (opencode's ACP layer talks to its own
    #: HTTP server): the confinement's port rule must let them through (S65-04a).
    local_ports: tuple[int, ...] = ()
    #: The file of `files` whose configuration makes the step's playbook the agent's system prompt
    #: (opencode's `opencode.json`, #2836). When the runner wrote it, the first prompt carries the task
    #: without the playbook; when it did not (the repository has its own), the playbook stays in it.
    instructions_file: str | None = None

    def materialize_home(self, home: Path) -> list[str]:
        """Writes `home_files` under the agent's `$HOME`. The directory belongs to the run, so
        nothing there is the project's, and a file left by a replay of the same run is replaced."""
        return LaunchPlan(command=[], files=self.home_files).materialize(home, overwrite=True)

    def materialize(
        self, workspace: Path, *, overwrite: bool = False, replace: Collection[str] = ()
    ) -> list[str]:
        """Write the backend's configuration without ever overwriting a file of the repository.

        A `CLAUDE.md` or a `.mcp.json` already present belongs to the project: it is
        authoritative. Returns the list of the files actually written, to exclude them from git.
        `replace` names files present that are NOT the repository's — an earlier attempt of the run left
        them in a kept tree (ADR 0315 §8): they are removed, following no link, and written again, so they
        are this run's and excluded as such.
        """
        written: list[str] = []
        for relative, content in self.files.items():
            target = workspace / relative
            if relative in replace:
                safe_files.remove(workspace, relative)
            elif target.exists() and not overwrite:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            if relative.endswith(".sh"):
                target.chmod(0o755)
            written.append(relative)
        return written


def openai_v1_base_url(base_url: str) -> str:
    """The gateway's OpenAI base URL, ending in `/v1`. The platform names its gateway by its root
    (`http://litellm:4000`); a client that appends `/responses` to what it is given needs the `/v1`
    (the loopback listener does the same, `loopback/model.py`)."""
    base = base_url.rstrip("/")
    return base if base.endswith("/v1") else f"{base}/v1"


class Backend:
    """Contract of an ACP backend."""

    name: ClassVar[str] = "base"
    capabilities: ClassVar[frozenset[str]] = frozenset({"acp"})
    model_constraint: ClassVar[tuple[str, ...]] = ()
    #: Where the backend reads an agent's skills (ADR 0033); `None`: it reads none, and the runner
    #: puts them under `.tranibor/skills` with their index in the prompt.
    skills_dir: ClassVar[str | None] = None
    #: The shell filters its launch plan wires (ADR 0055). Another one asked of it is not applied,
    #: and the run says so.
    shell_filters: ClassVar[frozenset[str]] = frozenset()
    #: Whether the agent's model calls can go through the runner's loopback model listener (ADR 0146 §7):
    #: it serves the OpenAI, Anthropic and Gemini shapes, so a backend that speaks another keeps the
    #: run's key in its container, and the run says so.
    loopback_model: ClassVar[bool] = True
    #: The providers whose subscription the backend's agent is the vendor's own CLI for (ADR 0264 §5): Claude
    #: Code's `anthropic`, and no other backend's. Placement offers a subscription run to no other backend.
    subscriptions: ClassVar[frozenset[SubscriptionProvider]] = frozenset()

    #: Whether the agent waits without end at start for an MCP server that does not answer (goose 1.9.0,
    #: #2757): the runner then probes the servers and leaves out the one that is down.
    waits_for_mcp_at_start: ClassVar[bool] = False
    #: Whether the backend's own configuration carries the run's reasoning effort (ADR 0255 §4). Inside a
    #: container the loopback listener writes it into the model call whatever the backend; a backend that
    #: is neither carries nothing, and the run says `backend_without_effort`.
    native_effort: ClassVar[bool] = False

    @staticmethod
    def effort_of(model: ModelRef) -> str | None:
        """The run's applied effort (`low` to `max`), or `None` for `auto` (ADR 0255)."""
        value = model.params.get("effort")
        return value if value in LEVELS else None

    def launch_plan(self, stage_input: StageInput, workspace: Path) -> LaunchPlan:
        raise NotImplementedError

    def model_env(self, model: ModelRef, key: str | None) -> dict[str, str]:
        raise NotImplementedError

    def subscription_model(self, model: ModelRef) -> ModelRef:
        """The run's model as the backend's vendor knows it, for a run on its person's own subscription
        (ADR 0264 §3): the model the launch plan and `model_env` then pin. As it is for a backend that is no
        vendor's CLI (`subscriptions` is empty)."""
        return model

    def subscription_env(self, home: Path) -> dict[str, str]:
        """What the vendor's CLI of a subscription run reads besides its model and its token, given the run's
        own `$HOME`: nothing for a backend that is no vendor's CLI."""
        return {}

    def subscription_session_meta(self) -> dict[str, Any]:
        """The `_meta` a subscription run's session is opened with, so that the vendor's CLI also sends what
        it knows of the tokens and of the plan (ADR 0304 §1): nothing for a backend that has no such thing."""
        return {}

    # ───────────────────────── shared tools ─────────────────────────

    @staticmethod
    def mcp_servers(stage_input: StageInput) -> list[dict[str, Any]]:
        """MCP servers mounted in the session: `tranibor-tools` and the memory."""
        servers: list[dict[str, Any]] = []
        for name, server in stage_input.tools.mcp.items():
            if server.url:
                # `headers` is REQUIRED by the ACP schema for an HTTP server, even empty:
                # omitting it made `session/new` refuse with "Invalid params" and a
                # tree of zod errors where the missing field is hard to read.
                # An HTTP MCP server carries its authentication in headers; here, what
                # is declared in `env` stands in for it.
                servers.append(
                    {
                        "name": name,
                        "type": "http",
                        "url": server.url,
                        "headers": [{"name": k, "value": v} for k, v in server.env.items()],
                    }
                )
            elif server.command:
                servers.append(
                    {
                        "name": name,
                        "type": "stdio",
                        "command": server.command[0],
                        "args": list(server.command[1:]),
                        "env": [{"name": k, "value": v} for k, v in server.env.items()],
                    }
                )
        return servers

    @staticmethod
    def mcp_config_json(stage_input: StageInput) -> str:
        """MCP configuration in the most common format (`mcpServers`)."""
        servers: dict[str, Any] = {}
        for name, server in stage_input.tools.mcp.items():
            if server.url:
                servers[name] = {"type": "http", "url": server.url}
            else:
                servers[name] = {
                    "command": server.command[0],
                    "args": list(server.command[1:]),
                    "env": server.env,
                }
        return json.dumps({"mcpServers": servers}, indent=2, ensure_ascii=False)

    @staticmethod
    def openai_env(model: ModelRef, key: str | None) -> dict[str, str]:
        if not key:
            # No run key: the deployment has no gateway and the agent brings
            # its own credentials (subscription, provider key placed in the pod).
            # Writing an empty key here would OVERWRITE them: the backend would talk to the right model
            # without being able to authenticate, and the error would say "401", not "key erased".
            return {"OPENAI_MODEL": model.litellm_model}
        return {
            "OPENAI_BASE_URL": model.base_url,
            "OPENAI_API_KEY": key,
            "OPENAI_MODEL": model.litellm_model,
        }

    @staticmethod
    def anthropic_env(model: ModelRef, key: str | None) -> dict[str, str]:
        if not key:
            # Same reason as `openai_env`: without a run key, we do not touch the pod's
            # authentication variables.
            return {"ANTHROPIC_MODEL": model.litellm_model}
        return {
            "ANTHROPIC_BASE_URL": model.base_url,
            "ANTHROPIC_AUTH_TOKEN": key,
            "ANTHROPIC_API_KEY": key,
            "ANTHROPIC_MODEL": model.litellm_model,
        }

    def validate_model(self, model: ModelRef) -> None:
        """Hard constraint of the backend, checked on the **real** model.

        A platform alias (`platform/standard`) says nothing about the model's family: it is
        `provider_model`, filled in by the resolver from the gateway's catalogue, that carries it.
        Failing that, we fall back on the name called: a direct identifier
        (`anthropic/claude-sonnet-5`) is checked as is.
        """
        effective = (model.provider_model or model.litellm_model).lower()
        if self.model_constraint and not any(token in effective for token in self.model_constraint):
            reason = BACKEND_MODEL_CONSTRAINT_REASONS.get(self.name)
            raise ValueError(
                f"the backend `{self.name}` only accepts "
                f"{' / '.join(self.model_constraint)} models (got `{model.litellm_model}`"
                + (f" → `{model.provider_model}`" if model.provider_model else "")
                + ")"
                + (f": {reason}" if reason else "")
            )

    @staticmethod
    def api_format(model: ModelRef) -> ApiFormat:
        return model.api_format
