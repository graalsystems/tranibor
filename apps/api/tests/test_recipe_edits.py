# SPDX-License-Identifier: Apache-2.0
"""A recipe is revised by edits (ADR 0341 §2, S102-17).

Each guard has its test. The house assistant revises the script of an artifact its discussion made by
`script_edits`, applied in order by the platform to the latest script a make wrote of that artifact; an edit
whose `old` is missing or found more than once is refused naming its index, and nothing is proposed; a
proposal gives exactly one of `script` and `script_edits`, and a first make has no script to edit; the card
shows the assistant's sentence and the diff the platform computed; the confirmed recipe is the edited script,
its digest too; a proposal whose script was changed by another make before its confirmation starts nothing
(`revision_moved`); the edited script is held to the size of a make's script and the diff to its own cap. The
scripts and pages are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import (
    PAGE,
    QUESTION,
    SCRIPT,
    _conversation,
    _deliver,
    _job,
    _makes,
    _revisions,
    _started,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .kits.task_inputs import _actions, _call
from .test_agent_sessions import Upstream, upstream  # noqa: F401

#: Two edits, the second applying to what the first left: the order is the point.
EDITS = [
    {"old": "groupby('region')", "new": "groupby('city')"},
    {"old": "groupby('city').sum()", "new": "groupby('city').mean()"},
]
EDITED = SCRIPT.replace("groupby('region').sum()", "groupby('city').mean()")
SAID = "Averages each city instead of totalling each region."


def _digest(script: str) -> str:
    return "sha256:" + hashlib.sha256(script.encode("utf-8")).hexdigest()


async def _made(client: AsyncClient, conversation: str, script: str, name: str = "week.html") -> None:
    """The person's make of `script`, whose job makes `name`, delivered."""
    item = await _started(client, conversation, script, only=False)
    await _job(item.id, {name: ("html", PAGE)})
    await _deliver()
    await _deliver()


async def _edit(conversation: str, edits: Any, **more: Any) -> str:
    inputs = {"question": QUESTION, "script_edits": edits, "summary": SAID, **more}
    return await _call(conversation, {"task": "make", "inputs": inputs})


