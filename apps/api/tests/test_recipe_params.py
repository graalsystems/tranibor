# SPDX-License-Identifier: Apache-2.0
"""A recipe's parameters are a form, a table included (S102-05, ADR 0334 §5).

Each guard has its test. A make carries its form and its values, refused with a sentence when they do not fit
(a table of more than 8 columns, more than 200 rows); the revision's recipe keeps what it ran with. Its owner
reads and changes the values with no model, and neither the script nor its digest nor any revision changes;
the next run, by hand or on the schedule, takes them. Nobody but the owner reaches the form (404). A column
whose `options_from` names a read is offered that read's values, called as the owner; a write is refused and
never called. The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .agent_scopes_kit import as_user
from .kits.ask_sources import SUPPLIER, _open_to_ask
from .kits.conversations import ME
from .kits.discussion_offers import ADMIN, MEMBER, _house, plugins  # noqa: F401
from .kits.make_jobs import (
    PAGE,
    QUESTION,
    SCRIPT,
    _conversation,
    _deliver,
    _job,
    _makes,
    _revisions,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .kits.user_exchange import _calls, _declare, _sign_in_sealed, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_broker import TOOLS

API = "/api/v1"
#: The supplier's read and its write, as the fake server declares them.
READ = "stock"
WRITE = str(TOOLS[1]["name"])
PARAMETERS: dict[str, Any] = {
    "type": "object",
    "properties": {
        "since": {"type": "string", "format": "date", "title": "From"},
        "mapping": {
            "type": "array",
            "title": "Category to kind",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "maxLength": 100},
                    "kind": {"type": "string", "options_from": {"connector": SUPPLIER, "operation": READ}},
                    "other": {"type": "string", "options_from": {"connector": SUPPLIER, "operation": WRITE}},
                },
                "required": ["category", "kind"],
            },
        },
    },
    "required": ["since"],
}
VALUES: dict[str, Any] = {"since": "2026-12-01", "mapping": [{"category": "fuel", "kind": "travel"}]}
NEXT: dict[str, Any] = {
    "since": "2026-12-08",
    "mapping": [{"category": "fuel", "kind": "travel"}, {"category": "meals", "kind": "food"}],
}


async def _start(client: AsyncClient, conversation: str, **extra: Any) -> Any:
    return await client.post(
        f"{ME}/{conversation}/jobs", json={"task": "make", "question": QUESTION, "script": SCRIPT, **extra}
    )


async def _made_with_a_form(client: AsyncClient) -> tuple[str, str]:
    """A make of a script with a form, delivered and checked: (discussion, the artifact's id)."""
    await _house(client)
    conversation = await _conversation(client)
    started = await _start(client, conversation, parameters=PARAMETERS, params=VALUES)
    assert started.status_code == 201, started.text
    (item,) = await _makes()
    assert item.fields["parameters"] == PARAMETERS and item.fields["params"] == VALUES, (
        "the job is handed both"
    )
    await _job(item.id, {"week.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    page = (await _revisions(conversation))["week.html"]
    assert page.recipe["parameters"] == PARAMETERS and page.recipe["params"] == VALUES
    return conversation, str(page.head_id)


async def test_a_make_with_a_form_outside_the_subset_or_values_that_do_not_fit_is_refused(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    wide = copy.deepcopy(PARAMETERS)
    wide["properties"]["mapping"]["items"]["properties"] = {f"c{i}": {"type": "string"} for i in range(9)}
    for refused, said in (
        (await _start(client, conversation, parameters=wide, params={"since": "2026-12-01"}), "at most 8"),
        (
            await _start(
                client,
                conversation,
                parameters=PARAMETERS,
                params={**VALUES, "mapping": VALUES["mapping"] * 201},
            ),
            "201 rows, and at most 200",
        ),
        (await _start(client, conversation, params=VALUES), "declares none"),
    ):
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "params_refused" and said in refused.json()["detail"]
    assert await _makes() == [], "nothing was started"


async def test_the_owner_changes_a_value_and_neither_the_script_nor_its_digest_changes(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    conversation, artifact = await _made_with_a_form(client)
    form = await client.get(f"{API}/artifacts/{artifact}/recipe/params")
    assert form.status_code == 200, form.text
    assert form.json()["parameters"] == PARAMETERS and form.json()["params"] == VALUES
    digest = form.json()["script_digest"]

    changed = await client.put(f"{API}/artifacts/{artifact}/recipe/params", json={"params": NEXT})
    assert changed.status_code == 200, changed.text
    assert changed.json()["params"] == NEXT
    assert changed.json()["script_digest"] == digest, "the script's digest is the same"
    page = (await _revisions(conversation))["week.html"]
    assert page.version == 1 and page.recipe["params"] == VALUES, (
        "no revision changed: it ran with its values"
    )
    assert page.recipe["script"] == SCRIPT
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe/params")).json()["params"] == NEXT

    made = await client.post(f"{API}/artifacts/{artifact}/again")
    assert made.status_code == 201, made.text
    (item,) = [i for i in await _makes() if i.id == made.json()["work_item_id"]]
    assert item.fields["script"] == SCRIPT and item.fields["params"] == NEXT, (
        "the next run takes the new values"
    )
    assert item.fields["parameters"] == PARAMETERS

    scheduled = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": "0 7 * * *"})
    assert scheduled.status_code == 200, scheduled.text
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import run_due
    from tranibor_core.cron import next_fire

    later = next_fire("0 7 * * *", datetime.now(UTC), "UTC") + timedelta(minutes=1)
    async with session_scope(orgs="*") as session:
        assert await run_due(session, later)
    (on_schedule,) = [i for i in await _makes() if i.id not in {item.id} and i.fields.get("params") == NEXT]
    assert on_schedule.fields["script"] == SCRIPT, "the schedule runs with the current values too"


async def test_values_that_do_not_fit_the_form_are_refused_with_where(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, artifact = await _made_with_a_form(client)
    for values, said in (
        ({**VALUES, "mapping": VALUES["mapping"] * 201}, "holds 201 rows, and at most 200"),
        ({**VALUES, "mapping": [{"category": "fuel"}]}, "`mapping`, row 1: `kind` is required"),
        ({"mapping": []}, "`since` is required"),
    ):
        refused = await client.put(f"{API}/artifacts/{artifact}/recipe/params", json={"params": values})
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "params_refused" and said in refused.json()["detail"]
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe/params")).json()["params"] == VALUES


async def test_nobody_but_the_owner_reaches_the_form(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    _, artifact = await _made_with_a_form(client)
    await as_user(client, MEMBER)
    for refused in (
        await client.get(f"{API}/artifacts/{artifact}/recipe/params"),
        await client.put(f"{API}/artifacts/{artifact}/recipe/params", json={"params": NEXT}),
        await client.get(
            f"{API}/artifacts/{artifact}/recipe/options", params={"parameter": "mapping", "column": "kind"}
        ),
    ):
        assert refused.status_code == 404, refused.text
    await as_user(client, ADMIN)
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe/params")).json()["params"] == VALUES


async def test_a_column_is_offered_the_values_of_its_read_as_the_owner_and_a_write_is_never_called(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    checker: FakeRenderChecker,
    source: Any,
    idp: Any,
) -> None:
    _, artifact = await _made_with_a_form(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    source.structured[READ] = {
        "kinds": [{"id": "travel", "label": "Travel"}, {"id": "food", "label": "Food"}, {"id": "travel"}]
    }
    source.received.clear()
    offered = await client.get(
        f"{API}/artifacts/{artifact}/recipe/options", params={"parameter": "mapping", "column": "kind"}
    )
    assert offered.status_code == 200, offered.text
    assert offered.json()["options"] == [
        {"value": "travel", "label": "Travel"},
        {"value": "food", "label": "Food"},
    ]
    assert (offered.json()["connector"], offered.json()["operation"]) == (SUPPLIER, READ)
    assert len(_calls(source)) == 1, "the read was called once"

    source.received.clear()
    write = await client.get(
        f"{API}/artifacts/{artifact}/recipe/options", params={"parameter": "mapping", "column": "other"}
    )
    assert write.status_code == 422 and write.json()["code"] == "options_from_write", write.text
    assert _calls(source) == [], "a write is never called to offer values"

    none = await client.get(
        f"{API}/artifacts/{artifact}/recipe/options", params={"parameter": "mapping", "column": "category"}
    )
    assert none.status_code == 422 and none.json()["code"] == "no_options_from", none.text


def test_a_reads_answer_is_read_as_a_list_of_values() -> None:
    from tranibor_api.services.recipe_params import MAX_OPTIONS, Option, options_of

    assert options_of({"structuredContent": ["a", "b", "a"]}) == ([Option("a", "a"), Option("b", "b")], False)
    text = {"content": [{"type": "text", "text": '[{"code": "x", "name": "Ex"}]'}]}
    assert options_of(text) == ([Option("x", "Ex")], False)
    many = {"structuredContent": {"items": [str(i) for i in range(MAX_OPTIONS + 5)]}}
    found, truncated = options_of(many)
    assert len(found) == MAX_OPTIONS and truncated
    assert options_of({"structuredContent": {"a": [1], "b": [2]}}) == ([], False), (
        "two lists: none is guessed"
    )
