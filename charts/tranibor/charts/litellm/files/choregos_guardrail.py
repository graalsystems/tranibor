# SPDX-License-Identifier: Apache-2.0
"""The guardrail on the LLM path: secrets masked in what leaves the gateway for a provider (ADR 0084).

An agent sends its model everything it read: a file holding a key, a log line with a bearer token,
a clone URL with credentials. The agent process cannot be trusted to clean that up — it is the
thing being guarded — so the masking happens at the gateway, in LiteLLM, before the provider call.

The gateway loads this file as a custom guardrail (`charts/tranibor/charts/litellm/files/`, a
byte-identical copy, and the local install writes it next to LiteLLM's config). It runs on every
request but acts only for a key whose **metadata** says `choregos_llm_guard: redact`, which the
platform writes when it mints a run's key and the policy sets `sandbox.llm_security_analyzer`. A
key's metadata is the platform's, not the agent's: a request's own `metadata` is never read.

Only high-precision shapes are masked, because the model sees what is left and may write it back:
known token shapes (the `no_secrets` gate's), a long bearer or basic credential, and literal URL
user-info. `password = getpass()` stays code. The model sees `[REDACTED]` instead of the value; an
edit whose old text held that value fails, which is the price of the value never reaching the
provider. A real scanner does more; this one would rather miss than shred a prompt.

The answer is guarded on the way back too (`post_call`): a secret the model writes — one it
inferred, or read through a tool that does not go through the gateway — is masked before it
reaches the agent, and so before it reaches the run's record. Every string of the answer is read,
whatever the route (`/chat/completions`, `/v1/messages`, `/v1/responses`) and whatever the field:
the text, a tool call's arguments, the model's reasoning (`reasoning_content`, thinking blocks, a
reasoning summary). What the provider signs or encrypts is left as it is (a thinking block's
`signature`, a reasoning item's `encrypted_content`, a redacted thinking block): it carries no
text, and a changed one is refused when the agent sends it back. A thinking block whose text was
masked is no longer the block the provider signed: it goes out **without its signature**, streamed
or not, rather than with one that no longer matches (ADR 0084 §6). Sent back as it is, the provider
refuses it for the missing signature, which is visible, where the secret would not have been.
For an Anthropic model on `/v1/responses`, LiteLLM writes those blocks as plain JSON in
`encrypted_content`: that field is read, and removed when it shows a secret.

A streamed answer is held line by line where a secret can straddle chunks: a choice's content,
reasoning and refusal, a tool call's arguments (a legacy `function_call`'s too), an Anthropic
block's text, JSON or thinking, a Responses event's `delta`, a Gemini candidate's text. Each chunk is
then masked whole on its way out, for the fields no channel holds. Raw bytes arrive cut anywhere by the
network, in the middle of an event or of a character: they are put back into whole events first.

Routing is not the caller's (ADR 0350, S106-21). Whatever the key's metadata says, a request whose model sits
under the aggregator's route prefixes has its `provider` routing object decided here: on `openrouter-zdr/…` it
is forced to `{"zdr": true, "data_collection": "deny"}` (the aggregator then reaches only endpoints that keep
nothing, or refuses), on `openrouter/…` it is removed. On both, the caller chooses the model by its name only:
fallback models, presets, plugins and routing preferences are removed, and both the top level of the request
and `extra_body` are cut to an allowlist. The prefix alone guarantees nothing: the route is only as good as
this guard, which the chart refuses to render without for the zero-retention route.

Nor is the provider itself, for any model: the fields that would choose it, its key, its account or its
headers are removed from every request, and LiteLLM's direct routes to a provider are refused.

LiteLLM's token counts send the text to the model's provider without calling any guard: they are refused to a
key whose requests this one masks (`refuse_unguarded_counts`).

Stdlib only: LiteLLM's image has no Tranibor package. When LiteLLM is importable the class is a
`CustomGuardrail`; otherwise a plain class the tests drive the same way.
"""

from __future__ import annotations

import copy
import importlib
import json
import logging
import re
from collections.abc import AsyncIterator, Callable, Iterable
from contextvars import ContextVar
from typing import Any, NamedTuple

#: The key metadata entry the guard reads, and the one value that turns it on.
GUARD_METADATA_KEY = "choregos_llm_guard"
GUARD_REDACT = "redact"

#: The aggregator's route prefixes (`tranibor_core.provider_routes` holds the table; this file is copied into
#: the gateway image and imports nothing, so a test keeps the two in agreement).
ROUTE_PLAIN = "openrouter"
ROUTE_ZERO_RETENTION = "openrouter-zdr"
#: What the platform demands of the aggregator on the zero-retention route: the whole object, nothing added.
ZERO_RETENTION_ROUTING: dict[str, Any] = {"zdr": True, "data_collection": "deny"}

