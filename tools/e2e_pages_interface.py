# SPDX-License-Identifier: Apache-2.0
"""A discussion whose answer shows a service's own card, for `e2e_pages_api.py` (ADR 0353).

A turn of Ask is played for the administrator, as the API plays it: a fake model calls the one tool of a
fake MCP server that announces an interface, as the person. Nothing is written in the tables by hand: what
the console then reads is what the call left. `FAKE_MCP` keeps what the card's own calls reached.
"""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import yaml

#: Ask, as this repository ships it.
ASK = Path(__file__).resolve().parents[1] / "plugins" / "ask"
URI = "ui://tickets/ticket.html"
SOURCE = "tickets"
PROFILE = "text/html;profile=mcp-app"
REFRESH = "refresh-of-the-person"
KEY = "tickets-key"
API = "/api/v1"


def _server() -> Any:
    from tranibor_adapters.fakes.identity_provider import minted_by_a_fake_provider
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    def tool(name: str, description: str, ui: dict[str, Any] | None = None) -> dict[str, Any]:
        reads = {"annotations": {"readOnlyHint": True}, "_meta": {"ui": ui}} if ui else {}
        return {"name": name, "description": description, "inputSchema": {"type": "object"}, **reads}

    server = FakeMcpServer(
        tools=[
            tool("get_ticket", "one ticket", {"resourceUri": URI}) | {"title": "Get a ticket"},
            tool("list_transitions", "where a ticket may go", {"visibility": ["app"]}),
            tool("transition_ticket", "moves a ticket"),
        ],
        # As a real service does (ADR 0286): its own key, or the token of a person the provider signed in.
        accepts=lambda bearer: bearer == KEY or minted_by_a_fake_provider(bearer),
    )
    server.structured["get_ticket"] = {"key": "OPS-90", "title": "Rotate the certificates", "status": "To do"}
    server.structured["list_transitions"] = {"to": ["To do", "In progress", "Done"]}
    return server


class Cards:
    """One discussion for each page asked for; the fakes are put in place once."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.server: Any = None
        self.model: Any = None

    async def _ready(self, client: Any) -> None:
        import httpx
        import tranibor_adapters
        from sqlalchemy import select
        from tranibor_adapters.fakes import FakeGateway, FakeModelServer
        from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
        from tranibor_api.db.models import Organization, User
        from tranibor_api.db.session import ALL_ORGS, session_scope
        from tranibor_api.secret_store import SealedDbSecretStore, parse_keyring, set_secret_store
        from tranibor_api.services import ask_install
        from tranibor_api.services.agent_sessions import set_model_transport, set_session_gateway
        from tranibor_api.services.identity_exchange import seal_refresh_token, set_exchange_transport
        from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

        self.server, self.model = _server(), FakeModelServer()
        tranibor_adapters.FAKE_MCP = self.server
        set_session_gateway(FakeGateway())
        set_model_transport(httpx.MockTransport(self.model.answer))
        set_secret_store(SealedDbSecretStore(parse_keyring("k1:" + base64.b64encode(b"k" * 32).decode())))
        async with session_scope(orgs=ALL_ORGS) as session:
            org = (await session.execute(select(Organization))).scalars().first()
            user = (await session.execute(select(User))).scalars().first()
            assert org is not None and user is not None
            provider = FakeIdentityProvider(refresh_tokens={REFRESH: f"dev|{user.email}"})
            set_exchange_transport(provider.transport())
            await seal_refresh_token(session, [org.id], user.id, REFRESH)
        manifest = yaml.safe_load((ASK / "plugin.yaml").read_text(encoding="utf-8"))
        self.plugins = tempfile.TemporaryDirectory(prefix="tranibor-e2e-plugins-")
        shutil.copytree(ASK, Path(self.plugins.name) / "ask" / str(manifest["metadata"]["version"]))
        use_plugin_supply(OfflineDirectory(Path(self.plugins.name)))
        await ask_install.reconcile_all()
        config = {
            "url": "https://tickets.test/mcp",
            "identity_modes": ["service", "user_exchange"],
            "token_exchange": {"audience": "tickets-mcp"},
            "interfaces": True,
        }
        os.environ["CONNECTOR_TEST_TICKETS_KEY"] = KEY
        refs = {"token": "env:CONNECTOR_TEST_TICKETS_KEY"}
        declared = {"name": SOURCE, "type": "mcp", "config": config, "secret_refs": refs}
        org_url = f"{API}/orgs/northwind"
        for method, path, body in (
            ("POST", "/connectors", declared),
            ("POST", f"/connectors/{SOURCE}/discover", None),
            ("PUT", f"/ask/connectors/{SOURCE}", None),
        ):
            answer = await client.request(method, org_url + path, json=body)
            assert answer.status_code < 300, answer.text

    async def discussion(self, page: str, meta: dict[str, Any], email: str) -> str:
        """The id of a new discussion of `email` whose answer has the card `page` draws."""
        from httpx import ASGITransport, AsyncClient

        transport = ASGITransport(app=self.app)
        async with AsyncClient(
            transport=transport, base_url="http://localhost", follow_redirects=False
        ) as http:
            entered = await http.get(f"{API}/auth/login", params={"as": email})
            while entered.is_redirect and entered.headers["location"].startswith(("/", "http://localhost")):
                if "/api/v1/" not in entered.headers["location"]:
                    break
                entered = await http.get(entered.headers["location"])
            if self.server is None:
                await self._ready(http)
            self.server.contents[URI] = [{"uri": URI, "mimeType": PROFILE, "text": page, "_meta": meta}]
            opened = await http.post(f"{API}/me/conversations", json={"about": {"kind": "organisation"}})
            assert opened.status_code == 201, opened.text
            self.model.call(f"{SOURCE}__get_ticket", {"key": "OPS-90"}).say("Here is the ticket.")
            url = f"{API}/me/conversations/{opened.json()['id']}/messages"
            turn = await http.post(url, json={"input": "Show me OPS-90"})
            assert turn.status_code == 200, turn.text
            self.server.calls.clear()
            return str(opened.json()["id"])

    def reached(self) -> list[Any]:
        calls = list(self.server.calls) if self.server is not None else []
        if self.server is not None:
            self.server.calls.clear()
        return calls
