#!/usr/bin/env python3
"""Candidates for the MCP catalogue's seed, from the lists the world publishes (ADR 0065).

    GITHUB_TOKEN=$(gh auth token) uv run python -m tools.catalogues.discover_mcp --report candidates.md

The seed stays the human curation: this tool writes nothing under `tools/catalogues/mcp/`. It reads
three sources, keeps what could become a seed line, asks each hosted candidate an MCP `initialize`,
and writes a Markdown report a maintainer reads in the weekly refresh pull request:

- the official MCP Registry, every latest active server with a streamable-http remote on the
  domain its namespace proves (`com.vendor/x` served from `*.vendor.com`), the domain ranked in the
  Tranco list of popular sites (the registry is a phone book: most of its 80,000 servers are hobby
  projects, tunnels and pay-per-call relays, and a popular vendor domain is the cheapest signal that
  a server is someone's product);
- `jaw9c/awesome-remote-mcp-servers`, a reviewed table of hosted servers with their URL and
  authentication;
- `punkpeye/awesome-mcp-servers`, repositories ranked by stars (stdio servers, listed for the record:
  they are `needs_hosting` here).

A candidate already in the seed (by registry name or remote host), on an excluded host or name
(`exclusions.yaml`), on a shared-hosting suffix of the Public Suffix List, or whose URL does not
answer like an MCP server (200, or 401 asking for credentials) is left out, with its reason counted.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import json
import os
import re
import sys
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml

from tools.catalogues import _github
from tools.catalogues.build_mcp_catalogue import REGISTRY, SEED_DIR, excluded_host, excluded_name
from tools.catalogues.mcp_probes import INITIALIZE, PROBE_HEADERS, auth_from_answer

REMOTE_LIST = "https://raw.githubusercontent.com/jaw9c/awesome-remote-mcp-servers/main/README.md"
AWESOME_LIST = "https://raw.githubusercontent.com/punkpeye/awesome-mcp-servers/main/README.md"
TRANCO = "https://tranco-list.eu/top-1m.csv.zip"
PSL = "https://publicsuffix.org/list/public_suffix_list.dat"
#: A vendor domain beyond this rank of the Tranco list is not proposed from the registry alone.
MAX_RANK = 20_000


@dataclass(frozen=True)
class PublicSuffixes:
    """The Public Suffix List, private section included: `workers.dev` is a suffix, so
    `x.workers.dev` is the registrable domain of anyone's worker, never Cloudflare's."""

    rules: frozenset[str]
    wildcards: frozenset[str]
    exceptions: frozenset[str]
    #: The rules of the list's private section: hosting platforms whose customers share a suffix.
    private: frozenset[str] = frozenset()

    @classmethod
    def parse(cls, text: str) -> PublicSuffixes:
        rules: set[str] = set()
        wildcards: set[str] = set()
        exceptions: set[str] = set()
        private: set[str] = set()
        in_private = False
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("// ===BEGIN PRIVATE DOMAINS==="):
                in_private = True
            if not line or line.startswith("//"):
                continue
            if line.startswith("!"):
                exceptions.add(line[1:])
            elif line.startswith("*."):
                wildcards.add(line[2:])
            else:
                rules.add(line)
            if in_private:
                private.add(line.removeprefix("*.").removeprefix("!"))
        return cls(frozenset(rules), frozenset(wildcards), frozenset(exceptions), frozenset(private))

    def shared(self, host: str) -> bool:
        """The host sits under a hosting platform's suffix (`x.workers.dev`): anyone's, not a vendor's."""
        labels = host.lower().rstrip(".").split(".")
        return any(".".join(labels[i:]) in self.private for i in range(1, len(labels)))

    def registrable(self, host: str) -> str | None:
        """The domain one owner registered (`mcp.vendor.co.uk` → `vendor.co.uk`), `None` for a suffix."""
        labels = host.lower().rstrip(".").split(".")
        for i in range(len(labels)):
            candidate = ".".join(labels[i:])
            if candidate in self.exceptions:
                return candidate
            parent = ".".join(labels[i + 1 :])
            if candidate in self.rules or (parent and parent in self.wildcards):
                return ".".join(labels[i - 1 :]) if i > 0 else None
        return ".".join(labels[-2:]) if len(labels) >= 2 else None