#: The request fields by which the aggregator lets a caller change which model or route answers, or send the
#: prompt elsewhere, from its public API reference (read 2026-12-21). Removed on a provider route; the caller
#: chooses the model through the model name only. `models` (fallback models), `route` (deprecated alias of
#: provider sorting), `provider` (routing preferences), `preset` (a stored configuration, which may
#: name models
#: and plugins), `plugins` (web search, file parsing: the prompt leaves for a third party), `transforms`
#: (legacy prompt rewriting), `service_tier` (picks endpoints and their price), `debug` (echoes the upstream
#: body), `trace` (metadata forwarded to the account's broadcast destinations), `deferred_tools` and
#: `stop_server_tools_when` (the aggregator's server-tool loop). From its public request schema (read
#: 2026-12-23): `fallbacks` (fallback models on `/messages`), `mcp_servers` (tools run by the aggregator),
#: `speed` (a dearer endpoint), `session_id` (a routing key that pins a provider), `image_config`
#: (provider-specific options), `background`, `access_programs` and `safeguards`. All of them are removed
#: because `PROVIDER_REQUEST_FIELDS` does not hold them; this list records that the omission is decided,
#: which the nightly check reads (`tools/check_provider_request_schema.py`).
ROUTING_FIELDS: tuple[str, ...] = (
    "models",
    "route",
    "provider",
    "preset",
    "plugins",
    "transforms",
    "service_tier",
    "debug",
    "trace",
    "deferred_tools",
    "stop_server_tools_when",
    "fallbacks",
    "mcp_servers",
    "speed",
    "session_id",
    "image_config",
    "background",
    "access_programs",
    "safeguards",
)
#: AN ALLOWLIST, NOT A DENYLIST: the only top-level fields of a caller's request that survive on a provider
#: route. Anything else is removed: a field added tomorrow, at the aggregator or at the gateway, is decided
#: here before it is forwarded. Read from what codex, goose and opencode send through the gateway (recorded
#: 2026-12-23), from the platform's own calls, and from the fields of the public schema that only shape the
#: answer. A field missing here costs a caller that option.
PROVIDER_REQUEST_FIELDS: frozenset[str] = frozenset(
    {
        # what is asked
        "model",
        "messages",
        "system",
        "input",
        "instructions",
        "prompt",  # a text; a stored prompt template (an object) is removed below
        # how the answer is shaped
        "cache_control",
        "compaction",
        "context_management",
        "dimensions",
        "encoding_format",
        "frequency_penalty",
        "include",
        "input_type",
        "logit_bias",
        "logprobs",
        "max_completion_tokens",
        "max_output_tokens",
        "max_tokens",
        "max_tool_calls",
        "min_p",
        "modalities",
        "output_config",
        "parallel_tool_calls",
        "prediction",
        "presence_penalty",
        "previous_response_id",  # the provider refuses it, which the caller should hear
        "prompt_cache_key",
        "prompt_cache_options",
        "reasoning",
        "reasoning_effort",
        "repetition_penalty",
        "response_format",
        "seed",
        "stop",
        "stop_sequences",
        "store",
        "stream",
        "stream_options",
        "temperature",
        "text",
        "thinking",
        "tool_choice",
        "tools",
        "top_a",
        "top_k",
        "top_logprobs",
        "top_p",
        "truncation",
        "verbosity",
        # who asks
        "client_metadata",  # codex
        "metadata",
        "safety_identifier",
        "user",
        # cut down on its own (`EXTRA_BODY_ALLOWED`)
        "extra_body",
    }
)
#: What a decision step asks (`/v1/systemone`, ADR 0121): fields of that call alone, kept on a provider route.
DECISION_REQUEST_FIELDS: frozenset[str] = frozenset({"state", "questions"})
#: What Gemini's own API asks (`…:generateContent`, which gemini-cli speaks), and LiteLLM's two marks on it.
GEMINI_REQUEST_FIELDS: frozenset[str] = frozenset(
    {
        "contents",
        "generationConfig",
        "safetySettings",
        "systemInstruction",
        "system_instruction",
        "toolConfig",
        "_litellm_raw_sse_stream",
        "_litellm_skip_openai_stream_done",
    }
)
CALL_REQUEST_FIELDS: dict[str, frozenset[str]] = {
    "asystemone": DECISION_REQUEST_FIELDS,
    "agenerate_content": GEMINI_REQUEST_FIELDS,
    "agenerate_content_stream": GEMINI_REQUEST_FIELDS,
}
#: The calls whose provider request carries the zero-retention demand (checked in LiteLLM 1.108.12). It builds
#: the others' without `extra_body`, where the demand is written: on `openrouter-zdr/…` they are refused.
ZERO_RETENTION_CALL_TYPES: frozenset[str] = frozenset(
    {"acompletion", "aresponses", "anthropic_messages", "atext_completion", "aembedding"}
)
#: What LiteLLM itself puts in the request it hands to the hook (1.108.12, `add_litellm_data_to_request`):
#: its logging object, the caller's headers, the key's metadata, timeouts and retries read from headers.
#: Removing one breaks the call or its record, so they stay.
GATEWAY_REQUEST_FIELDS: frozenset[str] = frozenset(
    {
        "allowed_model_region",
        "api_version",
        "client_side_timeout",
        "drop_params",
        "guardrails",
        "keepalive_seconds",
        "litellm_call_id",
        "litellm_logging_obj",
        "litellm_metadata",
        "litellm_session_id",
        "litellm_trace_id",
        "num_retries",
        "policies",
        "proxy_server_request",
        "request_timeout",
        "secret_fields",
        "standard_logging_guardrail_information",
        "stream_timeout",
        "tags",
        "timeout",
    }
)
#: Which model answers when a call fails is the gateway's configuration, not the request's: these fields are
#: removed from every request, whatever the model and the key's metadata. The lists of the gateway's own
#: `router_settings` still apply; those saved on one key or team arrive in the request and are removed too.
#: No platform code sends or saves them.
FALLBACK_FIELDS: tuple[str, ...] = ("fallbacks", "context_window_fallbacks", "content_policy_fallbacks")
#: Which provider is called, with which key, account and headers, is the gateway's configuration too: these
#: fields are removed from every request, whatever the model and the key's metadata. LiteLLM merges a request
#: over the deployment's own parameters, so inside the gateway its whole list of them is added
#: (`_deployment_fields`). No engine and no platform code sends them.
UPSTREAM_FIELDS: tuple[str, ...] = (
    "api_key",
    "custom_llm_provider",
    "extra_headers",
    "headers",
    "organization",
    "use_litellm_proxy",
)
#: A deployment parameter that is also a field of the request: what a vector store search names.
DEPLOYMENT_FIELDS_KEPT: frozenset[str] = frozenset({"vector_store_id"})
#: LiteLLM's direct routes to a provider (`/anthropic/…`, `/openai/…`): they use the gateway's own key, check
#: the model only when the request names one, and their answers skip the guard. The platform uses none.
DIRECT_CALL_TYPES: frozenset[str] = frozenset({"pass_through_endpoint", "allm_passthrough_route"})
#: The ends of LiteLLM's token-count routes, in Anthropic's, Gemini's and OpenAI's form.
TOKEN_COUNT_ENDINGS: tuple[str, ...] = ("/count_tokens", ":countTokens", "/input_tokens")
#: LiteLLM's own field for the headers it scopes to a provider. It carries the version and the betas an engine
#: asks of Anthropic, which stay; any other header in it is removed.
SCOPED_HEADER_FIELD = "provider_specific_header"
SCOPED_HEADERS_KEPT: frozenset[str] = frozenset({"anthropic-version", "anthropic-beta"})
#: Suffixes of a model name that make the aggregator route differently (`:online` adds web search,
#: `:nitro` and
#: `:floor` sort providers by speed or price). `:free`, `:thinking` and `:extended` are real models and stay.
ROUTING_SUFFIXES: tuple[str, ...] = ("online", "nitro", "floor")
#: AN ALLOWLIST, NOT A DENYLIST: the only keys of a client's `extra_body` that survive on a
#: provider route. The
#: spike (ADR 0350) found that `extra_body` beats what a hook sets at the top level, and that LiteLLM forwards
#: whatever it holds to the aggregator, so a denylist would leave the next routing field open. Each key only
#: shapes the answer: `reasoning` (effort and budget of a reasoning model), `usage` (asks the aggregator to
#: report the cost, which the gateway's budget reads), `cache_control` (prompt-cache breakpoints, which the
#: platform's own calls use for Anthropic models).
EXTRA_BODY_ALLOWED: tuple[str, ...] = ("reasoning", "usage", "cache_control")

#: A key's personal-data guard, `mode:type,type` (`mask:email,phone`, `block:iban`), written like
#: `choregos_llm_guard` at mint time from the policy's `content.pii` (ADR 0257 section 7, S91-26).
PII_METADATA_KEY = "choregos_llm_pii"

#: A run key whose policy denies the built-in web tools (`network.builtin_web_tools: deny`, the effective
#: value of the organisation, the project and the agent) carries `tranibor_web_tools: deny`, written at mint
#: time like the guard's own entry: the gateway then refuses a request that asks the provider for its own web
#: search or fetch, which runs at the provider with no allowlist, no redaction and no ledger row (#786).
WEB_TOOLS_METADATA_KEY = "tranibor_web_tools"
WEB_TOOLS_DENY = "deny"

#: The provider-side web tools a request can name (ADR 0083): Anthropic's `web_search_*` and `web_fetch_*`
#: server tools, OpenAI's `web_search*` tools, Gemini's search and URL tools (camelCase or snake_case).
SERVER_WEB_TOOL_TYPES = ("web_search", "web_fetch")
SERVER_WEB_TOOL_KEYS = frozenset(
    {
        "googleSearch",
        "google_search",
        "googleSearchRetrieval",
        "google_search_retrieval",
        "enterpriseWebSearch",
        "enterprise_web_search",
        "urlContext",
        "url_context",
    }
)

#: What a masked value becomes (the same marker as `tranibor_core.redaction`).
REDACTED = "[REDACTED]"

