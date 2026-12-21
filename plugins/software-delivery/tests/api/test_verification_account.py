# SPDX-License-Identifier: Apache-2.0
"""A project's verification account (S99-04, ADR 0312 §3): the deployment check signs in with a sealed secret.

The account is a connector of the kind `verification`: the application's address, how to sign in, the roles
that may use it, and a secret typed once and sealed (ADR 0058). Only a run of that project whose role the
connector names is offered `verification_fetch`; the API sends the secret under the application's address
only, audits every use, and the value never comes back: not in the tool's answer (even when the application
echoes it), not in the run's events, not in the audit log, not in the connector's own answers.

The `verification` kind and its `http` type are the `software-delivery` plugin's (ADR 0181, round D): without
its extension no account can be declared, so these tests left `apps/api/tests` for the plugin's suite.
"""

from __future__ import annotations

import base64
import json
import os
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

SECRET = "verify-token-7f3a9c2e-PLEASE-NEVER-ECHO"
APP = "https://app.dev.example.com"
PRIVATE = "10.20.30.40"


@pytest.fixture(autouse=True)
def sealed_key(monkeypatch: pytest.MonkeyPatch) -> str:
    """The deployment's key: without it no secret can be typed (ADR 0058)."""
    from tranibor_core.redaction import forget_secrets

    key = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{key}")
    forget_secrets()
    return key


@pytest.fixture
def app_server() -> Iterator[Any]:
    """The application on dev, faked: a private address, pages that echo what they were sent."""
    from tranibor_api.services import web_fetch

    fake = web_fetch.FakeWebClient()

    async def resolver(host: str) -> list[str]:
        return [PRIVATE] if host == "app.dev.example.com" else ["93.184.216.34"]

    web_fetch.set_web_client(fake)
    web_fetch.set_resolver(resolver)
    yield fake
    web_fetch.set_web_client(None)
    web_fetch.set_resolver(None)


async def _run(project: dict[str, Any], run_id: str, stage_role: str = "implement") -> dict[str, str]:
    """A running run of `project` in the role `stage_role`, and the headers its pod calls the API with."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=f"BILLING-{run_id}", title="T", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id=run_id,
                work_item_id=item.id,
                project_id=project["id"],
                stage_role=stage_role,
                status="running",
            )
        )
    token = mint_run_token(
        run_id, project_slug="billing-api", work_item_key=f"BILLING-{run_id}", ttl_minutes=30
    )
    return {"Authorization": f"Bearer {token}"}


async def _declare(client: AsyncClient, project: dict[str, Any], **config: Any) -> dict[str, Any]:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/verification",
        json={
            "type": "http",
            "config": {"base_url": APP, **config},
            "secret_values": {"secret": SECRET},
        },
    )
    assert put.status_code == 200, put.text
    assert SECRET not in put.text
    return dict(put.json())


async def _tools(client: AsyncClient, run: str, headers: dict[str, str]) -> list[str]:
    listed = await client.get(f"/api/v1/internal/runs/{run}/tools", headers=headers)
    assert listed.status_code == 200, listed.text
    return [t["name"] for t in listed.json()["tools"]]


async def _call(client: AsyncClient, run: str, headers: dict[str, str], **args: Any) -> Any:
    return await client.post(
        f"/api/v1/internal/runs/{run}/tools/verification_fetch", headers=headers, json=args
    )


async def _audit() -> list[tuple[str, dict[str, Any]]]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AuditLog).order_by(AuditLog.id))).scalars().all()
    return [(r.action, dict(r.payload or {})) for r in rows]


async def _everything_kept(run: str) -> str:
    """The run's events, the audit log and the tool ledger, as one text the secret must not be in."""
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, CostLedger, Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        events = (await session.execute(select(Event))).scalars().all()
        audit = (await session.execute(select(AuditLog))).scalars().all()
        ledger = (await session.execute(select(CostLedger).where(CostLedger.run_id == run))).scalars().all()
    return json.dumps(
        [
            [e.payload for e in events],
            [(a.action, a.payload) for a in audit],
            [(c.provider, c.model) for c in ledger],
        ],
        default=str,
    )


