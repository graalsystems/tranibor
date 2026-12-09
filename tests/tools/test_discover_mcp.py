"""Candidates for the MCP seed: what the discovery keeps, what it leaves out, and why (ADR 0065)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx
import pytest

from tools.catalogues import _github
from tools.catalogues import discover_mcp as dm

PSL = """
// ===BEGIN ICANN DOMAINS===
com
uk
co.uk
*.ck
!www.ck
// ===BEGIN PRIVATE DOMAINS===
workers.dev
vercel.app
"""
SUFFIXES = dm.PublicSuffixes.parse(PSL)
EXCLUSIONS: dict[str, Any] = {
    "hosts": [{"pattern": "*.ngrok.io", "reason": "an ngrok tunnel"}],
    "names": [{"pattern": "wallet", "reason": "crypto wallet control"}],
}


def _server(
    name: str, url: str, *, status: str = "active", latest: bool = True, kind: str = "streamable-http"
) -> dict[str, Any]:
    server = {
        "name": name,
        "title": name.rsplit("/", maxsplit=1)[-1].title(),
        "description": "  Does  things. ",
        "remotes": [{"type": kind, "url": url}],
    }
    return {
        "server": server,
        "_meta": {"io.modelcontextprotocol.registry/official": {"status": status, "isLatest": latest}},
    }


@pytest.mark.parametrize(
    ("host", "registrable"),
    [
        ("mcp.vendor.com", "vendor.com"),
        ("mcp.vendor.co.uk", "vendor.co.uk"),
        ("someone.workers.dev", "someone.workers.dev"),
        ("a.b.someone.vercel.app", "someone.vercel.app"),
        ("x.foo.ck", "x.foo.ck"),
        ("www.ck", "www.ck"),
        ("com", None),
        ("workers.dev", None),
    ],
)
def test_the_registrable_domain_follows_the_public_suffix_list(host: str, registrable: str | None) -> None:
    assert SUFFIXES.registrable(host) == registrable


def test_a_registry_server_is_kept_on_its_own_popular_domain_only() -> None:
    ranks = {"vendor.com": 120, "obscure.com": 900_000, "someone.workers.dev": 5}
    servers = [
        _server("com.vendor/mcp", "https://mcp.vendor.com/mcp"),
        _server("com.obscure/mcp", "https://mcp.obscure.com/mcp"),  # not popular
        _server("com.other/mcp", "https://mcp.vendor.com/other"),  # a domain its namespace does not prove
        _server("io.github.someone/mcp", "https://mcp.vendor.com/x"),  # an account, not a domain
        _server("dev.workers.someone/mcp", "https://x.someone.workers.dev/mcp"),  # shared hosting
        _server("com.vendor/old", "https://old.vendor.com/mcp", status="deprecated"),
        _server("com.vendor/prev", "https://prev.vendor.com/mcp", latest=False),
        _server("com.vendor/sse", "https://sse.vendor.com/sse", kind="sse"),
        _server("com.vendor/plain", "http://plain.vendor.com/mcp"),
        _server("com.vendor/tpl", "https://{tenant}.vendor.com/mcp"),
        _server("com.vendor/wallet", "https://wallet.vendor.com/mcp"),  # excluded name
    ]
    kept = dm.registry_candidates(servers, ranks, SUFFIXES, EXCLUSIONS)
    assert [(c.registry, c.url, c.rank) for c in kept] == [
        ("com.vendor/mcp", "https://mcp.vendor.com/mcp", 120)
    ]
    assert kept[0].description == "Does things."


def test_the_remote_table_is_read_with_its_authentication() -> None:
    table = """
