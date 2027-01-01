# SPDX-License-Identifier: Apache-2.0
"""Adapter interfaces (docs/plan/01 §1.9).

Every `Protocol` has a real implementation and an in-memory `Fake*`. The streams work against
the fakes until the real connector exists: that is what lets the thirteen streams move in
parallel without blocking each other.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol, runtime_checkable

from tranibor_contracts import ContextPack, InboundEvent, ProjectConfig
from tranibor_core.domain import (
    CodeEntry,
    CodeFile,
    CodeMatch,
    ExecRef,
    ExecStatus,
    Fact,
    GatewayModel,
    LaunchContext,
    LaunchSpec,
    Memory,
    Message,
    NewItem,
    Provenance,
    Spend,
    StageJobSpec,
    TrackerStateMapping,
    VirtualKey,
    WorkItemData,
)

from .decisions import DecisionCall, DecisionReply
from .oci.builder import BuildRequest, BuildResult
from .oci.signatures import SignatureVerdict


@runtime_checkable
class TrackerAdapter(Protocol):
    """The tracker is the human interface: Tranibor reflects the state, the cost and the proofs in it.

    `owns_items` says **who holds the ticket**. With GitHub or Jira, the ticket lives outside:
    Tranibor reads it back, reflects it, and discovers through `list_candidates` what is assigned
    to it. With the internal tracker there is no outside: Tranibor's database IS the tracker.
    Without this distinction, a ticket created by the platform (a promoted finding, a request
    typed in the front end) was never discovered: `list_candidates` returned an empty list, and
    the ticket stayed in `inbox` forever. Seen on the bench of 2026-09-23.

    `create_item` is also what files a person's request from the board or MCP in an external
    tracker (ADR 0059): the work item is then recorded under the key it returns.
    """

    #: False when Tranibor's database is the source (see `tracker: internal`).
    owns_items: bool

    async def fetch_item(self, key: str) -> WorkItemData: ...
    async def create_item(self, data: NewItem) -> str: ...
    async def set_state(self, key: str, state_mapping: TrackerStateMapping) -> None: ...
    async def upsert_status_comment(self, key: str, markdown: str, marker: str) -> None: ...
    #: Closes a delivered work item (S22-28). Idempotent: closing a closed item does nothing.
    async def close_item(self, key: str) -> None: ...
    async def comment(self, key: str, markdown: str) -> str: ...
    async def link(self, a: str, b: str, relation: Literal["origin", "duplicate", "blocks"]) -> None: ...
    async def set_fields(self, key: str, fields: dict[str, Any]) -> None: ...
    async def list_candidates(self, project: ProjectConfig) -> list[str]: ...
    def parse_webhook(self, headers: Mapping[str, str], body: bytes) -> list[InboundEvent]: ...
    def verify_webhook(self, headers: Mapping[str, str], body: bytes) -> bool: ...


#: What an executor may be able to do besides starting, observing and stopping.
#:
#: This vocabulary is the **seam** through which a more capable sandbox will enter one day, such
#: as Google's (Agent Substrate, gVisor) or another. It is laid down now, while a single executor
#: fills a single one of them, so that nothing else moves on that day: the orchestrator will ask
#: what the runtime can do instead of assuming it.
#:
#: - `queue`    : can make a run wait WITHOUT a pod (concurrency ceiling).
#: - `suspend`  : can stop a RUNNING run without losing its work.
#: - `resume`   : can resume it where it stopped.
#: - `renew`    : can replace the token of a run THAT HAS NOT STARTED YET. Indispensable as soon
#:                as there is a queue: a token minted when queued expires during the wait, and
#:                the agent starts only to receive "Signature has expired".
#: - `snapshot` : every run gets a sandbox made from a clean template and never used before
#:                (ADR 0016, ADR 0053) — what makes a pool of warm runners acceptable
#:                (ADR 0013), because no run inherits another's filesystem or credentials.
#:                A property of `start`, like `queue`: no method. Freezing a RUNNING sandbox
#:                and restoring it is not what this word promises.
#: - `separate_agent`: starts the step's agent in a container of its own in the run's pod, beside the
#:                runner's, when the deployment asks for it (`TRANIBOR_RUNNER_AGENT_ISOLATION=container`,
#:                ADR 0146 §9). A property of `start`, like `queue`: no method. Under `container` an
#:                executor without it refuses the run (`tranibor_core.agent_isolation`).
#: - `claim`    : the place that runs the run claims it, and the run's token is minted at that claim, never
#:                at the start (ADR 0262 §4): the orchestrator mints none for such an executor, so none
#:                waits, valid, in a queue or crosses a payload. A property of `start`, like `queue`: no
#:                method. The outpost executor's (`executor/outpost_runs.py`).
EXECUTOR_CAPABILITIES: frozenset[str] = frozenset(
    {"queue", "renew", "suspend", "resume", "snapshot", "separate_agent", "claim"}
)
#: The capability of an executor whose run token is minted when its run is claimed (`EXECUTOR_CAPABILITIES`).
CLAIM: Final = "claim"


@runtime_checkable
class Executor(Protocol):
    """What runs a run: a Tekton PipelineRun, a K8s Job, a local container, an ACA Job."""

    #: What THIS executor can do, taken from `EXECUTOR_CAPABILITIES`. Declaring a capability that
    #: is not implemented is refused by conformance: a capability announced and absent is worse
    #: than absent, the caller relies on it.
    capabilities: frozenset[str]

    async def start(self, spec: StageJobSpec) -> ExecRef: ...
    async def status(self, ref: ExecRef) -> ExecStatus: ...
    def logs(self, ref: ExecRef) -> AsyncIterator[str]: ...
    async def cancel(self, ref: ExecRef) -> None: ...


@runtime_checkable
class RegistryClient(Protocol):
    """An OCI registry, read-only: the digest a reference names now (ADR 0080). Nothing is pulled."""

    async def resolve(self, reference: str) -> str: ...


@runtime_checkable
class ImageVerifier(Protocol):
    """Whether a pinned image (`ref@sha256:…`) carries a signature the operator trusts (ADR 0080)."""

    async def verify(self, pinned: str) -> SignatureVerdict: ...


@runtime_checkable
class ImageBuilder(Protocol):
    """Builds a hosted agent's zip into an image, once per build key (ADR 0080 §9)."""

    name: str

    async def build(self, request: BuildRequest) -> BuildResult: ...


