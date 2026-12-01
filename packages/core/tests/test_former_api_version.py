# SPDX-License-Identifier: Apache-2.0
"""ADR 0226, R7 (0.32.0): the former `apiVersion` is refused on a document a person sends, and read as
`tranibor/v1` from what cannot be rewritten: a stored version, a plugin's archive, a template's folder."""

from __future__ import annotations

import pytest
from tranibor_core import plugins
from tranibor_core.dsl.parser import checksum, parse_workflow
from tranibor_core.errors import ValidationError
from tranibor_core.policy import parse_policy

WORKFLOW = """apiVersion: {version}
kind: Workflow
metadata: {{name: former, version: 1}}
actors: {{owner: {{type: human, group: po}}}}
states:
  inbox: {{display: Inbox}}
  done: {{display: Done, terminal: true}}
transitions:
  - {{id: close, from: inbox, to: done, by: owner}}
"""
POLICY = "apiVersion: {version}\nkind: Policy\nmetadata: {{name: former, version: 1}}\n"


def test_a_workflow_a_person_sends_under_the_former_api_version_is_refused() -> None:
    with pytest.raises(ValidationError) as refused:
        parse_workflow(WORKFLOW.format(version="choregos/v1"))
    assert any("tranibor/v1" in issue.message for issue in refused.value.issues)


@pytest.mark.parametrize("how", ["stored", "recorded"])
def test_a_stored_or_shipped_workflow_under_the_former_api_version_is_read(how: str) -> None:
    workflow, report = parse_workflow(WORKFLOW.format(version="choregos/v1"), **{how: True})
    assert report.valid and workflow.apiVersion == "tranibor/v1"
    new, _ = parse_workflow(WORKFLOW.format(version="tranibor/v1"))
    assert checksum(workflow) == checksum(new), "a pin made under either name holds"


def test_a_policy_is_refused_when_sent_and_read_when_recorded() -> None:
    with pytest.raises(ValidationError):
        parse_policy(POLICY.format(version="choregos/v1"))
    assert parse_policy(POLICY.format(version="choregos/v1"), recorded=True).apiVersion == "tranibor/v1"


def test_the_offline_plugins_signed_under_the_former_api_version_still_load() -> None:
    """The content plugins the core ships offline were signed under `choregos/v1`: a signed archive is never
    rewritten, so the loader reads its documents as `tranibor/v1`."""
    from pathlib import Path

    offline = Path(__file__).resolve().parents[3] / "plugins" / "offline"
    archives = sorted(offline.glob("*.tar.gz"))
    assert archives
    for archive in archives:
        with plugins.opened(archive) as plugin:
            assert plugin.manifest["apiVersion"] == "tranibor/v1", archive.name
