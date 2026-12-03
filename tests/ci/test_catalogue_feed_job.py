# SPDX-License-Identifier: Apache-2.0
"""`.github/workflows/catalogue-feed.yml` publishes the signed MCP catalogue (ADR 0263).

It runs on main when the catalogue changes, the signing key reaches the signing step only, the job may
write release assets and nothing more, an absent key publishes nothing, and what it uploads is the bundle
and its signature to the rolling `catalogue-feed` pre-release, never a release of Tranibor.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

WORKFLOW = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows" / "catalogue-feed.yml"


def _workflow() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return loaded


def test_it_runs_on_main_when_the_catalogue_changes() -> None:
    triggers = _workflow()[True]  # YAML reads the key `on` as True
    assert triggers["push"]["branches"] == ["main"]
    assert "packages/core/src/tranibor_core/mcp_catalogue/**" in triggers["push"]["paths"]
    assert "workflow_dispatch" in triggers


def test_the_key_reaches_the_signing_step_only_and_the_job_writes_contents_only() -> None:
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    job = workflow["jobs"]["publish"]
    assert job["permissions"] == {"contents": "write"}
    holders = [s["name"] for s in job["steps"] if "CATALOGUE_FEED_SIGNING_KEY" in str(s.get("env", {}))]
    assert holders == ["sign it"]
    assert "CATALOGUE_FEED_SIGNING_KEY" not in str(job.get("env", {}))


def test_without_the_key_nothing_is_published_and_the_upload_is_the_bundle_and_its_signature() -> None:
    steps = {s.get("name"): s for s in _workflow()["jobs"]["publish"]["steps"]}
    assert "::notice" in steps["sign it"]["run"] and "signed=false" in steps["sign it"]["run"]
    publish = steps["publish the assets of the `catalogue-feed` pre-release"]
    assert publish["if"] == "steps.sign.outputs.signed == 'true'"
    assert "--prerelease --latest=false" in publish["run"]
    assert "mcp-catalogue.tar.gz dist/catalogue-feed/mcp-catalogue.tar.gz.sig" in publish["run"]