#: The `no_secrets` gate's shapes (`tranibor_core.gates.SECRET_PATTERNS`); a test keeps them equal.
KNOWN_SHAPES: tuple[str, ...] = (
    r"AKIA[0-9A-Z]{16}",
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    r"gh[pousr]_[A-Za-z0-9]{20,}",
    r"sk-ant-[A-Za-z0-9_-]{20,}",
    r"sk-(?:proj-)?[A-Za-z0-9]{32,}",
    r"xox[baprs]-[A-Za-z0-9-]{10,}",
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    # A person's Google subscription tokens (ADR 0264); the Claude ones are `sk-ant-` above.
    r"\bya29\.[A-Za-z0-9_-]{20,}",
    r"(?<![A-Za-z0-9])1//0[A-Za-z0-9_-]{30,}",
)
_SHAPES = [re.compile(pattern) for pattern in KNOWN_SHAPES]

#: `Bearer <16+ chars with a digit>`: "a basic example" and "bearer tokens" stay prose.
_SCHEME_CREDENTIALS = re.compile(r"(?i)\b(bearer|basic)\s+(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{16,}")

#: `scheme://user:password@` with a literal password: `{password}` or `$(PASSWORD)` stays a template.
_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[A-Za-z0-9._~%!*+-]+:[A-Za-z0-9._~%!*+-]+@")

#: The types whose value has a shape a pattern can check (ADR 0257 section 7, S91-26).
DETECTABLE: tuple[str, ...] = ("email", "phone", "iban", "card", "national_id")
#: The types a pattern cannot tell from prose: asked for, never found here.
UNDETECTABLE: tuple[str, ...] = ("address", "name")


_EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
#: `+33 6 12 34 56 78`, `06 12 34 56 78`, `(415) 555-0132`: 9 to 15 digits, with the separators people use.
_PHONE = re.compile(r"(?<![\w.])(?:\+|00)?\d(?:[\s.-]?\(?\d{1,4}\)?){7,14}(?![\w.])")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
_CARD = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
_FR_ID = re.compile(
    r"(?<!\d)[12]\s?\d{2}\s?(?:0[1-9]|1[0-2]|[2-9]\d)\s?(?:\d{2}|2[AB])\s?\d{3}\s?\d{3}\s?\d{2}(?!\d)"
)
_US_ID = re.compile(r"(?<!\d)(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?!\d)")


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
    return total % 10 == 0


def _iban_ok(text: str) -> bool:
    flat = text.replace(" ", "")
    if not 15 <= len(flat) <= 34:
        return False
    moved = flat[4:] + flat[:4]
    number = "".join(str(int(c, 36)) for c in moved)
    return int(number) % 97 == 1


def _fr_id_ok(text: str) -> bool:
    flat = text.replace(" ", "")
    body, key = flat[:13], flat[13:]
    try:
        value = int(body.replace("2A", "19").replace("2B", "18"))
    except ValueError:
        return False
    return 97 - value % 97 == int(key)


# A NamedTuple, not a dataclass: litellm execs this file without registering it in sys.modules,
# which `dataclasses` cannot survive under `from __future__ import annotations`.
class PiiFinding(NamedTuple):
    type: str
    start: int
    end: int


def detect_pii(text: str, types: Iterable[str]) -> list[PiiFinding]:
    """Every value of the asked types in `text`, in order, without overlaps. A card or an IBAN is a
    finding only when its check digit holds, so an order number is not one."""
    wanted = set(types)
    found: list[PiiFinding] = []
    if "email" in wanted:
        found += [PiiFinding("email", m.start(), m.end()) for m in _EMAIL.finditer(text)]
    if "iban" in wanted:
        found += [PiiFinding("iban", m.start(), m.end()) for m in _IBAN.finditer(text) if _iban_ok(m.group())]
    if "national_id" in wanted:
        found += [
            PiiFinding("national_id", m.start(), m.end())
            for m in _FR_ID.finditer(text)
            if _fr_id_ok(m.group())
        ]
        found += [PiiFinding("national_id", m.start(), m.end()) for m in _US_ID.finditer(text)]
    if "card" in wanted:
        for m in _CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if 13 <= len(digits) <= 19 and _luhn(digits):
                found.append(PiiFinding("card", m.start(), m.end()))
    if "phone" in wanted:
        for m in _PHONE.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if 9 <= len(digits) <= 15 and not _luhn_card_shaped(digits):
                found.append(PiiFinding("phone", m.start(), m.end()))
    found.sort(key=lambda f: (f.start, -(f.end - f.start)))
    clean: list[PiiFinding] = []
    for finding in found:
        if clean and finding.start < clean[-1].end:
            continue
        clean.append(finding)
    return clean


def _luhn_card_shaped(digits: str) -> bool:
    return len(digits) >= 13 and _luhn(digits)


def mask_pii(text: str, types: Iterable[str]) -> tuple[str, dict[str, int]]:
    """`text` with each value replaced by `[PII:type]`, and how many of each type."""
    counts: dict[str, int] = {}
    out: list[str] = []
    cursor = 0
    for finding in detect_pii(text, types):
        out.append(text[cursor : finding.start])
        out.append(f"[PII:{finding.type}]")
        counts[finding.type] = counts.get(finding.type, 0) + 1
        cursor = finding.end
    out.append(text[cursor:])
    return "".join(out), counts


#: The request fields a provider reads as text, across the OpenAI and Anthropic shapes.
_TEXT_FIELDS = (
    "messages",
    "system",
    "input",
    "prompt",
    "instructions",
    "state",
    "contents",
    "systemInstruction",
    "system_instruction",
)

#: Content blocks that carry media, not text: base64 is left alone, by block type, never by key
#: name — a tool call's `data` argument is text the model wrote.
_MEDIA_TYPES = frozenset(
    {"image", "image_url", "input_image", "document", "file", "input_file", "input_audio", "audio"}
)

#: Blocks the provider produced opaque: an encrypted thinking, a generated image, a signature.
_OPAQUE_TYPES = _MEDIA_TYPES | {
    "redacted_thinking",
    "signature_delta",
    "image_generation_call",
    "image_generation.partial_image",
}

#: The provider's signed or encrypted fields, by the type of the block that holds them — never by
#: key name alone: a tool call's `signature` argument is text the model wrote.
_OPAQUE_FIELDS: dict[str, frozenset[str]] = {
    "thinking": frozenset({"signature"}),
    "reasoning": frozenset({"encrypted_content"}),
}

#: In a part of a Gemini content (`{"role": …, "parts": […]}`), which has no `type`: media, a signature.
_OPAQUE_PART_FIELDS = frozenset({"inlineData", "inline_data", "thoughtSignature", "thought_signature"})


#: The personal-data types the current request is guarded for, and a tally of what was found: set by
#: the hooks (each runs in its own task), read by `mask`, so the walkers stay unchanged.
_pii_types: ContextVar[tuple[str, ...]] = ContextVar("choregos_pii_types", default=())
_pii_tally: ContextVar[list[int] | None] = ContextVar("choregos_pii_tally", default=None)


def pii_setting(key_metadata: Any) -> tuple[str, tuple[str, ...]] | None:
    """`(mode, types)` from the key's metadata, `None` when the key asks for no personal-data guard."""
    if not isinstance(key_metadata, dict):
        return None
    raw = key_metadata.get(PII_METADATA_KEY)
    if not isinstance(raw, str) or ":" not in raw:
        return None
    mode, _, listed = raw.partition(":")
    types = tuple(t for t in listed.split(",") if t in DETECTABLE)
    return (mode, types) if mode in ("mask", "block") and types else None


