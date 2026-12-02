# SPDX-License-Identifier: Apache-2.0
"""Dynamic Client Registration (RFC 7591): the platform registers itself as an OAuth client at an
authorization server that offers it.

Two callers: a remote agent's credential (ADR 0062), at the endpoint its card advertises, and an MCP
server a person signs in to (ADR 0261), at the endpoint its authorization server's metadata names. The
client is public (`token_endpoint_auth_method: none`, PKCE carries the proof); a server that issues a
secret anyway gets it back to the caller, who seals it and never returns it.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from tranibor_core.egress import EgressRefusedError

#: The name a person reads on the authorization server's consent screen.
CLIENT_NAME = "Tranibor"


class RegistrationFailure(Exception):  # noqa: N818 - the server's refusal, said in a sentence
    """The registration endpoint is unreachable, refused, or answered without a client id."""


@dataclass(frozen=True, slots=True)
class RegisteredClient:
    client_id: str
    client_secret: str | None = None


async def register_client(
    endpoint: str,
    *,
    redirect_uri: str,
    scopes: list[str] | tuple[str, ...],
    transport: httpx.AsyncBaseTransport | None,
    timeout_s: float = 20,
) -> RegisteredClient:
    """Registers a public authorization-code client whose only redirect is `redirect_uri`."""
    payload: dict[str, object] = {
        "client_name": CLIENT_NAME,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": " ".join(scopes),
    }
    try:
        async with httpx.AsyncClient(
            transport=transport, timeout=timeout_s, follow_redirects=False
        ) as client:
            response = await client.post(endpoint, json=payload)
    except EgressRefusedError:
        raise  # the caller opens the host, or says which one is closed
    except httpx.HTTPError as exc:
        raise RegistrationFailure(f"the registration endpoint is unreachable ({type(exc).__name__})") from exc
    if response.status_code >= 400:
        raise RegistrationFailure(f"the registration endpoint refused (HTTP {response.status_code})")
    try:
        registered = response.json()
    except ValueError:
        registered = None
    client_id = registered.get("client_id") if isinstance(registered, dict) else None
    if not client_id:
        raise RegistrationFailure("the registration endpoint answered without a client_id")
    assert isinstance(registered, dict)
    secret = registered.get("client_secret")
    return RegisteredClient(str(client_id), str(secret) if secret else None)
