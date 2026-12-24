# SPDX-License-Identifier: Apache-2.0
"""What an administrator reads of the audit log: platform entries, search, export, and the sensitive reads
that leave an entry of their own (ADR 0357).

Run on SQLite and, with `TRANIBOR_TEST_SUITE_ON_POSTGRES`, on PostgreSQL under row-level security, where the
platform's entries are invisible to the request's own scope."""

from __future__ import annotations

import csv
import io
import json
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.artifacts import _run, _work_item
from .kits.audit_log import ADMIN, _only_northwind, _user_id
from .kits.mcp_two_organisations import two_organisations  # noqa: F401  (a fixture)
from .kits.work_item_exports import REPORT, _reported
from .test_knowledge_rights import _as

OUTSIDER = "outsider@subsidiary.dev"
READER = "org_admin@northwind.dev"


async def _write(
    org: str | None,
    action: str,
    *,
    actor_id: str | None = None,
    target_type: str | None = "thing",
    target_id: str | None = None,
    payload: dict[str, Any] | None = None,
    age: timedelta = timedelta(0),
) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        org_id = (
            None
            if org is None
            else (await session.execute(select(Organization.id).where(Organization.slug == org))).scalar_one()
        )
        row = AuditLog(
            actor_id=actor_id,
            actor_kind="user",
            org_id=org_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            payload=payload or {},
            ts=utcnow() - age,
        )
        session.add(row)
        await session.flush()
        return row.id


async def _rows(action: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog, Organization.slug)
            .outerjoin(Organization, Organization.id == AuditLog.org_id)
            .where(AuditLog.action == action)
        )
        return [(row, slug) for row, slug in found.all()]


async def _ids(client: AsyncClient, **params: Any) -> list[str]:
    found: list[str] = []
    cursor: str | None = None
    while True:
        page = await client.get("/api/v1/audit", params={**params, **({"cursor": cursor} if cursor else {})})
        assert page.status_code == 200, page.text
        found += [item["id"] for item in page.json()["items"]]
        cursor = page.json()["meta"]["next_cursor"]
        if cursor is None:
            return found


async def _outsider(client: AsyncClient) -> str:
    added = await client.post(
        "/api/v1/orgs/subsidiary/members", json={"email": OUTSIDER, "role": "contributor"}
    )
    assert added.status_code in {200, 201}, added.text
    return await _user_id(OUTSIDER)


async def _sign_ins(member: str, outsider: str) -> tuple[dict[str, str], dict[str, str]]:
    """Platform entries: those an auditor of the member's organisation reads, and those they must not."""
    seen = {
        "login": await _write(None, "auth.login", actor_id=member, target_type="user", target_id=member),
        "logout": await _write(None, "auth.logout", actor_id=member, target_type="user", target_id=member),
        "reauth": await _write(
            None, "auth.reauthenticate", target_type="session", target_id="s-1", payload={"user_id": member}
        ),
    }
    hidden = {
        "outsider": await _write(
            None, "auth.login", actor_id=outsider, target_type="user", target_id=outsider
        ),
        "outsider reauth": await _write(
            None, "auth.reauthenticate", target_type="session", payload={"user_id": outsider}
        ),
        "before they were a member": await _write(
            None, "auth.login", target_type="user", target_id=member, age=timedelta(days=2)
        ),
        "another platform entry": await _write(
            None, "api_token.create", actor_id=member, target_type="user", target_id=member
        ),
    }
    return seen, hidden