def web_tools_metadata(allowed: bool) -> dict[str, str]:
    """The run key's metadata entry for its built-in web tools: none when they are allowed."""
    return {} if allowed else {WEB_TOOLS_METADATA_KEY: WEB_TOOLS_DENY}


def web_tools_denied(key_metadata: Any) -> bool:
    return isinstance(key_metadata, dict) and key_metadata.get(WEB_TOOLS_METADATA_KEY) == WEB_TOOLS_DENY


def server_web_tool(data: Any) -> str | None:
    """The first provider-side web tool `data` (a request's body) asks for, or `None`."""
    if not isinstance(data, dict):
        return None
    if data.get("web_search_options") is not None:
        return "web_search_options"
    tools = data.get("tools")
    for tool in tools if isinstance(tools, list) else ():
        if not isinstance(tool, dict):
            continue
        kind = tool.get("type")
        if isinstance(kind, str) and kind.startswith(SERVER_WEB_TOOL_TYPES):
            return kind
        named = next((key for key in tool if key in SERVER_WEB_TOOL_KEYS), None)
        if named is not None:
            return str(named)
    return None


def mask(text: str) -> tuple[str, int]:
    """`text` with every high-precision secret replaced by `REDACTED`, and how many were.
    Personal data of the types the request is guarded for is masked too (`[PII:type]`)."""
    count = 0

    def _counted(replacement: str) -> Callable[[re.Match[str]], str]:
        def replace(match: re.Match[str]) -> str:
            nonlocal count
            count += 1
            return match.expand(replacement)

        return replace

    masked = _SCHEME_CREDENTIALS.sub(_counted(rf"\1 {REDACTED}"), text)
    masked = _URL_USERINFO.sub(_counted(rf"\1{REDACTED}@"), masked)
    for shape in _SHAPES:
        masked = shape.sub(_counted(REDACTED), masked)
    types = _pii_types.get()
    if types:
        masked, found = mask_pii(masked, types)
        tally = _pii_tally.get()
        if tally is not None:
            tally[0] += sum(found.values())
        count += sum(found.values())
    return masked, count


def _kind(value: Any) -> str | None:
    """A block's or an event's `type`, LiteLLM's enums included (they are `str` subclasses)."""
    value = getattr(value, "value", value)
    return value if isinstance(value, str) else None


def _field(block: Any, name: str) -> Any:
    """A block's field, whether LiteLLM hands it over as a dict or as an object."""
    return block.get(name) if isinstance(block, dict) else getattr(block, name, None)


def _walk(value: Any) -> tuple[Any, int]:
    """`value` with its strings masked: lists and dicts rebuilt, any other object in place.

    The objects are LiteLLM's (pydantic models: their fields and extras) or the tests' namespaces;
    a name with a leading underscore is the object's own state, not what the client receives.
    """
    if isinstance(value, str):
        return mask(value)
    if value is None or isinstance(value, (bool, int, float, bytes)):
        return value, 0
    if isinstance(value, list):
        total = 0
        items = []
        for item in value:
            masked, count = _walk(item)
            items.append(masked)
            total += count
        return items, total
    if isinstance(value, dict):
        return _walk_dict(value)
    return _walk_object(value)


def _walk_dict(value: dict[Any, Any]) -> tuple[Any, int]:
    kind = _kind(value.get("type"))
    if kind in _OPAQUE_TYPES:
        return value, 0
    opaque = _OPAQUE_FIELDS.get(kind or "", frozenset())
    parts = value.keys() <= {"role", "parts"} and isinstance(value.get("parts"), list)
    total = 0
    out: dict[Any, Any] = {}
    for key, item in value.items():
        if key in opaque:
            out[key] = item
            continue
        out[key], count = _walk_parts(item) if parts and key == "parts" else _walk(item)
        total += count
    if kind == "thinking" and total:
        out.pop("signature", None)  # masked: no longer the block the provider signed
    if kind == "reasoning" and (count := _secrets_in_the_clear(out.get("encrypted_content"))):
        del out["encrypted_content"]
        total += count
    return out, total


def _walk_parts(parts: list[Any]) -> tuple[list[Any], int]:
    """The parts of a Gemini content, masked but for their media and their signature."""
    total = 0
    out = []
    for part in parts:
        opaque = {k: v for k, v in part.items() if k in _OPAQUE_PART_FIELDS} if isinstance(part, dict) else {}
        masked, count = _walk({k: v for k, v in part.items() if k not in opaque} if opaque else part)
        out.append({**masked, **opaque} if opaque else masked)
        total += count
    return out, total


def _walk_object(value: Any) -> tuple[Any, int]:
    kind = _kind(getattr(value, "type", None))
    if kind in _OPAQUE_TYPES:
        return value, 0
    opaque = _OPAQUE_FIELDS.get(kind or "", frozenset())
    fields = dict(vars(value)) if hasattr(value, "__dict__") else {}
    extra = getattr(value, "__pydantic_extra__", None)
    if isinstance(extra, dict):
        fields.update(extra)
    total = 0
    for name, item in fields.items():
        if name.startswith("_") or name in opaque:
            continue
        masked, count = _walk(item)
        if count:
            setattr(value, name, masked)
            total += count
    if kind == "thinking" and total and getattr(value, "signature", None) is not None:
        value.signature = None  # masked: no longer the block the provider signed
    if kind == "reasoning" and (count := _secrets_in_the_clear(fields.get("encrypted_content"))):
        value.encrypted_content = None
        total += count
    return value, total


def _secrets_in_the_clear(content: Any) -> int:
    """How many secrets a reasoning item's `encrypted_content` shows. A provider's own is opaque; the one
    LiteLLM writes for an Anthropic model on `/v1/responses` is the thinking blocks as plain JSON, whose
    signature no longer holds once masked: the caller removes the field."""
    if not isinstance(content, str) or not content.lstrip().startswith(("[", "{")):
        return 0
    try:
        blocks = json.loads(content)
    except ValueError:
        return mask(content)[1]
    return int(_walk(blocks)[1])


def guard_request(data: dict[str, Any]) -> int:
    """Masks the text fields of a provider request in place; returns how many secrets it masked."""
    total = 0
    for field in (*_TEXT_FIELDS, "extra_body"):  # `extra_body` is merged into the provider's request
        if field in data:
            data[field], count = _walk(data[field])
            total += count
    return total


def guard_response(response: Any) -> int:
    """Masks a whole provider answer in place; returns how many secrets it masked.

    Three shapes reach the hook: LiteLLM's `ModelResponse` for `/chat/completions` (an object:
    `choices[].message` with its content, reasoning, thinking blocks and tool calls), a dict for
    `/v1/messages` (Anthropic's `content` blocks) and LiteLLM's `ResponsesAPIResponse` for
    `/v1/responses` (an object: `output[]` with its messages, reasoning and function calls). Every
    string is read, so a field this list forgot is masked all the same.
    """
    if isinstance(response, dict):
        masked, count = _walk(response)
        if count:
            response.clear()
            response.update(masked)
        return count
    return int(_walk(response)[1])


#: How much text a stream may hold back without a line break before it is released at a space.
HOLD_MAX = 4096

