# SPDX-License-Identifier: Apache-2.0
"""`tranibor-runner serve-turn`: one conversation turn, run by Claude Code on its person's subscription
(S89-38, ADR 0262 §11, ADR 0264 §10).

The daemon of a personal outpost starts it for one `conversation_turn` offer it claimed: `TRANIBOR_RUN_ID` is
the turn's id (`turn-{conversation}-{n}`), `TRANIBOR_RUN_TOKEN` the run token minted at the claim, which
speaks
for this turn on the internal session routes only, and the person's Claude token is in the environment, for
the
vendor's CLI alone (`subscription.vendor_environment`). The runner

- takes the turn from the platform (instructions, the platform's history, the person's message);
- starts the vendor's CLI (`claude-agent-acp`) under a configuration directory of its own,
`CLAUDE_CONFIG_DIR`,
  never the person's `~/.claude`, in a workspace of its own whose `CLAUDE.md` is the instructions (project
  memory), with the platform's tools on one MCP listener of the runner's loopback (`tranibor`) and no other
  server, and none of the CLI's built-in tools: they are denied twice, in the configuration's `settings.json`
  and by the permission handler, which allows `mcp__tranibor__*` only. The runner serves the CLI no file
  and no
  terminal;
- starts the CLI from `subscription.vendor_cli_base`, the token by name and the model's pins, and removes
  every gateway variable (`ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_BASE_URL`, ...): an API key
  would outrank the subscription;
- reopens the CLI's session of the previous turn (`session/load`) when what the platform sends is exactly what
  the runner left it with (the previous turn, the instructions' digest, the history's digest), else opens a
  new
  session and tells the model the history in a recap;
- posts what the CLI says as numbered deltas, batched, with a tail held back so that no copy of the token is
  cut in two, and the answer once, when the turn ends; every URL and body that leaves goes through the run's
  `Scrubber` first (ADR 0264 §6).

Between turns the runner keeps no platform credential: its state is the CLI's session id, the last turn it
recorded and two digests (`TurnMemory`). The platform's history is the conversation's truth; the CLI's session
is a cache of it.

The routes of the turn are the contract's (S89-08, openapi `nextAgentSessionTurn`,
`postAgentSessionTurnDeltas`, `postAgentSessionTurnResult`): `GET turns/next`, `POST turns/{turn_id}/deltas`
and `POST turns/{turn_id}`; `TurnClient` speaks them and the tools routes of S89-35. The models below carry
the contract's names and fields (`AgentSessionTurn`, `AgentSessionTurnResult`, ...): the contract has no
generated Python model for them, so the test of the client validates every request against the openapi.
The platform pins no model on a person's own machine: the CLI's default for the person's plan applies.

On a runner of the platform (`TRANIBOR_RUN_PLACE=platform`, S89-97, ADR 0307) the same command serves a turn
on the account its person lent. Five things differ. The turn names the model and the effort. The CLI is given
the names of the platform's tools, hundreds of them, and loads the ones it uses (`ToolSearch`), and none of
its own. It reaches its vendor through the runner's loopback tunnel (`vendor_tunnel`). Nothing outlives the
turn: its directory is a temporary one, its CLI keeps no memory, and every turn tells the model the history.
The result says the tokens the CLI counted and what the vendor said of the plan (`subscription_meter`).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import secrets
import signal
import tempfile
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from tranibor_contracts.enums import SubscriptionProvider
from tranibor_core.hosted import parse_turn_run_id
from tranibor_core.subscription_credentials import SUBSCRIPTION_SHAPES
from tranibor_core.subscription_usage import COUNTERS, MAX_COUNT, MODEL_USAGE_EVENT, PLAN_USAGE_EVENT

from .acp.client import (
    AcpClient,
    AgentDidNotStartError,
    AgentProtocolError,
    PromptOutcome,
    started_session,
)
from .acp.guard import TurnGuard
from .backends import backend_version
from .backends.claude_code import CLAUDE_CODE_QUIET_ENV, CONFIG_DIR_VARIABLE, ClaudeCodeBackend
from .budget import subscription_limit, subscription_signed_out
from .config import RunnerSettings
from .exits import Exit
from .guardrails import Decision
from .loopback import Loopback
from .serve_session import SessionApiError, SessionClient, SessionEndedError, SessionToolsMcp
from .subscription import (
    GATEWAY_VARIABLES,
    PLATFORM_PLACE,
    Scrubber,
    limit_summary,
    placed_for_a_subscription,
    signed_out_summary,
    token_values,
    vendor_cli_base,
    vendor_environment,
)
from .subscription_meter import SubscriptionMeter
from .vendor_tunnel import vendor_tunnel

#: The one MCP server the CLI is given: the platform's tools for the turn. Its tools are `mcp__tranibor__*`.
TURN_MCP = "tranibor"
#: What the permission handler allows, and nothing else.
ALLOWED_TOOL_PREFIX = f"mcp__{TURN_MCP}__"
#: Every built-in tool of Claude Code that reads, writes, runs or reaches out: denied in `settings.json`. The
#: permission handler is the second wall, and denies anything not named `mcp__tranibor__*`, this list or not.
BUILTIN_TOOLS = (
    "Agent",
    "Bash",
    "BashOutput",
    "Edit",
    "ExitPlanMode",
    "Glob",
    "Grep",
    "KillShell",
    "LS",
    "MultiEdit",
    "NotebookEdit",
    "NotebookRead",
    "Read",
    "Skill",
    "SlashCommand",
    "Task",
    "TodoWrite",
    "WebFetch",
    "WebSearch",
    "Write",
)
#: The vendor's CLI as the runner starts it: the backend's own adapter, never a command the platform names.
ADAPTER = ("claude-agent-acp",)
#: The CLI's own tool that loads another's description, the one it keeps when it loads them on demand; it asks
#: no permission, and reads nothing but the platform's list.
TOOL_SEARCH = "ToolSearch"
#: What the CLI starts with to load tools on demand, which it only does by itself on its vendor's own address.
ON_DEMAND_ENV = {"ENABLE_TOOL_SEARCH": "true"}
#: Nothing of a turn is kept where the next one is another person's.
FORGETFUL_ENV = {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
#: A conversation's id as it names a directory: nothing that climbs out of the state directory.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
#: The reasons a turn's result carries (the web's own messages, S89-41).
#: The statuses of `AgentSessionTurnResult` a runner's turn ends with.
Status = Literal[
    "answered",
    "failed",
    "timeout",
    "max_turns",
    "cancelled",
    "subscription_limited",
    "subscription_unauthorized",
]
Continuity = Literal["warm", "loaded", "recap", "new"]
STATUS_ANSWERED: Status = "answered"
STATUS_FAILED: Status = "failed"
STATUS_UNAUTHORIZED: Status = "subscription_unauthorized"
STATUS_LIMITED: Status = "subscription_limited"
STATUS_MAX_TURNS: Status = "max_turns"
STATUS_TIMEOUT: Status = "timeout"
STATUS_CANCELLED: Status = "cancelled"
#: The contract's bounds of a delta batch.
CHUNK_CHARS = 8192
BATCH_CHUNKS = 64
#: What the recap says first and last, and how much history it carries at most.
RECAP_HEAD = "[The conversation so far, as the platform kept it. Continue from it; do not repeat it.]"
RECAP_TAIL = "[The person's new message:]"
RECAP_CHARS = 48_000
#: A delta goes out once this many seconds passed since the last, or this many characters wait.
FLUSH_SECONDS = 0.25
FLUSH_CHARS = 2048
#: What stays unsent while a turn goes on, at least, so that a copy of the token is never cut between two
#: deltas (a token is far shorter); longer when the exact forms are.
HOLD_BACK = 96
_STARTERS = re.compile(
    r"(?:sk-ant-o[ar]?t?\d{0,2}-?|ya29\.?|1//0?)[A-Za-z0-9_-]*\Z|claudeAiOauth[\"']?\s*:?\Z"
)
_SHAPES = tuple(re.compile(pattern) for _, pattern in SUBSCRIPTION_SHAPES)


# ───────────────────────── what the platform tells the runner ─────────────────────────


class TurnMessage(BaseModel):
    """`AgentSessionHistoryMessage`."""

    model_config = ConfigDict(extra="ignore")

    role: Literal["user", "assistant"]
    text: str = ""


class TurnLimits(BaseModel):
    """`AgentSessionTurnLimits`: what bounds the turn; the runner enforces each."""

    model_config = ConfigDict(extra="ignore")

    max_tool_calls: int = Field(ge=0)
    max_minutes: int = Field(ge=1)
    builtin_web_tools: bool = False


class TurnInput(BaseModel):
    """`AgentSessionTurn` as the runner reads it from `turns/next`: what it needs, nothing of the platform's
    own. The conversation is the run id's, the person's message is `input`."""

    model_config = ConfigDict(extra="ignore")

    turn_id: str
    input: str
    number: int = Field(ge=1)
    instructions: str = ""
    instructions_sha256: str | None = None
    history: list[TurnMessage] = Field(default_factory=list)
    answered_turns: int = Field(default=0, ge=0)
    limits: TurnLimits = Field(default_factory=lambda: TurnLimits(max_tool_calls=25, max_minutes=10))
    #: The vendor's own id of the model, and the effort, for a turn on a lent account.
    model: str | None = None
    effort: str | None = None
    tools_on_demand: bool = False


class TurnChunk(BaseModel):
    """`AgentSessionTurnDelta`."""

    model_config = ConfigDict(extra="forbid")

    n: int = Field(ge=1)
    text: str = Field(max_length=CHUNK_CHARS)


class TurnDeltas(BaseModel):
    """`AgentSessionTurnDeltas`: at most `BATCH_CHUNKS` chunks of `CHUNK_CHARS`."""

    model_config = ConfigDict(extra="forbid")

    chunks: list[TurnChunk] = Field(min_length=1, max_length=BATCH_CHUNKS)


class TurnUsed(BaseModel):
    """`AgentSessionTurnUsed`: the tokens the CLI counted, all models together."""

    model_config = ConfigDict(extra="forbid")

    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0


class TurnResult(BaseModel):
    """`AgentSessionTurnResult`, the fields a runner's turn sets."""

    model_config = ConfigDict(extra="forbid")

    status: Status
    text: str = Field(default="", max_length=200_000)
    error: str | None = Field(default=None, max_length=4000)
    turns: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    continuity: Continuity | None = None
    adapter_version: str | None = Field(default=None, max_length=64)
    used: TurnUsed | None = None
    windows: dict[str, Any] | None = None


