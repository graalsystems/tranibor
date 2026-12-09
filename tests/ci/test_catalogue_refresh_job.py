"""The weekly refresh of the MCP library opens a pull request; it never merges or ships by itself.

`.github/workflows/catalogue-refresh.yml` (ADR 0065, amended 2026-12-02) records the sources again,
regenerates the catalogue from the reviewed seed and opens or updates one pull request. What these
checks hold: it runs on a schedule and on demand only, its token can write contents and pull
requests and nothing else, its commit is signed off (the `dco` job refuses one that is not), it
never pushes to `main` and never merges, and it writes only the catalogue's own files.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "catalogue-refresh.yml"


def _workflow() -> dict[Any, Any]:
    return dict(yaml.safe_load(WORKFLOW.read_text(encoding="utf-8")))


def _runs() -> str:
    job = _workflow()["jobs"]["refresh"]
    return "\n".join(step.get("run", "") for step in job["steps"])


def test_it_runs_on_a_schedule_and_on_demand_only() -> None:
    triggers = _workflow().get("on", _workflow().get(True))
    assert set(triggers) == {"schedule", "workflow_dispatch"}


def test_its_token_writes_contents_and_pull_requests_only() -> None:
    assert _workflow()["permissions"] == {"contents": "read"}
    assert _workflow()["jobs"]["refresh"]["permissions"] == {"contents": "write", "pull-requests": "write"}


def test_every_action_is_pinned_by_commit() -> None:
    for step in _workflow()["jobs"]["refresh"]["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", step["uses"]), step["uses"]


def test_it_opens_a_pull_request_and_never_merges_or_pushes_main() -> None:
    runs = _runs()
    assert 'gh pr create --head "$BRANCH" --base main' in runs
    assert "gh pr merge" not in runs
    assert re.search(r"git push[^\n]*\bmain\b", runs) is None
    assert _workflow()["jobs"]["refresh"]["env"]["BRANCH"] == "catalogue/mcp-refresh"


def test_its_commit_is_signed_off() -> None:
    assert "git commit -s " in _runs()


def test_it_commits_the_catalogue_files_only() -> None:
    added = re.search(r"git add (.*?)\n\s*git commit", _runs(), re.S)
    assert added is not None
    paths = set(added.group(1).replace("\\", " ").split())
    assert paths == {
        "tools/catalogues/mcp/overrides.yaml",
        "tools/catalogues/mcp/probes.lock.yaml",
        "packages/core/src/tranibor_core/mcp_catalogue/catalogue.yaml",
        "apps/web/src/mocks/mcp-catalogue.json",
        "tests/fixtures/catalogues/mcp",
        # #2926: the logos the refresh records, and their lock.
        "tools/catalogues/mcp/icons.lock.yaml",
        "packages/core/src/tranibor_core/mcp_catalogue/icons",
    }


def test_the_refreshed_file_is_checked_and_the_version_bumped_only_on_a_change() -> None:
    runs = _runs()
    assert runs.index("--record") < runs.index("refresh_report bump") < runs.index("--check")
    assert "UNCHANGED=1" in runs