# ───────────────────────────── offered to whom ─────────────────────────────


async def test_only_the_verification_step_of_the_project_is_offered_the_account(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project)
    verify = await _run(project, "run-verify", stage_role="verify_prod")
    implement = await _run(project, "run-implement")  # stage_role="implement"

    assert "verification_fetch" in await _tools(client, "run-verify", verify)
    assert "verification_fetch" not in await _tools(client, "run-implement", implement)
    refused = await _call(client, "run-implement", implement, url=f"{APP}/health")
    assert refused.status_code == 404, "another step does not learn that the account exists"
    assert app_server.requests == [], "nothing was sent for the step that may not use it"


async def test_the_roles_the_connector_names_are_the_ones_offered(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project, roles=["verify_dev"])
    dev = await _run(project, "run-verify-dev", stage_role="verify_dev")
    prod = await _run(project, "run-verify-prod", stage_role="verify_prod")
    assert "verification_fetch" in await _tools(client, "run-verify-dev", dev)
    assert "verification_fetch" not in await _tools(client, "run-verify-prod", prod)


async def test_a_project_without_an_account_or_without_its_secret_is_not_offered_the_tool(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    assert "verification_fetch" not in await _tools(client, "run-verify", headers)
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/verification",
        json={"type": "http", "config": {"base_url": APP}},
    )
    assert put.status_code == 200, put.text
    assert "verification_fetch" not in await _tools(client, "run-verify", headers), "no secret typed yet"


# ───────────────────────────── the use ─────────────────────────────


async def test_the_account_signs_in_the_answer_and_every_record_never_hold_the_secret(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    """The redaction test: the application echoes the token in its page, a header and a cookie."""
    await _declare(client, project)
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    app_server.add(
        f"{APP}/api/me",
        json.dumps({"user": "qa-bot", "echo": f"Bearer {SECRET}", "quoted": SECRET.replace("-", "%2D")}),
        content_type="application/json",
        set_cookie=f"session={SECRET}",
        x_debug_token=SECRET,
    )

    answer = await _call(client, "run-verify", headers, url=f"{APP}/api/me")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["status_code"] == 200
    assert SECRET not in answer.text, "the secret never comes back to the agent"
    text = body["result"]["content"][0]["text"]
    assert "qa-bot" in text and "[REDACTED]" in text

    # it was sent, to the application, at the address the platform resolved
    method, url, sent, address = app_server.requests[-1]
    assert (method, url, address) == ("GET", f"{APP}/api/me", PRIVATE)
    assert sent["Authorization"] == f"Bearer {SECRET}"

    kept = await _everything_kept("run-verify")
    assert SECRET not in kept, "no event, audit line or ledger line holds the secret"
    assert SECRET not in (await client.get(f"/api/v1/projects/{project['id']}/connectors")).text

    used = [payload for action, payload in await _audit() if action == "verification.credential.used"]
    assert len(used) == 1, "every use is audited"
    assert used[0]["run_id"] == "run-verify" and used[0]["role"] == "verify_prod"
    assert used[0]["method"] == "GET" and used[0]["url"] == f"{APP}/api/me" and used[0]["status"] == 200


async def test_basic_and_header_accounts_are_redacted_in_every_form_they_take(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project, auth="basic", username="qa-bot")
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    pair = base64.b64encode(f"qa-bot:{SECRET}".encode()).decode()
    app_server.add(f"{APP}/whoami", f"<p>you sent Basic {pair}</p>")
    answer = await _call(client, "run-verify", headers, url=f"{APP}/whoami")
    assert answer.status_code == 200, answer.text
    assert pair not in answer.text and SECRET not in answer.text
    assert app_server.requests[-1][2]["Authorization"] == f"Basic {pair}"

    await _declare(client, project, auth="header", header="X-Api-Key")
    app_server.add(f"{APP}/key", f"key={SECRET}", content_type="text/plain")
    answer = await _call(client, "run-verify", headers, url=f"{APP}/key")
    assert answer.status_code == 200 and SECRET not in answer.text
    assert app_server.requests[-1][2]["X-Api-Key"] == SECRET


async def test_the_forms_only_the_account_knows_are_redacted_too(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    """The platform's generic masking knows the value as typed; the tool also knows how it travelled: the bare
    `user:secret` Base64 pair and the secret URL-encoded, which an application may echo back."""
    from urllib.parse import quote

    secret = "pa/ss+word=0123456789-abcdef"
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/verification",
        json={
            "type": "http",
            "config": {"base_url": APP, "auth": "basic", "username": "qa-bot"},
            "secret_values": {"secret": secret},
        },
    )
    assert put.status_code == 200, put.text
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    pair = base64.b64encode(f"qa-bot:{secret}".encode()).decode()
    encoded = quote(secret, safe="")
    app_server.add(
        f"{APP}/echo",
        json.dumps({"pair": pair, "next": f"{APP}/login?password={encoded}"}),
        content_type="application/json",
    )
    answer = await _call(client, "run-verify", headers, url=f"{APP}/echo")
    assert answer.status_code == 200, answer.text
    assert pair not in answer.text and encoded not in answer.text and secret not in answer.text
    assert answer.text.count("[REDACTED]") >= 2
    assert pair not in await _everything_kept("run-verify")


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/steal",
        "http://app.dev.example.com/api/me",  # another scheme
        "https://app.dev.example.com:8443/api/me",  # another port
        "https://qa-bot:pw@app.dev.example.com/api/me",  # a user in the address
        "https://app.dev.example.com.evil.example.com/",
    ],
)
async def test_the_account_is_never_sent_outside_the_application(
    client: AsyncClient, project: dict[str, Any], app_server: Any, url: str
) -> None:
    await _declare(client, project)
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    answer = await _call(client, "run-verify", headers, url=url)
    assert answer.status_code == 200, answer.text
    assert answer.json()["status_code"] == 403
    assert answer.json()["result"]["type"] == "outside_base_url"
    assert app_server.requests == [], "nothing left"
    assert not [a for a, _ in await _audit() if a == "verification.credential.used"], "no use to audit"


