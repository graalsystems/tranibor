"""When each hosted MCP server last answered an unauthenticated `initialize` (ADR 0065).

`probes.lock.yaml` holds, per entry, the URL that was asked and the day it answered with a 200 or a
401 (an MCP-shaped reply). `build_mcp_catalogue --record` probes and rewrites the lock; the replay
(`make catalogues`, `make catalogues-check`) only reads it, so it stays offline and deterministic.
A probe never sends a credential and never follows a redirect.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "tools" / "catalogues" / "mcp" / "probes.lock.yaml"

#: What `initialize` is sent with; the probe never sends a credential.
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "tranibor-catalogue-probe", "version": "1"},
    },
}
PROBE_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
    "MCP-Protocol-Version": "2025-11-25",
}
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def auth_from_answer(status: int, www_authenticate: str) -> str | None:
    """What an `initialize` without credentials says about the server, `None` when it is no MCP answer."""
    if status == 200:
        return "none"
    if status == 401:
        return "oauth" if "resource_metadata" in www_authenticate else "bearer"
    return None


async def answers(client: httpx.AsyncClient, url: str) -> bool:
    """The URL answered an unauthenticated `initialize` like an MCP server (200, or 401)."""
    try:
        response = await client.post(url, json=INITIALIZE, headers=PROBE_HEADERS)
    except httpx.HTTPError:
        return False
    return auth_from_answer(response.status_code, response.headers.get("www-authenticate", "")) is not None


async def _probe_all(urls: dict[str, str], client: httpx.AsyncClient | None) -> dict[str, bool]:
    limits = httpx.Limits(max_connections=16)
    if client is not None:
        results = await asyncio.gather(*(answers(client, u) for u in urls.values()))
    else:
        async with httpx.AsyncClient(timeout=20, follow_redirects=False, limits=limits) as own:
            results = await asyncio.gather(*(answers(own, u) for u in urls.values()))
    return dict(zip(urls, results, strict=True))


def record_probes(
    entries: list[dict[str, Any]],
    today: str,
    previous: dict[str, dict[str, str]],
    client: httpx.AsyncClient | None = None,
) -> dict[str, dict[str, str]]:
    """The new lock: a remote entry that answers today is stamped today; one that does not keeps its
    earlier stamp when the URL is the same (the date is the last time it was seen), else has none."""
    urls = {e["id"]: e["remote"]["url"] for e in entries if e.get("remote")}
    answered = asyncio.run(_probe_all(urls, client))
    lock: dict[str, dict[str, str]] = {}
    for entry_id, url in sorted(urls.items()):
        if answered[entry_id]:
            lock[entry_id] = {"url": url, "probed_at": today}
        elif previous.get(entry_id, {}).get("url") == url:
            lock[entry_id] = dict(previous[entry_id])
    return lock


def with_probes(document: dict[str, Any], lock: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Each remote entry gets `probed_at` when the lock saw its current URL answer; others get nothing."""
    for entry in document["entries"]:
        seen = lock.get(entry["id"])
        remote = entry.get("remote")
        if seen and remote and seen["url"] == remote["url"]:
            entry["probed_at"] = seen["probed_at"]
        else:
            entry.pop("probed_at", None)
    return document


def read_lock() -> dict[str, dict[str, str]]:
    if not LOCK.exists():
        return {}
    raw = yaml.safe_load(LOCK.read_text(encoding="utf-8")) or {}
    return {str(k): {str(a): str(b) for a, b in v.items()} for k, v in raw.get("probes", {}).items()}


def write_lock(lock: dict[str, dict[str, str]]) -> None:
    header = (
        "# Written by `build_mcp_catalogue --record` (tools/catalogues/mcp_probes.py): the URL of each\n"
        "# hosted server and the day it last answered an unauthenticated `initialize` (a 200 or a 401).\n"
        "# Do not edit by hand.\n"
    )
    body = yaml.safe_dump({"probes": dict(sorted(lock.items()))}, sort_keys=True, width=200)
    LOCK.write_text(header + body, encoding="utf-8")


def check_lock(lock: dict[str, dict[str, str]], entries: list[dict[str, Any]]) -> list[str]:
    """What is wrong between the lock and the catalogue: an entry that is not remote, a bad date."""
    remote_ids = {e["id"] for e in entries if e.get("remote")}
    problems: list[str] = []
    for entry_id, item in sorted(lock.items()):
        if entry_id not in remote_ids:
            problems.append(f"{entry_id}: not a remote entry of the catalogue")
        if not DAY.match(item.get("probed_at", "")):
            problems.append(f"{entry_id}: probed_at {item.get('probed_at')!r} is not YYYY-MM-DD")
    return problems
