# SPDX-License-Identifier: Apache-2.0
"""A page or a diagram a model wrote is opened by whoever may read it, in their browser session, and what let
it be opened is asked again each time (S95-15, ADR 0301 points 1, 2, 3, 6 and 11).

Everything goes through the real application: the address is asked of the API by a signed-in browser, and
opened on the content host, told by its `Host` header, by a browser without a cookie. What the frame then lets
the page do is the browsers' to say: `apps/web/e2e-pages/`.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`), and `test_artifact_pages_postgres.py` holds the parts of it that the
database's policies decide.
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from starlette.requests import Request
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_api.config import get_settings, reset_settings_cache
from tranibor_api.content import headers as policy
from tranibor_api.content import tokens
from tranibor_api.services import artifact_pages, person_artifacts

from .kits.artifact_pages import (
    API,
    CLEAN,
    CONSOLE,
    CONTENT,
    DIAGRAM,
    ORIGIN,
    OWNER,
    PAGE,
    READER,
    Enter,
    a_page,
    a_runs_output,
    an_organisation,
    another_browser,
    as_served,
    ask,
    ask_item,
    opened,
    pages_run,
    shape,
    token_of,
)
from .kits.artifacts import _work_item
from .kits.person_artifacts import _ids, _revisions, _write

pytestmark = pytest.mark.usefixtures("content_host")

FILE = {"kind": "file", "ref": {"file": "f1"}, "label": "salaries.xlsx", "restricted": False}
WEB = {"kind": "web", "ref": {"host": "example.org"}, "label": "example.org", "restricted": False}


async def _change(model: Any, where: Any, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(model).where(where).values(**values))


async def _share(owner: AsyncClient, head: str, email: str) -> str:
    _, user_id = await _ids(email)
    shared = await owner.post(
        f"{API}/artifacts/{head}/grants", json={"subject_type": "user", "subject": user_id}
    )
    assert shared.status_code == 201, shared.text
    return next(str(grant["id"]) for grant in shared.json()["grants"] if grant["subject"] == user_id)


async def _refused(client: AsyncClient, token: str) -> None:
    """Both parts give the one refusal of the content host, which says nothing."""
    for part in ("s", "p"):
        answer = await opened(client, token, part)
        assert (answer.status_code, answer.content) == (404, policy.REFUSAL), part


INERT = policy.inert_headers(f"https://{CONTENT}", CONSOLE)["Content-Security-Policy"]
RUNS = policy.page_headers(f"https://{CONTENT}", CONSOLE)["Content-Security-Policy"]


async def _shown_inert(client: AsyncClient, token: str) -> None:
    """The address opens the page without a script (ADR 0338 §5): a frame without `allow-scripts` in its
    shell, the inert policy on the page, and its bytes in the design system's look all the same."""
    shell = await opened(client, token, "s")
    assert shell.status_code == 200 and 'sandbox=""' in shell.text and "allow-scripts" not in shell.text
    page = await opened(client, token)
    assert (page.status_code, page.content) == (200, as_served(PAGE))
    csp = page.headers["content-security-policy"]
    assert csp == INERT and "script-src 'none'" in csp and "allow-scripts" not in csp


async def _running(client: AsyncClient, token: str) -> None:
    """The address opens the page with its scripts, as a page that runs is."""
    shell = await opened(client, token, "s")
    assert shell.status_code == 200 and 'sandbox="allow-scripts"' in shell.text
    page = await opened(client, token)
    assert (page.status_code, page.headers["content-security-policy"]) == (200, RUNS)


# ───────────────────────── the address, and what it opens ─────────────────────────


async def test_the_owner_opens_the_shell_then_the_bytes_of_the_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store)
    answer = await ask(owner, head)
    token = token_of(answer)
    expires = datetime.fromisoformat(answer.json()["expires_at"])
    assert timedelta(seconds=280) < expires - datetime.now(UTC) <= timedelta(seconds=300)

    shell = await opened(client, token, "s")
    assert shell.status_code == 200, shell.text
    assert f'src="https://{CONTENT}/p/{token}"' in shell.text and "MARMOTFALCON" not in shell.text
    assert f"frame-ancestors {CONSOLE}" in shell.headers["content-security-policy"]
    page = await opened(client, token)
    assert (page.status_code, page.content) == (200, as_served(PAGE))
    assert page.headers["content-security-policy"].startswith("sandbox allow-scripts; default-src 'none'")
    assert answer.json()["inert"] is False
    for served in (shell, page):
        assert served.headers["cache-control"] == "no-store" and "set-cookie" not in served.headers