#: An Anthropic `content_block_delta`'s text field, by delta type; `signature_delta` is opaque.
_SSE_DELTA_FIELDS = {"text_delta": "text", "input_json_delta": "partial_json", "thinking_delta": "thinking"}

#: The blank line that ends a server-sent event, captured so that it goes out as it came in.
_SSE_END = re.compile(rb"(\r?\n\r?\n)")
#: How many bytes of the longest end (CRLF twice) an earlier chunk may hold: all but the last.
_SSE_END_BEFORE = 3


class _Slot:
    """One string field of one held chunk: a delta's `content`, a tool call's `arguments`..."""

    def __init__(self, owner: int, text: str, write: Callable[[str], None]) -> None:
        self.owner = owner
        self.text = text
        self.write = write


class _Channel:
    """One stream of text (a choice's content, one tool call's arguments, one Anthropic block).

    A secret can straddle chunks, so the text is held until a line break — or `HOLD_MAX`
    characters, then cut at the last space — masked whole, and written back: all of it into the
    first held slot, nothing into the others. What follows the cut stays held, and the
    last slot stays held with it, so that the rest has a slot to be released in.
    """

    def __init__(self) -> None:
        self.slots: list[_Slot] = []
        self.masked = 0
        self._start("")

    def _start(self, carry: str) -> None:
        """Start the held text over with `carry`."""
        self._pieces: list[str] = []
        self._length = 0
        self._line_end = 0  # where the held text's last line break ends, 0 without one
        self._blank_end = 0  # the same for its last space or tab
        self._hold(carry)

    def _hold(self, piece: str) -> None:
        """Add `piece` to the held text, searching it alone: this runs on the gateway's event loop, and
        a text with no space may be held for megabytes."""
        if line_end := piece.rfind("\n") + 1:
            self._line_end = self._length + line_end
        if blank_end := max(piece.rfind(" "), piece.rfind("\t")) + 1:
            self._blank_end = self._length + blank_end
        self._pieces.append(piece)
        self._length += len(piece)

    def _release(self, head: str, keep_last: bool) -> None:
        masked, count = mask(head)
        self.masked += count
        for index, slot in enumerate(self.slots):
            slot.write(masked if index == 0 else "")
        self.slots = [self.slots[-1]] if keep_last else []
        for slot in self.slots:
            slot.text = ""

    def add(self, slot: _Slot) -> None:
        self.slots.append(slot)
        self._hold(slot.text)
        cut = self._line_end
        if not cut and self._length > HOLD_MAX:
            cut = self._blank_end
        # A lone slot cut in the middle would be both the released head and the held rest.
        if not cut or (cut < self._length and len(self.slots) < 2):
            return
        text = "".join(self._pieces)
        self._start(text[cut:])
        self._release(text[:cut], keep_last=cut < len(text))

    def close(self) -> None:
        if self.slots:
            text = "".join(self._pieces)
            self._start("")
            self._release(text, keep_last=False)

    def holds(self, owner: int) -> bool:
        return any(slot.owner == owner for slot in self.slots)


def _with_data(block: bytes, data: Any) -> bytes:
    """The event `block` with `data` as its data: one line, where the first data line was."""
    lines: list[bytes] = []
    written = False
    for line in block.split(b"\n"):
        if not line.startswith(b"data:"):
            lines.append(line)
        elif not written:
            written = True
            lines.append(b"data: " + json.dumps(data).encode() + (b"\r" if line.endswith(b"\r") else b""))
    return b"\n".join(lines)