async def test_an_auditor_reads_the_sign_ins_of_their_members_and_nothing_else_of_the_platform(
    client: AsyncClient,
    two_organisations: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    elsewhere = await _write("subsidiary", "org.update")
    reader = await _only_northwind(client, monkeypatch, "org_admin")
    try:
        outsider = await _outsider(client)
        seen, hidden = await _sign_ins(await _user_id(READER), outsider)
        listed = (await reader.get("/api/v1/audit", params={"limit": 200})).json()["items"]
        ids = {item["id"] for item in listed}
        assert set(seen.values()) <= ids
        assert not ids & {*hidden.values(), elsewhere}
        assert {item["org"] for item in listed if item["id"] in seen.values()} == {None}, "platform entries"
        for entry in seen.values():
            one = await reader.get(f"/api/v1/audit/{entry}")
            assert one.status_code == 200, one.text
            # Its place in the platform's chain would count the whole instance's events.
            assert one.json()["integrity"] is None and one.json()["org"] is None
        for name, entry in {**hidden, "another organisation": elsewhere}.items():
            assert (await reader.get(f"/api/v1/audit/{entry}")).status_code == 404, name
        # Neither a filter nor a search reaches further than the list.
        for params in ({"actor": outsider}, {"q": OUTSIDER}, {"q": "api_token"}, {"q": "org.update"}):
            found = set(await _ids(reader, **params))
            assert not found & {*hidden.values(), elsewhere}, params
        exported = await reader.get("/api/v1/audit/export", params={"format": "ndjson"})
        out = {json.loads(line)["id"] for line in exported.text.splitlines()}
        assert set(seen.values()) <= out and not out & {*hidden.values(), elsewhere}
    finally:
        await reader.aclose()


async def test_a_platform_administrator_reads_the_whole_platform_chain(
    client: AsyncClient,
    two_organisations: dict[str, Any],  # noqa: F811
) -> None:
    outsider = await _outsider(client)
    seen, hidden = await _sign_ins(await _user_id(ADMIN), outsider)
    elsewhere = await _write("subsidiary", "org.update")
    ids = set(await _ids(client, limit=200))
    assert {*seen.values(), *hidden.values(), elsewhere} <= ids
    one = await client.get(f"/api/v1/audit/{hidden['another platform entry']}")
    assert one.status_code == 200 and one.json()["org"] is None
    assert set(await _ids(client, action="api_token")) == {hidden["another platform entry"]}


async def test_an_owner_of_one_organisations_project_reads_no_platform_entry_of_others(
    client: AsyncClient,
    two_organisations: dict[str, Any],  # noqa: F811
) -> None:
    other = await _write(None, "api_token.create", actor_id=await _user_id(ADMIN))
    async with _as(client, "lead@northwind.dev", org_role="project_owner") as lead:
        assert other not in await _ids(lead, limit=200)
        assert (await lead.get(f"/api/v1/audit/{other}")).status_code == 404


async def test_pages_merge_platform_and_organisation_entries_in_order(
    client: AsyncClient, admin: str
) -> None:
    written = [
        await _write("northwind" if n % 3 else None, "page.thing", age=timedelta(minutes=10 - n))
        for n in range(7)
    ]
    for limit in (1, 2, 3, 50):
        assert await _ids(client, action="page", limit=limit) == written[::-1], limit


async def test_the_search_looks_at_names_and_ids_and_escapes_what_it_is_given(
    client: AsyncClient, admin: str
) -> None:
    me = await _user_id(ADMIN)
    by_action = await _write("northwind", "zebra.create")
    by_target = await _write("northwind", "a.b", target_id="wi-Quokka-7")
    by_actor = await _write("northwind", "a.c", actor_id=me)
    by_person = await _write(None, "auth.reauthenticate", payload={"user_id": me})
    payloads = {
        key: await _write("northwind", "a.d", payload={key: f"Okapi {key}"})
        for key in ("name", "slug", "connector", "operation", "project")
    }
    other_key = await _write("northwind", "a.e", payload={"note": "Okapi"})
    percent = await _write("northwind", "a.f", payload={"name": "100% sure_thing"})
    lookalike = await _write("northwind", "a.g", payload={"name": "100 sureXthing"})

    async def found(q: str) -> set[str]:
        return set(await _ids(client, q=q, limit=200))

    assert await found("ZEBRA") == {by_action}
    assert await found("quokka") == {by_target}
    assert {by_actor, by_person} <= await found(ADMIN[:8])
    assert await found("okapi") == set(payloads.values()) and other_key not in await found("okapi")
    assert await found("0% s") == {percent}
    assert await found("e_t") == {percent} and lookalike not in await found("e_t")
    assert await found(by_target[:13]) >= {by_target}, "the trace id as the console shows it"
    for refused in ("a", "x" * 201):
        assert (await client.get("/api/v1/audit", params={"q": refused})).status_code == 422


async def test_a_search_without_a_start_reads_the_last_ninety_days_and_says_so(
    client: AsyncClient, admin: str
) -> None:
    old = await _write("northwind", "walrus.old", age=timedelta(days=120))
    new = await _write("northwind", "walrus.new")
    answer = (await client.get("/api/v1/audit", params={"q": "walrus"})).json()
    assert [item["id"] for item in answer["items"]] == [new] and answer["search_since"]
    from tranibor_core import utcnow

    since = (utcnow() - timedelta(days=200)).isoformat()
    asked = (await client.get("/api/v1/audit", params={"q": "walrus", "since": since})).json()
    assert [item["id"] for item in asked["items"]] == [new, old] and asked["search_since"] is None
    assert (await client.get("/api/v1/audit")).json()["search_since"] is None
    exported = await client.get("/api/v1/audit/export", params={"q": "walrus"})
    assert exported.headers["x-audit-search-since"] and exported.headers["x-audit-export-rows"] == "1"


async def test_the_export_holds_the_payload_and_runs_no_formula(client: AsyncClient, admin: str) -> None:
    hostile = ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx")
    for value in hostile:
        await _write("northwind", "cell.write", target_id=value, payload={"name": value})
    answer = await client.get("/api/v1/audit/export", params={"action": "cell"})
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"].startswith("text/csv")
    assert answer.headers["content-disposition"] == 'attachment; filename="audit.csv"'
    assert answer.headers["x-audit-export-rows"] == str(len(hostile))
    assert answer.headers["x-audit-export-truncated"] == "false"
    assert answer.headers["x-audit-export-limit"] == "100000"
    rows = list(csv.DictReader(io.StringIO(answer.text, newline="")))
    assert [row["target_id"] for row in rows] == [f"'{value}" for value in hostile[::-1]]
    assert [json.loads(row["payload"])["name"] for row in rows] == list(hostile[::-1])
    assert {row["org"] for row in rows} == {"northwind"}
    as_json = await client.get("/api/v1/audit/export", params={"action": "cell", "format": "ndjson"})
    assert [json.loads(line)["target_id"] for line in as_json.text.splitlines()] == list(hostile[::-1])
    assert (await client.get("/api/v1/audit/export", params={"format": "xml"})).status_code == 422


async def test_the_export_is_batched_capped_and_says_so(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import audit_download

    monkeypatch.setattr(audit_download, "BATCH", 2)
    written = [
        await _write("northwind" if n % 2 else None, "bulk.thing", age=timedelta(minutes=10 - n))
        for n in range(7)
    ]

    async def export() -> tuple[list[str], dict[str, str]]:
        answer = await client.get("/api/v1/audit/export", params={"action": "bulk", "format": "ndjson"})
        assert answer.status_code == 200, answer.text
        return [json.loads(line)["id"] for line in answer.text.splitlines()], dict(answer.headers)

    ids, headers = await export()
    assert ids == written[::-1] and headers["x-audit-export-truncated"] == "false"
    monkeypatch.setattr(audit_download, "MAX_ROWS", 5)
    ids, headers = await export()
    assert ids == written[::-1][:5]
    assert headers["x-audit-export-truncated"] == "true" and headers["x-audit-export-rows"] == "5"


async def test_the_export_is_audited_in_each_chain_without_what_was_typed(
    client: AsyncClient,
    two_organisations: dict[str, Any],  # noqa: F811
) -> None:
    await _write("northwind", "seal.a", payload={"name": "secretive"})
    await _write("subsidiary", "seal.b", payload={"name": "secretive"})
    await _write("subsidiary", "seal.c", payload={"name": "secretive"})
    await _write(None, "seal.d", payload={"name": "secretive"})
    answer = await client.get(
        "/api/v1/audit/export",
        params={
            "q": "secretive",
            "action": "seal",
            "actor": "typed@nowhere.dev",
            "person": "typed@nowhere.dev",
            "format": "ndjson",
        },
    )
    assert answer.status_code == 200 and answer.text == ""
    nothing = {slug: row.payload for row, slug in await _rows("audit.export")}
    assert set(nothing) == {"northwind", "subsidiary", None}
    # A filter that matched nothing may hold anything a person typed: only that it was set is kept.
    for payload in nothing.values():
        assert payload["action_filter"] is True and payload["actor_filter"] is True
        assert payload["person_filter"] is True
        assert payload["searched"] is True and payload["rows"] == 0
        assert "secretive" not in json.dumps(payload) and "typed@" not in json.dumps(payload)

    answer = await client.get("/api/v1/audit/export", params={"q": "secretive", "action": "seal"})
    assert answer.headers["x-audit-export-rows"] == "4"
    counted = {slug: row.payload for row, slug in await _rows("audit.export") if row.payload["rows"]}
    assert {slug: payload["rows"] for slug, payload in counted.items()} == {
        "northwind": 1,
        "subsidiary": 2,
        None: 1,
    }
    assert counted["northwind"]["action_filter"] == "seal" and counted["northwind"]["format"] == "csv"
    assert "secretive" not in json.dumps(counted["northwind"])
    assert "audit.export" not in answer.text, "the file does not hold the entry of its own export"


async def test_who_may_not_read_may_not_export(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = await _only_northwind(client, monkeypatch, "viewer")
    try:
        assert (await reader.get("/api/v1/audit/export")).status_code == 403
        assert await _rows("audit.export") == []
    finally:
        await reader.aclose()


async def _journal(
    item: dict[str, Any], project: dict[str, Any], run_id: str, initiated_by: str | None
) -> None:
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _run(item, project, run_id, "write")
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.initiated_by = initiated_by
        session.add(RunEvent(run_id=run_id, seq=1, type="agent.message", ts=utcnow(), payload={}))


async def test_an_administrator_reading_someone_elses_run_leaves_one_entry_an_hour(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _work_item(client, project)
    long_id = "run-" + "x" * 90
    await _journal(item, project, long_id, "person:someone@northwind.dev")
    await _journal(item, project, "run-mine", "mcp:Auditor@northwind.dev")
    async with _as(client, "auditor@northwind.dev", org_role="org_admin") as auditor:
        for path in ("events", "transcript", "logs", "transcript"):
            assert (await auditor.get(f"/api/v1/runs/{long_id}/{path}")).status_code == 200, path
            assert (await auditor.get(f"/api/v1/runs/run-mine/{path}")).status_code == 200, path
        ((row, org),) = await _rows("run.transcript.read")
        assert org == "northwind" and row.payload == {"run_id": long_id, "project": "billing-api"}
        assert row.target_id == long_id[:64] and row.actor_id == await _user_id("auditor@northwind.dev")

        # An hour later, one more.
        from tranibor_api.services import sensitive_reads

        with pytest.MonkeyPatch.context() as later:
            later.setattr(sensitive_reads, "RUN_READ_ONCE_PER", timedelta(0))
            assert (await auditor.get(f"/api/v1/runs/{long_id}/logs")).status_code == 200
        assert len(await _rows("run.transcript.read")) == 2


async def test_a_member_of_the_project_reading_a_run_leaves_no_entry(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _work_item(client, project)
    await _journal(item, project, "run-1", "person:someone@northwind.dev")
    member = {"projects": {"billing-api": "contributor"}}
    async with _as(client, "dev@northwind.dev", **member) as dev:
        assert (await dev.get("/api/v1/runs/run-1/transcript")).status_code == 200
    async with _as(client, "both@northwind.dev", org_role="org_admin", **member) as both:
        assert (await both.get("/api/v1/runs/run-1/transcript")).status_code == 200
    assert await _rows("run.transcript.read") == []


async def test_taking_an_output_away_leaves_an_entry(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item, artifacts = await _reported(client, project, {"report": REPORT})
    assert (await client.get(f"{artifacts}/report/content")).status_code == 200
    assert await _rows("workitem.output.export") == [], "reading it on the page is not taking it away"
    assert (await client.get(f"{artifacts}/report/export", params={"format": "md"})).status_code == 200
    assert (await client.get(f"{artifacts}/report/content", params={"download": True})).status_code == 200
    found = sorted(await _rows("workitem.output.export"), key=lambda pair: pair[0].payload["format"])
    assert [(row.target_id, org, row.payload) for row, org in found] == [
        (item["id"], "northwind", {"name": "report", "version": 1, "format": format_})
        for format_ in ("content", "md")
    ]
