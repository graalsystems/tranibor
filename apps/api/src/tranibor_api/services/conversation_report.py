# SPDX-License-Identifier: Apache-2.0
"""A finished research's report, read back for the discussion that started it (S63-78).

The conversation delivery (S63-75) appends three messages when a task ends: the report's Summary and Sources
quoted as data (a user-role message that opens with `QUOTED_PREFIX`), the readable notice with the link, and a
system frame. The transcript the person reads leaves the quoted message out, so the notice would be the only
trace. This module parses the quoted message into the notice's `report` field: the summary lines and the
numbered sources, still untrusted text, which a client shows as data (links only to safe addresses).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from ..schemas.agent_sessions import AgentSource, ConversationReport

#: The fence around the untrusted lines; no line of the text can imitate it (the delivery defangs them).
UNTRUSTED_OPEN = "<<<UNTRUSTED REPORT TEXT"
UNTRUSTED_CLOSE = "UNTRUSTED REPORT TEXT>>>"
#: The readable notice the delivery writes (S63-94: plain words, never the task's code name). `_NOTICE` also
#: reads the notice journaled before that change ("The task `research` ended: …"), so an older discussion
#: still shows its report card.
NOTICE_DONE = "The background work you started from this discussion is done"
_NOTICE = re.compile(
    rf"^(?:{re.escape(NOTICE_DONE)}|The task `[^`]+` ended): \[[^\]]+\]\((?P<link>[^)\s]+)\)\.?$"
)
_SOURCE = re.compile(r"^\[?(\d{1,3})[\].)]\s*(.+)$")
_URL = re.compile(r"https?://[^\s)>\]]+")
_LINKED_TITLE = re.compile(r"^\[([^\]]+)\]\([^)]*\)")


def report_link_of(notice: dict[str, Any]) -> str | None:
    """The report's link when `notice` is the assistant message the delivery wrote when a task ended."""
    if notice.get("role") != "assistant":
        return None
    found = _NOTICE.match(str(notice.get("content") or "").strip())
    return found.group("link") if found else None


def parse_report(quoted: str, link: str, read_at: datetime) -> ConversationReport:
    """The Summary and the numbered Sources between the fences of a quoted report message."""
    lines = quoted.split("\n")
    opened = next((i for i, line in enumerate(lines) if line.strip() == UNTRUSTED_OPEN), None)
    closed = next((i for i, line in enumerate(lines) if line.strip() == UNTRUSTED_CLOSE), None)
    body = (
        []
        if opened is None
        else lines[opened + 1 : closed if closed is not None and closed > opened else None]
    )
    split = next((i for i, line in enumerate(body) if line.strip() == "Sources:"), None)
    summary = "\n".join(body if split is None else body[:split]).strip()
    sources: list[AgentSource] = []
    for line in [] if split is None else body[split + 1 :]:
        found = _SOURCE.match(line.strip())
        if found is None:
            continue
        text = found.group(2).strip()
        url_found = _URL.search(text)
        url = url_found.group(0).rstrip(".,;") if url_found else ""
        title = _LINKED_TITLE.sub(r"\1", text).strip()
        sources.append(
            AgentSource(n=int(found.group(1)), kind="web", title=title or url, url=url, read_at=read_at)
        )
    return ConversationReport(summary=summary, sources=sources, link=link)
