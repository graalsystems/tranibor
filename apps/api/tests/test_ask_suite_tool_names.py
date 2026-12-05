# SPDX-License-Identifier: Apache-2.0
"""The names a plugin's conversation suite may use for the platform's own tools are the names the chat
offers (S63-50): a reader renamed or added in the services without the list of `check_suite` following
would let a suite assert on a tool the model never sees."""

from tranibor_api.services.conversation_knowledge import KNOWLEDGE_TOOLS
from tranibor_api.services.conversation_platform_reads import PREFIX, READERS
from tranibor_api.services.web_fetch import TOOL_NAME as WEB_FETCH
from tranibor_api.services.web_search import TOOL_NAME as WEB_SEARCH
from tranibor_core.plugins.assistants import PLATFORM_TOOLS


def test_the_suite_checker_knows_exactly_the_tools_the_chat_offers() -> None:
    offered = {f"{PREFIX}{reader}" for reader in READERS} | set(KNOWLEDGE_TOOLS) | {WEB_SEARCH, WEB_FETCH}
    assert set(PLATFORM_TOOLS) == offered