def digest_of(messages: list[TurnMessage]) -> str:
    """What two histories share when they are the same conversation word for word."""
    body = json.dumps([[m.role, m.text] for m in messages], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@dataclass
class TurnMemory:
    """All the runner keeps of a conversation between two turns (ADR 0262 §11): no platform credential, no
    text of the conversation, only what lets it recognise the same conversation again."""

    acp_session_id: str
    turn: int
    instructions_digest: str
    history_digest: str

    def matches(self, turn: TurnInput) -> bool:
        """The platform's history is the one this runner left after the previous turn, to the word."""
        return (
            self.turn == turn.number - 1
            and self.instructions_digest == digest_text(turn.instructions)
            and self.history_digest == digest_of(turn.history)
        )

    @classmethod
    def read(cls, path: Path) -> TurnMemory | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                str(raw["acp_session_id"]),
                int(raw["turn"]),
                str(raw["instructions_digest"]),
                str(raw["history_digest"]),
            )
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write(self, path: Path) -> None:
        body = json.dumps(self.__dict__, sort_keys=True)
        temporary = path.with_name(path.name + ".new")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(body)
        temporary.replace(path)


class LeaseLostError(RuntimeError):
    """The platform answered 409 `lease_lost`: this turn no longer speaks for the conversation."""