@runtime_checkable
class AgentBackend(Protocol):
    """An ACP backend: how to launch it and how to give it its model."""

    name: str
    capabilities: frozenset[str]

    def launch_spec(self, ctx: LaunchContext) -> LaunchSpec: ...
    def model_env(self, model: Any) -> dict[str, str]: ...


@runtime_checkable
class MemoryAdapter(Protocol):
    async def context_pack(
        self, project: str, query: str, paths: list[str], budget_tokens: int, kinds: list[str] | None = None
    ) -> ContextPack: ...
    async def write_fact(self, project: str, fact: Fact) -> str: ...
    async def propose_fact(self, project: str, fact: Fact, provenance: Provenance) -> str: ...
    async def ingest_events(self, project: str, events: list[dict[str, Any]]) -> None: ...
    async def search(self, project: str, query: str, k: int) -> list[Memory]: ...


#: What a gateway can do. A gateway declares the subset it really implements, and a conformance
#: test refuses a declaration its behaviour contradicts (same discipline as `Executor.capabilities`).
#:
#: - `list_models`: discovers the models it routes;
#: - `virtual_keys`: mints one key per run, limited to the models asked for;
#: - `hard_budget`: the key's budget is a cap enforced at the source;
#: - `spend_readback`: the spend of a key can be read back (cost measured at the source);
#: - `teams`: a project's day budget is held by the gateway;
#: - `pricing`: the catalogue carries input/output prices;
#: - `realtime`: relays the realtime WebSocket API (`/realtime?model=`) under a virtual key, which a
#:   voice agent needs (ADR 0080): one is refused at publication on a gateway that does not;
#: - `llm_guard`: masks secrets in what a marked key sends the provider and in the answer
#:   (ADR 0084): a policy with `sandbox.llm_security_analyzer` is refused on a gateway without it;
#: - `systemone`: serves decision models on `POST /v1/systemone` under a virtual key, with the same
#:   budgets and spend logs as chat models (LiteLLM >= 1.104.2), which a decision step needs
#:   (ADR 0121): one is refused for a project whose gateway does not.
GATEWAY_CAPABILITIES: frozenset[str] = frozenset(
    {
        "list_models",
        "virtual_keys",
        "hard_budget",
        "spend_readback",
        "teams",
        "pricing",
        "realtime",
        "llm_guard",
        "systemone",
    }
)


