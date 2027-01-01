# SPDX-License-Identifier: Apache-2.0
"""`verification_fetch`: a project's deployment check reads its application signed in (ADR 0312 §3).

The step that checks an application on dev could not read a page behind its sign-in, reported it "not
observed" and fell back on the image tag. A project declares a verification account as a connector of the
kind `verification` (the software-delivery plugin's `verification/http`): the application's address
(`base_url`), how to sign in (`auth`), the roles of the steps that may use it (`roles`), and its secret,
sealed (ADR 0058).

This built-in tool is the only way the account is used, and the API makes the request, as `web_fetch` does:

- it is offered to a run of the project whose stage role the connector names, when the secret is set, and to
  no other run: the call of a run that is not offered it is answered as an unknown tool;
- GET or HEAD, at an address under `base_url` only (same scheme, host and port, a path below its path, no
  user): the account is never sent to another host, and a redirect is not followed: its `location` comes
  back;
- the host is the one a person allowed to write the project's connectors typed: a private address is read
  (an application on dev often has one), unlike `web_fetch`;
- every use writes `verification.credential.used` in the audit log: the run, its role, the method, the address
  and the answer's status, never a value;
- the secret never comes back: the answer is text, without the response's `set-cookie` or `authorization`, and
  every form of the secret (as typed, Base64 with the user for `basic`, URL-encoded) is `[REDACTED]` in it.
"""

from __future__ import annotations

import base64
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.redaction import REDACTED, redact_known

from ..audit import record
from ..db.models import Connector, Project, Run
from ..db.session import outside_the_transaction
from ..secret_store import resolved_configuration
from .platform_network import user_agent
from .web_fetch import (
    MAX_BYTES,
    TEXT_TYPES,
    Refused,
    WebResponse,
    get_resolver,
    get_web_client,
    html_to_text,
)

TOOL_NAME = "verification_fetch"
#: The connector kind of a verification account (`tranibor_software_delivery.connectors.verification`).
KIND = "verification"
SECRET_FIELD = "secret"  # noqa: S105 - the name of the connector's secret field, not a secret
#: The roles that may sign in when the connector names none.
DEFAULT_ROLES: tuple[str, ...] = ("verify_prod",)
AUDIT_ACTION = "verification.credential.used"
#: What is never handed back of the application's answer.
DROPPED_HEADERS = frozenset({"set-cookie", "authorization", "proxy-authorization", "www-authenticate"})
SHOWN_HEADERS = ("content-type", "content-length", "location", "last-modified", "etag")

INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["url"],
    "additionalProperties": False,
    "properties": {
        "url": {"type": "string", "maxLength": 2048, "description": "an address under the application's"},
        "method": {"type": "string", "enum": ["GET", "HEAD"], "default": "GET"},
    },
}


async def account_of(session: AsyncSession, run: Run, project: Project) -> Connector | None:
    """The project's verification account when THIS run may use it: its role is one the connector names and
    the secret is set. `None` otherwise, and the tool is neither listed nor callable."""
    if project.app_person_id is not None:
        return None  # a person's own app reaches its connectors and nothing else (ADR 0401)
    row = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == KIND)
        )
    ).scalar_one_or_none()
    if row is None or run.project_id != project.id:
        return None
    roles = (row.config or {}).get("roles") or list(DEFAULT_ROLES)
    if not run.stage_role or run.stage_role not in roles:
        return None
    if SECRET_FIELD not in (row.secret_refs or {}):
        return None
    return row


def announcement(row: Connector) -> dict[str, Any]:
    """The tool as the run's MCP sidecar lists it: it names the application, never the account."""
    base = str((row.config or {}).get("base_url") or "")
    return {
        "name": TOOL_NAME,
        "description": (
            f"Read a page or an API of the application under {base}, signed in as the project's verification "
            "account (GET or HEAD). Only addresses under that one; redirects are not followed. The platform "
            "signs "
            "in for you: you never see the account's secret. Text, HTML (as text) and JSON come back."
        ),
        "inputSchema": INPUT_SCHEMA,
    }


def within(url: str, base: str) -> bool:
    """Whether `url` is under `base`: same scheme, host and port, a path at or below its path, no user."""
    asked, root = urlsplit(url), urlsplit(base)
    if asked.username or asked.password or asked.scheme not in {"https", "http"}:
        return False
    if (asked.scheme, (asked.hostname or "").lower()) != (root.scheme, (root.hostname or "").lower()):
        return False
    if _port(asked.scheme, asked.port) != _port(root.scheme, root.port):
        return False
    prefix = root.path.rstrip("/")
    path = asked.path or "/"
    return not prefix or path == prefix or path.startswith(prefix + "/")


def _port(scheme: str, port: int | None) -> int:
    return port or (443 if scheme == "https" else 80)


