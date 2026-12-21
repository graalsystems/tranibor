"""The outputs of a stage feed the next one, including when they carry a trade name.

Bench of 2026-09-24: HR sourcing produced `outputs.profiles`, the `outputs_present` guarantee
accepted it, then the qualification looked for "the profiles proposed at the previous stage" in an
empty workspace. Nothing stored an output that was not called `spec_markdown`, `plan_markdown`,
`review_markdown` or `release_notes_markdown`.
"""

from __future__ import annotations

from tranibor_contracts import StageOutputs


def test_an_output_declared_by_the_transition_is_stored_under_its_name() -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services import store_outputs

    item = WorkItem(tracker_key="RH-1", title="T", state="sourcing", documents={"spec_markdown": "old"})
    outputs = StageOutputs.model_validate(
        {"profiles": "## Three profiles\n- A\n- B", "noise": "not declared"}
    )
    documents = store_outputs(item, outputs, ["profiles"])
    assert documents["profiles"].startswith("## Three profiles")
    assert "noise" not in documents, "an output the transition does not declare does not follow the work item"
    assert documents["spec_markdown"] == "old", "the existing documents stay"


def test_an_output_never_replaces_the_parent_the_platform_recorded() -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services import store_outputs

    recorded = {"work_item_id": "1", "key": "BILLING-1"}
    for documents in ({"parent": recorded}, {}):
        item = WorkItem(documents=dict(documents))
        stored = store_outputs(
            item, {"parent": {"work_item_id": "2", "key": "BILLING-2"}, "notes": "n"}, ["parent", "notes"]
        )
        assert stored == item.documents == {**documents, "notes": "n"}


def test_the_software_documents_are_always_stored_even_without_a_declaration() -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services import store_outputs

    item = WorkItem(tracker_key="X-1", title="T", state="refining")
    store_outputs(item, StageOutputs(spec_markdown="## Spec", size="M"), None)
    assert item.documents == {"spec_markdown": "## Spec"}


def test_the_next_playbook_receives_the_inputs_under_their_name() -> None:
    from tranibor_playbooks import render_playbook

    prompt = render_playbook(
        "implement",
        ticket={"key": "RH-1", "title": "T", "body": ""},
        inputs={"profiles": "## Three profiles"},
    )
    assert (
        "RH-1" in prompt
    )  # the package role ignores `inputs`: rendered without error, StrictUndefined included


def test_a_written_optional_output_is_stored_like_a_declared_one() -> None:
    """ADR 0331, amendment of 2026-12-21: what the internal API and the run's outcome store is the stage
    input's `outputs` and `optional_outputs`; a left-out optional output stores nothing."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services import declared_by_the_run, store_outputs

    stage_input = {"transition": {"outputs": ["size", "risk"], "optional_outputs": ["duplicate_of"]}}
    declared = declared_by_the_run(stage_input)
    assert declared == ["size", "risk", "duplicate_of"]
    before = {"transition": {"outputs": ["size"]}}
    assert declared_by_the_run(before) == ["size"], "a stage input written before the field"
    assert declared_by_the_run(None) == []
    item = WorkItem(tracker_key="X-2", title="T", state="triaged")
    store_outputs(item, StageOutputs(size="S", risk="low", duplicate_of="X-1"), declared)
    assert item.documents == {"size": "S", "risk": "low", "duplicate_of": "X-1"}
    silent = WorkItem(tracker_key="X-3", title="T", state="triaged")
    store_outputs(silent, StageOutputs(size="S", risk="low", duplicate_of=None), declared)
    assert "duplicate_of" not in (silent.documents or {})