@dataclass
class Candidate:
    """A server that could become a seed line."""

    source: str
    title: str
    url: str | None
    publisher: str = ""
    description: str = ""
    registry: str | None = None
    repo: str | None = None
    rank: int | None = None
    stars: int | None = None
    auth: str | None = None
    status: str = ""

    def seed_line(self) -> str:
        """The candidate as a seed line to paste; `categories` is the reviewer's to choose."""
        ident = re.sub(r"[^a-z0-9]+", "-", self.title.lower()).strip("-")[:62] or "server"
        if not ident[0].isalpha():
            ident = f"mcp-{ident}"[:62]
        lines = [
            f"- id: {ident}",
            f"  title: {json.dumps(self.title, ensure_ascii=False)}",
            f"  publisher: {json.dumps(self.publisher or self.title, ensure_ascii=False)}",
            f"  description: {json.dumps(self.description[:300], ensure_ascii=False)}",
            "  categories: []  # the reviewer chooses",
            f"  auth: {self.auth or 'bearer'}",
        ]
        if self.registry:
            lines.append(f"  registry: {self.registry}")
        if self.repo:
            lines.append(f"  repo: {self.repo}")
        return "\n".join(lines)


@dataclass
class Known:
    """What the seed already holds, so a candidate is not proposed twice."""

    registry_names: set[str] = field(default_factory=set)
    hosts: set[str] = field(default_factory=set)
    repos: set[str] = field(default_factory=set)
    titles: set[str] = field(default_factory=set)

    def has(self, candidate: Candidate) -> bool:
        host = _host(candidate.url) if candidate.url else None
        return bool(
            (candidate.registry and candidate.registry in self.registry_names)
            or (host and host in self.hosts)
            or (candidate.repo and candidate.repo.lower() in self.repos)
            or candidate.title.strip().lower() in self.titles
        )