class StreamGuard:
    """Masks a streamed answer chunk by chunk, without changing the order of what it says.

    Each chunk is fed in; `ready()` returns, in order, the chunks no open channel still holds. A
    chunk is LiteLLM's `ModelResponseStream` (`/chat/completions`: a choice's `delta.content`, its
    `reasoning_content` and thinking blocks, its tool calls' `arguments`), SSE bytes
    (`/v1/messages`: a block's `text_delta`, `input_json_delta` or `thinking_delta`; Gemini's own route: a
    candidate's text parts) or a Responses
    event (`/v1/responses`: any `response.*.delta`, closed by its `.done`). Once no channel holds
    it, a chunk is masked whole: the `.done` events and the final response repeat the text whole.

    Bytes are not events: a chunk of them ends wherever the network cut it. The end of a chunk that
    does not finish its event waits for the rest, so every event is read whole, and what goes out
    does not depend on where the bytes were cut. Objects keep their number; bytes do not.
    """

    def __init__(self) -> None:
        self._held: list[tuple[int, Any]] = []
        self._channels: dict[tuple[Any, ...], _Channel] = {}
        self._events: dict[int, list[dict[str, Any]]] = {}
        #: A chunk's signatures, with the channel of the thinking they sign: dropped on the way out
        #: when that channel masked anything.
        self._signed: dict[int, list[tuple[tuple[Any, ...], Callable[[], None]]]] = {}
        self._next = 0
        #: The chunks of an event whose end has not arrived yet, joined once it has, and their last
        #: bytes, where that end may have begun.
        self._partial: list[bytes] = []
        self._edge = b""
        self._whole = 0
        self.unsigned = 0

    @property
    def masked(self) -> int:
        return self._whole + sum(channel.masked for channel in self._channels.values())

    def _add(self, key: tuple[Any, ...], slot: _Slot) -> None:
        self._channels.setdefault(key, _Channel()).add(slot)

    def _sign(self, owner: int, key: tuple[Any, ...], unsign: Callable[[], None]) -> None:
        self._signed.setdefault(owner, []).append((key, unsign))

    def _close(self, prefix: tuple[Any, ...]) -> None:
        for key, channel in self._channels.items():
            if key[: len(prefix)] == prefix:
                channel.close()

    def feed(self, chunk: Any) -> None:
        if isinstance(chunk, bytes):
            chunk = self._whole_events(chunk)
            if not chunk:
                return
        self._take(chunk)

    def _whole_events(self, raw: bytes) -> bytes:
        """The events `raw` completes; what follows the last of them waits for the next chunk.

        Each byte is searched once, whatever the size of the event: this runs on the gateway's event
        loop, and an image or a whole final response is one event of several megabytes.
        """
        read = self._edge + raw
        end = 0
        for found in _SSE_END.finditer(read):
            end = found.end()
        self._partial.append(raw)
        if not end:
            self._edge = read[-_SSE_END_BEFORE:]
            return b""
        whole, rest = b"".join(self._partial), read[end:]
        self._partial, self._edge = [rest] if rest else [], rest[-_SSE_END_BEFORE:]
        return whole[: len(whole) - len(rest)]

    def _take(self, chunk: Any) -> None:
        owner = self._next
        self._next += 1
        if isinstance(chunk, bytes):
            self._feed_sse(owner, chunk)
        else:
            self._feed_object(owner, chunk)
        self._held.append((owner, chunk))

    def _feed_object(self, owner: int, chunk: Any) -> None:
        kind = _kind(getattr(chunk, "type", None))
        if kind and kind.startswith("response."):
            self._feed_responses(owner, chunk, kind)
            return
        for choice in getattr(chunk, "choices", None) or []:
            index = getattr(choice, "index", 0)
            delta = getattr(choice, "delta", None)
            self._feed_fields(owner, ("chat", index), delta, ("content", "reasoning_content", "refusal"))
            # `/completions`: on the choice itself.
            self._feed_fields(owner, ("chat", index, "choice"), choice, ("text", "reasoning_content"))
            for number, block in enumerate(getattr(delta, "thinking_blocks", None) or []):
                self._feed_thinking(owner, ("chat", index, "thinking", number), block)
            # An Anthropic model's delta also carries the provider's own thinking blocks, as Anthropic
            # streamed them: the raw thinking, a few characters a chunk, and the signature at the end
            # (LiteLLM 1.105.5 and 1.108.12, S40-16j). A channel of its own, or the secret it holds
            # leaves in pieces no single chunk shows whole.
            extra = getattr(delta, "provider_specific_fields", None)
            if isinstance(extra, dict):
                for number, block in enumerate(extra.get("thinking_blocks") or []):
                    self._feed_thinking(owner, ("chat", index, "provider_thinking", number), block)
            calls: list[tuple[tuple[Any, ...], Any]] = [
                (("chat", index, "function_call"), getattr(delta, "function_call", None))
            ]
            calls += [
                (("chat", index, "tool", getattr(call, "index", 0)), getattr(call, "function", None))
                for call in getattr(delta, "tool_calls", None) or []
            ]
            for key, function in calls:
                arguments = getattr(function, "arguments", None)
                if isinstance(arguments, str) and arguments:

                    def write_arguments(text: str, function: Any = function) -> None:
                        function.arguments = text

                    self._add(key, _Slot(owner, arguments, write_arguments))
            if getattr(choice, "finish_reason", None):
                self._close(("chat", index))

    def _feed_fields(self, owner: int, key: tuple[Any, ...], holder: Any, fields: tuple[str, ...]) -> None:
        for field in fields:
            text = getattr(holder, field, None)
            if isinstance(text, str) and text:

                def write(new: str, field: str = field) -> None:
                    setattr(holder, field, new)

                self._add((*key, field), _Slot(owner, text, write))

    def _feed_thinking(self, owner: int, key: tuple[Any, ...], block: Any) -> None:
        """A chat delta's thinking block: its text is a channel, its signature waits on it."""
        thinking, signature = _field(block, "thinking"), _field(block, "signature")
        if isinstance(thinking, str) and thinking:

            def write(new: str, block: Any = block) -> None:
                if isinstance(block, dict):
                    block["thinking"] = new
                else:
                    block.thinking = new

            self._add(key, _Slot(owner, thinking, write))
        if signature:

            def unsign(block: Any = block) -> None:
                if isinstance(block, dict):
                    block.pop("signature", None)
                else:
                    block.signature = None

            self._sign(owner, key, unsign)

    def _feed_responses(self, owner: int, event: Any, kind: str) -> None:
        output = getattr(event, "output_index", None)
        delta = getattr(event, "delta", None)
        if kind.endswith(".delta") and isinstance(delta, str):
            if delta:

                def write(new: str, event: Any = event) -> None:
                    event.delta = new

                where = (getattr(event, "content_index", None), getattr(event, "summary_index", None))
                self._add(("responses", output, *where, kind), _Slot(owner, delta, write))
        elif kind.endswith(".done"):
            self._close(("responses", output))
        elif kind in {"response.completed", "response.incomplete", "response.failed"}:
            self._close(("responses",))

    def _feed_sse(self, owner: int, raw: bytes) -> None:
        events: list[dict[str, Any]] = []
        pieces = _SSE_END.split(raw)
        for block, end in zip(pieces[::2], [*pieces[1::2], b""], strict=True):
            event: dict[str, Any] = {"raw": block, "end": end}
            events.append(event)
            # An event's data may be spread over several lines: they are one value.
            text_lines = [line[5:] for line in block.split(b"\n") if line.startswith(b"data:")]
            if not text_lines:
                continue
            payload = b"\n".join(text_lines).strip()
            try:
                data = json.loads(payload)
            except ValueError:
                # The stream stopped in the middle of an event. A client discards it, and it may hold
                # the end of a secret whose beginning is in a channel: it does not go out.
                event["dropped"] = not end and payload.startswith(b"{")
                continue
            if not isinstance(data, dict):
                continue
            event["data"] = data
            self._feed_gemini(owner, event, data)
            kind, index, delta = data.get("type"), data.get("index"), data.get("delta")
            if kind == "content_block_delta" and isinstance(delta, dict):
                field = _SSE_DELTA_FIELDS.get(str(delta.get("type")))
                text = delta.get(field) if field else None
                if field and isinstance(text, str) and text:

                    def write(
                        new: str,
                        event: dict[str, Any] = event,
                        data: dict[str, Any] = data,
                        field: str = field,
                    ) -> None:
                        data["delta"][field] = new
                        event["written"] = True  # re-serialized when the chunk goes out

                    self._add(("sse", index), _Slot(owner, text, write))
                elif delta.get("type") == "signature_delta":

                    def drop(event: dict[str, Any] = event) -> None:
                        event["dropped"] = True

                    self._sign(owner, ("sse", index), drop)
            elif kind == "content_block_stop":
                self._close(("sse", index))
            elif kind == "message_stop":
                self._close(("sse",))
        self._events[owner] = events

    def _feed_gemini(self, owner: int, event: dict[str, Any], data: dict[str, Any]) -> None:
        """A chunk of Gemini's stream: each candidate's text and thought, in turn; a function call's
        arguments come whole."""
        candidates = data.get("candidates")
        for number, candidate in enumerate(candidates if isinstance(candidates, list) else []):
            if not isinstance(candidate, dict):
                continue
            key = ("gemini", candidate.get("index", number))
            content = candidate.get("content")
            parts = content.get("parts") if isinstance(content, dict) else None
            for part in parts if isinstance(parts, list) else []:
                text = part.get("text") if isinstance(part, dict) else None
                if not isinstance(text, str) or not text:
                    continue
                thought = bool(part.get("thought"))
                self._close((*key, not thought))

                def write(new: str, part: dict[str, Any] = part) -> None:
                    part["text"] = new
                    event["written"] = True

                self._add((*key, thought), _Slot(owner, text, write))
            if candidate.get("finishReason"):
                self._close(key)

    def _render(self, owner: int, chunk: Any) -> Any:
        """The chunk on its way out, masked whole: what no channel held is masked here."""
        for key, unsign in self._signed.pop(owner, []):
            channel = self._channels.get(key)
            if channel is not None and channel.masked:
                unsign()
                self.unsigned += 1
        events = self._events.pop(owner, None)
        if events is None:
            self._whole += _walk(chunk)[1]
            return chunk
        for event in events:
            if "data" in event:
                event["data"], count = _walk(event["data"])
                self._whole += count
                event["written"] = event.get("written", False) or bool(count)
            else:
                # No JSON to read: a comment, `[DONE]`, a body that is no event stream. Its text is read.
                text, count = mask(event["raw"].decode("utf-8", "surrogateescape"))
                if count:
                    self._whole += count
                    event["raw"], event["read"] = text.encode("utf-8", "surrogateescape"), True
        if not any(event.get("written") or event.get("read") or event.get("dropped") for event in events):
            return chunk
        blocks = []
        for event in events:
            if event.get("dropped"):
                continue  # a masked thinking block's signature, or an event the stream cut short
            raw = event["raw"]
            if event.get("written"):
                raw = _with_data(raw, event["data"])
            blocks.append(raw + event["end"])
        return b"".join(blocks)

    def ready(self) -> list[Any]:
        """The chunks at the head of the stream that no channel holds any more."""
        out = []
        while self._held:
            owner, chunk = self._held[0]
            if any(channel.holds(owner) for channel in self._channels.values()):
                break
            self._held.pop(0)
            out.append(self._render(owner, chunk))
        return out

    def finish(self) -> list[Any]:
        """The end of the stream: every channel is released and every chunk left goes out."""
        if self._partial:
            tail, self._partial, self._edge = b"".join(self._partial), [], b""
            self._take(tail)
        for channel in self._channels.values():
            channel.close()
        return self.ready()


