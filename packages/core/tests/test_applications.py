# SPDX-License-Identifier: Apache-2.0
"""What an application is made of (S97-10, ADR 0309 §8): its reason in a sentence, its starter, its
repository's address, the workflow that delivers it, and the link a person keeps, which holds no code."""

from __future__ import annotations

import yaml
from tranibor_core import parse_workflow
from tranibor_core.applications import (
    CRITERIA,
    checked_criteria,
    checked_name,
    checked_starter,
    delivers_code,
    link_markdown,
    reason,
    repository_url,
)

FLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: flow, version: 1 }
initial: open
actors:
  dev: { type: agent, role: implement }
  owner: { type: human, group: owners, sla_hours: 24 }
states:
  open: { display: Open }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-do, from: open, to: done, by: dev }
"""


def test_the_four_criteria_are_the_ones_of_adr_0309_and_a_reason_names_those_that_hold() -> None:
    assert list(CRITERIA) == ["related_tables", "writes_elsewhere", "outside_readers", "uptime"]
    assert checked_criteria(["uptime", "related_tables", "uptime"]) == ["related_tables", "uptime"]
    assert checked_criteria([]) is None and checked_criteria(["a_checklist"]) is None
    assert checked_criteria("uptime") is None
    assert reason(["writes_elsewhere"], "it writes the deals into the CRM.") == (
        "An application rather than an artifact, because it needs a write to another system: it writes the "
        "deals into the CRM."
    )
    assert "several related tables, readers outside the organisation and an uptime someone answers for" in (
        reason(["related_tables", "outside_readers", "uptime"], "x")
    )


def test_a_starter_is_one_repository_over_https_and_the_application_is_started_beside_it() -> None:
    assert (
        checked_starter("https://github.com/acme/app-starter.git/") == "https://github.com/acme/app-starter"
    )
    for wrong in (
        "http://github.com/acme/s",
        "https://github.com/acme",
        "https://github.com/a/b/c",
        "ftp://x",
        3,
    ):
        assert checked_starter(wrong) is None, wrong
    assert repository_url("https://github.com/acme/app-starter", "slots") == "https://github.com/acme/slots"
    assert checked_name("supplier-slots") == "supplier-slots"
    assert checked_name("Supplier Slots") is None and checked_name("-x") is None


def test_a_workflow_delivers_code_when_one_of_its_agents_works_through_source_control() -> None:
    document = yaml.safe_load(FLOW)
    workflow, _ = parse_workflow(yaml.safe_dump(document), strict=False)
    assert not delivers_code(workflow)
    document["actors"]["dev"]["needs"] = ["scm"]
    workflow, _ = parse_workflow(yaml.safe_dump(document), strict=False)
    assert delivers_code(workflow)


def test_the_link_a_person_keeps_holds_links_and_no_code() -> None:
    text = link_markdown(
        name="slots",
        repository="https://forge.test/acme/slots",
        started=True,
        starter="https://forge.test/acme/app-starter",
        work_item="APPS-7",
        work_item_url="https://console.test/p/apps/items/7",
        project="apps",
        said="An application rather than an artifact, because it needs `uptime`.",
        requirements=["Run ```rm -rf```", "Suppliers   sign in"],
    )
    assert "[https://forge.test/acme/slots](https://forge.test/acme/slots)" in text
    assert "[APPS-7](https://console.test/p/apps/items/7)" in text
    assert "`" not in text, "no code span or block, whatever the requirements say"
    assert "- Suppliers sign in" in text
    later = link_markdown(
        name="slots",
        repository="https://forge.test/acme/slots",
        started=False,
        starter="https://forge.test/acme/app-starter",
        work_item="APPS-7",
        work_item_url="u",
        project="apps",
        said="s",
        requirements=["r"],
    )
    assert "to be started from the starter" in later and "no forge was written to" in later