def llm_guard_refusal(gateway: Any) -> str | None:
    """Why `gateway` cannot hold the LLM guard a policy asks for (ADR 0084), or None when it can.

    The guard lives in the gateway, not in the agent: a gateway without one (`direct`,
    `openai-compatible`) would carry the key's mark to nobody, so the key is refused, never minted
    unguarded.
    """
    if "llm_guard" in getattr(gateway, "capabilities", frozenset()):
        return None
    return (
        "the policy masks secrets on the LLM path (`sandbox.llm_security_analyzer`) and the "
        f"`{type(gateway).__name__}` gateway declares no `llm_guard`: use the LiteLLM gateway, "
        "or turn the analyzer off"
    )


def llm_guard_plan(sandbox: Any, gateway: Any) -> tuple[bool, str | None]:
    """What a run does about the LLM guard: `(mask, refusal)`.

    Masking is on by default (S91-07), so a gateway without the guard (`direct`,
    `openai-compatible`) must not refuse every run of a project that never asked for it:
    - the policy turned masking off: `(False, None)`;
    - the gateway holds the guard: `(True, None)`;
    - no guard, and the policy WROTE `llm_security_analyzer: true`: `(True, refusal)`, the run is refused;
    - no guard, and the value is the default: `(False, reason)`, the run goes on unmasked and the
      caller logs the reason as a warning.
    """
    if not getattr(sandbox, "llm_security_analyzer", False):
        return False, None
    refusal = llm_guard_refusal(gateway)
    if refusal is None:
        return True, None
    if "llm_security_analyzer" in getattr(sandbox, "model_fields_set", ()):
        return True, refusal
    return False, refusal


def decision_route_refusal(gateway: Any) -> str | None:
    """Why `gateway` cannot serve a decision step (ADR 0121), or None when it can.

    A decision step calls its model through the gateway, never directly, so that its cost is counted
    and capped at the source: a gateway without the decision route has nowhere to send it.
    """
    if "systemone" in getattr(gateway, "capabilities", frozenset()):
        return None
    return (
        "a decision step calls its model on the gateway's `/v1/systemone` route and the "
        f"`{type(gateway).__name__}` gateway declares no `systemone`: use the LiteLLM gateway"
    )


#: A key's metadata that lets it open the gateway's realtime socket: a voice session's, whose key the platform
#: holds. A run's key has it not: the realtime routes also hand out the provider's own short-lived secrets.
REALTIME_METADATA_KEY = "tranibor_realtime"
#: A key's metadata that lets it ask a decision model: a decision step's, whose key never leaves the platform.
DECISION_METADATA_KEY = "tranibor_decision"
#: A key's metadata that lets it send audio to be transcribed: the key of one dictated note (S112-33).
TRANSCRIPTION_METADATA_KEY = "tranibor_transcription"


@runtime_checkable
class GatewayAdapter(Protocol):
    """The model gateway: one virtual key per run, the cost counted at the source.

    Documented as `LlmGateway`: nothing in the protocol is specific to LiteLLM."""

    capabilities: frozenset[str]

    async def mint_key(
        self,
        metadata: dict[str, Any],
        budget_usd: float,
        ttl_s: int,
        models: list[str],
        team_id: str | None = None,
    ) -> VirtualKey: ...
    async def ensure_team(self, team_id: str, budget_usd: float, duration: str = "1d") -> str: ...
    async def spend(self, key_id: str) -> Spend: ...
    async def revoke(self, key_id: str) -> None: ...
    async def list_models(self) -> list[GatewayModel]: ...
    async def test(self) -> dict[str, Any]: ...


