# SPDX-License-Identifier: Apache-2.0
"""The names a plugin's conversation suite may use for the platform's own tools are the names the chat
offers (S63-50): a reader renamed or added in the services without the list of `check_suite` following
would let a suite assert on a tool the model never sees."""

from tranibor_api.services import conversation_documents
from tranibor_api.services.conversation_knowledge import KNOWLEDGE_TOOLS
from tranibor_api.services.conversation_platform_reads import PREFIX, READERS
from tranibor_api.services.conversation_player import suite_tools
from tranibor_api.services.web_fetch import TOOL_NAME as WEB_FETCH
from tranibor_api.services.web_search import TOOL_NAME as WEB_SEARCH
from tranibor_core.conversation_evals import ARTIFACT_TOOLS
from tranibor_core.plugins.assistants import PLATFORM_TOOLS


def test_the_suite_checker_knows_exactly_the_tools_the_chat_offers() -> None:
    offered = {f"{PREFIX}{reader}" for reader in READERS} | set(KNOWLEDGE_TOOLS) | {WEB_SEARCH, WEB_FETCH}
    assert set(PLATFORM_TOOLS) == offered


def test_a_suite_names_the_document_tools_the_chat_offers_and_plays_them_with_their_definition() -> None:
    """S97-02: a case asserting on artifacts names `write_artifact` and `edit_artifact` as the chat does, and
    the players offer the model the chat's own definition of them, so that a case measures what Ask would
    write (a generic tool would tell the model nothing about layouts, pages or the theme)."""
    assert set(ARTIFACT_TOOLS) == set(conversation_documents.TOOL_NAMES)
    suite = {"cases": [{"name": "c", "turns": ["a deck"], "assert": {"must_write": [{"layout": "slides"}]}}]}
    offered = {tool.name: tool for tool in suite_tools(suite)}
    assert offered == dict(conversation_documents.TOOLS)


def test_a_played_suite_is_an_organisation_that_turned_records_on_so_c05_c06_and_c15_get_the_library() -> (
    None
):
    """S97-09j: a case cannot state an organisation's settings (the suite's contract has no field for it), so
    the players play every case as an organisation with `artifacts.records` on: `write_records` and the
    `write_artifact` that teaches the manifest and the page library, the definitions the chat offers there.
    The records cases of Ask's corpus (C05, C06, C15) are played so; a case of an organisation with records
    off would need that field first."""
    from pathlib import Path

    import yaml

    corpus = Path(__file__).parents[3] / "plugins/ask/evals/artifact-corpus.yaml"
    suite = yaml.safe_load(corpus.read_text(encoding="utf-8"))
    for prefix in ("c05-", "c06-", "c15-"):
        (case,) = [case for case in suite["cases"] if case["name"].startswith(prefix)]
        offered = {tool.name: tool for tool in suite_tools({"cases": [case]})}
        assert offered["write_artifact"] is conversation_documents.WRITE_TOOL_WITH_RECORDS, prefix
        assert offered["write_records"] is conversation_documents.RECORDS_TOOL, prefix
        assert "/libs/records-" in offered["write_artifact"].description


def test_a_suite_names_the_proposal_of_an_application_as_the_chat_does_and_plays_its_definition() -> None:
    """S97-10: a case asserting that Ask proposes an application names the chat's tool, and is played with the
    chat's definition of it (its criteria and when not to use it), over one project of the case's."""
    from tranibor_api.services.conversation_applications import PROPOSE_APPLICATION
    from tranibor_core.applications import APPLICATION_TOOL

    assert APPLICATION_TOOL == PROPOSE_APPLICATION
    suite = {"cases": [{"name": "c", "turns": ["a portal"], "assert": {"must_call": [PROPOSE_APPLICATION]}}]}
    (offered,) = suite_tools(suite)
    assert offered.name == PROPOSE_APPLICATION
    assert "A checklist, one table" in offered.description and "project `apps`" in offered.description
    assert offered.parameters["properties"]["criteria"]["items"]["enum"] == [
        "related_tables",
        "writes_elsewhere",
        "outside_readers",
        "uptime",
    ]


def test_a_suite_names_the_task_tool_as_the_chat_does() -> None:
    """S102-07: a case asserting that Ask proposes a recipe names the chat's task tool."""
    from tranibor_api.services.conversation_tasks import TOOL
    from tranibor_core.plugins.assistants import TASK_TOOL

    assert TASK_TOOL == TOOL


def test_a_suite_names_the_skill_tools_as_the_chat_does_and_plays_use_skill_as_a_discussion_offers_it() -> (
    None
):
    """S109-12: whether Ask picks a skill depends on the names and descriptions it is told: a case offering
    `use_skill` without them would measure a guess."""
    from tranibor_api.services.conversation_skill_proposals import PROPOSE_SKILL
    from tranibor_api.services.conversation_skills import FIND_SKILL, USE_SKILL
    from tranibor_core.plugins.assistants import SKILL_TOOLS

    assert {"open_object", USE_SKILL, FIND_SKILL, PROPOSE_SKILL} == SKILL_TOOLS
    (offered,) = suite_tools(
        {"cases": [{"name": "c", "turns": ["notes"], "assert": {"must_call": [USE_SKILL]}}]}
    )
    assert "- release-notes-style (organisation): Use it whenever" in offered.description
    assert "- expense-check (yours)" in offered.description
    assert offered.parameters["required"] == ["skill"]


def test_a_suite_names_run_task_as_the_chat_does_and_plays_the_definition_a_discussion_gives_it() -> None:
    """S63-163: offered as a tool that takes any arguments, `run_task` let the model send a make's inputs
    at the top level, which no discussion would accept, and C20 measured that instead of what Ask does once
    refused. Over the assistant's on-demand tasks, a suite gets the discussion's own definition (its `inputs`,
    its task names); the corpus runner hands it Ask's tasks as the plugin ships them."""
    import sys
    from pathlib import Path

    from tranibor_api.services.conversation_tasks import TOOL, task_tool
    from tranibor_core.plugins.assistants import TASK_TOOL

    assert TOOL == TASK_TOOL
    root = Path(__file__).parents[3]
    sys.path.insert(0, str(root / "tools"))
    try:
        import artifact_corpus
    finally:
        sys.path.remove(str(root / "tools"))
    tasks = artifact_corpus.on_demand_tasks()
    assert {t["name"] for t in tasks} >= {"make", "research"}
    suite = {"cases": [{"name": "c", "turns": ["a recipe"], "assert": {"must_call": [TOOL]}}]}
    (offered,) = suite_tools(suite, tasks)
    assert offered == task_tool(tasks)
    assert offered.parameters["properties"]["inputs"]["type"] == "object"
    assert offered.parameters["additionalProperties"] is False, "a make's inputs go in `inputs`"
    assert "script_edits" in offered.description, "the make's own note, as a discussion has it"
    (generic,) = suite_tools(suite)
    assert generic.parameters == {"type": "object", "additionalProperties": True}, "no tasks: no definition"
