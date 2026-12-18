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