async def test_a_diagram_is_drawn_by_the_platforms_page_and_its_text_is_never_markup(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    hostile = "flowchart LR\n  A[\"</script><script>alert('&lt;')</script><!--\"] --> B\n"
    owner = await people(OWNER)
    head = await a_page(page_store, type_="mermaid", data=hostile.encode(), layout="diagram")
    page = await opened(client, token_of(await ask(owner, head)))
    assert page.status_code == 200
    assert '"securityLevel: "strict"' not in page.text and 'securityLevel: "strict"' in page.text
    assert 'src="/libs/mermaid-tiny-12.4.1.min.js"' in page.text
    held = page.text.partition('<script type="application/json" id="source">')[2].partition("</script>")[0]
    assert json.loads(held) == hostile
    # What a diagram's own text may not change, and what is taken out of the drawing (played in browsers by
    # `e2e-pages/hostile-page.spec.ts`).
    locked = json.loads(page.text.partition("secure: ")[2].partition("]")[0] + "]")
    assert {"secure", "securityLevel", "htmlLabels", "flowchart", "class", "themeCSS"} <= set(locked)
    assert "htmlLabels: false, flowchart: {htmlLabels: false}, class: {htmlLabels: false}" in page.text
    assert page.text.index('"x-dns-prefetch-control" content="off"') < page.text.index("<script")
    assert not {"<", ">", "&"} & set(held), "no parser of HTML ends the element early"
    library = await opened(client, "x", part="libs/mermaid-tiny-12.4.1.min.js?")
    assert library.status_code == 200 and library.headers["content-type"].startswith("text/javascript")


async def test_the_shell_names_the_console_the_person_is_on(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An organisation's own verified host (ADR 0175) is a console too; an origin nobody verified is not."""
    from tranibor_api import origin_guard

    async def ours(origin: str, *_: Any) -> bool:
        return origin == "https://ai.northwind.example"

    monkeypatch.setattr(origin_guard, "tenant_origin_allowed", ours)
    owner = await people(OWNER)
    head = await a_page(page_store)
    for origin, framed_by in {
        "https://ai.northwind.example": "https://ai.northwind.example",
        CONSOLE: CONSOLE,
        "null": CONSOLE,
    }.items():
        asked = await ask(owner, head, Origin=origin)
        if asked.status_code == 403:  # the guard on every change refuses `null` before the route
            assert origin == "null"
            continue
        for part in ("s", "p"):
            csp = (await opened(client, token_of(asked), part)).headers["content-security-policy"]
            assert csp.split("frame-ancestors ")[1].split()[-1] == framed_by, (origin, part)
    # An origin nobody verified is stopped by the guard (403) before the route, and would name nobody.
    for origin in ("https://evil.example", "null", ""):
        request = Request({"type": "http", "headers": [(b"origin", origin.encode())]})
        assert await origin_guard.console_of(request, get_settings()) == CONSOLE, origin


# ───────────────────────── who may ask ─────────────────────────


async def test_the_matrix_of_a_persons_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    """The owner, for each version; a reader, for the published one; nobody else, administrators included."""
    await an_organisation("acme")
    owner, reader = await people(OWNER), await people(READER)
    boss = await people("boss@northwind.dev", org_role="org_admin")
    stranger = await people("stranger@acme.dev", org_role="org_admin", org="acme")
    head = await a_page(page_store)
    await _share(owner, head, READER)
    assert await _write_again(page_store) == 2

    codes = {
        name: [(await ask(person, head, version)).status_code for version in (1, 2, 3)]
        for name, person in {"owner": owner, "reader": reader, "boss": boss, "stranger": stranger}.items()
    }
    assert codes == {
        "owner": [200, 200, 404],
        "reader": [200, 404, 404],
        "boss": [404, 404, 404],
        "stranger": [404, 404, 404],
    }
    async with another_browser(client) as nobody:
        assert (await ask(nobody, head)).status_code == 401
    assert (await opened(client, token_of(await ask(reader, head)))).content == as_served(PAGE)


async def _write_again(page_store: FakeObjectStore) -> int:
    _, version = await _write(
        page_store, OWNER, ORIGIN, "sales", type_="html", data=PAGE + b"<!-- 2 -->", provenance=CLEAN
    )
    return version


async def test_the_matrix_of_a_runs_page(
    client: AsyncClient, admin: str, project: dict[str, Any], people: Enter, page_store: FakeObjectStore
) -> None:
    """Whoever reads the project's work items; nobody else."""
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    await a_runs_output(page_store, project, item, name="flow", type_="mermaid", data=DIAGRAM)
    member = await people(READER, org_role=None, projects={project["slug"]: "viewer"})
    outsider = await people(OWNER, org_role=None)
    # A member of the organisation and of no project: 403, or 404 where the database hides the project.
    for person, expected in ((client, {200}), (member, {200}), (outsider, {403, 404})):
        read = await person.get(f"{API}/work-items/{item['id']}/artifacts/dashboard")
        assert read.status_code in expected
        assert (await ask_item(person, item["id"])).status_code == read.status_code
    async with another_browser(client) as nobody:
        assert (await ask_item(nobody, item["id"])).status_code == 401
    for ref in ("absent", "dashboard@2"):
        assert (await ask_item(member, item["id"], ref)).status_code == 404, ref
    assert (await opened(client, token_of(await ask_item(member, item["id"])))).content == as_served(PAGE)
    drawn = await opened(client, token_of(await ask_item(member, item["id"], "flow@1")))
    assert "A[Order] --\\u003e B[Invoice]" in drawn.text


async def test_an_api_token_gets_no_address(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    """It reads the artifact; it has no browser session to bind an address to."""
    head = await a_page(page_store, "admin@northwind.dev")
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    made = await client.post(f"{API}/me/tokens", json={"name": "ci", "expires_in_days": 1})
    bearer = {"Authorization": f"Bearer {made.json()['token']}"}
    async with another_browser(client) as script:
        assert (await script.get(f"{API}/artifacts/{head}", headers=bearer)).status_code == 200
        for refused in (await ask(script, head, **bearer), await ask_item(script, item["id"], **bearer)):
            assert (refused.status_code, refused.json()["code"]) == (403, "no_browser_session")


# ───────────────────────── what does not run, and why ─────────────────────────


@pytest.mark.parametrize(
    ("written", "code"),
    [
        ({"restricted": True}, "restricted"),
        ({"restricted": True, "provenance": None}, "restricted"),
        ({"provenance": None}, "provenance_unknown"),
        ({"provenance": {}}, "provenance_unknown"),
        ({"provenance": {**CLEAN, "truncated": True}}, "provenance_unknown"),
        ({"provenance": {"sources": [], "tainted": False}}, "provenance_unknown"),
        ({"provenance": {"sources": [], "truncated": False}}, "provenance_unknown"),
        ({"provenance": {**CLEAN, "tainted": "no"}}, "provenance_unknown"),
        ({"provenance": {**CLEAN, "sources": None}}, "provenance_unknown"),
        ({"provenance": {**CLEAN, "sources": ["web"]}}, "provenance_unknown"),
        ({"provenance": {**CLEAN, "tainted": True}}, "tainted"),
        ({"provenance": {**CLEAN, "tainted": True, "truncated": True}}, "tainted"),
        ({"provenance": {**CLEAN, "sources": [FILE]}}, "tainted"),
        ({"provenance": {**CLEAN, "sources": [{**WEB, "restricted": True}]}}, "restricted"),
        ({"provenance": {**CLEAN, "sources": [{"kind": "web"}]}}, "restricted"),
        ({"provenance": {**CLEAN, "sources": [WEB]}}, "sourced"),
        # Sources and any other reason: the other reason, never inert (ADR 0338 §5).
        ({"restricted": True, "provenance": {**CLEAN, "sources": [WEB]}}, "restricted"),
        ({"provenance": {**CLEAN, "sources": [WEB], "tainted": True}}, "tainted"),
        ({"provenance": {**CLEAN, "sources": [WEB, FILE]}}, "tainted"),
        ({"provenance": {**CLEAN, "sources": [WEB], "truncated": True}}, "provenance_unknown"),
        ({}, None),
        ({"type_": "svg", "data": b"<svg xmlns='http://www.w3.org/2000/svg'/>"}, "not_a_page"),
    ],
)
@pytest.mark.parametrize("type_", ["html", "mermaid"])
async def test_what_a_persons_revision_records_decides(
    people: Enter, page_store: FakeObjectStore, written: dict[str, Any], code: str | None, type_: str
) -> None:
    """Fail closed (point 2): under the default, a revision runs when its provenance proves that the
    discussion had read nothing, and one that records nothing (written before S95-05) does not. Where the
    organisation chose `all`, a source no longer stops it, and every other reason still does."""
    owner = await people(OWNER)
    data = PAGE if type_ == "html" else DIAGRAM
    head = await a_page(page_store, **{"type_": type_, "data": data, **written})
    # A page refused only for its sources opens inert (ADR 0338 §5); a diagram, drawn by a script, does not.
    inert = code == "sourced" and type_ == "html"
    # So does its owner's own page made after a file was read, whatever the setting (ADR 0374).
    made = written.get("provenance") or {}
    own_file = type_ == "html" and code == "tainted" and made.get("tainted") is True and not made["truncated"]
    for setting, expected in (
        (None, None if inert or own_file else code),
        ("not_sourced", None if inert or own_file else code),
        ("all", None if code == "sourced" or own_file else code),
    ):
        await pages_run(setting)
        asked = await ask(owner, head)
        if expected is None:
            token_of(asked)
            assert asked.json()["inert"] is (own_file or (inert and setting != "all")), setting
            continue
        status = artifact_pages.REFUSALS[expected][0]
        assert (asked.status_code, asked.json().get("code")) == (status, expected), asked.text
        assert asked.json()["detail"] == artifact_pages.REFUSALS[expected][1]


@pytest.mark.parametrize("kind", ["connector", "knowledge", "web", "platform", "anything"])
async def test_every_source_outside_the_discussion_stops_a_pages_scripts_until_an_administrator_chooses_it(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, kind: str
) -> None:
    """A page that runs can send out what it shows, whatever the web tools may do in the discussion: so the
    default runs no script of one that holds what the discussion read, and shows it inert (ADR 0338 §5).
    Asked again at each opening, every way."""
    owner = await people(OWNER)
    read = {"kind": kind, "ref": {"id": "x"}, "label": "Mail", "restricted": False}
    head = await a_page(page_store, provenance={**CLEAN, "sources": [read]})
    shown = await ask(owner, head)
    assert shown.json()["inert"] is True
    token = token_of(shown)
    await _shown_inert(client, token)
    await pages_run("all")
    await _running(client, token)
    assert (await ask(owner, head)).json()["inert"] is False
    await pages_run("not_sourced")
    await _shown_inert(client, token)
    await pages_run("off")
    await _refused(client, token)
    assert (await ask(owner, head)).json()["code"] == "pages_off"


async def test_an_output_of_a_run_counts_as_made_from_a_source(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    """Nothing says what a step read, so only `all` runs the scripts of what it left; the default shows it
    inert (ADR 0338 §5), and a diagram it left stays its source."""
    item = await _work_item(client, project)
    await a_runs_output(page_store, project, item)
    await a_runs_output(page_store, project, item, name="flow", type_="mermaid", data=DIAGRAM)
    from tranibor_api.db.models import ArtifactRecord

    for recorded in (CLEAN, None):  # even a record that would say "no source" is not believed of a step
        await _change(ArtifactRecord, ArtifactRecord.work_item_id == item["id"], provenance=recorded)
        shown = await ask_item(client, item["id"])
        assert shown.json()["inert"] is True, recorded
        await _shown_inert(client, token_of(shown))
        refused = await ask_item(client, item["id"], "flow@1")
        assert (refused.status_code, refused.json()["code"]) == (403, "sourced"), recorded
    await pages_run("all")
    token = token_of(await ask_item(client, item["id"]))
    await _running(client, token)
    await pages_run("not_sourced")
    await _shown_inert(client, token)


async def test_only_its_sources_open_a_page_inert_and_every_other_reason_still_refuses_it(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    page_store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Under the default (`not_sourced`), a run's page is shown inert (ADR 0338 §5); a restricted work item, a
    file handed to it and the size limit still refuse it, at the address and at an address already given."""
    from tranibor_api.db.models import ArtifactRecord, WorkItem

    item = await _work_item(client, project)
    await a_runs_output(page_store, project, item)
    shown = await ask_item(client, item["id"])
    assert shown.json()["inert"] is True
    token = token_of(shown)
    await _shown_inert(client, token)

    await _change(ArtifactRecord, ArtifactRecord.work_item_id == item["id"], run_id="person:u1")
    handed = await ask_item(client, item["id"])
    assert (handed.status_code, handed.json()["code"]) == (403, "handed_file")
    await _refused(client, token)
    await _change(ArtifactRecord, ArtifactRecord.work_item_id == item["id"], run_id="run-pages")
    await _shown_inert(client, token)

    monkeypatch.setattr(person_artifacts, "MAX_PAGE_BYTES", len(PAGE) - 1)
    heavy = await ask_item(client, item["id"])
    assert (heavy.status_code, heavy.json()["code"]) == (422, "too_large")
    await _refused(client, token)
    monkeypatch.undo()
    await _shown_inert(client, token)

    await _change(WorkItem, WorkItem.id == item["id"], restricted_knowledge=["salaries"])
    marked = await ask_item(client, item["id"])
    assert (marked.status_code, marked.json()["code"]) == (403, "restricted")
    await _refused(client, token)


def test_an_inert_page_is_served_with_nothing_the_browser_fetches_by_itself() -> None:
    """The policy of an inert page does not govern a `<link>` hint (ADR 0374), so none is served."""
    from tranibor_api.content.hints import without_hints

    written = (
        "\ufeff<head><LINK rel=preconnect href='https://a.example'><Link rel=dns-prefetch href=//b.example>"
        "<meta HTTP-EQUIV=x-dns-prefetch-control content=on><iframe SrcDoc='&lt;link&gt;'></iframe>"
        "<style>td{color:red}</style><p>Totals</p>"
    ).encode()
    served = without_hints(written).decode()
    lowered = served.lower()
    assert "<link" not in lowered and "\ufeff" not in served
    assert lowered.count("x-http-equiv") == 1 and lowered.count("x-srcdoc") == 1
    assert "<style>td{color:red}</style><p>Totals</p>" in served


def test_the_rule_of_an_inert_page() -> None:
    """`inert` (ADR 0338 §5): an `html` page whose one reason is `sourced`. `refusal` says it last, so the
    size limit is asked before it (`test_only_its_sources_open_a_page_inert_and_every_other_reason_...`)."""
    from tranibor_api.db.models import ArtifactRecord

    def row(type_: str = "html") -> ArtifactRecord:
        return ArtifactRecord(name="p", version=1, type=type_, size=len(PAGE))

    assert artifact_pages.inert(row(), artifact_pages.SOURCED)
    assert not artifact_pages.inert(row(), None)
    assert not artifact_pages.inert(row("mermaid"), artifact_pages.SOURCED)
    others = set(artifact_pages.REFUSALS) - {artifact_pages.SOURCED}
    assert not any(artifact_pages.inert(row(), code) for code in others)


async def test_markdown_is_not_a_page(people: Enter, page_store: FakeObjectStore) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store, type_="markdown", data=None, content="# Plan", layout="document")
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (422, "not_a_page")


async def test_a_deployment_without_a_content_host_gives_no_address(
    people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store)
    monkeypatch.setenv("TRANIBOR_CONTENT_ORIGIN", "")
    reset_settings_cache()
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (409, "no_content_origin")


async def test_bytes_that_changed_or_are_gone_get_no_address(
    people: Enter, page_store: FakeObjectStore
) -> None:
    owner = await people(OWNER)
    head = await a_page(page_store)
    (row,) = await _revisions(head)
    page_store.tamper(row.storage_key, PAGE + b"<script>changed()</script>")
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (409, "altered")
    page_store.forget(row.storage_key)
    assert (await ask(owner, head)).json()["code"] == "altered"


async def test_a_page_is_at_most_two_mebibytes(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    people: Enter,
    page_store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One of a person is not written past it; one a run left is a download."""
    heavy = PAGE + b" " * person_artifacts.MAX_PAGE_BYTES
    with pytest.raises(person_artifacts.ArtifactRefusedError, match="at most 2 MiB"):
        await people(OWNER)
        await a_page(page_store, data=heavy)
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item, data=heavy)
    refused = await ask_item(client, item["id"])
    assert (refused.status_code, refused.json()["code"]) == (422, "too_large")


async def test_a_restricted_work_item_and_a_file_handed_to_it_do_not_run(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRecord, WorkItem

    item = await _work_item(client, project)
    other = await _work_item(client, project)  # a file handed to another ticket says nothing of this one
    await a_runs_output(page_store, project, other)
    await _change(ArtifactRecord, ArtifactRecord.work_item_id == other["id"], run_id="person:u1")
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    token = token_of(await ask_item(client, item["id"]))
    assert (await opened(client, token)).status_code == 200
    for producer in ("person:u1", "a2a:t1"):
        await _change(ArtifactRecord, ArtifactRecord.work_item_id == item["id"], run_id=producer)
        handed = await ask_item(client, item["id"])
        assert (handed.status_code, handed.json()["code"]) == (403, "handed_file"), producer
        await _refused(client, token)
    await _change(ArtifactRecord, ArtifactRecord.work_item_id == item["id"], run_id="run-pages")
    assert (await opened(client, token)).status_code == 200, "the same address, once it is an output again"
    # A step writes a handed file back: another name, a run as its producer, and the bytes of the file.
    await a_runs_output(page_store, project, item, name="brief", type_="markdown", data=b"# Brief")
    brief = (ArtifactRecord.work_item_id == item["id"]) & (ArtifactRecord.name == "brief")
    for producer in ("person:u1", "a2a:t1"):
        await _change(ArtifactRecord, brief, run_id=producer)
        copied = await ask_item(client, item["id"])
        assert (copied.status_code, copied.json()["code"]) == (403, "handed_file"), producer
        await _refused(client, token)
    await _change(ArtifactRecord, brief, run_id="run-pages")
    assert (await opened(client, token)).status_code == 200
    await _change(WorkItem, WorkItem.id == item["id"], restricted_knowledge=["salaries"])
    marked = await ask_item(client, item["id"])
    assert (marked.status_code, marked.json()["code"]) == (403, "restricted"), "its reader still reads it"
    await _refused(client, token)


async def test_a_file_handed_to_a_parent_closes_its_childrens_pages(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    """A fan-out child's title and fields come from what the parent's steps wrote, which may be the file."""
    from tranibor_api.db.models import ArtifactRecord, WorkItem

    grandparent, parent, child = [await _work_item(client, project) for _ in range(3)]
    for younger, elder in ((child, parent), (parent, grandparent)):
        started = f"work_item:{elder['tracker_key']}"
        await _change(WorkItem, WorkItem.id == younger["id"], initiated_by=started)
    await pages_run("all")
    await a_runs_output(page_store, project, child)
    token = token_of(await ask_item(client, child["id"]))
    assert (await opened(client, token)).status_code == 200
    await a_runs_output(page_store, project, grandparent, name="brief", type_="markdown", data=b"# Brief")
    await _change(ArtifactRecord, ArtifactRecord.work_item_id == grandparent["id"], run_id="person:u1")
    handed = await ask_item(client, child["id"])
    assert (handed.status_code, handed.json()["code"]) == (403, "handed_file")
    await _refused(client, token)
    # One that goes round, or is too deep to be followed, does not run either.
    await _change(ArtifactRecord, ArtifactRecord.work_item_id == grandparent["id"], run_id="run-pages")
    await _change(
        WorkItem, WorkItem.id == grandparent["id"], initiated_by=f"work_item:{child['tracker_key']}"
    )
    assert (await ask_item(client, child["id"])).json()["code"] == "handed_file"


async def test_the_copy_of_a_runs_page_runs_where_the_output_would(
    client: AsyncClient, people: Enter, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    """Sharing an output of a ticket (S95-11) makes no page run that did not: the copy counts as made from a
    source, and a file handed to the ticket, before or after, closes it, for its owner and for its reader."""
    from tranibor_api.db.models import ArtifactRecord, WorkItem

    owner, reader = await people(OWNER), await people(READER)
    item = await _work_item(client, project)
    await a_runs_output(page_store, project, item)
    _, reader_id = await _ids(READER)
    made = await owner.post(
        f"{API}/work-items/{item['id']}/artifacts/dashboard/share",
        json={"subject_type": "user", "subject": reader_id},
    )
    assert made.status_code == 201, made.text
    head = str(made.json()["artifact"]["id"])
    sourced = await ask(owner, head)
    assert sourced.json()["inert"] is True
    await _shown_inert(client, token_of(sourced))
    await pages_run("all")
    held = [token_of(await ask(who, head)) for who in (owner, reader)]
    for token in held:
        assert (await opened(client, token)).content == as_served(PAGE)

    await a_runs_output(page_store, project, item, name="brief", type_="markdown", data=b"# Brief")
    brief = (ArtifactRecord.work_item_id == item["id"]) & (ArtifactRecord.name == "brief")
    for producer in ("person:u1", "a2a:t1"):
        await _change(ArtifactRecord, brief, run_id=producer)
        for who, token in zip((owner, reader), held, strict=True):
            handed = await ask(who, head)
            assert (handed.status_code, handed.json()["code"]) == (403, "tainted"), producer
            assert "work item" not in handed.text, "a reader is told nothing of the ticket"
            await _refused(client, token)
    await _change(ArtifactRecord, brief, run_id="run-pages")
    assert (await opened(client, held[0])).status_code == 200, "the same address, once it is an output again"

    await _change(WorkItem, WorkItem.id == item["id"], restricted_knowledge=["salaries"])
    marked = await ask(owner, head)
    assert (marked.status_code, marked.json()["code"]) == (403, "restricted"), "its owner still reads it"
    assert (await ask(reader, head)).status_code == 404
    for token in held:
        await _refused(client, token)


# ───────────────────────── asked again when the address is opened ─────────────────────────


async def _of(head: str, **values: Any) -> None:
    from tranibor_api.db.models import ArtifactRecord

    await _change(ArtifactRecord, ArtifactRecord.head_id == head, **values)


async def _ended(browser: AsyncClient) -> None:
    assert (await browser.post(f"{API}/auth/logout")).status_code == 204


async def _expired() -> None:
    from tranibor_api.db.models import UserSession

    await _change(
        UserSession, UserSession.id.is_not(None), expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )


async def _erased(owner: AsyncClient, head: str) -> None:
    assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204


Act = Callable[[AsyncClient, AsyncClient, str, str, FakeObjectStore], Awaitable[Any]]

#: What closes an address already given, from the owner's or the platform's side: (owner, reader, head, grant,
#: store). Each leaves everything else as it was.
CLOSES: dict[str, Act] = {
    "the reader signed out": lambda owner, reader, head, grant, store: _ended(reader),
    "the session expired": lambda *_: _expired(),
    "the reader left the organisation": lambda *_: shape(READER, None, {}, "northwind"),
    "the owner unshared it": lambda owner, reader, head, grant, store: owner.delete(
        f"{API}/artifacts/{head}/grants/{grant}"
    ),
    "the owner published another version": lambda owner, reader, head, grant, store: owner.post(
        f"{API}/artifacts/{head}/publish", json={"version": 2}
    ),
    "the owner erased it": lambda owner, reader, head, grant, store: _erased(owner, head),
    "the revision is restricted": lambda o, r, head, g, s: _of(head, restricted=True),
    "its provenance is tainted": lambda o, r, head, g, s: _of(head, provenance={**CLEAN, "tainted": True}),
    "its provenance is lost": lambda o, r, head, g, s: _of(head, provenance=None),
    "its type changed": lambda o, r, head, g, s: _of(head, type="svg"),
    "the organisation turned pages off": lambda *_: pages_run("off"),
    "the setting is not a value it knows": lambda *_: pages_run("anything"),
}


@pytest.mark.parametrize("what", sorted(CLOSES))
async def test_what_let_the_address_be_made_is_asked_again(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, what: str
) -> None:
    owner, reader = await people(OWNER), await people(READER)
    head = await a_page(page_store)
    grant = await _share(owner, head, READER)
    assert await _write_again(page_store) == 2
    token = token_of(await ask(reader, head))
    assert [(await opened(client, token, part)).status_code for part in ("s", "p")] == [200, 200]
    done = await CLOSES[what](owner, reader, head, grant, page_store)
    assert done is None or done.status_code < 300, done.text
    await _refused(client, token)


async def test_the_address_ends_after_five_minutes(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 290)
    assert (await opened(client, token)).status_code == 200, "opened again within its five minutes"
    monkeypatch.setattr(time, "time", lambda: now + 301)
    await _refused(client, token)


async def test_bytes_changed_behind_the_platform_are_not_served(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    """Both ways: the object is not the row's any more, and the row is not the address's any more."""
    from tranibor_contracts import artifact_digest

    owner = await people(OWNER)
    head = await a_page(page_store)
    token = token_of(await ask(owner, head))
    (row,) = await _revisions(head)
    changed = PAGE + b"<script>changed()</script>"
    page_store.tamper(row.storage_key, changed)
    await _refused(client, token)
    await _of(head, digest=artifact_digest(changed))
    assert (await opened(client, token_of(await ask(owner, head)))).content == as_served(changed)
    await _refused(client, token)


async def test_an_address_of_a_runs_page_ends_with_the_right_to_read_it(
    client: AsyncClient, admin: str, project: dict[str, Any], people: Enter, page_store: FakeObjectStore
) -> None:
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    member = await people(READER, org_role=None, projects={project["slug"]: "viewer"})
    token = token_of(await ask_item(member, item["id"]))
    assert (await opened(client, token)).content == as_served(PAGE)
    await pages_run("off")
    await _refused(client, token)
    await pages_run("all")
    assert (await opened(client, token)).status_code == 200
    await shape(READER, None, {}, "northwind")
    await _refused(client, token)


async def test_a_later_version_does_not_change_what_an_address_opens(
    client: AsyncClient, admin: str, project: dict[str, Any], page_store: FakeObjectStore
) -> None:
    """Asked by the name alone, it is for the version the name meant then."""
    item = await _work_item(client, project)
    await pages_run("all")
    await a_runs_output(page_store, project, item)
    token = token_of(await ask_item(client, item["id"], "dashboard"))
    await a_runs_output(page_store, project, item, data=PAGE + b"<!-- 2 -->")
    assert (await opened(client, token)).content == as_served(PAGE)
    assert (await opened(client, token_of(await ask_item(client, item["id"])))).content != PAGE


# ───────────────────────── the request, and the token ─────────────────────────


@pytest.mark.parametrize("dest", [None, "document", "script", "empty", "embed", "object", "frame", "IFRAME"])
async def test_only_a_frame_opens_a_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, dest: str | None
) -> None:
    """The address typed, followed, fetched or opened in a tab: the same refusal, with a live token."""
    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    sent = {"Host": CONTENT} | ({} if dest is None else {"Sec-Fetch-Dest": dest})
    for part in ("s", "p"):
        answer = await owner.get(f"/{part}/{token}", headers=sent)
        assert (answer.status_code, answer.content) == (404, policy.REFUSAL), part
        assert answer.headers["content-security-policy"].startswith("sandbox; default-src 'none'")


async def test_only_the_token_of_an_address_opens_a_page(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session's cookie, a value signed for something else, one sealed elsewhere or for something else and
    one that was touched open nothing; and an address is no session."""
    from dataclasses import asdict

    from tranibor_api.security import sign_session

    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    settings = get_settings()
    page = tokens.read(token, settings)
    assert page is not None and (await opened(client, token)).status_code == 200
    claims = {**asdict(page), "exp": int(time.time()) + 300}
    cookie = owner.cookies["tranibor_session"]
    with monkeypatch.context() as patch:
        patch.setattr(tokens, "PURPOSE", b"tranibor/something-else")
        for_something_else = tokens.mint(page, settings)[0]
    incomplete = tokens._sealed({k: v for k, v in claims.items() if k != "digest"}, settings)
    assert tokens.read(incomplete, settings) is None
    foreign = [
        cookie,
        sign_session(claims, settings),
        sign_session(claims, settings, purpose="embed-frame"),
        for_something_else,
        incomplete,
        tokens._sealed({k: v for k, v in claims.items() if k != "exp"}, settings),
        *(
            token[:at] + ("A" if token[at] != "A" else "B") + token[at + 1 :]
            for at in (0, 20, len(token) - 2)
        ),
        *(token[:-1], token[:8], f"{token}A", f"{token[:30]}.{token[30:]}", "A"),
    ]
    assert tokens.read(tokens._sealed(claims, settings), settings) == page, (
        "what the others lack is the reason"
    )
    for other in foreign:
        await _refused(client, other)
    async with another_browser(client) as thief:
        thief.cookies.set("tranibor_session", token)
        assert (await thief.get(f"{API}/me")).status_code == 401
        bearer = {"Authorization": f"Bearer {token}"}
        assert (await thief.get(f"{API}/me", headers=bearer)).status_code == 401
    elsewhere = "another-installation-0123456789-0123456789"  # gitleaks:allow
    monkeypatch.setenv("TRANIBOR_SESSION_SECRET", elsewhere)
    reset_settings_cache()
    await _refused(client, token)


def _says_nothing_readable(token: str, claims: dict[str, Any]) -> None:
    """Neither the token nor the bytes it encodes carry a claim's value, nor its key as the JSON writes it.

    A key is searched quoted, as the sealed JSON writes it: a bare `exp` turns up by chance in the base64 of
    random bytes (the nonce), which says nothing about what is sealed (#3313).
    """
    import base64

    raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    with pytest.raises(ValueError):  # not JSON: sealed
        json.loads(raw)
    for value in (v for v in claims.values() if isinstance(v, str) and v):
        assert value not in token and value.encode() not in raw, value
    for key in claims:
        written = json.dumps(key)
        assert written not in token and written.encode() not in raw, key


async def test_an_address_tells_the_page_nothing_about_who_reads_it(
    people: Enter, page_store: FakeObjectStore
) -> None:
    """The page reads its own address: no part of it decodes to the person, their session, the artifact or the
    console, and two addresses for the same page share nothing."""
    owner = await people(OWNER)
    org_id, user_id = await _ids(OWNER)
    head = await a_page(page_store)
    first, second = token_of(await ask(owner, head)), token_of(await ask(owner, head))
    page = tokens.read(first, get_settings())
    assert page is not None and page.user_id == user_id and page.holder_id == head
    claims = {**asdict(page), "exp": 1, "org_id": org_id}
    assert {"user_id", "session_id", "exp"} <= claims.keys() and CONSOLE in claims.values()
    _says_nothing_readable(first, claims)
    assert first[:12] != second[:12] and first[-24:] != second[-24:]


async def test_a_token_whose_encoding_happens_to_spell_a_claim_name_still_tells_nothing(
    people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The nonce is random: one whose base64 reads `exp` made the substring check fail about 1 time in 50."""
    import base64

    nonce = base64.urlsafe_b64decode("MexpjGMexpjGAAAA")
    real = os.urandom
    monkeypatch.setattr(tokens.os, "urandom", lambda size: nonce if size == len(nonce) else real(size))
    owner = await people(OWNER)
    head = await a_page(page_store)
    token = token_of(await ask(owner, head))
    assert "exp" in token  # what the old check tripped on
    page = tokens.read(token, get_settings())
    assert page is not None
    _says_nothing_readable(token, {**asdict(page), "exp": 1})


async def test_the_previous_session_secret_still_opens_what_it_sealed(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rotation closes no page before its five minutes, as it ends no session. An empty one opens none."""
    from dataclasses import replace

    owner = await people(OWNER)
    token = token_of(await ask(owner, await a_page(page_store)))
    settings = get_settings()
    page = tokens.read(token, settings)
    assert page is not None
    rotated = settings.model_copy(
        update={"session_secret": "rotated-" * 8, "session_secret_previous": settings.session_secret}
    )
    assert tokens.read(token, rotated) == page
    assert tokens.read(token, rotated.model_copy(update={"session_secret_previous": ""})) is None
    empty = settings.model_copy(update={"session_secret": ""})
    assert tokens.read(tokens.mint(replace(page, version=2), empty)[0], settings) is None


async def test_a_session_asks_for_so_many_addresses_and_opens_so_many_pages_in_a_minute(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A page that loads itself again and again, or a console that asks in a loop: bounded for the session,
    and for nobody else's. A refusal counts for nothing."""
    from tranibor_api.rate_limit import RateLimiter

    monkeypatch.setattr(artifact_pages, "ASKED", RateLimiter(3))
    monkeypatch.setattr(artifact_pages, "OPENED", RateLimiter(4))
    owner, other = await people(OWNER), await people(READER)
    head, theirs = await a_page(page_store), await a_page(page_store, READER)
    assert await a_page(page_store, data=PAGE + b"<!-- 2 -->", provenance=None) == head
    assert {(await ask(owner, head, 2)).status_code for _ in range(4)} == {403}
    tokens_given = [token_of(await ask(owner, theirs_or_mine)) for theirs_or_mine in (head, head, head)]
    refused = await ask(owner, head)
    assert (refused.status_code, refused.json()["code"]) == (429, "too_many")
    assert 1 <= int(refused.headers["retry-after"]) <= 61
    opened_so = [(await opened(client, token)).status_code for token in [*tokens_given, *tokens_given]]
    assert opened_so == [200, 200, 200, 200, 404, 404], "counted for the session, whichever address"
    assert (await opened(client, token_of(await ask(other, theirs)))).status_code == 200


def test_the_limits_are_the_records() -> None:
    assert (artifact_pages.ASKED.per_minute, artifact_pages.OPENED.per_minute) == (30, 120)


async def test_opening_a_page_says_nothing_to_a_log_and_is_not_a_first_read(
    client: AsyncClient, people: Enter, page_store: FakeObjectStore
) -> None:
    """A reader's first read is noted when they read the artifact, not again when its frame loads."""
    import structlog
    from tranibor_api.db.models import ArtifactRead

    from .kits.person_artifacts import _rows

    owner, reader = await people(OWNER), await people(READER)
    head = await a_page(page_store)
    await _share(owner, head, READER)
    token = token_of(await ask(reader, head))
    noted = len(await _rows(ArtifactRead))
    with structlog.testing.capture_logs() as logs:
        assert (await opened(client, token)).status_code == 200
    assert token not in json.dumps(logs, default=str)
    assert len(await _rows(ArtifactRead)) == noted


async def test_the_token_of_an_address_is_written_nowhere_by_the_platform(
    client: AsyncClient,
    people: Enter,
    page_store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Written alone, without its `/s/`, nothing cuts it from a log (ADR 0301, finding 8): so no line, no
    traceback, no audit row and no metric holds it, when the address is given, opened, refused, and when
    opening it fails in a way nobody foresaw."""
    from tranibor_api.db.models import AuditLog
    from tranibor_api.logging import configure_logging
    from tranibor_api.metrics import http_requests

    from .kits.person_artifacts import _rows

    def broken() -> Any:
        raise RuntimeError("the store fell over")

    owner = await people(OWNER)
    head = await a_page(page_store)
    configure_logging("DEBUG", json_logs=True)
    caplog.set_level(logging.DEBUG)
    capsys.readouterr()
    token = token_of(await ask(owner, head))
    for part in ("s", "p"):
        assert (await opened(client, token, part)).status_code == 200
    await _refused(client, f"{token}x")
    with monkeypatch.context() as patch:
        patch.setattr(artifact_pages, "object_store", broken)
        await _refused(client, token)
        with pytest.raises(RuntimeError) as failed:
            await artifact_pages.resolve(token)
    await pages_run("off")
    await _refused(client, token)

    printed = capsys.readouterr().out
    assert "content.page_failed" in printed and "the store fell over" in printed
    # The test's own HTTP client logs what it asks; the platform's loggers are the others.
    lines = [
        entry.getMessage() for entry in caplog.records if not entry.name.startswith(("httpx", "httpcore"))
    ]
    audited = [json.dumps(row.payload, default=str) for row in await _rows(AuditLog)]
    measured = [str(sample.labels) for metric in http_requests.collect() for sample in metric.samples]
    assert any("content:/p/{token}" in labels for labels in measured)
    written = "\n".join([printed, str(failed.value), repr(failed.value), *lines, *audited, *measured])
    assert token not in written


# ───────────────────────── its source, and no Office file ─────────────────────────


@pytest.mark.parametrize(("type_", "data", "ext"), [("html", PAGE, "html"), ("mermaid", DIAGRAM, "mmd")])
async def test_the_export_of_a_page_is_its_source(
    people: Enter, page_store: FakeObjectStore, type_: str, data: bytes, ext: str
) -> None:
    owner = await people(OWNER)
    layout = "page" if type_ == "html" else "diagram"
    head = await a_page(page_store, type_=type_, data=data, layout=layout)
    path = f"{API}/artifacts/{head}/versions/1/export"
    for query in ("", "?format=md"):
        source = await owner.get(f"{path}{query}")
        assert (source.status_code, source.content) == (200, data)
        assert source.headers["content-type"] == "text/plain; charset=utf-8", "never a page of this origin"
        assert source.headers["content-disposition"] == f"attachment; filename*=UTF-8''Sales.{ext}"
        assert source.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in source.headers["content-security-policy"]
    for office in ("pptx", "docx", "xlsx"):
        refused = await owner.get(f"{path}?format={office}")
        assert refused.status_code == 422
        assert "its only export is its source" in refused.json()["detail"]
