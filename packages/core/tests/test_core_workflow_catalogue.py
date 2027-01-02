"""The core's workflow catalogue (S59-02, ADR 0111): each catalogue workflow is presented (title, summary,
tags), and every agent it names is an agent of the built-in catalogue the core ships (its offline
plugins, ADR 0093), so adopting it never asks for an agent the deployment cannot install.

Each is read as the platform loads a template (`load_template`): a delivery workflow names the
`software-delivery` plugin's gates, which a deployment without that extension refuses at publication, not
when it reads the catalogue (ADR 0181, round D). Its validity is `test_dsl_validation`'s."""

from __future__ import annotations

import pytest
from tranibor_contracts import AgentActor
from tranibor_core.agent_catalogue import entries
from tranibor_core.dsl import NOT_DEPLOYED, TEMPLATE_NAMES, load_template

#: The catalogue of S59-02; the six earlier workflows are presented by their description only.
CATALOGUE = TEMPLATE_NAMES[TEMPLATE_NAMES.index("dev-feature") :]


def test_the_catalogue_covers_development_audit_and_more() -> None:
    assert len(CATALOGUE) == 13
    tags = {tag for name in CATALOGUE for tag in load_template(name).metadata.catalogue.tags}
    assert {"development", "audit", "security", "documentation", "incident", "architecture"} <= tags


@pytest.mark.parametrize("name", CATALOGUE)
def test_a_catalogue_workflow_is_presented(name: str) -> None:
    workflow = load_template(name)
    presented = workflow.metadata.catalogue
    assert presented is not None and presented.title and presented.summary and presented.tags
    assert ("production" in presented.tags) == (name not in NOT_DEPLOYED), "the tag says whether it deploys"


@pytest.mark.parametrize("name", TEMPLATE_NAMES)
def test_every_agent_a_core_workflow_names_is_in_the_built_in_catalogue(name: str) -> None:
    shipped = {entry.slug for entry in entries()}
    workflow = load_template(name)
    named = {a.agent.split("@")[0] for a in workflow.actors.values() if isinstance(a, AgentActor) and a.agent}
    assert named <= shipped, f"{name} names agents the core does not ship: {sorted(named - shipped)}"


#: The code `reviewer` of each core workflow, with the version that dropped its `fresh_context` (ADR
#: TRANIBOR-18): a second pass on a small diff keeps the delta of ADR 0329, which a fresh actor no longer
#: receives.
CODE_REVIEWERS = {
    "dev-feature": 6,
    "dev-fix": 4,
    "hotfix": 4,
    "refactoring": 4,
    "advanced": 7,
    "full-auto": 5,
}


@pytest.mark.parametrize(("name", "version"), CODE_REVIEWERS.items())
def test_a_code_reviewer_keeps_the_review_round_delta_of_adr_0329(name: str, version: int) -> None:
    workflow = load_template(name)
    reviewer = workflow.actors["reviewer"]
    assert isinstance(reviewer, AgentActor) and not reviewer.fresh_context
    assert workflow.metadata.version >= version, "a changed template is a new version"


def test_the_judges_of_a_document_still_start_fresh() -> None:
    workflow = load_template("dev-feature")
    for name in ("spec_reviewer", "spec_second_reviewer", "security_reviewer"):
        actor = workflow.actors[name]
        assert isinstance(actor, AgentActor) and actor.fresh_context, name
