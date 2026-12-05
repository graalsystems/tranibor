#!/usr/bin/env python3
"""The weekly refresh of the MCP catalogue, as a pull request a person merges (ADR 0065).

    uv run python -m tools.catalogues.refresh_report bump                 # next CalVer in overrides.yaml
    uv run python -m tools.catalogues.refresh_report body --base base.yaml --drops drops.log \\
        --candidates candidates.md                                         # the pull request's body

`.github/workflows/catalogue-refresh.yml` runs them around `build_mcp_catalogue --record` and
`discover_mcp`. The body says what changed for an administrator: entries added and removed, entries
whose install kind changed, the seed lines the rules dropped, then the candidates outside the seed.
Stars and versions move every week; they are counted, not listed.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from tranibor_core.mcp_catalogue import McpEntry

from tools.catalogues.build_mcp_catalogue import OUTPUT, SEED_DIR

_CALVER = re.compile(r"^(\d{4})\.(\d{2})\.(\d+)$")
_VERSION_LINE = re.compile(r"^catalogue_version: .*$", re.M)


def next_calver(current: str, today: date) -> str:
    """`2026.12.0` → `2026.12.1` within the month, `2027.01.0` in a new one; never backwards."""
    match = _CALVER.match(current)
    month = f"{today.year:04d}.{today.month:02d}"
    if match is None:
        return f"{month}.0"
    if f"{match.group(1)}.{match.group(2)}" == month:
        return f"{month}.{int(match.group(3)) + 1}"
    if f"{match.group(1)}.{match.group(2)}" > month:
        raise ValueError(f"catalogue version {current} is ahead of {today.isoformat()}")
    return f"{month}.0"


def bump(overrides: Path, today: date) -> str:
    text = overrides.read_text(encoding="utf-8")
    current = str(yaml.safe_load(text)["catalogue_version"])
    new = next_calver(current, today)
    overrides.write_text(_VERSION_LINE.sub(f"catalogue_version: {new}", text, count=1), encoding="utf-8")
    return new


def _install(entry: dict[str, Any]) -> str:
    return McpEntry.model_validate(entry).install


def summarize(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """What an administrator would notice between two catalogue files, as Markdown lines."""
    before = {e["id"]: e for e in old.get("entries", [])}
    after = {e["id"]: e for e in new.get("entries", [])}
    lines = [
        f"Catalogue {old.get('catalogue_version')} → **{new.get('catalogue_version')}**: "
        f"{len(before)} → {len(after)} servers.",
        "",
    ]
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    if added:
        lines.append("**Added**: " + ", ".join(f"{after[i]['title']} (`{i}`)" for i in added) + ".")
    if removed:
        lines.append("**Removed**: " + ", ".join(f"{before[i]['title']} (`{i}`)" for i in removed) + ".")
    moved = [
        f"{after[i]['title']}: {_install(before[i])} → {_install(after[i])}"
        for i in sorted(set(before) & set(after))
        if _install(before[i]) != _install(after[i])
    ]
    if moved:
        lines.append("**Install kind changed**: " + "; ".join(moved) + ".")
    lost = sorted(i for i in set(before) & set(after) if before[i]["official"] and not after[i]["official"])
    if lost:
        lines.append("**No longer official**: " + ", ".join(f"`{i}`" for i in lost) + ".")
    remote = [
        i
        for i in sorted(set(before) & set(after))
        if (before[i].get("remote") or {}).get("url") != (after[i].get("remote") or {}).get("url")
    ]
    if remote:
        lines.append("**Remote URL changed**: " + ", ".join(f"`{i}`" for i in remote) + ".")
    versions = sum(
        1
        for i in set(before) & set(after)
        if before[i].get("registry_version") != after[i].get("registry_version")
    )
    stars = sum(1 for i in set(before) & set(after) if before[i].get("stars") != after[i].get("stars"))
    lines.append(f"Registry versions moved for {versions} servers, stars for {stars}.")
    return lines


def body(base: dict[str, Any], new: dict[str, Any], drops: str, candidates: str) -> str:
    dropped = [line.strip() for line in drops.splitlines() if line.startswith("dropped ")]
    parts = [
        "The weekly refresh of the MCP server catalogue (ADR 0065): the registry and GitHub were "
        "recorded again and the catalogue regenerated from the reviewed seed. Nothing here is "
        "installed anywhere: merging ships a new library to every organisation, where an "
        "administrator still installs each server.",
        "",
        *summarize(base, new),
        "",
    ]
    if dropped:
        parts += [
            "### Seed lines the rules dropped",
            "",
            "Each is the rules working (an archived repository, a deprecated registry entry, an "
            "excluded host…): fix the seed line or delete it.",
            "",
            *[f"- {d}" for d in dropped],
            "",
        ]
    parts += [
        "### Before merging",
        "",
        "- [ ] Read the added, removed and changed entries above.",
        "- [ ] `make catalogues-check` is green (CI).",
        "",
        candidates.strip(),
        "",
    ]
    return "\n".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("bump", help="write the next CalVer into overrides.yaml")
    make_body = sub.add_parser("body", help="print the pull request's body")
    make_body.add_argument("--base", type=Path, required=True, help="the catalogue file before the refresh")
    make_body.add_argument("--drops", type=Path, help="the generator's stderr")
    make_body.add_argument("--candidates", type=Path, help="the report of discover_mcp")
    args = parser.parse_args(argv)
    if args.command == "bump":
        print(bump(SEED_DIR / "overrides.yaml", date.today()))
        return 0
    base = yaml.safe_load(args.base.read_text(encoding="utf-8"))
    new = yaml.safe_load(OUTPUT.read_text(encoding="utf-8"))
    drops = args.drops.read_text(encoding="utf-8") if args.drops and args.drops.exists() else ""
    found = (
        args.candidates.read_text(encoding="utf-8") if args.candidates and args.candidates.exists() else ""
    )
    sys.stdout.write(body(base, new, drops, found))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