def credential(config: dict[str, Any]) -> tuple[str, str, list[str]]:
    """The header that signs in, its value, and every form of the secret an answer could echo."""
    secret = str(config.get(SECRET_FIELD) or "")
    auth = str(config.get("auth") or "bearer")
    forms = [secret, quote(secret, safe="")]
    if auth == "basic":
        pair = base64.b64encode(f"{config.get('username') or ''}:{secret}".encode()).decode()
        forms.append(pair)
        header, value = "Authorization", f"Basic {pair}"
    elif auth == "header":
        header, value = str(config.get("header") or "X-Api-Key"), secret
    else:
        header, value = "Authorization", f"Bearer {secret}"
    return header, value, sorted({form for form in forms if form}, key=len, reverse=True)


def scrub(value: Any, forms: list[str]) -> Any:
    """`value`, every form of the secret replaced by `[REDACTED]`, then what the redaction already knows."""
    if isinstance(value, str):
        for form in forms:
            value = value.replace(form, REDACTED)
        return redact_known(value)
    if isinstance(value, dict):
        return {key: scrub(item, forms) for key, item in value.items()}
    if isinstance(value, list):
        return [scrub(item, forms) for item in value]
    return value


async def fetch(
    session: AsyncSession,
    run: Run,
    project: Project,
    row: Connector,
    arguments: dict[str, Any],
    *,
    fakes: bool,
) -> tuple[int, dict[str, Any], str]:
    """One signed-in read for `run`: (status code, result, provider); the call is booked by its door."""
    base = str((row.config or {}).get("base_url") or "")
    url = str(arguments.get("url") or "")
    method = str(arguments.get("method") or "GET").upper()
    host = urlsplit(url).hostname or "-"
    provider = f"verification:{host}"
    if not within(url, base):
        refused = Refused(
            403,
            "outside_base_url",
            f"`{url}` is not under {base}: the account is sent to that application only",
        )
        return refused.code, refused.body(), provider
    config = await resolved_configuration(
        session, project.org_id, row.kind, row.type, row.config, row.secret_refs, row.secret_ref
    )
    header, value, forms = credential(config)
    try:
        addresses = await get_resolver()(host)
    except OSError:
        addresses = []
    if not addresses:
        refused = Refused(502, "unreachable", f"`{host}` does not resolve")
        return refused.code, refused.body(), provider
    headers = {
        "User-Agent": await user_agent(session, project.org_id),
        "Accept": "text/html, text/plain, application/json;q=0.9, */*;q=0.1",
        "Accept-Encoding": "identity",
        header: value,
    }
    try:
        # Read with no connection of the request's transaction held (#1354), as `web_fetch` reads.
        async with outside_the_transaction(session):
            response = await get_web_client(fakes).request(
                method, url, headers=headers, address=addresses[0], max_bytes=MAX_BYTES
            )
    except (httpx.HTTPError, OSError) as bad:
        refused = Refused(502, "unreachable", f"`{host}` could not be reached: {type(bad).__name__}")
        return refused.code, refused.body(), provider
    # The use, whatever the application answered: the secret left with the request.
    await record(
        session,
        None,
        AUDIT_ACTION,
        org_id=project.org_id,
        target_type="connector",
        target_id=row.id,
        project=project.slug,
        run_id=run.id,
        work_item_id=run.work_item_id,
        role=run.stage_role,
        method=method,
        url=scrub(url, forms),
        status=response.status,
    )
    return 200, scrub(_answer(method, url, response), forms), provider


def _answer(method: str, url: str, response: WebResponse) -> dict[str, Any]:
    """What the application said, as a tool result: its text and the headers a person would check."""
    from .web_fetch import _decode, _media_type

    headers = {k: v for k, v in response.headers.items() if k not in DROPPED_HEADERS}
    media = _media_type(headers)
    shown = [f"HTTP {response.status}"] + [
        f"{name}: {headers[name]}" for name in SHOWN_HEADERS if name in headers
    ]
    if method == "HEAD" or not response.body:
        text = "\n".join(shown)
    elif media in TEXT_TYPES or media.endswith("+json"):
        raw = _decode(response.body, headers)
        body = html_to_text(raw)[0] if media in {"text/html", "application/xhtml+xml"} else raw
        text = "\n".join([*shown, "", body])
    else:
        text = "\n".join(
            [*shown, "", f"({len(response.body)} bytes of `{media or 'unknown type'}`, not shown)"]
        )
    structured: dict[str, Any] = {
        "url": url,
        "status": response.status,
        "content_type": media,
        "bytes": len(response.body),
        "truncated": response.truncated,
    }
    if "location" in headers:
        structured["location"] = urljoin(url, headers["location"])
    return {"content": [{"type": "text", "text": text}], "structuredContent": structured}


__all__ = [
    "AUDIT_ACTION",
    "INPUT_SCHEMA",
    "KIND",
    "TOOL_NAME",
    "account_of",
    "announcement",
    "credential",
    "fetch",
    "scrub",
    "within",
]
