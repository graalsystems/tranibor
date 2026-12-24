# SPDX-License-Identifier: Apache-2.0
"""A person holds artifacts (S95-02, ADR 0295 §2, §3, §6 and §8).

A head names the output, its revisions are rows of `artifacts` recorded by the rules of ADR 0049: the plain
sha256 recomputed on every read, a version per distinct content, a file's bytes in the object store under the
person. Only its owner reads it: another member and an administrator get 404 everywhere, and every route
asks the one function. It is erased with the discussion that wrote it, bytes first, unless it was kept.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_core import utcnow

from .egress_support import as_person
from .kits.artifact_pages import a_page
from .kits.conversations import ME, _open
from .kits.person_artifacts import DECK, _digest, _ids, _revisions, _rows, _write
from .kits.shared_outputs import a_ticket, output
from .test_agent_sessions import _agent

API = "/api/v1"
PLAN = "# Launch plan\n\nShip on the first Tuesday of March.\n"
PLAN_2 = "# Launch plan\n\nShip on the second Tuesday of March.\n"
DECK_2 = b"PK\x03\x04" + b"more slides" * 50
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
DEV = "dev@northwind.dev"
SANDBOX = "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; frame-ancestors 'none'"


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


async def _erasures() -> list[Any]:
    from tranibor_api.db.models import AuditLog

    return await _rows(AuditLog, action="artifact.erase")


# ───────────────────────── read back by its owner ─────────────────────────


async def test_a_revision_is_read_back_by_its_owner_with_the_plain_sha256_of_its_bytes(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    org_id, user_id = await _ids(admin)
    plan, _ = await _write(store, admin, "conv-1", content=PLAN, layout="document", title="Launch plan")
    deck, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK, layout="slides")

    listed = (await client.get(f"{API}/me/artifacts")).json()
    assert [(a["name"], a["layout"], a["version"], a["type"]) for a in listed["items"]] == [
        ("deck", "slides", 1, "pptx"),
        ("plan", "document", 1, "markdown"),
    ], "the last written first"
    assert listed["items"][1]["title"] == "Launch plan" and listed["items"][1]["origin"] == "conv-1"
    assert listed["items"][0]["size"] == len(DECK) and listed["items"][0]["media_type"] == PPTX

    head = (await client.get(f"{API}/artifacts/{plan}")).json()
    assert (head["id"], head["name"], head["version"]) == (plan, "plan", 1)
    (revision,) = head["versions"]["items"]
    assert revision == (await client.get(f"{API}/artifacts/{plan}/versions/1")).json()
    assert (revision["type"], revision["kind"], revision["media_type"]) == (
        "markdown",
        "markdown",
        "text/markdown",
    )
    assert revision["digest"] == _digest(PLAN.encode()) and revision["size"] == len(PLAN.encode())
    assert revision["produced_by"]["run_id"] == "assistant:conv-1"
    assert revision["storage_url"] is None, "an inline value stays in the database"

    served = await client.get(f"{API}/artifacts/{plan}/versions/1/content")
    assert served.status_code == 200 and served.content == PLAN.encode()
    assert _digest(served.content) == revision["digest"] == served.headers["X-Tranibor-Digest"]
    assert served.headers["ETag"] == f'"{revision["digest"]}"'
    assert served.headers["content-type"].startswith("text/markdown")
    assert served.headers["Content-Disposition"] == 'inline; filename="plan.md"'
    assert served.headers["X-Content-Type-Options"] == "nosniff"
    assert served.headers["Content-Security-Policy"] == SANDBOX

    file = (await client.get(f"{API}/artifacts/{deck}/versions/1")).json()
    assert file["digest"] == _digest(DECK) and file["size"] == len(DECK)
    key = f"orgs/{org_id}/people/{user_id}/artifacts/{deck}/{hashlib.sha256(DECK).hexdigest()}"
    assert list(store.objects) == [key], "a file's bytes are in the object store, under the person"
    assert store.objects[key] == (DECK, PPTX)
    (row,) = await _revisions(deck)
    assert (row.storage_key, row.content, row.work_item_id) == (key, None, None)
    download = await client.get(f"{API}/artifacts/{deck}/versions/1/content", params={"download": "true"})
    assert download.content == DECK and _digest(download.content) == file["digest"]
    assert download.headers["Content-Disposition"] == 'attachment; filename="deck.pptx"'
    assert download.headers["Content-Security-Policy"] == SANDBOX

    assert (await client.get(f"{API}/artifacts/{plan}/versions/2")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{plan}/versions/2/content")).status_code == 404
    assert (await client.get(f"{API}/artifacts/nope")).status_code == 404


async def test_bytes_altered_behind_the_platform_are_refused_on_read(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    plan, _ = await _write(store, admin, "conv-1", content=PLAN)
    deck, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    assert (await client.get(f"{API}/artifacts/{deck}/versions/1/content")).status_code == 200

    (key,) = store.objects
    store.tamper(key, DECK + b"!")
    refused = await client.get(f"{API}/artifacts/{deck}/versions/1/content")
    assert refused.status_code == 409 and b"slides" not in refused.content
    assert "no longer matches its digest" in refused.json()["detail"]
    store.forget(key)
    assert (await client.get(f"{API}/artifacts/{deck}/versions/1/content")).status_code == 409

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(ArtifactRecord).where(ArtifactRecord.head_id == plan).values(content=PLAN_2)
        )
    edited = await client.get(f"{API}/artifacts/{plan}/versions/1/content")
    assert edited.status_code == 409 and b"second Tuesday" not in edited.content
    still = (await client.get(f"{API}/artifacts/{plan}/versions/1")).json()
    assert still["digest"] == _digest(PLAN.encode()), "the metadata is still read: only the bytes are refused"


# ───────────────────────── a version is a distinct content ─────────────────────────


async def test_the_same_content_twice_makes_no_new_version_and_a_different_one_makes_the_next(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    plan, first = await _write(store, admin, "conv-1", content=PLAN)
    assert (await _write(store, admin, "conv-1", content=PLAN)) == (plan, first) == (plan, 1)
    assert len(await _revisions(plan)) == 1, "the same content again makes no new version"

    assert (await _write(store, admin, "conv-1", content=PLAN_2)) == (plan, 2)
    one, two = await _revisions(plan)
    assert (one.version, one.content, one.digest) == (1, PLAN, _digest(PLAN.encode())), "a row never changes"
    assert (two.version, two.content, two.digest) == (2, PLAN_2, _digest(PLAN_2.encode()))

    deck, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    assert store.puts == 1
    assert (await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)) == (deck, 1)
    assert store.puts == 1, "the same bytes again are not even sent to the store"
    assert (await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK_2)) == (deck, 2)
    assert store.puts == 2 and len(store.objects) == 2

    newest_first = (await client.get(f"{API}/artifacts/{plan}")).json()["versions"]["items"]
    assert [(v["version"], v["digest"]) for v in newest_first] == [
        (2, _digest(PLAN_2.encode())),
        (1, _digest(PLAN.encode())),
    ]
    for version, text in ((1, PLAN), (2, PLAN_2)):
        served = await client.get(f"{API}/artifacts/{plan}/versions/{version}/content")
        assert served.content == text.encode()

    other, version = await _write(store, admin, "conv-2", content=PLAN)
    assert other != plan and version == 1, "the same name in another discussion is another output"


async def test_the_listing_and_the_versions_are_paged_by_the_server(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    for name in ("a", "b", "c"):
        await _write(store, admin, "conv-1", name, content=f"# {name}\n")
    elsewhere, _ = await _write(store, admin, "conv-2", "d", content="# d\n")
    for text in ("# a\n\ntwo\n", "# a\n\nthree\n"):
        a, _ = await _write(store, admin, "conv-1", "a", content=text)

    first = (await client.get(f"{API}/me/artifacts", params={"limit": 2})).json()
    assert [i["name"] for i in first["items"]] == ["a", "d"] and first["meta"]["has_more"] is True
    rest = (
        await client.get(f"{API}/me/artifacts", params={"limit": 2, "cursor": first["meta"]["next_cursor"]})
    ).json()
    assert [i["name"] for i in rest["items"]] == ["c", "b"] and rest["meta"]["has_more"] is False
    of_one = (await client.get(f"{API}/me/artifacts", params={"conversation": "conv-2"})).json()
    assert [i["id"] for i in of_one["items"]] == [elsewhere]
    assert (await client.get(f"{API}/me/artifacts", params={"conversation": "none"})).json()["items"] == []

    page = (await client.get(f"{API}/artifacts/{a}", params={"limit": 2})).json()
    assert page["version"] == 3 and [v["version"] for v in page["versions"]["items"]] == [3, 2]
    cursor = page["versions"]["meta"]["next_cursor"]
    last = (await client.get(f"{API}/artifacts/{a}", params={"limit": 2, "cursor": cursor})).json()
    assert [v["version"] for v in last["versions"]["items"]] == [1]
    assert last["versions"]["meta"]["has_more"] is False


# ───────────────────────── its owner's alone ─────────────────────────


async def test_another_member_and_an_administrator_get_404_everywhere(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    """`client` is an organisation administrator; the artifact is a contributor's."""
    async with as_person(client, DEV, "contributor") as owner:
        head, _ = await _write(store, DEV, "conv-dev", content=PLAN)
        await _write(store, DEV, "conv-dev", "deck", type_="pptx", data=DECK)
        paths = (
            f"/artifacts/{head}",
            f"/artifacts/{head}/versions/1",
            f"/artifacts/{head}/versions/1/content",
        )
        async with as_person(client, "viewer@northwind.dev", "viewer") as member:
            for person in (client, member):
                for path in paths:
                    refused = await person.get(f"{API}{path}")
                    assert refused.status_code == 404, (path, refused.status_code, refused.text)
                    assert "Launch plan" not in refused.text
                assert (await person.delete(f"{API}/artifacts/{head}")).status_code == 404
                for query in ({}, {"conversation": "conv-dev"}):
                    listing = await person.get(f"{API}/me/artifacts", params=query)
                    assert listing.status_code == 200 and listing.json()["items"] == []
        for path in paths:
            assert (await owner.get(f"{API}{path}")).status_code == 200, "nothing was erased by the refusals"
        assert len((await owner.get(f"{API}/me/artifacts")).json()["items"]) == 2
    assert await _erasures() == []