class DeltaOutOfOrderError(RuntimeError):
    """The platform answered 409 `delta_out_of_order`: its journal has a hole before this number."""


#: What the runner announces to the CLI it serves: no file, no terminal. The CLI's built-in tools are denied;
#: this is what keeps it from asking the runner for a file by the protocol instead.
NO_FILES = {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}


class TurnAcpClient(AcpClient):
    """The ACP client of a turn: it announces `NO_FILES` at `initialize`."""

    async def initialize(self, client_capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
        return await super().initialize(client_capabilities or NO_FILES)


class TurnClient(SessionClient):
    """The runner's calls to `/internal/agent-sessions/{conversation}`: the turn, its deltas, its result
    (the contract's `turns/next`, `turns/{turn_id}/deltas`, `turns/{turn_id}`) and the tools the SessionClient
    already speaks. A 409 `lease_lost` is the lease lost: the turn is over, whatever the agent does."""

    async def _request(self, method: str, suffix: str, **kwargs: Any) -> httpx.Response:
        try:
            return await super()._request(method, suffix, **kwargs)
        except SessionApiError as refused:
            if refused.status_code == 409:
                if "delta_out_of_order" in str(refused):
                    raise DeltaOutOfOrderError(str(refused)) from refused
                raise LeaseLostError(str(refused)) from refused
            raise

    async def fetch_turn(self) -> TurnInput:
        """The claimed turn; a 204 (none waits) is a turn the runner cannot serve."""
        document = await self.next_turn(0)
        if document is None:
            raise SessionApiError(204, "no turn waits")
        return TurnInput.model_validate(document)

    async def post_deltas(self, turn_id: str, chunks: list[TurnChunk]) -> int:
        """One batch; the last number the platform's journal holds (`last_n`)."""
        body = TurnDeltas(chunks=chunks).model_dump()
        answer = await self._request("POST", f"/turns/{turn_id}/deltas", json=body)
        return int(answer.json()["last_n"])

    async def post_result(self, turn_id: str, result: TurnResult) -> None:
        await self.post_turn(turn_id, result.model_dump(exclude_none=True))


# ───────────────────────── what the turn used ─────────────────────────


@dataclass
class TurnTold:
    """What the vendor's CLI said a turn used, and of its person's plan (ADR 0304), numbers only."""

    used: dict[str, int] = field(default_factory=lambda: dict.fromkeys(COUNTERS, 0))
    windows: dict[str, Any] = field(default_factory=dict)

    async def hear(self, event: str, payload: dict[str, Any]) -> None:
        if event == MODEL_USAGE_EVENT:
            for tally in payload["models"].values():
                for name in COUNTERS:
                    self.used[name] = min(self.used[name] + tally[name], MAX_COUNT)
        elif event == PLAN_USAGE_EVENT:
            self.windows.update(payload["windows"])


# ───────────────────────── what the CLI is told ─────────────────────────


def on_demand_meta() -> dict[str, Any]:
    """A subscription run's session, whose one built-in tool loads the platform's."""
    asked = ClaudeCodeBackend().subscription_session_meta()["claudeCode"]
    return {"claudeCode": {**asked, "options": {"tools": [TOOL_SEARCH]}}}


def cli_settings(model: str | None) -> dict[str, Any]:
    """The runner-owned `settings.json` of the CLI's configuration directory: every built-in tool denied, no
    hook, no environment, no project MCP server (the first wall; the permission handler is the second)."""
    settings: dict[str, Any] = {
        "permissions": {"deny": list(BUILTIN_TOOLS), "allow": [], "ask": []},
        "enableAllProjectMcpServers": False,
        "enabledMcpjsonServers": [],
        "hooks": {},
        "env": {},
        "includeCoAuthoredBy": False,
    }
    if model:
        settings["model"] = model
    return settings


def tool_named(params: dict[str, Any]) -> str:
    """The tool a permission request is for, as the CLI names it: its own name when it gives one, else the
    request's title."""
    call = params.get("toolCall") or params.get("tool_call") or {}
    if not isinstance(call, dict):
        return ""
    meta = (call.get("_meta") or {}).get("claudeCode") if isinstance(call.get("_meta"), dict) else None
    named = meta.get("toolName") if isinstance(meta, dict) else None
    return str(named or call.get("title") or call.get("name") or "")


async def only_the_platforms_tools(params: dict[str, Any]) -> tuple[bool, str]:
    """The second wall: the CLI may call `mcp__tranibor__*` and nothing else, whatever `settings.json`
    says."""
    name = tool_named(params)
    if name.startswith(ALLOWED_TOOL_PREFIX) and len(name) > len(ALLOWED_TOOL_PREFIX):
        return True, "the platform's tool"
    return False, f"a conversation turn on a runner may use the platform's tools only, not `{name[:100]}`"


class PlatformToolsOnly:
    """The MCP listener's judge: it serves one server, so every call that reaches it is a platform tool."""

    def decide(self, params: dict[str, Any]) -> Decision:
        return Decision(True, "the platform's tool", "other", "")


class TurnToolsMcp(SessionToolsMcp):
    """The turn's tools, one call at a time: the platform numbers the sources and the steps of a turn in the
    order of its calls, and keeps that count between two of them (S89-97)."""

    def __init__(self, client: SessionClient) -> None:
        super().__init__(client, PlatformToolsOnly(), _no_journal, server=TURN_MCP)
        self._one = asyncio.Lock()

    async def _call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        async with self._one:
            return await super()._call(tool, arguments)


def recap_of(history: list[TurnMessage]) -> str:
    """The history in words, newest last, as much as fits."""
    lines: list[str] = []
    used = 0
    for message in reversed(history):
        line = f"{'Person' if message.role == 'user' else 'You'}: {message.text}"
        if used + len(line) > RECAP_CHARS and lines:
            lines.append("(earlier messages left out)")
            break
        lines.append(line[:RECAP_CHARS])
        used += len(line)
    return "\n".join([RECAP_HEAD, *reversed(lines)])


# ───────────────────────── deltas ─────────────────────────


class DeltaStream:
    """What the CLI says, posted as numbered deltas: batched, and scrubbed of its person's token.

    A delta is the scrubbed text of a stretch of what was said. The stretch never ends inside a copy of the
    token (exact, or of a subscription shape) nor where one may be starting: the end of the text is held back
    until the turn ends (`flush(final=True)`), and a copy found across the cut moves the cut before it. So the
    deltas, put end to end, are the answer's text, and none holds half a token."""

    def __init__(self, client: TurnClient, scrubber: Scrubber, turn_id: str, lost: asyncio.Event) -> None:
        self.client = client
        self.scrubber = scrubber
        self.turn_id = turn_id
        self.lost = lost
        self.raw = ""
        self._sent = 0  # how much of `raw` went out
        self.posted = 0  # the number of the last chunk
        self.broken = False  # the platform's journal has a hole: no more deltas, the answer carries the text
        self._last = time.monotonic()
        self._hold = max([HOLD_BACK, *(len(form) for form in scrubber.forms)])

    def hear(self, text: str) -> None:
        self.raw += text

    @property
    def text(self) -> str:
        """The answer: all that was said, scrubbed."""
        return self.scrubber.text(self.raw)

    async def maybe_flush(self) -> None:
        waiting = len(self.raw) - self._sent
        if waiting >= FLUSH_CHARS or (waiting and time.monotonic() - self._last >= FLUSH_SECONDS):
            await self.flush()

    def _cut(self, final: bool) -> int:
        end = len(self.raw)
        if final:
            return end
        cut = max(self._sent, end - self._hold)
        if started := _STARTERS.search(self.raw, self._sent):
            cut = min(cut, started.start())
        # A copy that straddles the cut is left for the next delta, whole.
        for form in self.scrubber.forms:
            at = self.raw.find(form, self._sent)
            while at != -1:
                if at < cut < at + len(form):
                    cut = at
                at = self.raw.find(form, at + 1)
        for shape in _SHAPES:
            for found in shape.finditer(self.raw, self._sent):
                if found.start() < cut < found.end():
                    cut = found.start()
        return max(cut, self._sent)

    async def flush(self, *, final: bool = False) -> None:
        cut = self._cut(final)
        if cut <= self._sent:
            return
        piece = self.scrubber.text(self.raw[self._sent : cut])
        self._sent, self._last = cut, time.monotonic()
        if self.lost.is_set() or not piece:
            return
        if self.broken:
            return
        chunks = [
            TurnChunk(n=self.posted + i + 1, text=piece[at : at + CHUNK_CHARS])
            for i, at in enumerate(range(0, len(piece), CHUNK_CHARS))
        ]
        self.posted += len(chunks)
        for first in range(0, len(chunks), BATCH_CHUNKS):
            if not await self._post(chunks[first : first + BATCH_CHUNKS]):
                return

    async def _post(self, batch: list[TurnChunk]) -> bool:
        """One batch, retried; false when the stream must stop (lease lost, hole in the journal)."""
        for attempt in range(3):
            try:
                await self.client.post_deltas(self.turn_id, batch)
                return True
            except (LeaseLostError, SessionEndedError):
                self.lost.set()
                return False
            except DeltaOutOfOrderError:
                self.broken = True
                return False
            except (SessionApiError, httpx.HTTPError):
                await asyncio.sleep(0.2 * (attempt + 1))
        # A delta is a courtesy: the answer carries the whole text. The gap is the platform's to see: the next
        # batch is out of order, and ends the stream.
        return True


# ───────────────────────── the server ─────────────────────────


@dataclass
class Ended:
    """How a turn ended, before it is posted."""

    status: Status = STATUS_ANSWERED
    error: str | None = None
    exit: Exit = Exit.OK


class TurnServer:
    """Runs one conversation turn."""

    def __init__(self, settings: RunnerSettings) -> None:
        self.settings = settings
        self.stopping = asyncio.Event()
        #: For tests only: the platform's transport, the agent's command.
        self.api_transport: httpx.AsyncBaseTransport | None = None
        self.command: list[str] | None = None
        self.cancel_grace_s = 10.0
        #: Whether a cancel was asked before the agent's prompt returned: a cancel after a finished answer
        #: does not take the answer back.
        self._cancelled_in_prompt = False

    def stop(self) -> None:
        self.stopping.set()

    # -- where things are --

    @property
    def on_the_platform(self) -> bool:
        """In a pod of the platform, on an account its person lent; else on their own machine."""
        return self.settings.run_place == PLATFORM_PLACE

    @contextlib.asynccontextmanager
    async def _way_out(self, provider: SubscriptionProvider) -> AsyncIterator[dict[str, str]]:
        """The proxy variables the CLI needs in a pod; on a person's machine, the daemon's are kept."""
        if not self.on_the_platform:
            yield {}
            return
        async with vendor_tunnel(self.settings, provider) as proxied:
            yield proxied

    @contextlib.contextmanager
    def _root(self) -> Iterator[Path]:
        """Where the conversation's files live: kept for the next turn on a person's machine, gone with
        this one in a pod."""
        if not self.on_the_platform:
            yield self.state_root()
            return
        with tempfile.TemporaryDirectory(prefix="tranibor-turn-") as root:
            yield Path(root)

    def state_root(self) -> Path:
        configured = self.settings.turn_state_dir
        if configured is not None and str(configured) not in ("", "."):
            return configured
        base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        return Path(base) / "tranibor" / "turns"

    def _prepare(self, root: Path, conversation: str, turn: TurnInput) -> tuple[Path, Path, Path, Path]:
        """`(directory, config dir, home, workspace)` of the conversation, written for this turn: the CLI's
        settings, and the instructions as its project memory."""
        directory = root / conversation
        config, home, workspace = directory / "config", directory / "home", directory / "workspace"
        for path in (root, directory, config, home, workspace):
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
        (config / "settings.json").write_text(
            json.dumps(cli_settings(turn.model), indent=2), encoding="utf-8"
        )
        (workspace / "CLAUDE.md").write_text(turn.instructions, encoding="utf-8")
        return directory, config, home, workspace

    def _environment(
        self, config: Path, home: Path, turn: TurnInput, proxied: dict[str, str]
    ) -> dict[str, str]:
        """What the CLI starts from beyond `vendor_cli_base`: its home, its configuration directory and the
        token by name, last; on a runner of the platform, the turn's effort, its tools on demand and the way
        to the vendor too. No gateway variable, whatever the runner's own environment holds."""
        env: dict[str, str] = {"HOME": str(home), CONFIG_DIR_VARIABLE: str(config), **CLAUDE_CODE_QUIET_ENV}
        if self.on_the_platform:
            env |= FORGETFUL_ENV | proxied
        if turn.tools_on_demand:
            env |= ON_DEMAND_ENV
        if turn.effort:
            env["CLAUDE_CODE_EFFORT_LEVEL"] = turn.effort
        env = {name: value for name, value in env.items() if name not in GATEWAY_VARIABLES}
        env.update(vendor_environment(self.settings.run_provider))
        return env

    # -- the turn --

    async def serve(self) -> Exit:
        settings = self.settings
        parsed = parse_turn_run_id(settings.run_id)
        if parsed is None or not _NAME.fullmatch(parsed[0]):
            return Exit.INPUT_NOT_FOUND
        conversation, number = parsed
        if (
            not placed_for_a_subscription(settings.run_place)
            or settings.run_provider is not SubscriptionProvider.ANTHROPIC
        ):
            return Exit.SUBSCRIPTION_OFF_RUNNER
        if settings.run_credential.value != "subscription":
            return Exit.SUBSCRIPTION_OFF_RUNNER
        scrubber = Scrubber(token_values(settings.run_provider))
        client = TurnClient(
            settings.api_url,
            conversation,
            settings.run_token,
            transport=self.api_transport,
            rewrite=scrubber.request,
        )
        try:
            try:
                turn = await client.fetch_turn()
            except (SessionEndedError, LeaseLostError):
                return Exit.OK
            except (SessionApiError, httpx.HTTPError, ValidationError, ValueError):
                return Exit.INPUT_NOT_FOUND
            if turn.turn_id != settings.run_id or turn.number != number:
                return Exit.INPUT_NOT_FOUND
            async with self._way_out(settings.run_provider) as proxied:
                with self._root() as root:
                    return await self._run(
                        client, scrubber, self._prepare(root, conversation, turn), turn, proxied
                    )
        finally:
            await client.aclose()

    async def _run(
        self,
        client: TurnClient,
        scrubber: Scrubber,
        places: tuple[Path, Path, Path, Path],
        turn: TurnInput,
        proxied: dict[str, str],
    ) -> Exit:
        directory, config, home, workspace = places
        told = TurnTold()
        memory_path = directory / "memory.json"
        lost = asyncio.Event()
        stream = DeltaStream(client, scrubber, turn.turn_id, lost)
        speaking = {"on": False}

        async def on_update(params: dict[str, Any]) -> None:
            update = params.get("update", params)
            if speaking["on"] and update.get("sessionUpdate") == "agent_message_chunk":
                content = update.get("content")
                text = content.get("text") if isinstance(content, dict) else None
                if isinstance(text, str) and text:
                    stream.hear(text)
                    await stream.maybe_flush()

        tools = TurnToolsMcp(client)
        #: What the CLI must present to the listener: another process on this machine cannot call the
        #: platform's tools with the turn's authority without it.
        bearer = secrets.token_urlsafe(32)
        tools.bearer = bearer
        agent = TurnAcpClient(
            self.command or list(ADAPTER),
            cwd=str(workspace),
            env=self._environment(config, home, turn, proxied),
            on_update=on_update,
            on_permission=only_the_platforms_tools,
            write_guard=_no_writes,
            unset=GATEWAY_VARIABLES,
            base=vendor_cli_base(),
            guard=self._guard(turn),
            session_meta=on_demand_meta() if turn.tools_on_demand else None,
            on_extension=SubscriptionMeter(told.hear),
        )
        ended: Ended
        outcome: PromptOutcome | None = None
        answer = ""
        remembered = TurnMemory.read(memory_path)
        continuity: Continuity = "new"
        try:
            # Port 0: the kernel hands the listener its port, bound once; it is read back, never probed.
            async with Loopback(None, tools, None, ports=(0, 0, 0)) as loopback:
                mcp_servers = [
                    {
                        "name": TURN_MCP,
                        "type": "http",
                        "url": f"http://127.0.0.1:{loopback.mcp_port}/mcp/{TURN_MCP}",
                        "headers": [{"name": "Authorization", "value": f"Bearer {bearer}"}],
                    }
                ]
                try:
                    async with started_session(agent, _noop) as running:
                        continuity = await self._open_session(
                            running, turn, remembered, str(workspace), mcp_servers
                        )
                        # What a session/load replayed is not this turn's: not its calls, not its words.
                        running.forget_replay(self._guard(turn))
                        outcome, ended = await self._prompt(
                            running, turn, continuity == "recap", stream, speaking, lost
                        )
                        answer = stream.text
                        ended = self._judge(running, outcome, ended, answer)
                        if ended.status not in (STATUS_LIMITED, STATUS_UNAUTHORIZED):
                            # The CLI says those two as if it answered: held back till now, and dropped.
                            await stream.flush(final=True)
                except AgentDidNotStartError as failed:
                    ended = self._did_not_start(agent, failed)
                    answer = ""
        except OSError as unreachable:
            ended = Ended(
                STATUS_FAILED,
                f"the runner's MCP listener could not start: {unreachable}",
                Exit.AGENT_UNREACHABLE,
            )
        if lost.is_set():
            return Exit.OK  # the lease is gone: nothing more of this turn is the platform's to hear
        result = TurnResult(
            status=ended.status,
            text=answer if ended.status == STATUS_ANSWERED else "",
            error=(ended.error or None) if ended.status != STATUS_ANSWERED else None,
            turns=outcome.turns if outcome else 0,
            tool_calls=tools.calls if self.on_the_platform else outcome.tool_calls if outcome else 0,
            continuity=continuity,
            adapter_version=backend_version("claude-code"),
            used=TurnUsed(**told.used) if self.on_the_platform else None,
            windows=told.windows if self.on_the_platform else None,
        )
        try:
            await client.post_result(turn.turn_id, result)
        except (LeaseLostError, SessionEndedError):
            return Exit.OK
        except (SessionApiError, httpx.HTTPError):
            return Exit.INPUT_NOT_FOUND
        if ended.status == STATUS_ANSWERED and outcome is not None and agent.session_id:
            TurnMemory(
                agent.session_id,
                turn.number,
                digest_text(turn.instructions),
                digest_of(
                    [
                        *turn.history,
                        TurnMessage(role="user", text=turn.input),
                        TurnMessage(role="assistant", text=answer),
                    ]
                ),
            ).write(memory_path)
        return ended.exit

    def _guard(self, turn: TurnInput) -> TurnGuard:
        """The turn's bound on tool calls. A tool loaded on demand takes a call of its own first; the platform
        counts its tools' calls itself, and this bounds the CLI's loop. 0 is a policy without a ceiling."""
        calls = turn.limits.max_tool_calls * (2 if turn.tools_on_demand else 1)
        return TurnGuard(max_turns=calls or None, loop_threshold=self.settings.loop_threshold)

    async def _open_session(
        self,
        agent: AcpClient,
        turn: TurnInput,
        remembered: TurnMemory | None,
        cwd: str,
        servers: list[dict[str, Any]],
    ) -> Continuity:
        """Opens the CLI's session: the previous one when the platform's history is what the runner left
        (`loaded`), else a new one: `recap` when there is a history to tell the model, `new` for a first
        turn. Returns the contract's `continuity`."""
        if remembered is not None and remembered.matches(turn) and agent.can_load_session:
            try:
                await agent.load_session(remembered.acp_session_id, cwd, servers)
                return "loaded"
            except AgentProtocolError:
                pass  # the CLI lost it: the platform's history is the truth, told again
        await agent.new_session(cwd, servers)
        return "recap" if turn.history else "new"

    async def _prompt(
        self,
        agent: AcpClient,
        turn: TurnInput,
        recapped: bool,
        stream: DeltaStream,
        speaking: dict[str, bool],
        lost: asyncio.Event,
    ) -> tuple[PromptOutcome, Ended]:
        text = f"{recap_of(turn.history)}\n\n{RECAP_TAIL}\n{turn.input}" if recapped else turn.input
        speaking["on"] = True  # a session/load replays the conversation: that is not the turn's to say
        watcher = asyncio.create_task(self._watch(agent, lost))
        try:
            outcome = await agent.prompt(text, timeout=turn.limits.max_minutes * 60)
        finally:
            self._cancelled_in_prompt = self.stopping.is_set()
            watcher.cancel()
            with contextlib.suppress(BaseException):
                await watcher
            speaking["on"] = False
        return outcome, Ended(STATUS_ANSWERED)

    async def _watch(self, agent: AcpClient, lost: asyncio.Event) -> None:
        """A SIGTERM (the daemon's cancel) or a lost lease stops the CLI at its next checkpoint."""
        stop = asyncio.ensure_future(self.stopping.wait())
        gone = asyncio.ensure_future(lost.wait())
        try:
            await asyncio.wait({stop, gone}, return_when=asyncio.FIRST_COMPLETED)
            await agent.cancel()
        finally:
            stop.cancel()
            gone.cancel()

    def _judge(self, agent: AcpClient, outcome: PromptOutcome, ended: Ended, answer: str) -> Ended:
        """What the CLI's turn comes to: the person's subscription first (ADR 0264 §8), then the runner's own
        limits, then the agent's."""
        provider = self.settings.run_provider
        said = list(outcome.said)
        if agent.auth_required or (
            signed_out := subscription_signed_out(agent.stderr_tail, outcome.error_messages, [answer], said)
        ):
            how = signed_out_summary(
                (signed_out if not agent.auth_required else None) or "Authentication required",
                provider,
                self.settings.run_place,
            )
            return Ended(STATUS_UNAUTHORIZED, how, Exit.SUBSCRIPTION_SIGNED_OUT)
        if limit := subscription_limit(outcome.error_messages, [outcome.last_message], [answer]):
            return Ended(STATUS_LIMITED, limit_summary(limit), Exit.SUBSCRIPTION_LIMIT)
        if outcome.guard is not None:
            return Ended(
                STATUS_MAX_TURNS if outcome.guard == "max_turns" else STATUS_FAILED,
                f"the turn was stopped: {outcome.guard_detail or outcome.guard}",
            )
        if self._cancelled_in_prompt:
            return Ended(STATUS_CANCELLED, "the turn was cancelled")
        if outcome.stop_reason == "timeout":
            return Ended(STATUS_TIMEOUT, "the turn ran out of time")
        if outcome.stop_reason == "cancelled":
            return Ended(STATUS_CANCELLED, "the turn was cancelled")
        if outcome.stop_reason == "error" or outcome.errors:
            return Ended(STATUS_FAILED, "; ".join(outcome.error_messages)[:300] or "the agent failed")
        return ended

    def _did_not_start(self, agent: AcpClient, failed: AgentDidNotStartError) -> Ended:
        if agent.auth_required or subscription_signed_out(agent.stderr_tail, [str(failed)]):
            said = signed_out_summary(
                "Authentication required", self.settings.run_provider, self.settings.run_place
            )
            return Ended(STATUS_UNAUTHORIZED, said, Exit.SUBSCRIPTION_SIGNED_OUT)
        return Ended(
            STATUS_FAILED,
            f"the agent did not start ({failed.phase}): {str(failed)[:200]}",
            Exit.AGENT_UNREACHABLE,
        )


async def _noop(_: AcpClient) -> None:
    return None


async def _no_journal(_type: str, _payload: dict[str, Any]) -> None:
    """A turn posts no journal: the platform books its answer, its deltas and its counts, nothing of the
    agent's own events."""


def _no_writes(_: str) -> tuple[bool, str]:
    return False, "a conversation turn writes no file"


async def serve_turn(settings: RunnerSettings) -> Exit:
    """Runs the turn; a SIGTERM (the daemon's cancel) stops the CLI and posts the turn cancelled."""
    server = TurnServer(settings)
    loop = asyncio.get_running_loop()
    with contextlib.suppress(NotImplementedError, RuntimeError):
        loop.add_signal_handler(signal.SIGTERM, server.stop)
    return await server.serve()


__all__ = ["TurnClient", "TurnInput", "TurnMemory", "TurnServer", "serve_turn"]
