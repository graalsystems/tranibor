# SPDX-License-Identifier: Apache-2.0
"""#3251: a triage reads each open work item with its state and what filed it, to name a duplicate."""

from __future__ import annotations

from tranibor_contracts import ContextPack
from tranibor_contracts.stage import RelatedItem
from tranibor_runner.workspace import _context_markdown


def test_a_related_item_is_listed_with_its_state_and_what_filed_it() -> None:
    pack = ContextPack(
        query="q",
        related_items=[
            RelatedItem(
                key="app#41",
                title="react-router 7.18.4 has two high advisories",
                state="planned",
                summary="filed from a finding: security, high",
            ),
            RelatedItem(key="app#2", title="Plain"),
        ],
    )

    text = _context_markdown(pack)

    assert (
        "- **related item** · app#41 — react-router 7.18.4 has two high advisories [planned] "
        "(filed from a finding: security, high)"
    ) in text
    assert "- **related item** · app#2 — Plain\n" in text


def test_the_triage_prompt_tells_the_agent_where_the_open_items_are() -> None:
    from tranibor_playbooks import render_playbook

    pack = ContextPack(
        query="q", related_items=[RelatedItem(key="app#41", title="Router advisories", state="planned")]
    )
    prompt = render_playbook("triage", context=pack, invariants="")

    assert "*related item* — app#41: Router advisories [planned]" in prompt
    assert "open work items of the project are listed above" in prompt