#: The modules of the application with routes that hold revisions, and read them by their work item only
#: (`tests/architecture/test_person_artifacts_are_read_through_one_function.py` refuses a revision selected
#: there without one).
OF_A_WORK_ITEM = {
    "tranibor_api.a2a.door",
    "tranibor_api.routers.internal",
    "tranibor_api.routers.workitems",
}


def _api_routes(app: Any) -> list[tuple[str, Any]]:
    """(path, route) of every HTTP route the application serves: FastAPI keeps an included router as one
    entry of `app.routes`, its routes under `original_router`."""
    from fastapi.routing import APIRoute

    found: list[tuple[str, Any]] = []

    def walk(routes: Any, prefix: str) -> None:
        for route in routes:
            included = getattr(route, "original_router", None)
            if included is not None:
                walk(included.routes, prefix + (route.include_context.prefix or ""))
            elif isinstance(route, APIRoute):
                found.append((prefix + route.path, route))

    walk(app.routes, "")
    return found


def _routes_of_a_persons_artifact(app: Any) -> list[tuple[str, str]]:
    """(path, method) of every route that may serve a person's artifact: those of the router, and those of
    any module of the application that names the models or the services that hold one, wherever its paths
    are (`/conversations/{id}/artifacts` would be one). A module that names the revisions and reads them by
    their work item says so in `OF_A_WORK_ITEM`."""
    from tranibor_api.db import models
    from tranibor_api.routers import person_artifacts as router
    from tranibor_api.services import artifact_grants, person_artifacts

    holders = [person_artifacts, artifact_grants, models.ArtifactHead, models.ArtifactGrant]
    served = _api_routes(app)
    endpoints = {route.endpoint for _, route in _api_routes(router.router)}
    assert endpoints and endpoints <= {route.endpoint for _, route in served}
    modules = {route.endpoint.__module__ for _, route in served}
    naming: set[str] = set()
    holding_revisions: set[str] = set()
    for name in modules:
        values = list(vars(sys.modules[name]).values())
        if any(value is holder for value in values for holder in holders):
            naming.add(name)
        elif any(value is models.ArtifactRecord for value in values):
            holding_revisions.add(name)
    assert holding_revisions == OF_A_WORK_ITEM, (
        f"a module with routes names the revisions of artifacts: {holding_revisions ^ OF_A_WORK_ITEM}"
    )
    return sorted(
        (path, method)
        for path, route in served
        if route.endpoint in endpoints or route.endpoint.__module__ in naming
        for method in route.methods or ()
        if method not in ("HEAD", "OPTIONS")
    )