LlmGateway = GatewayAdapter


@dataclass(frozen=True, slots=True)
class Transcription:
    """The words of a recording, and what the gateway says they cost. `cost_usd` is `None` when it says
    nothing, which is not a free call."""

    text: str
    language: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


@runtime_checkable
class Transcriber(Protocol):
    """A gateway that turns a recording into words (S112-33). Apart from `GatewayAdapter`, for not every
    gateway serves it. `key` is a virtual key minted with `TRANSCRIPTION_METADATA_KEY`. The bytes are sent
    and kept nowhere."""

    async def transcribe(
        self, data: bytes, media_type: str, model: str, language: str | None, key: str
    ) -> Transcription: ...


class CodeNotIndexed(Exception):  # noqa: N818 - an answer of the forge, not a failure
    """The forge's code search does not cover the repository: it answered nothing and said its answer was
    incomplete (GitHub's `incomplete_results`). `paths` are the repository's files under the searched
    directory, as the forge lists them, so a caller can still say where to look; `truncated` when the forge
    cut that list."""

    def __init__(self, paths: list[str], *, truncated: bool = False) -> None:
        super().__init__("the forge's code search does not cover this repository")
        self.paths, self.truncated = paths, truncated


@runtime_checkable
class CodeReader(Protocol):
    """What a source control that declares `read_code` answers (ADR 0300): the default branch of one
    repository, read only. `None` is an absence; any other failure is raised, an outage is not an absence.
    `search_code` is called only on an adapter that declares that capability too; it raises `CodeNotIndexed`
    when the forge says its search does not cover the repository, rather than answer an empty list."""

    capabilities: frozenset[str]

    async def read_code(self, repo: str, path: str) -> CodeFile | None: ...
    async def list_code(self, repo: str, path: str) -> list[CodeEntry] | None: ...
    async def search_code(self, repo: str, text: str, path: str) -> list[CodeMatch]: ...


@runtime_checkable
class DecisionClient(Protocol):
    """Asks a decision model typed questions through the gateway's `/v1/systemone` (ADR 0121 §2).

    Never a model directly: `call.base_url` is the project's gateway and `call.key` the virtual key
    minted for the step, so the gateway counts and caps the cost. Raises `InvalidDecisionError` for an
    answer that cannot be used as it is and `DecisionUnreachableError` when there is no answer
    (`tranibor_adapters.decisions`, which also holds the wire format and its sources)."""

    async def decide(self, call: DecisionCall) -> DecisionReply: ...


class RealtimeClosed(Exception):  # noqa: N818 - the end of a realtime link, not a failure
    """The other end closed the realtime link."""

    def __init__(self, code: int = 1000, reason: str = "") -> None:
        super().__init__(f"closed ({code}) {reason}".strip())
        self.code = code
        self.reason = reason


@runtime_checkable
class RealtimeLink(Protocol):
    """One open realtime WebSocket: JSON text events, both ways."""

    async def send(self, message: str) -> None: ...
    async def recv(self) -> str: ...
    async def close(self) -> None: ...


@runtime_checkable
class RealtimeConnector(Protocol):
    """Opens the gateway's realtime WebSocket (ADR 0080 §10): a voice session's upstream."""

    async def connect(self, url: str, headers: dict[str, str]) -> RealtimeLink: ...


@runtime_checkable
class Notifier(Protocol):
    async def send(self, channel: str, message: Message) -> None: ...


__all__ = [
    "CLAIM",
    "EXECUTOR_CAPABILITIES",
    "GATEWAY_CAPABILITIES",
    "AgentBackend",
    "DecisionClient",
    "Executor",
    "GatewayAdapter",
    "LlmGateway",
    "MemoryAdapter",
    "Notifier",
    "RealtimeClosed",
    "RealtimeConnector",
    "RealtimeLink",
    "TrackerAdapter",
    "decision_route_refusal",
    "llm_guard_refusal",
]