async def test_edits_apply_in_order_the_card_shows_the_diff_and_the_recipe_is_the_edited_script(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.services.action_preview import preview_of

    await _house(client)
    conversation = await _conversation(client)
    await _made(client, conversation, SCRIPT)

    told = await _edit(conversation, EDITS)
    assert "NOTHING was started" in told and "2 edit(s)" in told and "version 1" in told, told
    (action,) = await _actions(conversation)
    assert action.arguments["inputs"]["script"] == EDITED, "the edits, in order, on the latest script"
    assert {"script_edits", "summary", "artifact"}.isdisjoint(action.arguments["inputs"]), "never the run's"

    change = preview_of(action).script_change
    assert change is not None and change.summary == SAID
    assert (change.artifact, change.version, change.truncated) == ("week.html", 1, False)
    assert change.diff is not None
    assert "-table.groupby('region').sum().to_html('out/totals.html')" in change.diff
    assert "+table.groupby('city').mean().to_html('out/totals.html')" in change.diff
    assert change.diff.startswith("--- week.html (version 1)\n+++ week.html (proposed)\n")

    confirmed = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    item = next(i for i in await _makes() if i.id == confirmed.json()["result"]["work_item_id"])
    assert item.fields["script"] == EDITED
    await _job(item.id, {"week.html": ("html", PAGE)}, attempt=2)
    await _deliver()
    await _deliver()
    page = (await _revisions(conversation))["week.html"]
    assert page.version == 2, "the edited recipe is the next version of the same artifact"
    assert page.recipe["script"] == EDITED and page.recipe["script_digest"] == _digest(EDITED)


async def test_an_edit_whose_old_is_missing_or_found_twice_is_refused_naming_its_index(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.recipe_proposals import resolve_script

    await _house(client)
    conversation = await _conversation(client)
    await _made(client, conversation, SCRIPT)

    missing = await _edit(conversation, [EDITS[0], {"old": "groupby('region')", "new": "x"}])
    assert missing.startswith("task not proposed"), missing
    assert "`script_edits[1]`" in missing and "is not in the script" in missing, missing
    assert SCRIPT in missing, "the refusal shows the script as it stands, to copy from"
    twice = await _edit(conversation, [{"old": "table", "new": "frame"}])
    assert "`script_edits[0]`" in twice and "found more than once" in twice, twice
    assert await _actions(conversation) == [], "nothing proposed"

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        try:
            await resolve_script(
                session,
                record,
                {"question": QUESTION, "script_edits": [{"old": "nope", "new": ""}], "summary": SAID},
            )
        except ApiError as refused:
            assert refused.extra["code"] == "script_edit_missing"
            assert refused.errors[0]["loc"] == ["inputs", "script_edits", 0, "old"]
        else:
            raise AssertionError("a missing passage is refused")


async def test_a_proposal_gives_script_or_edits_and_a_first_make_has_no_script_to_edit(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)

    first = await _edit(conversation, EDITS)
    assert first.startswith("task not proposed") and "a first make proposes its whole `script`" in first, (
        first
    )

    await _made(client, conversation, SCRIPT)
    both = await _edit(conversation, EDITS, script=SCRIPT)
    assert both.startswith("task not proposed") and "exactly one of `script`" in both, both
    unsaid = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script_edits": EDITS}}
    )
    assert unsaid.startswith("task not proposed") and "`summary`" in unsaid, "edits come with their sentence"
    assert await _actions(conversation) == []

    # Two scripts made this discussion's artifacts: the edits name the one they revise.
    other = "import pandas as pd\npd.DataFrame({'month': [1]}).to_html('out/month.html')\n"
    await _made(client, conversation, other, "month.html")
    which = await _edit(conversation, EDITS)
    assert which.startswith("task not proposed") and "made by 2 scripts" in which, which
    named = await _edit(conversation, [{"old": "'month'", "new": "'quarter'"}], artifact="month.html")
    assert "NOTHING was started" in named, named
    (action,) = await _actions(conversation)
    assert action.arguments["inputs"]["script"] == other.replace("'month'", "'quarter'")

    # A whole script may carry its sentence: shown, with no diff.
    whole = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": EDITED, "summary": SAID}}
    )
    assert "NOTHING was started" in whole, whole
    from tranibor_api.services.action_preview import preview_of

    latest = next(a for a in await _actions(conversation) if a.id != action.id)
    change = preview_of(latest).script_change
    assert change is not None and (change.summary, change.diff) == (SAID, None)


async def test_a_proposal_whose_script_changed_before_its_confirmation_starts_nothing(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    await _made(client, conversation, SCRIPT)
    assert "NOTHING was started" in await _edit(conversation, EDITS)
    (action,) = await _actions(conversation)
    assert action.target["script_change"]["base_digest"] == _digest(SCRIPT)

    # Meanwhile another make changed the artifact's script.
    await _made(client, conversation, SCRIPT + "# by hand\n")
    before = len(await _makes())
    moved = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert moved.status_code == 409, moved.text
    assert moved.json()["code"] == "revision_moved"
    assert len(await _makes()) == before, "nothing started"


async def test_the_edited_script_holds_to_a_makes_size_and_the_diff_to_its_cap(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.services.action_preview import preview_of
    from tranibor_api.services.recipe_proposals import DIFF_CHARS
    from tranibor_core.make import SCRIPT_CHARS

    await _house(client)
    conversation = await _conversation(client)
    await _made(client, conversation, SCRIPT)

    over = await _edit(conversation, [{"old": "import pandas as pd\n", "new": "#" * SCRIPT_CHARS + "\n"}])
    assert over.startswith("task not proposed") and f"at most {SCRIPT_CHARS} characters" in over, over
    assert await _actions(conversation) == []

    lines = "".join(f"# line {n} of a long note on the calculation\n" for n in range(1, 1200))
    assert len(SCRIPT) + len(lines) < SCRIPT_CHARS < len(lines) * 2
    told = await _edit(
        conversation, [{"old": "import pandas as pd\n", "new": "import pandas as pd\n" + lines}]
    )
    assert "NOTHING was started" in told, told
    (action,) = await _actions(conversation)
    change = preview_of(action).script_change
    assert change is not None and change.truncated is True and change.diff is not None
    assert len(change.diff) <= DIFF_CHARS and change.diff.endswith("\n"), "cut at the end of a line"