async def test_a_path_below_the_base_is_required_when_the_base_has_one(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project, base_url=f"{APP}/shop")
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    outside = await _call(client, "run-verify", headers, url=f"{APP}/shopping/cart")
    assert outside.json()["status_code"] == 403
    app_server.add(f"{APP}/shop/cart", "<p>cart</p>")
    inside = await _call(client, "run-verify", headers, url=f"{APP}/shop/cart")
    assert inside.json()["status_code"] == 200


async def test_a_redirect_is_returned_not_followed(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project)
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    app_server.add(f"{APP}/login", "", status=302, location="https://sso.example.com/authorize")
    answer = await _call(client, "run-verify", headers, url=f"{APP}/login")
    result = answer.json()["result"]
    assert result["structuredContent"]["status"] == 302
    assert result["structuredContent"]["location"] == "https://sso.example.com/authorize"
    assert [r[1] for r in app_server.requests] == [f"{APP}/login"], "the identity provider was not called"


async def test_only_get_and_head_are_accepted(
    client: AsyncClient, project: dict[str, Any], app_server: Any
) -> None:
    await _declare(client, project)
    headers = await _run(project, "run-verify", stage_role="verify_prod")
    refused = await _call(client, "run-verify", headers, url=f"{APP}/api/orders", method="POST")
    assert refused.status_code == 400
    assert app_server.requests == []


# ───────────────────────────── the declaration ─────────────────────────────


@pytest.mark.parametrize(
    ("config", "said"),
    [
        ({"base_url": "ftp://app.dev.example.com"}, "base_url"),
        ({"base_url": "https://u:p@app.dev.example.com"}, "base_url"),
        ({"base_url": APP, "auth": "basic"}, "username"),
        ({"base_url": APP, "auth": "header"}, "header"),
        ({"base_url": APP, "auth": "cookie"}, "auth"),
    ],
)
async def test_a_declaration_the_platform_could_not_use_safely_is_refused(
    client: AsyncClient, project: dict[str, Any], config: dict[str, Any], said: str
) -> None:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/verification",
        json={"type": "http", "config": config, "secret_values": {"secret": SECRET}},
    )
    assert put.status_code == 422, put.text
    assert said in put.text and SECRET not in put.text