| Name | Category | URL | Authentication | Maintainer |
|------|----------|-----|----------------|------------|
| Attio | CRM | `https://mcp.attio.com/mcp` | OAuth2.1 | [Attio](https://attio.com) |
| Astro Docs | Documentation | `https://mcp.docs.astro.build/mcp` | Open | [Astro](https://astro.build) |
| Telnyx | Communication | `https://api.telnyx.com/v2/mcp` | API Key | [Telnyx](https://telnyx.com) |
| Broken | Row |
"""
    rows = dm.parse_remote_table(table)
    assert [(r.title, r.url, r.auth, r.publisher) for r in rows] == [
        ("Attio", "https://mcp.attio.com/mcp", "oauth", "Attio"),
        ("Astro Docs", "https://mcp.docs.astro.build/mcp", "none", "Astro"),
        ("Telnyx", "https://api.telnyx.com/v2/mcp", "bearer", "Telnyx"),
    ]


@pytest.mark.parametrize(
    ("status", "www", "auth"),
    [
        (200, "", "none"),
        (401, 'Bearer resource_metadata="https://x/.well-known/oauth-protected-resource"', "oauth"),
        (401, "Bearer", "bearer"),
        (307, "", None),
        (404, "", None),
        (500, "", None),
    ],
)
def test_an_initialize_answer_says_the_auth(status: int, www: str, auth: str | None) -> None:
    assert dm.auth_from_answer(status, www) == auth


def test_the_probe_sends_no_credential_and_follows_no_redirect() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "moved.vendor.com":
            return httpx.Response(307, headers={"location": "https://elsewhere.example/mcp"})
        return httpx.Response(401, headers={"www-authenticate": 'Bearer resource_metadata="https://a/b"'})

    ok = dm.Candidate(source="t", title="Ok", url="https://mcp.vendor.com/mcp")
    moved = dm.Candidate(source="t", title="Moved", url="https://moved.vendor.com/mcp")

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler), follow_redirects=False
        ) as client:
            await dm.probe(client, ok)
            await dm.probe(client, moved)

    asyncio.run(run())
    assert (ok.status, ok.auth) == ("ok", "oauth")
    assert moved.status == "answered 307" and moved.auth is None
    assert len(seen) == 2
    assert all("authorization" not in r.headers for r in seen)
    assert all(b'"method":"initialize"' in r.content.replace(b" ", b"") for r in seen)


def test_what_the_seed_holds_is_not_proposed_again() -> None:
    known = dm.known_from(
        [{"id": "a", "title": "Alpha", "registry": "com.alpha/mcp", "repo": "Alpha/Server"}],
        {"remotes": {"b": {"url": "https://mcp.beta.com/mcp"}}},
        {"entries": [{"remote": {"url": "https://mcp.gamma.com/mcp"}}]},
    )
    assert known.has(dm.Candidate(source="t", title="X", url=None, registry="com.alpha/mcp"))
    assert known.has(dm.Candidate(source="t", title="X", url="https://mcp.beta.com/other"))
    assert known.has(dm.Candidate(source="t", title="X", url="https://mcp.gamma.com/mcp"))
    assert known.has(dm.Candidate(source="t", title="alpha ", url=None))
    assert known.has(dm.Candidate(source="t", title="X", url=None, repo="alpha/server"))
    assert not known.has(dm.Candidate(source="t", title="Delta", url="https://mcp.delta.com/mcp"))
    assert dm.awesome_repositories(
        "see https://github.com/Alpha/Server and https://github.com/x/y", known
    ) == ["x/y"]


def test_the_report_offers_seed_lines_and_counts_what_it_left_out() -> None:
    ok = dm.Candidate(source="registry", title="Vendor Docs", url="https://mcp.vendor.com/mcp",
                      publisher="vendor.com", description="Docs.", registry="com.vendor/docs", auth="none",
                      rank=10, status="ok")  # fmt: skip
    dead = dm.Candidate(
        source="awesome-remote", title="Dead", url="https://dead.example/mcp", status="answered 404"
    )
    repo = dm.Candidate(source="awesome", title="o/r", url=None, repo="o/r", stars=42)
    report = dm.render_report([ok, dead], [repo], {"already in the seed": 3}, limit=10)
    assert "| Vendor Docs | registry | `https://mcp.vendor.com/mcp` | none | 10 |" in report
    assert "- id: vendor-docs\n" in report and "  registry: com.vendor/docs" in report
    assert "categories: []" in report  # the reviewer chooses, never the tool
    assert "Dead" not in report
    assert "- o/r (42 stars)" in report
    assert "already in the seed: 3" in report


def test_a_seed_line_id_is_valid_for_the_schema() -> None:
    line = dm.Candidate(source="t", title="3D Tools!", url=None).seed_line()
    ident = line.splitlines()[0].removeprefix("- id: ")
    assert ident == "mcp-3d-tools"
    assert re.fullmatch(r"[a-z][a-z0-9-]{1,62}", ident)


def test_a_host_under_a_hosting_platform_is_shared() -> None:
    assert SUFFIXES.shared("x.someone.workers.dev")
    assert SUFFIXES.shared("app.vercel.app")
    assert not SUFFIXES.shared("mcp.vendor.com")
    assert not SUFFIXES.shared("workers.dev")


def test_github_refusing_the_stars_leaves_the_repositories_out_not_the_report() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"message": "secondary rate limit"}, request=request)

    left_out: dict[str, int] = {}
    found = dm.awesome_candidates("t", ["a/b", "c/d"], left_out, transport=httpx.MockTransport(handler))
    assert found == []
    assert left_out == {"repositories GitHub did not let us read": 2}


def test_one_refused_batch_leaves_out_its_repositories_not_the_others() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        query = json.loads(request.content)["query"]
        if '"a"' in query:
            return httpx.Response(403, json={"message": "secondary rate limit"}, request=request)
        nodes = {
            f"r{i}": {
                "nameWithOwner": f"z/r{i}",
                "stargazerCount": i,
                "isArchived": False,
                "licenseInfo": None,
            }
            for i in range(query.count("repository("))
        }
        return httpx.Response(200, json={"data": nodes}, request=request)

    names = [f"a/r{i}" for i in range(_github.BATCH)] + ["z/r0", "z/r1"]
    left_out: dict[str, int] = {}
    found = dm.awesome_candidates("t", names, left_out, transport=httpx.MockTransport(handler))
    assert [c.repo for c in found] == ["z/r1", "z/r0"]
    assert left_out == {"repositories GitHub did not let us read": _github.BATCH}
