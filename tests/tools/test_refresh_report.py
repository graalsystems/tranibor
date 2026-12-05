"""The weekly refresh's CalVer and the body of its pull request (ADR 0065)."""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from tools.catalogues import refresh_report as rr


@pytest.mark.parametrize(
    ("current", "today", "expected"),
    [
        ("2026.12.0", date(2026, 12, 7), "2026.12.1"),
        ("2026.12.9", date(2026, 12, 28), "2026.12.10"),
        ("2026.12.3", date(2027, 1, 4), "2027.01.0"),
        ("2026.10.0", date(2026, 12, 7), "2026.12.0"),
        ("not-calver", date(2026, 12, 7), "2026.12.0"),
    ],
)
def test_the_next_calver(current: str, today: date, expected: str) -> None:
    assert rr.next_calver(current, today) == expected


def test_a_version_ahead_of_today_is_refused() -> None:
    with pytest.raises(ValueError, match="ahead"):
        rr.next_calver("2027.03.0", date(2026, 12, 7))


def test_bump_rewrites_only_the_version_line(tmp_path: Path) -> None:
    overrides = tmp_path / "overrides.yaml"
    overrides.write_text("# keep me\ncatalogue_version: 2026.12.0\nremotes: {}\n", encoding="utf-8")
    assert rr.bump(overrides, date(2026, 12, 14)) == "2026.12.1"
    assert overrides.read_text(encoding="utf-8") == "# keep me\ncatalogue_version: 2026.12.1\nremotes: {}\n"


def _entry(entry_id: str, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": entry_id, "title": entry_id.title(), "description": "x", "publisher": "p", "official": True,
        "reference": False, "registry_name": None, "registry_version": "1.0.0", "repo": None, "licence": None,
        "terms_url": None, "transport": "remote",
        "remote": {"url": f"https://mcp.{entry_id}.com/mcp", "protocol": "streamable-http"},
        "auth": "bearer", "egress_hosts": [f"mcp.{entry_id}.com"], "categories": ["data"], "stars": 10,
        "stars_as_of": "2026-12-01", "hosting": None,
    }  # fmt: skip
    return base | kw


def test_the_summary_names_what_an_administrator_would_notice() -> None:
    old = {"catalogue_version": "2026.12.0", "entries": [_entry("alpha"), _entry("beta"), _entry("gamma")]}
    new = copy.deepcopy(old)
    new["catalogue_version"] = "2026.12.1"
    new["entries"] = [
        _entry("alpha", auth="oauth", official=False, stars=11),  # install kind changed, no longer official
        _entry(
            "beta",
            registry_version="2.0.0",
            remote={"url": "https://x.beta.com/mcp", "protocol": "streamable-http"},
        ),
        _entry("delta"),
    ]
    text = "\n".join(rr.summarize(old, new))
    assert "2026.12.0 → **2026.12.1**: 3 → 3 servers." in text
    assert "**Added**: Delta (`delta`)." in text
    assert "**Removed**: Gamma (`gamma`)." in text
    assert "**Install kind changed**: Alpha: installable → needs_oauth." in text
    assert "**No longer official**: `alpha`." in text
    assert "**Remote URL changed**: `beta`." in text
    assert "Registry versions moved for 1 servers, stars for 1." in text


def test_the_body_lists_the_drops_and_carries_the_candidates() -> None:
    doc = {"catalogue_version": "2026.12.0", "entries": [_entry("alpha")]}
    drops = "note: something\ndropped beta: repository o/beta is archived\n192 entries, 1 dropped\n"
    text = rr.body(doc, doc, drops, "## Candidates outside the seed\n\n| a |")
    assert "- dropped beta: repository o/beta is archived" in text
    assert "note: something" not in text
    assert text.rstrip().endswith("| a |")
    assert "- [ ] `make catalogues-check` is green (CI)." in text
