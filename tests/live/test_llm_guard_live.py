"""The LLM guard in a real LiteLLM, as the chart ships it: request and answer masked (S40-21b).

The unit tests drive the guard with stand-ins for LiteLLM's objects; only LiteLLM itself proves
that the hooks fire, on which routes, with which shapes. This test renders the chart, runs its
LiteLLM image with the chart's very `config.yaml` and guard file, in front of a fake provider
that answers with secrets (`llm_guard_upstream.py`), and calls it with a key minted marked, as
the platform mints a run's key under `sandbox.llm_security_analyzer`, and with one unmarked.

S40-21d adds a native Anthropic model (`anthropic/...`, pointed at the same fake provider, which then
speaks Anthropic's own Messages API): its thinking comes signed, as Anthropic's does, and the
signature of a thinking block the guard masked must not reach the agent.

Docker and Helm, and an opt-in — it pulls images and takes a minute:

    TRANIBOR_LIVE_LLM_GUARD=1 uv run pytest tests/live/test_llm_guard_live.py -m live
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx
import pytest
import yaml
from tranibor_adapters.base import DECISION_METADATA_KEY, REALTIME_METADATA_KEY
from tranibor_adapters.batch import BatchRequest, GatewayBatches
from tranibor_adapters.decisions import DecisionCall, DecisionUnreachableError
from tranibor_adapters.gateway.litellm import LiteLlmGateway
from tranibor_adapters.gateway.systemone import SystemOneClient
from tranibor_contracts.workflow import YesNoQuestion
from tranibor_core.llm_guardrail import (
    GUARD_METADATA_KEY,
    GUARD_REDACT,
    REDACTED,
    ZERO_RETENTION_ROUTING,
)

from .conftest import require
from .llm_guard_upstream import ARGUMENTS, PASSWORD, SECRET, SIGNATURE

pytestmark = pytest.mark.live

ROOT = pathlib.Path(__file__).resolve().parents[2]
UPSTREAM = pathlib.Path(__file__).with_name("llm_guard_upstream.py")
MASTER = "sk-master-" + uuid4().hex
MODEL = "platform/standard"
#: A native Anthropic model added to the chart's config (S40-21d): LiteLLM calls `/v1/messages`.
ANTHROPIC = "platform/anthropic"
#: A native Gemini model: LiteLLM calls `…:generateContent`.
GEMINI = "platform/gemini"
#: A decision model (ADR 0121), and one model on each provider route (ADR 0350).
DECIDER = "platform/decide"
ROUTED = "openrouter/acme/fast"
ZERO_RETENTION = "openrouter-zdr/acme/fast"
MODELS = [MODEL, ANTHROPIC, GEMINI, DECIDER, ROUTED, ZERO_RETENTION]


@dataclass
class Gateway:
    url: str
    upstream: str

    def key(self, metadata: dict[str, Any]) -> str:
        minted = httpx.post(
            f"{self.url}/key/generate",
            headers={"Authorization": f"Bearer {MASTER}"},
            json={"metadata": metadata, "models": MODELS},
            timeout=30,
        )
        minted.raise_for_status()
        return str(minted.json()["key"])

    def post(
        self, key: str, route: str, stream: bool, content: str = "hi", model: str = MODEL
    ) -> httpx.Response:
        body: dict[str, Any] = {"model": model, "stream": stream}
        if route == "/v1/responses":
            body["input"] = content
        else:
            body["messages"] = [{"role": "user", "content": content}]
        if route == "/v1/messages":
            body["max_tokens"] = 50
        return httpx.post(
            f"{self.url}{route}", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60
        )

    def call(self, key: str, route: str, stream: bool, content: str = "hi", model: str = MODEL) -> str:
        answer = self.post(key, route, stream, content, model)
        assert answer.status_code == 200, answer.text
        return answer.text

    def seen(self) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = httpx.get(f"{self.upstream}/_seen", timeout=10).json()
        return seen


def _docker(*args: str) -> str:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout.strip()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _chart_gateway(into: pathlib.Path) -> str:
    """The chart's LiteLLM files written to `into`; returns its image."""
    rendered = subprocess.run(
        [
            "helm",
            "template",
            "choregos",  # release name: rendered names (choregos-litellm) follow it
            str(ROOT / "charts" / "tranibor"),
            "--set",
            "global.gateway.embedded=true",
            "--set",
            "tranibor-litellm.upstream.apiBase=http://upstream:8080/v1",
            "--set",
            "tranibor-litellm.upstream.apiKeySecret=upstream",
            "--api-versions",
            "extensions.agents.x-k8s.io/v1beta1/SandboxTemplate",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    docs = [
        doc
        for doc in yaml.safe_load_all(rendered)
        if doc and doc.get("metadata", {}).get("name") == "choregos-litellm"
    ]
    (config,) = [doc for doc in docs if doc["kind"] == "ConfigMap"]
    (deployment,) = [doc for doc in docs if doc["kind"] == "Deployment"]
    for name, text in config["data"].items():
        (into / name).write_text(text, encoding="utf-8")
    litellm = yaml.safe_load(config["data"]["config.yaml"])
    litellm["model_list"].append(
        {
            "model_name": ANTHROPIC,
            "litellm_params": {
                "model": "anthropic/claude-sonnet-5-5",
                "api_base": "http://upstream:8080",
                "api_key": "os.environ/UPSTREAM_API_KEY",
            },
        }
    )
    for name, model, base in (
        (DECIDER, "typesafe/decider", "http://upstream:8080"),
        (GEMINI, "gemini/gemini-3-pro", "http://upstream:8080"),
        ("openrouter/*", "openrouter/*", "http://upstream:8080/v1"),
        ("openrouter-zdr/*", "openrouter/*", "http://upstream:8080/v1"),
    ):
        params = {"model": model, "api_base": base, "api_key": "os.environ/UPSTREAM_API_KEY"}
        litellm["model_list"].append({"model_name": name, "litellm_params": params})
    (into / "config.yaml").write_text(yaml.safe_dump(litellm, sort_keys=False), encoding="utf-8")
    (container,) = deployment["spec"]["template"]["spec"]["containers"]
    return str(container["image"])


def _wait(url: str, seconds: int = 240) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise TimeoutError(url)


#: What the guard file becomes in the second gateway: the answer side raises, the request side is
#: the chart's. LiteLLM must then withhold the answer, never pass it on unmasked.
SABOTAGE = """

def _fails(*args, **kwargs):
    raise RuntimeError("the guard fails on purpose")


guard_response = _fails
StreamGuard.feed = _fails
"""


def _files(tmp_path_factory: pytest.TempPathFactory, sabotage: str = "") -> tuple[pathlib.Path, str]:
    """The chart's LiteLLM files and the fake provider in a directory; returns it and the image."""
    require("TRANIBOR_LIVE_LLM_GUARD")
    for tool in ("docker", "helm"):
        if shutil.which(tool) is None:
            pytest.skip(f"live test skipped — `{tool}` absent")
    files = tmp_path_factory.mktemp("litellm")
    files.chmod(0o755)
    image = _chart_gateway(files)
    with (files / "choregos_guardrail.py").open("a", encoding="utf-8") as guard:
        guard.write(sabotage)
    shutil.copy(UPSTREAM, files / UPSTREAM.name)
    for path in files.iterdir():
        path.chmod(0o644)
    return files, image


@pytest.fixture(scope="module")
def gateway(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Gateway]:
    with _stack(*_files(tmp_path_factory)) as running:
        yield running


@pytest.fixture(scope="module")
def broken_gateway(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Gateway]:
    with _stack(*_files(tmp_path_factory, SABOTAGE)) as running:
        yield running


@contextlib.contextmanager
def _stack(files: pathlib.Path, image: str) -> Iterator[Gateway]:
    """PostgreSQL, the fake provider and LiteLLM on a network of their own, removed afterwards."""
    name = f"choregos-llm-guard-{uuid4().hex[:8]}"
    gateway_port, upstream_port = _free_port(), _free_port()
    user = f"{os.getuid()}:{os.getgid()}"
    try:
        _docker("network", "create", name)
        _docker(
            "run", "-d", "--name", f"{name}-pg", "--network", name,
            "-e", "POSTGRES_PASSWORD=pw", "-e", "POSTGRES_DB=litellm", "postgres:16-alpine",
        )  # fmt: skip
        _docker(
            "run", "-d", "--name", f"{name}-upstream", "--network", name, "--network-alias", "upstream",
            "-p", f"127.0.0.1:{upstream_port}:8080", "-v", f"{files}:/files:ro",
            "python:3.12-slim", "python", f"/files/{UPSTREAM.name}", "8080",
        )  # fmt: skip
        _docker(
            "run", "-d", "--name", f"{name}-litellm", "--network", name, "--user", user,
            "-p", f"127.0.0.1:{gateway_port}:4000", "-v", f"{files}:/etc/litellm:ro",
            "-e", f"LITELLM_MASTER_KEY={MASTER}", "-e", "UPSTREAM_API_KEY=upstream",
            "-e", f"DATABASE_URL=postgresql://postgres:pw@{name}-pg:5432/litellm",
            # What LiteLLM's direct routes read: without them a refusal would prove nothing.
            "-e", "ANTHROPIC_API_KEY=direct", "-e", "ANTHROPIC_API_BASE=http://upstream:8080",
            "-e", "OPENAI_API_KEY=direct", "-e", "OPENAI_API_BASE=http://upstream:8080",
            image, "--config", "/etc/litellm/config.yaml", "--port", "4000",
        )  # fmt: skip
        url = f"http://127.0.0.1:{gateway_port}"
        _wait(f"{url}/health/liveliness")
        yield Gateway(url=url, upstream=f"http://127.0.0.1:{upstream_port}")
    finally:
        for container in ("litellm", "upstream", "pg"):
            subprocess.run(["docker", "rm", "-f", f"{name}-{container}"], capture_output=True, check=False)
        subprocess.run(["docker", "network", "rm", name], capture_output=True, check=False)


ROUTES = [
    ("/v1/chat/completions", False),
    ("/v1/chat/completions", True),
    ("/v1/messages", False),
    ("/v1/messages", True),
    ("/v1/responses", False),
    ("/v1/responses", True),
]


@dataclass
class Read:
    """An answer put back together: its text, its tool call's arguments, the model's reasoning."""

    words: str
    arguments: str
    reasoning: str


def _events(text: str) -> list[dict[str, Any]]:
    return [
        json.loads(line[5:])
        for line in text.splitlines()
        if line.startswith("data:") and line.strip() != "data: [DONE]"
    ]


def _leaks(text: str) -> list[str]:
    """Every string field of a stream joined across its chunks, path by path: the fields a secret
    comes back whole in, once its pieces are put together. `_read` knows the fields a route is
    documented to stream in; this knows none, so a copy of the answer in a field nobody reads
    (LiteLLM's `provider_specific_fields`, S40-16j) is read too."""
    if not text.startswith(("data:", "event:")):
        return ["the whole body"] if SECRET in text or PASSWORD in text else []
    joined: dict[str, list[str]] = {}

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}")
        elif isinstance(value, list):
            for number, item in enumerate(value):
                walk(item, f"{path}[{number}]")
        elif isinstance(value, str):
            joined.setdefault(path, []).append(value)

    for event in _events(text):
        walk(event, "")
    whole = {path: "".join(parts) for path, parts in joined.items()}
    return sorted(path for path, value in whole.items() if SECRET in value or PASSWORD in value)


def _read_whole(answer: dict[str, Any]) -> Read:
    if "choices" in answer:
        message = answer["choices"][0]["message"]
        thinking = "".join(block.get("thinking", "") for block in message.get("thinking_blocks") or [])
        return Read(
            str(message["content"]),
            str(message["tool_calls"][0]["function"]["arguments"]),
            (message.get("reasoning_content") or "") + thinking,
        )
    if "output" in answer:
        items = answer["output"]
        (call,) = [item for item in items if item["type"] == "function_call"]
        words = [
            part.get("text", "") for item in items if item["type"] == "message" for part in item["content"]
        ]
        # An Anthropic model's thinking comes as the item's `content`, with no summary.
        summary = [
            part["text"]
            for item in items
            if item["type"] == "reasoning"
            for part in item.get("summary") or item.get("content") or []
        ]
        return Read("".join(words), str(call["arguments"]), "".join(summary))
    blocks = answer["content"]
    (tool,) = [block for block in blocks if block["type"] == "tool_use"]
    words = "".join(block["text"] for block in blocks if block["type"] == "text")
    thinking = "".join(block["thinking"] for block in blocks if block["type"] == "thinking")
    return Read(words, json.dumps(tool["input"]), thinking)


def _read(text: str) -> Read:
    """The answer put back together from whichever shape the route answered in: a stream cuts
    every secret across chunks."""
    if not text.startswith(("data:", "event:")):
        return _read_whole(json.loads(text))
    words, arguments, reasoning = [], [], []
    for event in _events(text):
        for choice in event.get("choices", []):
            delta = choice.get("delta", {})
            words.append(delta.get("content") or "")
            reasoning.append(delta.get("reasoning_content") or "")
            for call in delta.get("tool_calls") or []:
                arguments.append(call.get("function", {}).get("arguments") or "")
        kind = event.get("type")
        if kind == "content_block_delta":
            words.append(event["delta"].get("text", ""))
            arguments.append(event["delta"].get("partial_json", ""))
            reasoning.append(event["delta"].get("thinking", ""))
        delta = event.get("delta") if isinstance(event.get("delta"), str) else ""
        if kind == "response.output_text.delta":
            words.append(delta)
        if kind == "response.function_call_arguments.delta":
            arguments.append(delta)
        if kind == "response.reasoning_summary_text.delta":
            reasoning.append(delta)
    return Read("".join(words), "".join(arguments), "".join(reasoning))


@pytest.mark.parametrize(("route", "stream"), ROUTES)
def test_a_marked_key_never_sees_a_secret_in_the_model_s_answer(
    gateway: Gateway, route: str, stream: bool
) -> None:
    answer = gateway.call(gateway.key({GUARD_METADATA_KEY: GUARD_REDACT}), route, stream)
    read = _read(answer)
    # The whole body: a stream's `.done` events and its final response repeat the text whole.
    assert SECRET not in answer and PASSWORD not in answer
    assert not _leaks(answer), "a secret, put back together from the stream's pieces"
    assert REDACTED in read.words
    assert json.loads(read.arguments) == {"path": "k.txt", "content": REDACTED}
    assert REDACTED in read.reasoning, "the model's reasoning reached the agent, masked"


@pytest.mark.parametrize(("route", "stream"), ROUTES)
def test_an_unmarked_key_gets_the_answer_as_the_provider_wrote_it(
    gateway: Gateway, route: str, stream: bool
) -> None:
    """The proof that the fake provider does answer with secrets: the test above is not vacuous."""
    read = _read(gateway.call(gateway.key({"run_id": "r1"}), route, stream))
    assert SECRET in read.words and PASSWORD in read.words and REDACTED not in read.words
    assert json.loads(read.arguments) == json.loads(ARGUMENTS)
    assert SECRET in read.reasoning and PASSWORD in read.reasoning


@pytest.mark.parametrize(("route", "stream"), ROUTES)
def test_an_answer_the_guard_fails_on_is_withheld_not_passed_on(
    broken_gateway: Gateway, route: str, stream: bool
) -> None:
    """Fail closed, in LiteLLM itself: the guard's answer side raises, nothing of the answer leaves."""
    answer = broken_gateway.post(broken_gateway.key({GUARD_METADATA_KEY: GUARD_REDACT}), route, stream)
    assert SECRET not in answer.text and PASSWORD not in answer.text
    assert "bye" not in answer.text, answer.text
    if not stream:
        assert answer.status_code >= 500, answer.text


def test_a_marked_key_s_request_reaches_the_provider_masked(gateway: Gateway) -> None:
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    content = f"deploy with {SECRET} and clone https://bot:{PASSWORD}@git.example/a.git"
    gateway.call(gateway.key({GUARD_METADATA_KEY: GUARD_REDACT}), "/v1/chat/completions", False, content)
    gateway.call(gateway.key({}), "/v1/chat/completions", False, content)
    marked, unmarked = (json.dumps(seen["body"]["messages"]) for seen in gateway.seen())
    assert SECRET not in marked and PASSWORD not in marked and REDACTED in marked
    assert SECRET in unmarked


#: The routes an `anthropic/` model answers on: Anthropic's own `/v1/messages`, and the chat route
#: LiteLLM translates it to (`reasoning_content`, `thinking_blocks` with their signature), and the
#: Responses route, where LiteLLM writes the signed blocks as plain JSON in `encrypted_content`.
NATIVE = [
    ("/v1/messages", False),
    ("/v1/messages", True),
    ("/v1/chat/completions", False),
    ("/v1/chat/completions", True),
    ("/v1/responses", False),
    ("/v1/responses", True),
]


@pytest.mark.parametrize(("route", "stream"), NATIVE)
def test_a_native_anthropic_answer_is_masked_and_its_masked_thinking_unsigned(
    gateway: Gateway, route: str, stream: bool
) -> None:
    """S40-21d: Anthropic's own stream shape through the guard, and no signature that no longer
    matches the thinking it signed."""
    answer = gateway.call(gateway.key({GUARD_METADATA_KEY: GUARD_REDACT}), route, stream, model=ANTHROPIC)
    read = _read(answer)
    assert SECRET not in answer and PASSWORD not in answer
    assert not _leaks(answer), "a secret, put back together from the stream's pieces"
    assert REDACTED in read.words and REDACTED in read.reasoning
    assert json.loads(read.arguments) == {"path": "k.txt", "content": REDACTED}
    if (route, stream) == ("/v1/responses", True):
        # LiteLLM's last event keeps the last piece of the thinking: a block with no text, and its signature.
        assert answer.count(SIGNATURE) == 1 and '"thinking":"","signature"' in answer
        return
    assert SIGNATURE not in answer, "the signature of a thinking block the guard masked reached the agent"


@pytest.mark.parametrize(("route", "stream"), NATIVE)
def test_a_native_anthropic_answer_reaches_an_unmarked_key_signed(
    gateway: Gateway, route: str, stream: bool
) -> None:
    """The proof that the fake provider signs its thinking and writes secrets: the test above is
    not vacuous."""
    answer = gateway.call(gateway.key({"run_id": "r1"}), route, stream, model=ANTHROPIC)
    read = _read(answer)
    assert SECRET in read.words and SECRET in read.reasoning
    assert _leaks(answer), "the check the masked answer passes would find a secret"
    assert SIGNATURE in answer


#: What a request could say to be sent elsewhere, or as somebody else.
CHOICES: list[dict[str, Any]] = [
    {"custom_llm_provider": "anthropic"},
    {"custom_llm_provider": "openai"},
    {"use_litellm_proxy": True},
    {"organization": "org-other"},
    {"api_key": "other"},
    {"extra_headers": {"authorization": "Bearer other", "x-api-key": "other"}},
    {"headers": {"authorization": "Bearer other", "x-api-key": "other"}},
    {
        "provider_specific_header": {
            "custom_llm_provider": "openai,anthropic",
            "extra_headers": {"authorization": "Bearer other", "x-api-key": "other"},
        }
    },
]
_IDENTITY = {"authorization", "x-api-key", "openai-organization"}


def _asked(gateway: Gateway, key: str, route: str, body: dict[str, Any]) -> tuple[int, list[Any]]:
    """The status, and what the provider received: where, as whom, and the body."""
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    answer = httpx.post(
        f"{gateway.url}{route}", headers={"Authorization": f"Bearer {key}"}, json=body, timeout=60
    )
    return answer.status_code, [
        (
            seen["path"],
            sorted(h for h in map(tuple, seen["headers"]) if h[0].lower() in _IDENTITY),
            seen["body"],
        )
        for seen in gateway.seen()
    ]


@pytest.mark.parametrize("choice", CHOICES, ids=lambda c: "-".join(map(str, c)))
@pytest.mark.parametrize(
    ("route", "model"),
    [("/v1/chat/completions", MODEL), ("/v1/messages", ANTHROPIC), ("/v1/responses", MODEL)],
)
def test_a_request_chooses_neither_the_provider_nor_its_account(
    gateway: Gateway, route: str, model: str, choice: dict[str, Any]
) -> None:
    body: dict[str, Any] = {"model": model, "max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
    if route == "/v1/responses":
        body = {"model": model, "input": "hi"}
    key = gateway.key({})
    plain = _asked(gateway, key, route, body)
    assert plain[0] == 200 and len(plain[1]) == 1
    assert _asked(gateway, key, route, {**body, **choice}) == plain


@pytest.mark.parametrize("route", ["/anthropic/v1/messages", "/openai/v1/chat/completions"])
@pytest.mark.parametrize("model", [ANTHROPIC, None])
def test_a_direct_route_reaches_no_provider(gateway: Gateway, route: str, model: str | None) -> None:
    body: dict[str, Any] = {"max_tokens": 50, "messages": [{"role": "user", "content": "hi"}]}
    status, asked = _asked(gateway, gateway.key({}), route, {**body, **({"model": model} if model else {})})
    assert status == 403 and asked == []


async def _platform_key(gateway: Gateway, **metadata: str) -> str:
    """A key as the platform mints it for a run, with the routes it may call."""
    adapter = LiteLlmGateway(gateway.url, MASTER)
    try:
        minted = await adapter.mint_key({"run_id": uuid4().hex, **metadata}, 1.0, 600, MODELS)
    finally:
        await adapter.aclose()
    return str(minted.key)


@pytest.mark.parametrize(
    ("method", "route"),
    [
        ("GET", "/v1/files"),
        ("POST", "/v1/files"),
        ("GET", "/v1/files/file-1/content"),
        ("DELETE", "/v1/files/file-1"),
        ("GET", "/v1/batches"),
        ("POST", "/v1/batches"),
        ("GET", "/v1/batches/batch_1"),
        ("POST", "/v1/vector_stores"),
        ("POST", "/v1/realtime/client_secrets"),
        ("POST", "/anthropic/v1/messages"),
        ("POST", "/openai/v1/chat/completions"),
        ("GET", "/key/info"),
        ("GET", "/model/info"),
    ],
)
async def test_a_run_s_key_reaches_only_the_routes_it_infers_on(
    gateway: Gateway, method: str, route: str
) -> None:
    key = await _platform_key(gateway)
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    answer = httpx.request(
        method,
        f"{gateway.url}{route}",
        headers={"Authorization": f"Bearer {key}", "x-litellm-model": MODEL},
        json={} if method == "POST" else None,
        timeout=60,
    )
    assert answer.status_code == 403, answer.text
    assert gateway.seen() == []


async def test_a_run_s_key_calls_every_route_an_engine_infers_on(gateway: Gateway) -> None:
    """The routes claude-code, codex, goose, opencode and gemini-cli were seen calling, with and without
    `/v1`: goose and codex always add it, opencode calls the base URL as it is configured."""
    headers = {"Authorization": f"Bearer {await _platform_key(gateway)}"}
    messages = [{"role": "user", "content": "hi"}]
    chat = {"model": MODEL, "messages": messages}
    contents = {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}
    for route, body in (
        ("/v1/chat/completions", chat),
        ("/chat/completions", chat),
        ("/v1/responses", {"model": MODEL, "input": "hi"}),
        ("/responses", {"model": MODEL, "input": "hi"}),
        ("/v1/completions", {"model": MODEL, "prompt": "hi"}),
        ("/completions", {"model": MODEL, "prompt": "hi"}),
        ("/v1/messages?beta=true", {**chat, "max_tokens": 5}),
        ("/v1/messages/count_tokens?beta=true", chat),
        (f"/v1beta/models/{MODEL}:generateContent", contents),
        (f"/v1beta/models/{MODEL.replace('/', '%2F')}%3AstreamGenerateContent?alt=sse", contents),
    ):
        answer = httpx.post(f"{gateway.url}{route}", headers=headers, json=body, timeout=60)
        assert answer.status_code == 200, f"{route}: {answer.text}"
    assert httpx.get(f"{gateway.url}/v1/models", headers=headers, timeout=60).status_code == 200


async def test_only_a_voice_session_s_key_passes_the_realtime_door(gateway: Gateway) -> None:
    """The fake provider has no realtime API: what is read is who LiteLLM stops at the route itself."""
    run = await _platform_key(gateway)
    voice = await _platform_key(gateway, **{REALTIME_METADATA_KEY: "allow"})
    refused = [
        "not allowed to call this route"
        in httpx.post(
            f"{gateway.url}/v1/realtime/client_secrets",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": MODEL},
            timeout=60,
        ).text
        for key in (run, voice)
    ]
    assert refused == [True, False]


async def test_the_platform_s_own_batches_still_go_through(gateway: Gateway) -> None:
    """What the distiller and the memory audit call, with the master key."""
    batches = GatewayBatches(gateway.url, MASTER)
    batch = await batches.submit(MODEL, [BatchRequest("r1", "system", "user", 50)])
    assert (await batches.poll(batch)).state == "ended"
    (result,) = await batches.results(batch)
    assert (result.custom_id, result.status, result.text) == ("r1", "succeeded", "from the batch")


def _decision(gateway: Gateway, key: str, model: str, base: str = "") -> DecisionCall:
    question = YesNoQuestion(instructions="Today?")
    state = {"title": f"the key is {SECRET}"}
    return DecisionCall(gateway.url + base, key, model, state, {"urgent": question}, timeout_s=60)


@pytest.mark.parametrize("base", ["", "/v1"])
@pytest.mark.parametrize("model", [DECIDER, ROUTED])
async def test_a_decision_step_s_key_asks_a_decision_model(gateway: Gateway, model: str, base: str) -> None:
    """As the step does: its key minted by the adapter and marked, its call by the platform's client."""
    marks = {GUARD_METADATA_KEY: GUARD_REDACT, DECISION_METADATA_KEY: "allow"}
    key = await _platform_key(gateway, **marks)
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    reply = await SystemOneClient().decide(_decision(gateway, key, model, base))
    assert (reply.answers["urgent"].value, reply.answers["urgent"].probability) == (True, 0.9)
    (seen,) = gateway.seen()
    assert set(seen["body"]) == {"model", "state", "questions"}
    assert "Today?" in json.dumps(seen["body"]["questions"])
    assert REDACTED in json.dumps(seen["body"]["state"]) and SECRET not in json.dumps(seen["body"])


@pytest.mark.parametrize(
    ("model", "marks"), [(DECIDER, {}), (ZERO_RETENTION, {DECISION_METADATA_KEY: "allow"})]
)
async def test_a_decision_is_refused_to_a_run_s_key_and_where_zero_retention_cannot_be_asked(
    gateway: Gateway, model: str, marks: dict[str, str]
) -> None:
    key = await _platform_key(gateway, **marks)
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    with pytest.raises(DecisionUnreachableError) as refused:
        await SystemOneClient().decide(_decision(gateway, key, model))
    assert refused.value.status_code == 403 and gateway.seen() == []


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "route", ["/v1/chat/completions", "/v1/completions", "/v1/responses", "/v1/messages", "/v1/embeddings"]
)
def test_every_call_served_on_the_zero_retention_route_carries_the_demand(
    gateway: Gateway, route: str, stream: bool
) -> None:
    body: dict[str, Any] = {"model": ZERO_RETENTION, "stream": stream}
    if route.endswith(("/chat/completions", "/messages")):
        body |= {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 50}
    else:
        body["prompt" if route.endswith("/completions") else "input"] = "hi"
    if route == "/v1/embeddings":
        del body["stream"]
    _, asked = _asked(gateway, gateway.key({}), route, body)
    assert asked and all(sent["provider"] == ZERO_RETENTION_ROUTING for _, _, sent in asked)


@pytest.mark.parametrize("stream", [False, True])
def test_a_legacy_completion_is_masked_for_a_marked_key(gateway: Gateway, stream: bool) -> None:
    body = {"model": MODEL, "prompt": f"the key is {SECRET}", "stream": stream}
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    texts = []
    for metadata in ({GUARD_METADATA_KEY: GUARD_REDACT}, {}):
        headers = {"Authorization": f"Bearer {gateway.key(metadata)}"}
        answer = httpx.post(f"{gateway.url}/v1/completions", headers=headers, json=body, timeout=60)
        assert answer.status_code == 200, answer.text
        texts.append(answer.text)
    masked, plain = texts
    assert not _leaks(masked) and REDACTED in masked and _leaks(plain)
    sent = [json.dumps(seen["body"]) for seen in gateway.seen()]
    assert [SECRET in body for body in sent] == [False, True]


@pytest.mark.parametrize("action", ["generateContent", "streamGenerateContent?alt=sse"])
@pytest.mark.parametrize("model", [GEMINI, MODEL, ANTHROPIC, ROUTED])
def test_gemini_s_own_route_is_masked_for_a_marked_key(gateway: Gateway, model: str, action: str) -> None:
    said = [{"text": f"the key is {SECRET}"}]
    body = {"contents": [{"role": "user", "parts": said}], "systemInstruction": {"parts": said}}
    httpx.delete(f"{gateway.upstream}/_seen", timeout=10)
    texts = []
    for metadata in ({GUARD_METADATA_KEY: GUARD_REDACT}, {}):
        headers = {"Authorization": f"Bearer {gateway.key(metadata)}"}
        route = f"{gateway.url}/v1beta/models/{model}:{action}"
        answer = httpx.post(route, headers=headers, json=body, timeout=60)
        assert answer.status_code == 200, answer.text
        texts.append(answer.text)
    masked, plain = texts
    assert not _leaks(masked) and masked.count(REDACTED) >= 2 and _leaks(plain)
    sent = [json.dumps(seen["body"]) for seen in gateway.seen()]
    assert [sent[0].count(REDACTED), SECRET in sent[0], SECRET in sent[1]] == [2, False, True]


def test_gemini_s_own_route_is_refused_where_zero_retention_cannot_be_asked(gateway: Gateway) -> None:
    body = {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}
    route = f"/v1beta/models/{ZERO_RETENTION}:generateContent"
    assert _asked(gateway, gateway.key({}), route, body) == (403, [])


@pytest.mark.parametrize("model", [MODEL, ANTHROPIC, GEMINI])
async def test_a_token_count_is_refused_to_a_masked_key(gateway: Gateway, model: str) -> None:
    """LiteLLM sends the text to the provider to count it, and calls no guard."""
    said = f"the key is {SECRET}"
    messages = {"model": model, "messages": [{"role": "user", "content": said}]}
    contents = {"contents": [{"role": "user", "parts": [{"text": said}]}]}
    counts: list[tuple[str, dict[str, Any]]] = [
        ("/v1/messages/count_tokens?beta=true", messages),
        (f"/v1beta/models/{model}:countTokens", contents),
        (f"/v1beta/models/{model.replace('/', '%2F')}%3AcountTokens", contents),
        ("/v1/responses/input_tokens", {"model": model, "input": said}),
        ("/responses/input_tokens", {"model": model, "input": said}),
    ]
    masked = await _platform_key(gateway, **{GUARD_METADATA_KEY: GUARD_REDACT})
    assert [_asked(gateway, masked, route, body) for route, body in counts] == [(403, [])] * len(counts)
    plain = await _platform_key(gateway)
    assert [_asked(gateway, plain, route, body)[0] for route, body in counts] == [200] * len(counts)