def _scan(run: Callable[[], Any], types: tuple[str, ...]) -> int:
    """How many personal-data values `run` (a guard over a copy) found for `types`."""
    tally = [0]
    types_token, tally_token = _pii_types.set(types), _pii_tally.set(tally)
    try:
        run()
    finally:
        _pii_types.reset(types_token)
        _pii_tally.reset(tally_token)
    return tally[0]


def drop_fallbacks(data: dict[str, Any]) -> bool:
    """Remove the request's fallback lists in place, and those of its `router_settings_override` (whose other
    settings stay); returns whether there were any."""
    found = [data.pop(field) for field in FALLBACK_FIELDS if field in data]
    override = data.get("router_settings_override")
    if isinstance(override, dict):
        kept = {name: value for name, value in override.items() if name not in FALLBACK_FIELDS}
        if len(kept) != len(override):
            # A new object: the original may be the one the gateway keeps in its cache.
            data["router_settings_override"] = kept
            found.append(override)
    elif override is not None:
        found.append(data.pop("router_settings_override"))
    return bool(found)


def drop_upstream_fields(data: dict[str, Any]) -> bool:
    """Remove from the request, in place, the fields that choose the provider, its key, its account or the
    headers it receives, but for `SCOPED_HEADERS_KEPT`; returns whether there were any."""
    found = [data.pop(field) for field in (*UPSTREAM_FIELDS, *_DEPLOYMENT_FIELDS) if field in data]
    if SCOPED_HEADER_FIELD in data:
        given = data.pop(SCOPED_HEADER_FIELD)
        entries = given if isinstance(given, list) else [given]
        kept = [entry for entry in map(_kept_headers, entries) if entry is not None]
        if kept:
            data[SCOPED_HEADER_FIELD] = kept if isinstance(given, list) else kept[0]
        if kept != entries:
            found.append(given)
    return bool(found)


def _kept_headers(entry: Any) -> dict[str, Any] | None:
    """One provider's scoped headers cut down to those that stay; `None` when nothing does."""
    headers = entry.get("extra_headers") if isinstance(entry, dict) else None
    if not isinstance(headers, dict):
        return None
    kept = {n: v for n, v in headers.items() if isinstance(n, str) and n.lower() in SCOPED_HEADERS_KEPT}
    return {"custom_llm_provider": entry.get("custom_llm_provider"), "extra_headers": kept} if kept else None


def pin_provider_routing(data: dict[str, Any], call_type: str | None = "acompletion") -> str | None:
    """Decide how the aggregator is reached, in place (S106-21): the caller names the model, nothing else.

    For a model under a provider-route prefix (`openrouter/…`, `openrouter-zdr/…`): every top-level field
    outside `PROVIDER_REQUEST_FIELDS`, `GATEWAY_REQUEST_FIELDS` and the call's own `CALL_REQUEST_FIELDS` is
    removed, its name logged (so is a server tool such as `openrouter:web_search`), and the client's
    `extra_body` is cut down to `EXTRA_BODY_ALLOWED`. On `openrouter-zdr/…` the demand
    `ZERO_RETENTION_ROUTING` is then written into `extra_body["provider"]` (the spike showed that is where it
    wins); a call that would not carry it there is refused. A model name with a routing suffix (`:online`,
    `:nitro`, `:floor`) is refused. Any other model is untouched. Returns `"forced"`, `"removed"` or
    `None`."""
    model = data.get("model")
    if not isinstance(model, str) or "/" not in model:
        return None
    name = model.strip().lower()
    head = name.partition("/")[0]
    if head not in (ROUTE_PLAIN, ROUTE_ZERO_RETENTION):
        return None
    if name.rpartition(":")[2] in ROUTING_SUFFIXES and ":" in name:
        raise ValueError(
            f"request stopped: the model name `{model.strip()}` carries a routing suffix the platform "
            "does not serve (web search, speed or price routing); ask for the model by its plain name"
        )
    if head == ROUTE_ZERO_RETENTION and call_type not in ZERO_RETENTION_CALL_TYPES:
        raise _forbidden(
            f"request stopped: the gateway cannot ask for zero retention on this kind of call "
            f"(`{call_type}`), so `{ROUTE_ZERO_RETENTION}/…` models do not serve it"
        )
    kept_fields = PROVIDER_REQUEST_FIELDS | GATEWAY_REQUEST_FIELDS
    kept_fields |= CALL_REQUEST_FIELDS.get(call_type or "", frozenset())
    dropped = [f for f in data if f not in kept_fields]
    if isinstance(data.get("prompt"), dict):
        dropped.append("prompt")  # a stored template at the provider, which may name a model
    for field in dropped:
        del data[field]
    if dropped:
        # Names only, never values; a name is the caller's text too, so only a plain one is written.
        _logger.info(
            "llm guard removed from a provider-route request: %s",
            ", ".join(sorted(_field_name(f) for f in dropped)),
        )
    tools = data.get("tools")
    if isinstance(tools, list) and any(_server_tool(tool) for tool in tools):
        kept = [tool for tool in tools if not _server_tool(tool)]
        if kept:
            data["tools"] = kept
        else:
            data.pop("tools")
            data.pop("tool_choice", None)
    extra = data.get("extra_body")
    allowed = {k: v for k, v in extra.items() if k in EXTRA_BODY_ALLOWED} if isinstance(extra, dict) else {}
    if head == ROUTE_ZERO_RETENTION:
        allowed["provider"] = dict(ZERO_RETENTION_ROUTING)
        data["extra_body"] = allowed
        return "forced"
    if allowed:
        data["extra_body"] = allowed
    else:
        data.pop("extra_body", None)
    return "removed"


def _field_name(name: str) -> str:
    """A removed field's name as a log may hold it: an identifier that is no secret's shape."""
    return name if re.fullmatch(r"[A-Za-z_]\w{0,39}", name, re.ASCII) and not mask(name)[1] else "<unnamed>"


def _server_tool(tool: Any) -> bool:
    """A tool the aggregator runs itself (`{"type": "openrouter:web_search"}`): the prompt leaves for a third
    party and the cost is outside the model's price."""
    kind = tool.get("type") if isinstance(tool, dict) else None
    return isinstance(kind, str) and kind.strip().lower().startswith("openrouter:")


def is_on(key_metadata: Any) -> bool:
    """Whether the key's metadata — the platform's, set at mint time — asks for the guard."""
    return isinstance(key_metadata, dict) and key_metadata.get(GUARD_METADATA_KEY) == GUARD_REDACT


_logger = logging.getLogger("choregos.llm_guard")


def _base() -> type:
    try:
        module = importlib.import_module("litellm.integrations.custom_guardrail")
    except ImportError:
        return object
    base: type = module.CustomGuardrail
    return base


_Base: Any = _base()


