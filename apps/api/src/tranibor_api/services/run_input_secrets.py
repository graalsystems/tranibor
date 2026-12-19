# SPDX-License-Identifier: Apache-2.0
"""A run's MCP credentials are sealed wherever its stage input is kept (finding: the memory key in clear).

`tools.mcp.<server>.env` holds what the runner's loopback sends to that server and never shows the agent:
for the project's shared memory, Ecphoria's bearer key (`EcphoriaMemory.mcp_server`). The stage input is
kept in `runs.stage_input`, which outlives the run and is copied by every backup, and in the Temporal
payloads of the run's workflow. On production, on 2026-12-16, every run bound to its project's memory held
the deployment's Ecphoria key there, readable by anyone who reads that table.

Every value of an `env` is therefore sealed with the envelope of `org_secrets` (ADR 0103): a data key per
value, wrapped under the deployment's key, bound to the run, the server and the variable, so that it opens
nowhere else. Only `GET /internal/runs/{id}/input` opens it, for the runner that holds the run's token. A
deployment without a key wrapper (one that seals nothing, the in-memory fake) keeps the values as they are,
as before: there is nothing to seal them with.
"""

from __future__ import annotations

import base64
import json
from typing import Any

from ..secret_store import (
    NO_KEY_MESSAGE,
    Keyring,
    KeyWrapper,
    Sealed,
    SecretStoreUnavailable,
    active_key_wrapper,
    open_sealed,
    seal,
)

#: What a sealed value starts with. Versioned: a later envelope says so in its own prefix.
SEALED = "sealed:v1:"
#: Where an envelope's additional data names the organisation: a run's are bound to the run instead.
SCOPE = "run-input"


def _name(run_id: str, server: str, variable: str) -> str:
    return f"run/{run_id}/mcp/{server}/env/{variable}"


def is_sealed(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(SEALED)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode()


def _sealed_value(value: str, wrapper: KeyWrapper | Keyring, name: str) -> str:
    envelope = seal(value, wrapper, SCOPE, name, 1)
    parts = {
        "kek": envelope.kek_id,
        "dek": _b64(envelope.wrapped_dek),
        "dek_nonce": _b64(envelope.dek_nonce),
        "nonce": _b64(envelope.nonce),
        "ciphertext": _b64(envelope.ciphertext),
    }
    return SEALED + _b64(json.dumps(parts, separators=(",", ":")).encode())


def _opened_value(value: str, wrapper: KeyWrapper | Keyring, name: str) -> str:
    parts = json.loads(base64.urlsafe_b64decode(value.removeprefix(SEALED)))
    envelope = Sealed(
        ciphertext=base64.urlsafe_b64decode(parts["ciphertext"]),
        nonce=base64.urlsafe_b64decode(parts["nonce"]),
        wrapped_dek=base64.urlsafe_b64decode(parts["dek"]),
        dek_nonce=base64.urlsafe_b64decode(parts["dek_nonce"]),
        kek_id=str(parts["kek"]),
    )
    return open_sealed(envelope, wrapper, SCOPE, name, 1)


def _each_env(document: dict[str, Any], change: Any) -> dict[str, Any]:
    """The document with `change(server, variable, value)` applied to every `tools.mcp.*.env` value."""
    tools = document.get("tools")
    servers = tools.get("mcp") if isinstance(tools, dict) else None
    if not isinstance(servers, dict) or not any(
        isinstance(server, dict) and server.get("env") for server in servers.values()
    ):
        return document
    changed: dict[str, Any] = {}
    for server_name, server in servers.items():
        env = server.get("env") if isinstance(server, dict) else None
        if not env:
            changed[server_name] = server
            continue
        changed[server_name] = {
            **server,
            "env": {
                variable: change(str(server_name), str(variable), value) for variable, value in env.items()
            },
        }
    return {**document, "tools": {**tools, "mcp": changed}}  # type: ignore[dict-item]


def seal_mcp_env(document: dict[str, Any], wrapper: KeyWrapper | Keyring | None = None) -> dict[str, Any]:
    """The stage input with every MCP credential sealed; a sealed value is left as it is (idempotent)."""
    wrapper = wrapper or active_key_wrapper()
    if wrapper is None:
        return document
    run_id = str(document.get("run_id") or "")

    def sealed(server: str, variable: str, value: Any) -> Any:
        if is_sealed(value) or not isinstance(value, str):
            return value
        return _sealed_value(value, wrapper, _name(run_id, server, variable))

    return _each_env(document, sealed)


def open_mcp_env(document: dict[str, Any], wrapper: KeyWrapper | Keyring | None = None) -> dict[str, Any]:
    """The stage input as the runner needs it: every sealed MCP credential opened.

    `SecretStoreUnavailable` when one is sealed and this deployment holds no key that opens it."""
    run_id = str(document.get("run_id") or "")
    held = wrapper

    def opened(server: str, variable: str, value: Any) -> Any:
        nonlocal held
        if not is_sealed(value):
            return value
        held = held or active_key_wrapper()
        if held is None:
            raise SecretStoreUnavailable(NO_KEY_MESSAGE)
        return _opened_value(value, held, _name(run_id, server, variable))

    return _each_env(document, opened)
