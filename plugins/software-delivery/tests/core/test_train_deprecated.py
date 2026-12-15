# SPDX-License-Identifier: Apache-2.0
"""The release train is deprecated (S58-29, ADR 0302): no shipped workflow takes one, a workflow that does
still publishes, and is told what to write instead."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from tranibor_core import parse_workflow
from tranibor_testkit.delivery.train_templates import train_template

ROOT = Path(__file__).resolve().parents[4]
SHIPPED = sorted(
    [
        *ROOT.glob("packages/core/src/tranibor_core/dsl/templates/*.yaml"),
        *ROOT.glob("templates/*/workflows/*.yaml"),
    ]
)
#: The shipped workflows that reach production.
DEPLOYS = {"advanced", "dev-feature", "hotfix", "vulnerability-fix", "dev-complex", "governed-delivery"}


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_no_shipped_workflow_takes_a_train(path: Path) -> None:
    workflow, report = parse_workflow(path.read_text(encoding="utf-8"), strict=True)
    assert not [t.id for t in workflow.transitions if t.via or t.train]
    assert "workflow.release_train_deprecated" not in {w.code for w in report.warnings}


@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_a_shipped_workflow_reaches_production_by_an_approved_deployment_a_person_starts(path: Path) -> None:
    workflow, _ = parse_workflow(path.read_text(encoding="utf-8"), strict=True)
    to_production = [t for t in workflow.transitions if workflow.states[t.to].production]
    assert bool(to_production) == (workflow.metadata.name in DEPLOYS)
    for deployment in to_production:
        assert deployment.action is not None and deployment.action.approval is not None
        assert [e.effect for e in deployment.action.effects] == ["gitops.sync"]
        assert [g.name for g in deployment.gates] == ["applications_healthy"]
        # What deploys a change is built after its merge: a person says when. A refusal goes back to that
        # person, never straight to another proposal.
        (ready,) = [t for t in workflow.transitions if t.to == deployment.from_]
        assert workflow.actors[str(ready.by)].type == "human"
        assert deployment.on_reject == ready.from_
        assert deployment.on_fail is not None and deployment.on_fail.to == ready.from_


def test_no_shipped_template_declares_a_train_or_asks_for_its_connector() -> None:
    for path in ROOT.glob("templates/*/policy.yaml"):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "release_train" not in (document.get("delivery") or {}), path
    for path in ROOT.glob("templates/*/manifest.yaml"):
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "cd" not in ((document.get("requires") or {}).get("connectors") or {}), path


@pytest.mark.parametrize("name", ["default-simple", "advanced"])
def test_a_workflow_that_takes_a_train_is_valid_and_warned_once(name: str) -> None:
    _, report = parse_workflow(train_template(name), strict=True)
    warned = [w for w in report.warnings if w.code == "workflow.release_train_deprecated"]
    assert report.valid and len(warned) == 1
    assert "gitops.sync" in warned[0].message and "applications_healthy" in warned[0].message