def _deployment_fields() -> frozenset[str]:
    """The parameters LiteLLM reads from a deployment, but for those a request carries of right. Read from the
    version that runs, so a parameter added by an upgrade is closed with it; an upgrade that moves the class
    stops the gateway at its start."""
    if _Base is object:
        return frozenset()
    params = importlib.import_module("litellm.types.router").LiteLLM_Params
    return (
        frozenset(params.model_fields)
        - PROVIDER_REQUEST_FIELDS
        - GATEWAY_REQUEST_FIELDS
        - DEPLOYMENT_FIELDS_KEPT
    )


_DEPLOYMENT_FIELDS: frozenset[str] = _deployment_fields()


def _forbidden(reason: str) -> Exception:
    """A refusal the caller reads as one: inside the gateway a 403, which no client retries, where any other
    exception is answered with a 500."""
    if _Base is object:
        return ValueError(reason)
    refusal: Exception = importlib.import_module("fastapi").HTTPException(status_code=403, detail=reason)
    return refusal


def refuse_unguarded_counts() -> None:
    """Refuse a token count to a key this guard masks for: LiteLLM (1.108.12) calls no hook on those routes.

    Its setting for this, `admin_only_routes`, needs a licence, and a key's `allowed_routes` cannot leave
    out a path under one it allows. So the check every key's route goes through is wrapped, once, when the
    gateway loads this file; an upgrade that moves it stops the gateway at its start."""
    if _Base is object:
        return
    checks: Any = importlib.import_module("litellm.proxy.auth.route_checks").RouteChecks
    allowed = checks.should_call_route
    if getattr(allowed, "refuses_counts", False):
        return

    def should_call_route(route: str, valid_token: Any, request: Any = None) -> Any:
        if route.rstrip("/").endswith(TOKEN_COUNT_ENDINGS):
            metadata = getattr(valid_token, "metadata", None)
            if is_on(metadata) or pii_setting(metadata) is not None:
                raise _forbidden(
                    "request stopped: a token count would leave for the provider unmasked, and this key's "
                    "requests are masked; estimate the count"
                )
        return allowed(route=route, valid_token=valid_token, request=request)

    should_call_route.refuses_counts = True  # type: ignore[attr-defined]
    checks.should_call_route = staticmethod(should_call_route)


refuse_unguarded_counts()


class ChoregosGuardrail(_Base):  # type: ignore[misc]
    """LiteLLM's guardrail (`mode: [pre_call, post_call]`), `choregos_guardrail.ChoregosGuardrail`.

    Fails closed: an error here is LiteLLM's error for the request, which never reaches the
    provider, or for the answer, which never reaches the agent.
    """

    def __init__(self, **kwargs: Any) -> None:
        if _Base is not object:
            super().__init__(**kwargs)

    async def async_pre_call_hook(
        self, user_api_key_dict: Any, cache: Any, data: dict[str, Any], call_type: Any
    ) -> Any:
        call = _kind(call_type)
        if call in DIRECT_CALL_TYPES:
            raise _forbidden(
                "request stopped: the gateway's direct routes to a provider are not served; ask for a "
                "model by its name on /v1/chat/completions, /v1/responses or /v1/messages"
            )
        # Routing is the platform's, whatever the key's metadata says: before every other decision.
        if drop_fallbacks(data):
            _logger.info("llm guard removed the fallback lists of a request")
        if drop_upstream_fields(data):
            _logger.info("llm guard removed the provider, key or headers a request chose")
        if (routed := pin_provider_routing(data, call)) is not None:
            _logger.info("llm guard %s the provider routing of a request", routed)
        metadata = getattr(user_api_key_dict, "metadata", None)
        if web_tools_denied(metadata) and (asked := server_web_tool(data)) is not None:
            raise ValueError(
                f"request stopped: it asks the provider for its own web tool (`{asked}`), which this run's "
                "policy denies (network.builtin_web_tools: deny); the platform's web_search and web_fetch "
                "tools are the governed way to the web"
            )
        pii = pii_setting(metadata)
        if pii is not None and pii[0] == "block":
            probe = copy.deepcopy(data)
            if _scan(lambda: guard_request(probe), pii[1]):
                raise ValueError("request stopped: it holds personal data (policy content.pii: block)")
        if not is_on(metadata) and pii is None:
            return data
        _pii_types.set(pii[1] if pii and pii[0] == "mask" else ())
        masked = guard_request(data)
        if masked:
            # A count, never the values. Not written into the request: `metadata` reaches the provider.
            _logger.info("choregos llm guard masked %d secret(s)", masked)
        return data

    async def async_post_call_success_hook(self, data: Any, user_api_key_dict: Any, response: Any) -> Any:
        metadata = getattr(user_api_key_dict, "metadata", None)
        pii = pii_setting(metadata)
        if (
            pii is not None
            and pii[0] == "block"
            and _scan(lambda: guard_response(copy.deepcopy(response)), pii[1])
        ):
            raise ValueError("answer stopped: it holds personal data (policy content.pii: block)")
        if not is_on(metadata) and pii is None:
            return response
        _pii_types.set(pii[1] if pii and pii[0] == "mask" else ())
        masked = guard_response(response)
        if masked:
            _logger.info("choregos llm guard masked %d secret(s) in an answer", masked)
        return response

    async def async_post_call_streaming_iterator_hook(
        self, user_api_key_dict: Any, response: Any, request_data: Any
    ) -> AsyncIterator[Any]:
        metadata = getattr(user_api_key_dict, "metadata", None)
        pii = pii_setting(metadata)
        if not is_on(metadata) and pii is None:
            async for chunk in response:
                yield chunk
            return
        # A block cannot be honoured on a stream already on its way: it is masked instead.
        _pii_types.set(pii[1] if pii else ())
        guard = StreamGuard()
        async for chunk in response:
            guard.feed(chunk)
            for ready in guard.ready():
                yield ready
        for ready in guard.finish():
            yield ready
        if guard.masked:
            _logger.info(
                "choregos llm guard masked %d secret(s) in a streamed answer, dropped %d signature(s)",
                guard.masked,
                guard.unsigned,
            )


__all__ = [
    "CALL_REQUEST_FIELDS",
    "DECISION_REQUEST_FIELDS",
    "DEPLOYMENT_FIELDS_KEPT",
    "DIRECT_CALL_TYPES",
    "EXTRA_BODY_ALLOWED",
    "FALLBACK_FIELDS",
    "GATEWAY_REQUEST_FIELDS",
    "GEMINI_REQUEST_FIELDS",
    "GUARD_METADATA_KEY",
    "GUARD_REDACT",
    "HOLD_MAX",
    "KNOWN_SHAPES",
    "PII_METADATA_KEY",
    "PROVIDER_REQUEST_FIELDS",
    "REDACTED",
    "ROUTE_PLAIN",
    "ROUTE_ZERO_RETENTION",
    "ROUTING_FIELDS",
    "ROUTING_SUFFIXES",
    "SERVER_WEB_TOOL_KEYS",
    "SERVER_WEB_TOOL_TYPES",
    "TOKEN_COUNT_ENDINGS",
    "UPSTREAM_FIELDS",
    "WEB_TOOLS_DENY",
    "WEB_TOOLS_METADATA_KEY",
    "ZERO_RETENTION_CALL_TYPES",
    "ZERO_RETENTION_ROUTING",
    "ChoregosGuardrail",
    "StreamGuard",
    "detect_pii",
    "guard_request",
    "guard_response",
    "is_on",
    "mask",
    "mask_pii",
    "pii_setting",
    "pin_provider_routing",
    "refuse_unguarded_counts",
    "server_web_tool",
    "web_tools_denied",
    "web_tools_metadata",
]
