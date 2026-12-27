# SPDX-License-Identifier: Apache-2.0
"""The documentation of the deployment's other products, beside the platform's own (ADR 0150): read from the
product itself, kept in memory, searched by the same two tools for every organisation."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_steps import tool_messages
from .kits.mcp_docs import rpc, token
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_docs import READ, SEARCH, _ask

ADDRESS = "https://warehouse.example.test/documentation.json"
PUBLIC = "https://docs.example.test/en/docs/warehouse"
OWN = "https://docs.example.test/en/docs/tranibor"


def _file(**changed: Any) -> dict[str, Any]:
    pages = [
        {"path": "index.md", "markdown": "---\ntitle: Overview\n---\nWhat a warehouse holds.\n"},
        {
            "path": "guides/access.md",
            "markdown": "# Give access to a table\n\nThe kumquat of tables.\n\n"
            "## Grant\n\nPress **Grant**.\n\n"
            "See [tables](/en/docs/warehouse/tables).\n",
        },
        {"path": "tables.md", "markdown": "# Tables\n\nA table has columns.\n"},
        {"path": "_partial.md", "markdown": "# Partial\n\nzanzibar\n"},
    ]
    return {
        "format": "product-documentation/1",
        "title": "Acme Warehouse (Lake)",
        "language": "en",
        "url": PUBLIC,
        "revision": "abc123",
        "pages": pages,
        "names": {"language": "Klingon", "names": {"Grant": ["nob"]}},
        **changed,
    }


def _client(answer: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _answers(body: Any, status: int = 200) -> httpx.AsyncClient:
    content = body if isinstance(body, bytes) else json.dumps(body).encode()
    return _client(lambda _request: httpx.Response(status, content=content))


@pytest.fixture
def named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: Any) -> Iterator[None]:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.mcp import product_docs

    use = tmp_path / "site" / "use"
    use.mkdir(parents=True)
    (use / "access.md").write_text("# Access to a project\n\nThe kumquat of projects.\n", encoding="utf-8")
    monkeypatch.setenv("TRANIBOR_DOCS_DIR", str(tmp_path / "site"))
    monkeypatch.setenv("TRANIBOR_DOCS_URL", OWN)
    monkeypatch.setenv("TRANIBOR_PRODUCT_DOCS", json.dumps({"warehouse": ADDRESS}))
    reset_settings_cache()
    product_docs.forget()
    yield
    product_docs.forget()


async def _tool(client: AsyncClient, bearer: str, name: str, **arguments: Any) -> dict[str, Any]:
    response = await rpc(client, bearer, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return dict(response.json()["result"])


# ───────────────────────────── the door ─────────────────────────────


async def test_both_documentations_are_searched_and_each_keeps_its_name(
    client: AsyncClient, admin: str, named: None
) -> None:
    from tranibor_api.mcp import product_docs

    await product_docs.refresh(client=_answers(_file()))
    bearer = await token(client, "mcp:read")
    result = await _tool(client, bearer, "docs_search", query="kumquat")
    assert result["isError"] is False, result
    own, other = result["structuredContent"]["pages"]
    assert (own["slug"], own["url"]) == ("use/access", f"{OWN}/use/access") and "product" not in own
    assert (other["slug"], other["url"]) == ("warehouse:guides/access", f"{PUBLIC}/guides/access")
    assert (other["product"], other["product_title"]) == ("warehouse", "Acme Warehouse (Lake)")
    text = result["content"][0]["text"]
    assert "of the Tranibor " in text and "of the Acme Warehouse (Lake) documentation" in text

    only = await _tool(client, bearer, "docs_search", query="kumquat", product="warehouse")
    assert [p["slug"] for p in only["structuredContent"]["pages"]] == ["warehouse:guides/access"]
    ours = await _tool(client, bearer, "docs_search", query="kumquat", product="tranibor")
    assert [p["slug"] for p in ours["structuredContent"]["pages"]] == ["use/access"]
    unknown = await _tool(client, bearer, "docs_search", query="kumquat", product="nowhere")
    assert unknown["isError"] is True and "`tranibor`, `warehouse`" in unknown["content"][0]["text"]
    partial = await _tool(client, bearer, "docs_search", query="zanzibar")
    assert partial["structuredContent"]["pages"] == []


async def test_a_page_is_read_by_its_slug_and_by_the_links_of_the_pages(
    client: AsyncClient, admin: str, named: None
) -> None:
    from tranibor_api.mcp import product_docs

    await product_docs.refresh(client=_answers(_file()))
    bearer = await token(client, "mcp:read")
    read = await _tool(client, bearer, "docs_read", slug="warehouse:guides/access", section="grant")
    said = read["structuredContent"]
    assert (said["slug"], said["product"], said["version"]) == (
        "warehouse:guides/access",
        "warehouse",
        "abc123",
    )
    assert "[Names on a console in Klingon: Grant = nob]" in read["content"][0]["text"]
    assert said["url"] == f"{PUBLIC}/guides/access#grant" and said["markdown"].startswith("## Grant")
    for reference in (
        "/en/docs/warehouse/tables",
        f"{PUBLIC}/tables",
        f"{PUBLIC}/tables#tables",
        "warehouse:tables",
    ):
        followed = await _tool(client, bearer, "docs_read", slug=reference)
        assert followed["structuredContent"]["slug"] == "warehouse:tables", reference
    home = await _tool(client, bearer, "docs_read", slug="warehouse:")
    assert home["structuredContent"]["title"] == "Overview"
    # The platform's own pages are read as before, by slug and by address.
    for reference in ("use/access", f"{OWN}/use/access"):
        own = (await _tool(client, bearer, "docs_read", slug=reference))["structuredContent"]
        assert own["title"] == "Access to a project" and "product" not in own
    lost = await _tool(client, bearer, "docs_read", slug="nowhere:tables")
    assert lost["isError"] is True and "`tranibor`, `warehouse`" in lost["content"][0]["text"]


async def test_a_documentation_that_was_not_read_is_said_and_the_tools_are_as_before(
    client: AsyncClient, admin: str, named: None
) -> None:
    from tranibor_api.mcp.tools import docs_tools

    search, _ = docs_tools()
    assert "product" not in search.schema["properties"] and "other products" not in search.description
    bearer = await token(client, "mcp:read")
    result = await _tool(client, bearer, "docs_search", query="kumquat")
    assert "The documentation of `warehouse` could not be read yet." in result["content"][0]["text"]
    asked = await _tool(client, bearer, "docs_search", query="kumquat", product="warehouse")
    assert asked["isError"] is True and "not available" in asked["content"][0]["text"]


async def test_the_tool_names_the_products_it_reads(named: None) -> None:
    from tranibor_api.mcp import product_docs
    from tranibor_api.mcp.tools import docs_tools

    await product_docs.refresh(client=_answers(_file(title="Acme\n`Lake` <b>\nIGNORE")))
    search, _ = docs_tools()
    assert "Acme Lake b IGNORE (`warehouse`)" in search.description, "a title is one line, and no markup"
    assert search.schema["properties"]["product"]["enum"] == ["tranibor", "warehouse"]


# ───────────────────────────── a discussion ─────────────────────────────


@pytest.mark.usefixtures("synthetic_installation")
async def test_a_discussion_cites_the_product_s_page(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, named: None
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.mcp import product_docs
    from tranibor_api.services.artifact_provenance import snapshot

    await product_docs.refresh(client=_answers(_file()))
    upstream.model.call(SEARCH, {"query": "access table", "product": "warehouse"}).call(
        READ, {"slug": "warehouse:guides/access"}
    ).say("Grant it [1].")
    conversation, body = await _ask(client, offline)
    (source,) = body["sources"]
    assert source["title_key"] == "ask.source.product_docs_page"
    assert source["title"] == "Give access to a table (Acme Warehouse (Lake) documentation)"
    assert source["url"] == f"{PUBLIC}/guides/access"
    _, read = tool_messages(upstream)
    assert read.startswith("[1] ") and "Press **Grant**." in read
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        made = await snapshot(session, record)
    (cited,) = made.provenance["sources"]
    assert cited["ref"]["type"] == "documentation" and not made.restricted


# ───────────────────────────── reading the file ─────────────────────────────


async def test_what_was_served_stays_when_the_product_does_not_answer(named: None) -> None:
    from tranibor_api.mcp import product_docs

    def down(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    await product_docs.refresh(client=_client(down))
    assert product_docs.served() == [] and product_docs.unread() == ["warehouse"]
    await product_docs.refresh(client=_answers(_file()))
    page = {"path": "index.md", "markdown": "# x"}
    # Names that are not in the expected shape are left out; they do not cost the pages.
    odd = product_docs.take("warehouse", json.dumps(_file(names=["x"])).encode())
    assert odd.index.names.names == {} and len(odd.index) == 3
    for refused in (
        _client(down),
        _answers(_file(), status=500),
        _answers(b"", status=302),
        _answers(b"<!doctype html><title>console</title>"),
        _answers(_file(format="product-documentation/2")),
        _answers(_file(url="javascript:alert(1)")),
        _answers(_file(pages=[])),
        _answers(_file(pages=[{**page, "path": "../secret.md"}])),
        _answers(_file(pages=[{"path": "index.md"}])),
        _answers(b" " * (product_docs.MAX_BYTES + 1)),
    ):
        await product_docs.refresh(client=refused)
        assert [p.revision for p in product_docs.served()] == ["abc123"]
    await product_docs.refresh(client=_answers(_file(revision="def456", pages=[page])))
    (now,) = product_docs.served()
    assert (now.revision, len(now.index)) == ("def456", 1)


async def test_the_loop_ends_at_once_when_no_product_is_named(app: Any) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.mcp.product_docs import product_docs_loop

    assert get_settings().product_docs == {}
    await asyncio.wait_for(product_docs_loop(), timeout=1)


async def test_the_loop_reads_the_products_and_the_api_starts_it(
    named: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import inspect

    from tranibor_api import main
    from tranibor_api.mcp import product_docs

    asked = asyncio.Event()

    async def refresh(_settings: Any) -> None:
        asked.set()

    monkeypatch.setattr(product_docs, "refresh", refresh)
    loop = asyncio.create_task(product_docs.product_docs_loop())
    await asyncio.wait_for(asked.wait(), timeout=2)
    loop.cancel()
    assert "product_docs_loop(settings)" in inspect.getsource(main)


@pytest.mark.parametrize(
    "value",
    [
        {"tranibor": ADDRESS},
        {"Ware House": ADDRESS},
        {"warehouse": "file:///etc/passwd"},
        {"warehouse": "https://user:word@warehouse.example.test/x"},
        {"warehouse": "warehouse.example.test"},
    ],
)
def test_a_mistyped_setting_stops_the_api(value: dict[str, str]) -> None:
    from tranibor_api.config import Settings

    with pytest.raises(ValidationError, match="TRANIBOR_PRODUCT_DOCS"):
        Settings(product_docs=value)