def _host(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower()


def known_from(seed: list[dict[str, Any]], overrides: dict[str, Any], catalogue: dict[str, Any]) -> Known:
    known = Known()
    for line in seed:
        if line.get("registry"):
            known.registry_names.add(line["registry"])
        if line.get("repo"):
            known.repos.add(str(line["repo"]).lower())
        known.titles.add(str(line["title"]).strip().lower())
    for remote in (overrides.get("remotes") or {}).values():
        known.hosts.add(_host(remote["url"]))
    for entry in catalogue.get("entries", []):
        if entry.get("remote"):
            known.hosts.add(_host(entry["remote"]["url"]))
    return known


def parse_tranco(rows: str) -> dict[str, int]:
    """`rank,domain` lines → {domain: rank}, the first rank kept."""
    ranks: dict[str, int] = {}
    for row in csv.reader(io.StringIO(rows)):
        if len(row) == 2 and row[0].isdigit():
            ranks.setdefault(row[1].lower(), int(row[0]))
    return ranks


def namespace_domain(registry_name: str) -> str | None:
    """`com.vendor/x` → `vendor.com`; a `io.github.*` namespace proves an account, not a domain."""
    namespace = registry_name.split("/", maxsplit=1)[0]
    if namespace.startswith("io.github."):
        return None
    return ".".join(reversed(namespace.split(".")))


def registry_candidates(
    servers: list[dict[str, Any]],
    ranks: dict[str, int],
    suffixes: PublicSuffixes,
    exclusions: dict[str, Any],
    *,
    max_rank: int = MAX_RANK,
) -> list[Candidate]:
    """The registry's servers worth a reviewer's look: active, latest, a TLS streamable-http remote
    on the domain the namespace proves, that domain popular, nothing excluded. One per URL."""
    out: dict[str, Candidate] = {}
    for record in servers:
        meta = record.get("_meta", {}).get("io.modelcontextprotocol.registry/official", {})
        if meta.get("status") != "active" or meta.get("isLatest") is False:
            continue
        server = record.get("server", {})
        name = str(server.get("name", ""))
        domain = namespace_domain(name)
        if domain is None:
            continue
        for remote in server.get("remotes") or []:
            url = str(remote.get("url", ""))
            if remote.get("type") != "streamable-http" or not url.startswith("https://") or "{" in url:
                continue
            host = _host(url)
            if not (host == domain or host.endswith("." + domain)):
                continue
            if suffixes.shared(host):
                continue
            registrable = suffixes.registrable(host)
            rank = ranks.get(registrable or "")
            if rank is None or rank > max_rank:
                continue
            if excluded_host(host, exclusions.get("hosts", [])):
                continue
            line = {"id": name, "title": server.get("title") or name, "registry": name}
            if excluded_name(line, exclusions.get("names", [])):
                continue
            out.setdefault(
                url,
                Candidate(
                    source="registry",
                    title=str(server.get("title") or name.rsplit("/", maxsplit=1)[-1]),
                    url=url,
                    publisher=registrable or "",
                    description=" ".join(str(server.get("description", "")).split()),
                    registry=name,
                    rank=rank,
                ),
            )
            break
    return sorted(out.values(), key=lambda c: (c.rank or 0, c.title.lower()))


_CELL_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def parse_remote_table(markdown: str) -> list[Candidate]:
    """The table of awesome-remote-mcp-servers: `| Name | Category | URL | Authentication | Maintainer |`."""
    out: list[Candidate] = []
    for raw in markdown.splitlines():
        if not raw.startswith("|") or raw.startswith("|--") or raw.startswith("| Name"):
            continue
        cells = [c.strip() for c in raw.strip().strip("|").split("|")]
        if len(cells) < 5:
            continue
        name, category, url, auth, maintainer = cells[:5]
        url = url.strip("` ")
        if not url.startswith("http"):
            continue
        lowered = auth.lower()
        guess = "oauth" if "oauth" in lowered else "none" if lowered.startswith("open") else "bearer"
        out.append(
            Candidate(
                source="awesome-remote",
                title=name,
                url=url,
                publisher=_CELL_LINK.sub(r"\1", maintainer),
                description=f"{category}.",
                auth=guess,
            )
        )
    return out


async def probe(client: httpx.AsyncClient, candidate: Candidate) -> None:
    """Fills `auth` and `status` from one unauthenticated `initialize`; a probe never follows a
    redirect and never sends a credential."""
    assert candidate.url is not None
    try:
        response = await client.post(candidate.url, json=INITIALIZE, headers=PROBE_HEADERS)
    except httpx.HTTPError as error:
        candidate.status = f"unreachable ({type(error).__name__})"
        return
    auth = auth_from_answer(response.status_code, response.headers.get("www-authenticate", ""))
    if auth is None:
        candidate.status = f"answered {response.status_code}"
        return
    candidate.auth = auth
    candidate.status = "ok"


def awesome_repositories(markdown: str, known: Known) -> list[str]:
    """`owner/name` of every GitHub repository the awesome list links, minus the seed's."""
    found = {
        f"{m.group(1)}/{m.group(2)}"
        for m in re.finditer(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)", markdown)
    }
    return sorted(r for r in found if r.lower() not in known.repos)


def render_report(
    hosted: list[Candidate], repositories: list[Candidate], left_out: dict[str, int], limit: int
) -> str:
    lines = [
        "## Candidates outside the seed",
        "",
        "Nothing here is in the catalogue: a reviewer promotes a candidate by pasting its seed line "
        "into `tools/catalogues/mcp/seed.yaml` (categories chosen, description checked) in a later "
        "pull request. Hosted servers answered an unauthenticated `initialize` when this report was "
        "made; the auth is what that answer said.",
        "",
    ]
    ok = [c for c in hosted if c.status == "ok"][:limit]
    if ok:
        lines += ["| Server | Source | URL | Auth | Rank |", "|:--|:--|:--|:--|--:|"]
        for c in ok:
            lines.append(f"| {c.title} | {c.source} | `{c.url}` | {c.auth} | {c.rank or ''} |")
        lines += ["", "<details><summary>Seed lines</summary>", "", "```yaml"]
        lines += [c.seed_line() for c in ok]
        lines += ["```", "", "</details>", ""]
    else:
        lines += ["No hosted candidate this time.", ""]
    if repositories:
        lines += [
            "Repositories of awesome-mcp-servers by stars (stdio servers: `needs_hosting` here):",
            "",
        ]
        lines += [f"- {c.repo} ({c.stars} stars)" for c in repositories[:limit]]
        lines.append("")
    if left_out:
        detail = ", ".join(f"{reason}: {count}" for reason, count in sorted(left_out.items()))
        lines += [f"Left out: {detail}.", ""]
    return "\n".join(lines)


async def _probe_all(candidates: list[Candidate]) -> None:
    limits = httpx.Limits(max_connections=16)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, limits=limits) as client:
        await asyncio.gather(*(probe(client, c) for c in candidates))