@pytest.mark.usefixtures("content_host")
async def test_every_route_asks_the_one_function(
    app: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    store: FakeObjectStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR 0295 §8: with `artifact_access.readable` answering no, the OWNER is answered 404 on every route
    that serves a person's artifact and reads empty listings, their own and what is shared with them. The
    routes are read from the application (`_routes_of_a_persons_artifact`), whatever their path, so one
    added tomorrow that serves a head without asking fails here; the sharing routes (S95-06) are among them.
    `test_person_artifacts_sharing.py` holds the reader's half."""
    from tranibor_api.services import artifact_access

    head, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    # A Markdown revision is what the export route lays out (S95-03): it gets a head of its own.
    plan, _ = await _write(store, admin, "conv-1", "plan", content=PLAN, layout="document")
    # An address is given for a page alone (S95-15), on a deployment that has a content host.
    page = await a_page(store, admin)
    # Something another person shared with the caller: what the shared listing has to ask about.
    async with as_person(client, DEV, "contributor") as other:
        theirs, _ = await _write(store, DEV, "conv-dev", "notes", content=PLAN_2)
        shared = await other.post(f"{API}/artifacts/{theirs}/grants", json={"subject_type": "org"})
        assert shared.status_code == 201, shared.text
    listings = {f"{API}/me/artifacts": 3, f"{API}/me/artifacts/shared": 1}
    # An output of a work item the caller reads: what is shared from one is an artifact of theirs (S95-11).
    ticket = await a_ticket(project)
    await output(ticket)
    share = {"subject_type": "org"}
    bodies = {
        "/grants": share,
        "/publish": {"version": 1},
        "/share": share,
        "/schedule": {"cron": "0 7 * * *"},
        "/recipe/params": {"params": {}},
        "/delegation": {"agree_to": []},
    }
    # S97-11: what the owner of an artifact no make wrote is answered, past the door: no recipe, no schedule.
    past_the_door = {
        ("/again", "POST"): (409, "no_recipe"),
        ("/schedule", "PUT"): (409, "no_recipe"),
        ("/schedule", "GET"): (404, None),
        # S102-05: a recipe's values and a column's options, of an artifact no make wrote.
        ("/recipe/params", "GET"): (409, "no_recipe"),
        ("/recipe/params", "PUT"): (409, "no_recipe"),
        ("/recipe/options", "GET"): (409, "no_recipe"),
        # S102-06: the page of an automation, of an artifact no make wrote.
        ("/recipe", "GET"): (409, "no_recipe"),
        # S102-08: one run of an artifact's recipe, when the work item named is not one of its runs.
        ("/runs/{run_id}", "GET"): (404, None),
        # S102-12: the delegation an automation reads under, of an artifact no make wrote.
        ("/delegation", "GET"): (409, "no_recipe"),
        ("/delegation", "POST"): (409, "no_recipe"),
        # S102-16: the calls a run made, when the work item named is not one of its runs.
        ("/runs/{run_id}/calls", "GET"): (404, None),
        # S102-18: a replay, of an artifact no make wrote.
        ("/replay", "POST"): (409, "no_recipe"),
        # S102-27: a test of the schedule, of an artifact that has none.
        ("/schedule/rehearse", "POST"): (409, "not_scheduled"),
    }

    async def grant_of(artifact: str) -> str:
        """A grant of the caller's artifact, made when it has none: what a route about one grant names,
        and what publishing needs."""
        url = f"{API}/artifacts/{artifact}/grants"
        held = (await client.get(url)).json()["grants"]
        if not held:
            held = (await client.post(url, json={"subject_type": "org"})).json()["grants"]
        return str(held[0]["id"])

    def url_of(path: str, grant: str) -> str:
        served = {"export": plan, "page": page}.get(path.rpartition("/")[2], head)
        if path.startswith(f"{API}/work-items/"):
            served = ticket.id
        return (
            path.replace("{id}", served)
            .replace("{ref}", "report")
            .replace("{version}", "1")
            .replace("{grant_id}", grant)
            .replace("{run_id}", "not-one-of-its-runs")
            # S102-05: the column whose options are asked is named in the query.
            + ("?parameter=mapping&column=kind" if path.endswith("/recipe/options") else "")
        )

    def body_of(path: str, method: str) -> dict[str, Any] | None:
        writes = method in ("POST", "PUT")
        return next((body for end, body in bodies.items() if writes and path.endswith(end)), None)

    routes = _routes_of_a_persons_artifact(app)
    assert len(routes) >= 13, routes
    assert {path for path, _ in routes} >= set(listings), routes
    asked: list[str] = []

    def refuses(principal: Any, asked_head: Any, shared: Any = None) -> None:
        asked.append(asked_head.id)

    for path, method in routes:
        url = url_of(path, await grant_of(head))
        assert "{" not in url, f"a path parameter this test does not know: {path}"
        allowed = await client.request(method, url, json=body_of(path, method))
        answered = next(
            (a for (end, verb), a in past_the_door.items() if path.endswith(end) and verb == method), None
        )
        if answered is not None:
            assert allowed.status_code == answered[0], (method, path, allowed.text)
            assert answered[1] is None or allowed.json()["code"] == answered[1], (method, path, allowed.text)
        else:
            assert allowed.status_code in (200, 201, 204) or method == "DELETE", (method, path, allowed.text)
        if path in listings:
            assert len(allowed.json()["items"]) == listings[path], (path, allowed.text)
        if method == "DELETE":  # erased by the control request: written again for the next route
            head, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    grant = await grant_of(head)
    monkeypatch.setattr(artifact_access, "readable", refuses)
    for path, method in routes:
        before = len(asked)
        refused = await client.request(method, url_of(path, grant), json=body_of(path, method))
        assert len(asked) > before, f"{method} {path} did not ask artifact_access.readable"
        if path in listings:
            assert refused.status_code == 200 and refused.json()["items"] == []
        else:
            assert refused.status_code == 404, (method, path, refused.status_code)
    monkeypatch.undo()
    assert len(await _revisions(head)) == 1 and len(store.objects) == 2, "and nothing was erased"
    assert [g["id"] for g in (await client.get(f"{API}/artifacts/{head}/grants")).json()["grants"]] == [grant]


def test_only_the_owner_reads_whatever_the_role() -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.rbac import Principal
    from tranibor_api.services.artifact_access import readable
    from tranibor_contracts import Role

    head = ArtifactHead(id="h", org_id="o", owner_user_id="ann", origin="c", name="plan")
    assert readable(Principal(user_id="ann", email="ann@t.test"), head)
    administrator = Principal(user_id="bob", email="bob@t.test", org_roles={"northwind": Role.ORG_ADMIN})
    assert not readable(administrator, head)
    assert not readable(Principal(user_id="", email=""), head)


async def test_a_person_who_left_the_organisation_no_longer_reads_what_they_held_there(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    async with as_person(client, DEV, "contributor") as owner:
        head, _ = await _write(store, DEV, "conv-dev", content=PLAN)
        assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 200
        _, user_id = await _ids(DEV)
        async with session_scope(orgs="*") as session:
            await session.execute(delete(Membership).where(Membership.user_id == user_id))
        assert (await owner.get(f"{API}/artifacts/{head}")).status_code == 404
        assert (await owner.get(f"{API}/me/artifacts")).json()["items"] == []


# ───────────────────────── a work item or a head ─────────────────────────


async def test_a_row_of_artifacts_has_a_work_item_or_a_head_never_both_and_never_neither(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    org_id, _ = await _ids(admin)
    head, _ = await _write(store, admin, "conv-1", content=PLAN)
    created = await client.post(
        f"{API}/projects/{project['id']}/work-items", json={"title": "Quarterly review", "start": False}
    )
    assert created.status_code == 201, created.text
    item = created.json()["id"]

    def row(**held: Any) -> Any:
        return ArtifactRecord(
            org_id=org_id,
            name="orphan",
            version=7,
            type="markdown",
            kind="markdown",
            media_type="text/markdown",
            digest=_digest(b"x"),
            size=1,
            content="x",
            run_id="assistant:conv-1",
            **held,
        )

    for held in ({}, {"work_item_id": item, "head_id": head}):
        with pytest.raises(IntegrityError, match="work_item_or_head"):
            async with session_scope(orgs="*") as session:
                session.add(row(**held))
    async with session_scope(orgs="*") as session:
        session.add(row(work_item_id=item))
        session.add(row(head_id=head))
    with pytest.raises(IntegrityError):  # unique on head and version
        async with session_scope(orgs="*") as session:
            session.add(row(head_id=head))


# ───────────────────────── what is refused ─────────────────────────


async def test_a_discussion_holds_at_most_fifty_artifacts_and_a_revision_at_most_ten_mebibytes(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.services import person_artifacts
    from tranibor_api.services.person_artifacts import ArtifactRefusedError

    assert (person_artifacts.MAX_HEADS, person_artifacts.MAX_REVISION_BYTES) == (50, 10 * 1024 * 1024)
    for number in range(50):
        await _write(store, admin, "conv-1", f"note-{number}", content=f"# {number}\n")
    with pytest.raises(ArtifactRefusedError, match="already holds 50 artifacts") as too_many:
        await _write(store, admin, "conv-1", "one-too-many", content="# 51\n")
    assert too_many.value.code == "too_many"
    assert len(await _rows(ArtifactHead, origin="conv-1")) == 50
    assert (await _write(store, admin, "conv-1", "note-0", content="# 0, again\n"))[1] == 2, (
        "an output the discussion already holds is still written"
    )
    assert (await _write(store, admin, "conv-2", "fresh", content="# another discussion\n"))[1] == 1

    oversized = b"x" * (person_artifacts.MAX_REVISION_BYTES + 1)
    with pytest.raises(ArtifactRefusedError, match="at most 10 MiB") as too_large:
        await _write(store, admin, "conv-3", "dump", type_="file", data=oversized)
    assert too_large.value.code == "too_large"
    with pytest.raises(ArtifactRefusedError, match="at most 10 MiB"):
        await _write(store, admin, "conv-3", "essay", content=oversized.decode())
    assert await _rows(ArtifactHead, origin="conv-3") == [] and store.puts == 0, "nothing was written"


@pytest.mark.parametrize(
    ("code", "what"),
    [
        ("name", {"name": "../etc/passwd", "content": PLAN}),
        ("name", {"name": "diff", "content": PLAN}),
        ("type", {"type_": "spreadsheet", "content": PLAN}),
        ("type", {"type_": "level", "content": "high"}),
        ("layout", {"layout": "poster", "content": PLAN}),
        ("content", {"type_": "markdown", "data": b"# bytes"}),
        ("content", {"type_": "markdown", "content": {"not": "text"}}),
        ("content", {"type_": "pptx", "content": "a value"}),
        ("content", {"type_": "markdown", "content": ""}),
        ("content", {"type_": "pptx", "data": b""}),
        ("content", {"type_": "markdown"}),
    ],
)
async def test_a_write_that_is_not_one_is_refused_and_leaves_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore, code: str, what: dict[str, Any]
) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.services.person_artifacts import ArtifactRefusedError

    with pytest.raises(ArtifactRefusedError) as refused:
        await _write(store, admin, "conv-1", **{"name": "plan", **what})
    assert refused.value.code == code, str(refused.value)
    assert await _rows(ArtifactHead) == [] and store.puts == 0


async def test_a_store_that_refuses_the_bytes_leaves_no_head_behind(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_adapters.storage import ObjectStoreError
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    org_id, user_id = await _ids(admin)
    store.fail_next()
    async with session_scope(orgs="*") as session:
        with pytest.raises(ObjectStoreError):
            await person_artifacts.write_revision(
                session,
                store,
                org_id=org_id,
                owner_user_id=user_id,
                origin="conv-1",
                name="deck",
                type_="pptx",
                data=DECK,
            )
    # the caller's transaction committed: the head the write would have created did not survive it
    assert await _rows(ArtifactHead) == []
    assert (await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK))[1] == 1


# ───────────────────────── erased by its owner ─────────────────────────


async def test_the_owner_erases_an_artifact_bytes_and_rows_with_one_audit_row(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord

    _, user_id = await _ids(admin)
    deck, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK_2)
    plan, _ = await _write(store, admin, "conv-1", content=PLAN)
    assert len(store.objects) == 2

    assert (await client.delete(f"{API}/artifacts/{deck}")).status_code == 204
    assert store.objects == {} and store.deletes == 2
    assert [h.id for h in await _rows(ArtifactHead)] == [plan]
    assert [r.head_id for r in await _rows(ArtifactRecord)] == [plan]
    assert (await client.get(f"{API}/artifacts/{deck}")).status_code == 404
    assert (await client.delete(f"{API}/artifacts/{deck}")).status_code == 404
    (erased,) = await _erasures()
    assert (erased.actor_id, erased.target_type, erased.target_id) == (user_id, "artifact", deck)
    assert erased.payload == {"name": "deck", "origin": "conv-1", "versions": 2, "why": "deleted"}

    assert (await client.delete(f"{API}/artifacts/{plan}")).status_code == 204
    assert await _rows(ArtifactHead) == [] and await _rows(ArtifactRecord) == []
    assert all("Launch plan" not in str(row.payload) for row in await _erasures()), "never the content"


async def test_a_store_that_refuses_to_delete_erases_nothing(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    deck, _ = await _write(store, admin, "conv-1", "deck", type_="pptx", data=DECK)
    store.fail_next("delete refused")
    refused = await client.delete(f"{API}/artifacts/{deck}")
    assert refused.status_code == 502 and "nothing was erased" in refused.json()["detail"]
    assert len(await _revisions(deck)) == 1 and len(store.objects) == 1
    assert await _erasures() == [], "no audit row for an erasure that did not happen"
    assert (await client.get(f"{API}/artifacts/{deck}/versions/1/content")).content == DECK

    assert (await client.delete(f"{API}/artifacts/{deck}")).status_code == 204, "asked again, it goes"
    assert store.objects == {} and await _revisions(deck) == []


# ───────────────────────── erased with its discussion ─────────────────────────


async def _keep(head_id: str) -> None:
    """What the keep gesture of S95-04 will do."""
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(update(ArtifactHead).where(ArtifactHead.id == head_id).values(kept_at=utcnow()))


async def test_deleting_the_discussion_erases_its_artifacts_bytes_first_and_leaves_a_kept_one(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord

    await _agent(client)
    gone = await _open("northwind", admin)
    stays = await _open("northwind", admin)
    deck, _ = await _write(store, admin, gone, "deck", type_="pptx", data=DECK)
    plan, _ = await _write(store, admin, gone, content=PLAN)
    kept, _ = await _write(store, admin, gone, "kept", type_="pptx", data=DECK_2)
    other, _ = await _write(store, admin, stays, "deck", type_="pptx", data=DECK)
    await _keep(kept)

    assert (await client.delete(f"{ME}/{gone}")).status_code == 204
    assert sorted(h.id for h in await _rows(ArtifactHead)) == sorted([kept, other])
    assert sorted({r.head_id for r in await _rows(ArtifactRecord)}) == sorted([kept, other])
    assert sorted(key.split("/")[5] for key in store.objects) == sorted([kept, other])
    erased = {row.target_id: row for row in await _erasures()}
    assert sorted(erased) == sorted([deck, plan]), "one audit row per artifact erased"
    assert erased[deck].payload["why"] == "conversation deleted" and erased[deck].payload["origin"] == gone
    assert (await client.get(f"{API}/artifacts/{deck}")).status_code == 404
    assert (await client.get(f"{API}/artifacts/{kept}/versions/1/content")).content == DECK_2, (
        "a kept artifact outlives its discussion"
    )
    assert (await client.get(f"{API}/artifacts/{other}")).status_code == 200


async def test_a_store_that_refuses_keeps_the_discussion_and_its_artifacts(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    deck, _ = await _write(store, admin, conversation, "deck", type_="pptx", data=DECK)
    plan, _ = await _write(store, admin, conversation, content=PLAN)

    store.fail_next("delete refused")
    refused = await client.delete(f"{ME}/{conversation}")
    assert refused.status_code == 502, refused.text
    assert (await client.get(f"{ME}/{conversation}")).status_code == 200, "the discussion did not go"
    assert len(await _revisions(deck)) == 1 and len(await _revisions(plan)) == 1
    assert len(store.objects) == 1 and await _erasures() == []

    assert (await client.delete(f"{ME}/{conversation}")).status_code == 204
    assert (await client.get(f"{ME}/{conversation}")).status_code == 404
    assert store.objects == {} and len(await _erasures()) == 2


async def test_the_retention_loop_erases_the_artifacts_and_keeps_what_the_store_refuses(
    client: AsyncClient, admin: str, project: dict[str, Any], store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, ArtifactHead
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_conversations

    await _agent(client)
    first = await _open("northwind", admin)
    second = await _open("northwind", admin)
    held_back, _ = await _write(store, admin, first, "deck", type_="pptx", data=DECK)
    purged, _ = await _write(store, admin, second, "deck", type_="pptx", data=DECK_2)
    async with session_scope(orgs="*") as session:
        for conversation, days in ((first, 2), (second, 1)):
            record = await session.get(AgentSessionRecord, conversation)
            assert record is not None
            record.retention_until = utcnow() - timedelta(days=days)

    store.fail_next("delete refused")  # the first conversation's file
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await purge_conversations(session, utcnow()) == 1
    assert [h.id for h in await _rows(ArtifactHead)] == [held_back], "the refused one is whole"
    assert [c.id for c in await _rows(AgentSessionRecord, kind="conversation")] == [first]
    assert len(await _revisions(held_back)) == 1 and len(store.objects) == 1
    (erased,) = await _erasures()
    assert (erased.target_id, erased.actor_kind, erased.payload["why"]) == (purged, "system", "retention")

    async with session_scope(orgs=ALL_ORGS) as session:
        assert await purge_conversations(session, utcnow()) == 1, "the next pass tries again"
    assert await _rows(ArtifactHead) == [] and store.objects == {}
    assert await _rows(AgentSessionRecord, kind="conversation") == []
