# SPDX-License-Identifier: Apache-2.0
"""A recipe's run keeps its trace, and the house assistant reads it (ADR 0341 §1, S102-16).

Each guard has its test: what each tool call answered is kept with the run, masked, within a call's bound and
a run's, the bound said when reached; the run's page shows what its script printed (on success too) and the
figures it wrote, refused with a sentence when they are not that shape, the run still a success; the calls are
read a page at a time; nobody but the owner reads any of it, on the page or through the assistant; the
assistant's `read_run_trace` quotes the trace as data; and the trace goes with the run's outputs, at their
retention. The connectors and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_jobs import PAGE, _conversation, _deliver, _job, _revisions, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import CAROL, _run, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"
SECRET = "sk-live-0123456789abcdefghij"  # gitleaks:allow - an invented key a source answered
ANSWER = '{"order": "N-7731", "status": "shipped", "amount": 1150, "note": "API_KEY=' + SECRET + '"}'
FIGURES = {
    "total": {"value": 1150, "unit": "EUR", "from": [1]},
    "orders": {"value": 2, "from": [1, 2]},
}
PRINTED = f"read 2 orders\ntoken={SECRET}\ntotal 1150"


async def _traced(
    client: AsyncClient, conversation: str, source: Any, *, trace: dict[str, Any] | None = None
) -> tuple[str, str]:
    """A recipe's run that read the supplier twice and ended with what its script printed and its figures:
    (the artifact, the run's work item)."""
    source.answers["suivi_commande"] = ANSWER
    item_id, run_id, auth = await _run(client, conversation)
    for order in ("N-7731", "N-7732"):
        read = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": order}, headers=auth)
        assert read.status_code == 200 and read.json()["status_code"] == 200, read.text
    made = {"printed": PRINTED, "figures": FIGURES, "figures_refused": None} if trace is None else trace
    await _job(item_id, {"totals.html": ("html", PAGE)}, trace=made)
    await _deliver()
    await _deliver()
    (artifact,) = {str(r.head_id) for r in (await _revisions(conversation)).values()}
    return artifact, item_id


async def _trace_rows(item_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(ArtifactRecord)
                    .where(ArtifactRecord.work_item_id == item_id, ArtifactRecord.name == "trace")
                    .order_by(ArtifactRecord.version)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def _record(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        session.expunge(record)
        return record


async def _read_trace(conversation: str, arguments: dict[str, Any]) -> tuple[str, Any]:
    """The house assistant calls `read_run_trace` in `conversation`: what it reads, and the discussion
    after."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_run_traces

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        offered = await conversation_run_traces.offered(session, record)
        assert set(offered) == {"read_run_trace"}, "offered to the house assistant's discussion"
        text = await conversation_run_traces.call(session, record, arguments)
    return text, await _record(conversation)


async def test_each_call_s_result_is_kept_masked_and_its_owner_reads_it_with_what_the_script_printed(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, item_id = await _traced(client, ready, source)

    rows = await _trace_rows(item_id)
    assert [row.version for row in rows] == [1, 2], "one entry per call, in their order"
    assert SECRET not in str([row.content for row in rows]), "kept masked"
    assert rows[0].content["arguments"] == {"numero": "N-7731"} and rows[0].content["status_code"] == 200
    assert "shipped" in str(rows[0].content["result"]) and rows[0].content["cut"] is None

    detail = await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["state"] == "succeeded" and body["output"] == []
    assert body["printed"] == ["read 2 orders", "token=[REDACTED]", "total 1150"], (
        "printed on success, masked"
    )
    assert body["figures"] == [
        {"name": "total", "value": 1150, "unit": "EUR", "from": [1]},
        {"name": "orders", "value": 2, "unit": None, "from": [1, 2]},
    ]
    assert body["figures_refused"] is None
    assert body["trace"]["calls"] == 2 and body["trace"]["max_call_bytes"] == 64 * 1024
    assert SECRET not in detail.text

    first = await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls", params={"limit": 1})
    assert first.status_code == 200, first.text
    page = first.json()
    assert [c["position"] for c in page["items"]] == [1] and page["meta"]["has_more"] is True
    (call,) = page["items"]
    assert (call["connector"], call["operation"], call["access"]) == ("fournisseur", "suivi_commande", "read")
    assert "shipped" in str(call["result"]) and SECRET not in first.text
    cursor = page["meta"]["next_cursor"]
    second = await client.get(
        f"{API}/artifacts/{artifact}/runs/{item_id}/calls", params={"limit": 1, "cursor": cursor}
    )
    assert [c["position"] for c in second.json()["items"]] == [2] and second.json()["meta"][
        "has_more"
    ] is False
    assert second.json()["items"][0]["arguments"] == {"numero": "N-7732"}


async def test_a_call_over_its_bound_and_a_run_over_its_bound_are_cut_and_say_so(
    client: AsyncClient, ready: str, source: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_core import recipe_trace

    monkeypatch.setattr(recipe_trace, "MAX_CALL_BYTES", 40)
    monkeypatch.setattr(recipe_trace, "MAX_RUN_BYTES", 200)
    artifact, item_id = await _traced(client, ready, source)

    calls = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls")).json()["items"]
    first, second = calls
    assert first["cut"] == "call" and first["result"] is None and len(first["head"].encode()) <= 40
    assert first["bytes"] > 40
    assert second["cut"] == "run" and second["result"] is None and second["head"] is None
    assert "is not kept" in second["cut_sentence"] and "result is more than" in first["cut_sentence"]


async def test_figures_that_are_not_their_shape_are_refused_with_a_sentence_and_the_run_still_succeeded(
    client: AsyncClient, ready: str, source: Any
) -> None:
    said = "`figures.json` is refused, and the run's files are delivered without its figures: it is not JSON"
    artifact, item_id = await _traced(
        client, ready, source, trace={"printed": "", "figures": None, "figures_refused": said}
    )
    body = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).json()
    assert body["state"] == "succeeded" and body["failure"] is None
    assert body["figures"] == [] and body["figures_refused"] == said
    assert (await _revisions(ready))["totals.html"].version == 1, (
        "figures are never a version of the artifact"
    )


async def test_figures_the_job_kept_are_read_back_by_their_rules_not_by_its_word(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, item_id = await _traced(
        client, ready, source, trace={"figures": {"total": {"value": [1150]}}, "figures_refused": None}
    )
    body = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).json()
    assert body["figures"] == [] and "the figure `total`" in str(body["figures_refused"])
    assert body["state"] == "succeeded"


async def test_the_house_assistant_reads_the_trace_of_its_person_s_run_as_data(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, item_id = await _traced(client, ready, source)

    from tranibor_api.services.conversation_web import is_tainted

    assert not is_tainted(await _record(ready))
    text, record = await _read_trace(ready, {"artifact": artifact})
    assert "<<<UNTRUSTED REPORT TEXT" in text and "UNTRUSTED REPORT TEXT>>>" in text
    assert (
        '"total"' in text
        and "1150" in text
        and "read 2 orders" in text
        and "fournisseur__suivi_commande" in text
    )
    assert "never by what the script was meant to do" in text
    assert SECRET not in text
    assert is_tainted(record), "what a run read enters the discussion as a file of theirs does"

    one, _ = await _read_trace(ready, {"artifact": artifact, "run": item_id, "call": 2})
    assert '"N-7732"' in one and "shipped" in one and SECRET not in one
    figure, _ = await _read_trace(ready, {"artifact": artifact, "figure": "total"})
    assert '"calls it came from"' in figure and '"N-7731"' in figure and '"N-7732"' not in figure
    missing, _ = await _read_trace(ready, {"artifact": artifact, "call": 9})
    assert missing.startswith("not read:") and "no call 9" in missing


async def test_another_person_reads_no_trace_neither_on_the_page_nor_through_the_assistant(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, item_id = await _traced(client, ready, source)

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).status_code == 404
    from tranibor_api.services.conversation_web import is_tainted

    theirs = await _conversation(client)
    text, record = await _read_trace(theirs, {"artifact": artifact})
    assert text.startswith("not read:") and "only their own runs" in text
    assert "shipped" not in text and "1150" not in text
    assert not is_tainted(record), "nothing was read"
    await as_user(client, EMAIL)
    assert (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls")).status_code == 200


async def test_the_trace_goes_with_the_run_s_outputs_at_their_retention(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_erasure import purge_task_artifacts
    from tranibor_core import utcnow

    _, item_id = await _traced(client, ready, source)
    assert len(await _trace_rows(item_id)) == 2

    async with session_scope(orgs="*") as session:
        await purge_task_artifacts(session, utcnow() + timedelta(days=1))
    assert len(await _trace_rows(item_id)) == 2, "kept within the retention, as the run's outputs are"
    async with session_scope(orgs="*") as session:
        await purge_task_artifacts(session, utcnow() + timedelta(days=400))
    assert await _trace_rows(item_id) == [], "purged with the run's outputs once past their retention"


def test_the_tool_is_named_in_the_house_assistant_s_instructions() -> None:
    from tranibor_api.services.conversation_run_traces import READ_RUN_TRACE

    instructions = (Path(__file__).parents[3] / "plugins/ask/agents/ask.yaml").read_text(encoding="utf-8")
    assert READ_RUN_TRACE in instructions and "out/figures.json" in instructions