def fetch_registry(client: httpx.Client) -> list[dict[str, Any]]:
    """Every latest server of the registry, page by page."""
    servers: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params: dict[str, str | int] = {"limit": 100, "version": "latest"}
        if cursor:
            params["cursor"] = cursor
        response = client.get(f"{REGISTRY}/v0.1/servers", params=params)
        response.raise_for_status()
        page = response.json()
        servers.extend(page.get("servers", []))
        cursor = page.get("metadata", {}).get("nextCursor")
        if not cursor:
            return servers


def awesome_candidates(
    token: str, names: list[str], left_out: dict[str, int], transport: httpx.BaseTransport | None = None
) -> list[Candidate]:
    """The awesome-mcp-servers repositories by stars. A batch GitHub refuses leaves its repositories
    out of the report (counted, the reason on stderr), never the other batches or the hosted
    candidates already probed."""
    reasons: dict[str, int] = {}

    def refused(repos: list[str], reason: str) -> None:
        key = "repositories GitHub did not let us read"
        left_out[key] = left_out.get(key, 0) + len(repos)
        reasons[reason] = reasons.get(reason, 0) + len(repos)

    with httpx.Client(
        headers={"Authorization": f"Bearer {token}"}, timeout=60, transport=transport
    ) as client:
        facts = _github.fetch_repo_facts(client, names, refused=refused)
    for reason, count in reasons.items():
        print(f"GitHub did not let us read {count} repositories: {reason}", file=sys.stderr)
    ranked = sorted((f for f in facts.values() if f and not f.archived), key=lambda f: -f.stars)
    return [
        Candidate(source="awesome", title=f.full_name, url=None, repo=f.full_name, stars=f.stars)
        for f in ranked
    ]


def discover(token: str | None, limit: int) -> str:
    seed = yaml.safe_load((SEED_DIR / "seed.yaml").read_text(encoding="utf-8"))
    overrides = yaml.safe_load((SEED_DIR / "overrides.yaml").read_text(encoding="utf-8"))
    exclusions = yaml.safe_load((SEED_DIR / "exclusions.yaml").read_text(encoding="utf-8"))
    catalogue_path = (
        Path(__file__).resolve().parents[2] / "packages/core/src/tranibor_core/mcp_catalogue/catalogue.yaml"
    )
    known = known_from(seed, overrides, yaml.safe_load(catalogue_path.read_text(encoding="utf-8")))
    left_out: dict[str, int] = {}
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        suffixes = PublicSuffixes.parse(client.get(PSL).text)
        with zipfile.ZipFile(io.BytesIO(client.get(TRANCO).content)) as archive:
            ranks = parse_tranco(archive.read(archive.namelist()[0]).decode("utf-8"))
        registry = registry_candidates(fetch_registry(client), ranks, suffixes, exclusions)
        remote_table = parse_remote_table(client.get(REMOTE_LIST).text)
        awesome = client.get(AWESOME_LIST).text
    hosted: list[Candidate] = []
    seen_urls: set[str] = set()
    for candidate in [*remote_table, *registry]:
        assert candidate.url is not None
        host = _host(candidate.url)
        reason = None
        if known.has(candidate):
            reason = "already in the seed"
        elif not candidate.url.startswith("https://"):
            reason = "not served over TLS"
        elif excluded_host(host, exclusions.get("hosts", [])):
            reason = "excluded host"
        elif suffixes.registrable(host) is None or suffixes.shared(host):
            reason = "shared hosting or a public suffix"
        elif candidate.url.rstrip("/") in seen_urls:
            reason = "listed twice"
        if reason:
            left_out[reason] = left_out.get(reason, 0) + 1
            continue
        seen_urls.add(candidate.url.rstrip("/"))
        hosted.append(candidate)
    asyncio.run(_probe_all(hosted))
    for candidate in hosted:
        if candidate.status != "ok":
            left_out["no MCP answer"] = left_out.get("no MCP answer", 0) + 1
    names = awesome_repositories(awesome, known)
    repositories = awesome_candidates(token, names, left_out) if token and names else []
    return render_report(hosted, repositories, left_out, limit)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--report", type=Path, help="write the Markdown report here (stdout otherwise)")
    parser.add_argument("--limit", type=int, default=60, help="how many candidates of each kind")
    args = parser.parse_args(argv)
    report = discover(os.environ.get("GITHUB_TOKEN"), args.limit)
    if args.report:
        args.report.write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
