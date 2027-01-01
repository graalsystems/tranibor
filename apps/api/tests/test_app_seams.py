# SPDX-License-Identifier: Apache-2.0
"""What an edition can add around apps (S112-67, ADR 0396): each seam with a fake extension plugged in, and
the core as it is with none."""

from __future__ import annotations

import ast
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from tranibor_api import edition, extensions, tenant_host
from tranibor_api.extensions import (
    GestureRefused,
    declare_app_theme_provider,
    declare_gesture_check,
    declare_theme_provider,
)
from tranibor_core import utcnow

from .agent_scopes_kit import add_member
from .kits import app_fleet as kit
from .theme_fixtures import sample

ROOT = Path(__file__).resolve().parents[3]
ORG = "/api/v1/orgs/northwind"
APPS = f"{ORG}/apps"
ADMIN = "admin@northwind.dev"
OWNER = "owner@client.test"
INSTANCE = "http://localhost:3000"
HOST = "apps.northwind.example"
UNVERIFIED = "claimed.northwind.example"


@pytest.fixture(autouse=True)
def _nothing_plugged() -> Iterator[None]:
    extensions.reset()
    tenant_host.reset()
    yield
    extensions.reset()
    tenant_host.reset()
    edition.reset()


@pytest.fixture
async def desk(client: AsyncClient, admin: str, tmp_path: Path) -> AsyncIterator[AsyncClient]:
    async with kit.fleet(client, tmp_path / "plugins") as signed_in:
        yield signed_in


# ───────────────────────────── helpers ─────────────────────────────


async def _install(client: AsyncClient, slug: str, **more: Any) -> Response:
    body = {
        "plugin": "field-desk",
        "app": "field-desk",
        "slug": slug,
        "customer": slug.title(),
        "settings": {"trade_name": f"{slug} services"},
        **more,
    }
    return await client.post(APPS, json=body, headers={"Idempotency-Key": f"key-for-{slug}"})


async def _made(client: AsyncClient, slug: str, **more: Any) -> dict[str, Any]:
    person = {"email": OWNER, "role": "owner", "send_mail": False}
    made = await _install(client, slug, people=[person], **more)
    assert made.status_code == 201, made.text
    return dict(made.json())


def _token(answer: dict[str, Any]) -> str:
    return str(answer["invitations"][0]["link"]).split("#", 1)[1]


@asynccontextmanager
async def _person(app: Any, answer: dict[str, Any], base: str = "http://test") -> AsyncIterator[AsyncClient]:
    """The customer's person, signed in with the invitation of `answer`."""
    slug = answer["slug"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url=base) as browser:
        joined = await browser.post(
            f"/api/v1/public/apps/northwind/{slug}/join", json={"token": _token(answer)}
        )
        assert joined.status_code == 200, joined.text
        yield browser


def _mine(slug: str, path: str) -> str:
    return f"/api/v1/me/apps/northwind/{slug}/{path}"


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _confidential(slug: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()
        row.confidential = True


async def _audited(action: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog

    return [dict(row.payload or {}) for row in await _rows(AuditLog, AuditLog.action == action)]


async def _roles(slug: str) -> dict[str, str]:
    """address → role on the project `slug`."""
    from tranibor_api.db.models import Membership, Project, User

    (project,) = await _rows(Project, Project.slug == slug)
    emails = {user.id: user.email for user in await _rows(User)}
    held = await _rows(Membership, Membership.project_id == project.id)
    return {emails[m.user_id]: m.role for m in held}


class Recorder:
    """An extension that checks every gesture it is told to, and records what it was asked."""

    def __init__(self, *gestures: str) -> None:
        self.seen: list[tuple[str, dict[str, Any]]] = []
        self.refuses: set[str] = set()
        for gesture in gestures or tuple(extensions.GESTURES):
            declare_gesture_check(gesture, "recorder", self.check)

    def check(self, session: Any, request: Any) -> None:
        self.seen.append((request.gesture, dict(request.target)))
        if request.gesture in self.refuses:
            raise GestureRefused("not without the customer")

    def of(self, gesture: str) -> list[dict[str, Any]]:
        return [target for name, target in self.seen if name == gesture]


# ───────────────────────────── one door to every project role ─────────────────────────────

#: The only file that may make a membership of a project.
THE_DOOR = "apps/api/src/tranibor_api/services/project_roles.py"
#: Writes of `.role`, `.user_id` or `.project_id` in a module that knows `Membership`, outside the door:
#: each with why it gives nobody a role on a project.
NOT_A_PROJECT_ROLE = {
    "apps/api/src/tranibor_api/routers/admin.py": ["existing.role"],  # the organisation's row only
    "apps/api/src/tranibor_api/routers/auth.py": ["existing.role"],  # `project_id IS NULL`, the IdP's groups
    "apps/api/src/tranibor_api/services/user_admin.py": ["held.role"],  # the organisation's row only
    "apps/api/src/tranibor_api/routers/agents/lifecycle.py": ["agent.project_id"],  # an agent's, not a row
    "apps/api/src/tranibor_api/services/agent_promotions.py": ["agent.project_id"],  # an agent's
    "apps/api/src/tranibor_api/services/artifact_grants.py": ["grant.role"],  # an artifact's share
}
_SOURCES = ("apps/api/src", "apps/orchestrator/src", "packages", "plugins", "tools", "demo")


def _modules() -> Iterator[tuple[str, ast.Module]]:
    for source in _SOURCES:
        for path in sorted((ROOT / source).rglob("*.py")):
            relative = path.relative_to(ROOT).as_posix()
            if any(part in relative.split("/") for part in ("tests", "migrations", ".venv", "node_modules")):
                continue
            yield relative, ast.parse(path.read_text(encoding="utf-8"))


def _name(node: ast.expr) -> str:
    return node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ""


def _way_around(tree: ast.Module) -> list[str]:
    """What in a module could give a role on a project without the door."""
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom | ast.Import):
            found += [f"Membership as {a.asname}" for a in node.names if a.name == "Membership" and a.asname]
        if not isinstance(node, ast.Call):
            continue
        if _name(node.func) == "Membership":
            given = {keyword.arg: keyword.value for keyword in node.keywords}
            project = given.get("project_id")
            of_none = isinstance(project, ast.Constant) and project.value is None
            if None in given or node.args or (project is not None and not of_none):
                found.append(f"Membership(...) line {node.lineno}")
        writes = _name(node.func) in ("insert", "update", "pg_insert", "sqlite_insert")
        if writes and any(_name(arg) == "Membership" for arg in node.args):
            found.append(f"{_name(node.func)}(Membership) line {node.lineno}")
    return found


def _writes(tree: ast.Module) -> list[str]:
    if not any(isinstance(node, ast.Name) and node.id == "Membership" for node in ast.walk(tree)):
        return []
    return [
        f"{_name(target.value)}.{target.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Attribute) and target.attr in ("role", "project_id")
    ]


def test_no_module_gives_a_project_role_but_the_one_door() -> None:
    around: dict[str, list[str]] = {}
    written: dict[str, list[str]] = {}
    for path, tree in _modules():
        if path == THE_DOOR:
            continue
        if found := _way_around(tree):
            around[path] = found
        if found := _writes(tree):
            written[path] = found
    assert around == {}, "give a role on a project through `services/project_roles.give`"
    assert written == {path: writes for path, writes in NOT_A_PROJECT_ROLE.items() if writes}


@pytest.mark.parametrize(
    "source",
    [
        "Membership(user_id=u, org_id=o, project_id=p, role=r)",
        "models.Membership(**row)",
        "from x import Membership as Held",
        "session.execute(insert(Membership).values(row))",
        "update(Membership).values(role=r)",
    ],
)
def test_the_walk_sees_each_way_around(source: str) -> None:
    assert _way_around(ast.parse(source)), source


async def test_every_way_to_gain_a_project_role_plays_the_gesture(desk: AsyncClient) -> None:
    extension = Recorder("project.role.grant")

    def played() -> list[tuple[str, str, str, bool, str]]:
        seen = [
            (t["project"], t["address"].split("@")[0], t["role"], t["customer"], t["reason"])
            for t in extension.of("project.role.grant")
        ]
        extension.seen.clear()
        return seen

    # createProject
    config = {"slug": "plain", "org": "northwind"}
    made = await desk.post(f"{ORG}/projects", json={"slug": "plain", "name": "Plain", "config": config})
    assert made.status_code == 201, made.text
    assert played() == [("plain", "admin", "project_owner", False, "created")]
    # addMember, a new role
    await add_member(desk, "dee@northwind.dev", "viewer", "plain")
    assert played() == [("plain", "dee", "viewer", False, "invited")]
    # raised, and across to a role that holds what the other did not
    await add_member(desk, "dee@northwind.dev", "approver", "plain")
    assert played() == [("plain", "dee", "approver", False, "changed")]
    # lowered, the same again, and a role of the organisation: never asked
    await add_member(desk, "dee@northwind.dev", "viewer", "plain")
    await add_member(desk, "dee@northwind.dev", "viewer", "plain")
    await add_member(desk, "org-only@northwind.dev", "viewer")
    assert played() == []
    removed = await desk.delete(f"{ORG}/members/{await _user_id('dee@northwind.dev')}?project=plain")
    assert removed.status_code in {204, 404} and played() == []
    # a machine account
    from tranibor_api.db.models import Project

    (project,) = await _rows(Project, Project.slug == "plain")
    project_id = project.id
    robot = await desk.post(f"/api/v1/projects/{project_id}/machine-accounts", json={"slug": "robot"})
    assert robot.status_code == 201, robot.text
    assert [(p, r, c, why) for p, _, r, c, why in played()] == [("plain", "contributor", False, "invited")]
    # a customer made with a team: its creator by creation, a customer's project from the first moment
    await add_member(desk, "boss@northwind.dev", "viewer")
    team = [
        {"user": await _user_id(ADMIN), "role": "project_owner"},
        {"user": await _user_id("boss@northwind.dev"), "role": "approver"},
    ]
    assert (await _install(desk, "acme", team=team)).status_code == 201
    assert played() == [
        ("acme", "admin", "project_owner", True, "created"),
        ("acme", "boss", "approver", True, "team"),
    ]
    # a customer on a project that exists: its team added to
    project = {"slug": "given", "name": "Given", "template_ref": "plugin:field-desk/field-desk"}
    made = await desk.post(
        f"{ORG}/projects", json={**project, "config": {"slug": "given", "org": "northwind"}}
    )
    assert made.status_code == 201, made.text
    await add_member(desk, "kim@northwind.dev", "viewer", "given")
    await _confidential("given")
    played()
    team = [
        {"user": await _user_id("kim@northwind.dev"), "role": "project_owner"},
        {"user": await _user_id("boss@northwind.dev"), "role": "viewer"},
    ]
    given = await _install(desk, "bolt", project="given", team=team)
    assert given.status_code == 201, given.text
    assert played() == [
        ("given", "kim", "project_owner", True, "changed"),
        ("given", "boss", "viewer", True, "team"),
    ]
    # a merge of two accounts hands the roles of one to the other
    await add_member(desk, "old@northwind.dev", "approver", "plain")
    await add_member(desk, "new@northwind.dev", "viewer")
    played()
    merged = await desk.post(
        f"/api/v1/platform/users/{await _user_id('old@northwind.dev')}"
        f"/merge-into/{await _user_id('new@northwind.dev')}"
    )
    assert merged.status_code == 200, merged.text
    assert played() == [("plain", "new", "approver", False, "changed")]


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User

    (user,) = await _rows(User, User.email == email)
    return str(user.id)


async def test_a_refused_role_is_not_given_by_any_door(desk: AsyncClient) -> None:
    config = {"slug": "plain", "org": "northwind"}
    made = await desk.post(f"{ORG}/projects", json={"slug": "plain", "name": "Plain", "config": config})
    assert made.status_code == 201, made.text
    await add_member(desk, "dee@northwind.dev", "viewer", "plain")
    await add_member(desk, "boss@northwind.dev", "viewer")
    extension = Recorder("project.role.grant")
    extension.refuses.add("project.role.grant")

    invited = await desk.post(
        f"{ORG}/members", json={"email": "new@northwind.dev", "role": "viewer", "project_slug": "plain"}
    )
    assert invited.status_code == 403, invited.text
    assert "recorder: not without the customer" in invited.json()["detail"]
    raised = await desk.post(
        f"{ORG}/members",
        json={"email": "dee@northwind.dev", "role": "project_owner", "project_slug": "plain"},
    )
    assert raised.status_code == 403, raised.text
    team = [{"user": await _user_id("boss@northwind.dev"), "role": "project_owner"}]
    installed = await _install(desk, "acme", team=team)
    assert installed.status_code == 403, installed.text
    assert await _roles("plain") == {ADMIN: "project_owner", "dee@northwind.dev": "viewer"}
    from tranibor_api.db.models import Project, User

    assert await _rows(Project, Project.slug == "acme") == []
    assert await _rows(User, User.email == "new@northwind.dev") == []


async def test_a_refused_creator_has_the_project_and_not_the_role(desk: AsyncClient) -> None:
    extension = Recorder("project.role.grant")
    extension.refuses.add("project.role.grant")

    config = {"slug": "plain", "org": "northwind"}
    made = await desk.post(f"{ORG}/projects", json={"slug": "plain", "name": "Plain", "config": config})
    assert made.status_code == 201, made.text
    assert await _roles("plain") == {}
    (said,) = await _audited("project.role.refused")
    assert said["role"] == "project_owner" and "not without the customer" in said["refusal"]

    answer = await _install(desk, "acme")  # a customer too: made, with no member
    assert answer.status_code == 201, answer.text
    assert await _roles("acme") == {}


async def test_an_extension_that_raises_gives_nothing(desk: AsyncClient) -> None:
    def broken(session: Any, request: Any) -> None:
        raise RuntimeError("the check is down")

    declare_gesture_check("project.role.grant", "broken", broken)
    config = {"slug": "plain", "org": "northwind"}
    made = await desk.post(f"{ORG}/projects", json={"slug": "plain", "name": "Plain", "config": config})
    assert made.status_code == 500, made.text

    from tranibor_api.db.models import Project

    assert await _rows(Project, Project.slug == "plain") == []


# ───────────────────────────── the gestures of an app ─────────────────────────────


async def test_an_install_can_be_refused_and_leaves_nothing(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation, Project

    extension = Recorder("app.install")
    extension.refuses.add("app.install")
    refused = await _install(desk, "acme")
    assert refused.status_code == 403, refused.text
    assert extension.of("app.install") == [{"app": "field-desk/field-desk", "project": "acme"}]
    assert await _rows(AppInstallation) == [] and await _rows(Project, Project.slug == "acme") == []


async def test_an_invitation_is_checked_by_both_doors(desk: AsyncClient, app: Any) -> None:
    from tranibor_api.db.models import AppInstallation, AppInvitation

    extension = Recorder("app.person.invite")
    made = await _made(desk, "acme")
    assert extension.of("app.person.invite") == [
        {"app": "acme", "address": OWNER, "role": "owner", "first": True}
    ]
    async with _person(app, made):
        pass
    extension.seen.clear()
    invited = await desk.post(f"{APPS}/acme/invitations", json={"email": ADMIN, "role": "owner"})
    assert invited.status_code == 201, invited.text
    assert extension.of("app.person.invite") == [
        {"app": "acme", "address": ADMIN, "role": "owner", "first": False}
    ]

    extension.refuses.add("app.person.invite")
    before = len(await _rows(AppInvitation, AppInvitation.revoked_at.is_(None)))
    again = await desk.post(f"{APPS}/acme/invitations", json={"email": ADMIN, "role": "owner"})
    assert again.status_code == 403, again.text
    person = {"email": "other@client.test", "role": "owner"}
    assert (await _install(desk, "bolt", people=[person])).status_code == 403
    assert len(await _rows(AppInvitation, AppInvitation.revoked_at.is_(None))) == before
    assert [i.slug for i in await _rows(AppInstallation)] == ["acme"]


async def test_a_rollout_can_be_refused_at_its_start_and_at_its_continuation(desk: AsyncClient) -> None:
    for slug in ("acme", "bolt"):
        await kit.make(desk, slug)
    await kit.upgrade(desk)
    kit.declare_fleet()
    extension = Recorder("app.rollout")
    extension.refuses.add("app.rollout")

    refused = await kit.ask(desk)
    assert refused.status_code == 403, refused.text
    assert (await desk.get(f"{ORG}/app-rollouts")).json()["items"] == []
    assert (await kit.start(desk, dry_run=True))["counts"]["planned"] == 2  # a dry run moves nobody
    assert extension.of("app.rollout") == [
        {"app": "field-desk/field-desk", "version": "1.1.0", "customers": 2}
    ]

    extension.refuses.clear()
    rollout = await kit.start(desk, first=["acme"])
    assert await kit.drive(rollout["id"]) == "waiting"
    extension.seen.clear()
    extension.refuses.add("app.rollout")
    assert (await kit.control(desk, rollout["id"], "continue")).status_code == 403
    assert extension.of("app.rollout") == [
        {"app": "field-desk/field-desk", "version": "1.1.0", "customers": 1}
    ]
    assert (await kit.read(desk, rollout["id"]))["status"] == "waiting"
    assert (await kit.held("bolt"))["version"] == "1.0.0"
    assert (await kit.control(desk, rollout["id"], "stop")).status_code == 202  # going back is never asked


async def test_without_an_extension_nothing_is_asked_and_nothing_is_refused(
    desk: AsyncClient, app: Any
) -> None:
    made = await _made(desk, "acme")
    await add_member(desk, "dee@northwind.dev", "project_owner", "acme")
    assert (await _roles("acme"))["dee@northwind.dev"] == "project_owner"
    await kit.upgrade(desk)
    rollout = await kit.start(desk, installations=["acme"])
    assert rollout["status"] == "planned"
    assert made["invitations"][0]["link"].startswith(f"{INSTANCE}/a/northwind/acme/join#")
    async with _person(app, made) as person:
        questions = await person.get(_mine("acme", "questions"))
        assert questions.status_code == 200 and questions.json() == {"items": []}
        unknown = await person.post(_mine("acme", "questions/any:thing"), json={"choice": "yes"})
        assert unknown.status_code == 404, unknown.text
        account = (await person.get(_mine("acme", "account"))).json()
        assert account["attribution"] == "Runs on Tranibor"
        read = (await person.get("/api/v1/public/apps/northwind/acme")).json()
        assert read["look"] == {"colour": None, "logo": None}


# ───────────────────────────── a question to the customer ─────────────────────────────


class AccessOnRequest:
    """An extension: nobody gains a role on a customer's project unless the customer said yes."""

    def __init__(self) -> None:
        self.wanted: dict[tuple[str, str], datetime] = {}
        self.granted: set[tuple[str, str]] = set()
        declare_gesture_check("project.role.grant", "access", self.check)
        extensions.declare_app_questions("access", self.questions, self.answer)

    def check(self, session: Any, request: Any) -> None:
        asked = (request.target["project"], request.target["address"])
        if request.target["customer"] and asked not in self.granted:
            self.wanted.setdefault(asked, utcnow())
            raise GestureRefused("the customer is asked in their app: come back when they said yes")

    async def questions(self, session: Any, installation: Any, grant: Any) -> list[Any]:
        from tranibor_api.db.models import Project

        project = await session.get(Project, installation.project_id)
        return [
            extensions.AppQuestion(
                id=who,
                title="May we look?",
                text=f"{who} asks to see your data.",
                yes="Yes",
                no="No",
                asked_at=at,
            )
            for (slug, who), at in self.wanted.items()
            if slug == project.slug and (slug, who) not in self.granted
        ]

    async def answer(self, session: Any, installation: Any, grant: Any, id: str, choice: str) -> None:
        from tranibor_api.db.models import Project

        if grant.role != "owner":
            raise extensions.AppAnswerRefused("only the owner of the business answers this")
        project = await session.get(Project, installation.project_id)
        if choice == "yes":
            self.granted.add((project.slug, id))


async def test_an_extension_asks_is_answered_from_the_app_and_refuses_the_role_without_it(
    desk: AsyncClient, app: Any
) -> None:
    AccessOnRequest()
    made = await _made(desk, "acme")  # the creator is refused the role, not the project
    asked = {"email": ADMIN, "role": "project_owner", "project_slug": "acme"}
    refused = await desk.post(f"{ORG}/members", json=asked)
    assert refused.status_code == 403 and "asked in their app" in refused.json()["detail"]

    async with _person(app, made) as person:
        (question,) = (await person.get(_mine("acme", "questions"))).json()["items"]
        assert question["id"] == f"access:{ADMIN}" and question["title"] == "May we look?"
        assert question["yes"] == "Yes" and question["expires_at"] is None
        answered = await person.post(_mine("acme", f"questions/{question['id']}"), json={"choice": "yes"})
        assert answered.status_code == 204, answered.text
        assert (await person.get(_mine("acme", "questions"))).json() == {"items": []}

    assert (await desk.post(f"{ORG}/members", json=asked)).status_code == 201
    (said,) = await _audited("app.question.answered")
    assert said == {**said, "question": f"access:{ADMIN}", "choice": "yes", "role": "owner"}


async def test_a_question_is_for_its_installation_only(desk: AsyncClient, app: Any) -> None:
    extension = AccessOnRequest()
    acme, bolt = await _made(desk, "acme"), await _made(desk, "bolt")
    extension.wanted = {("acme", "ann@partner.test"): utcnow()}

    async with _person(app, bolt) as person:
        assert (await person.get(_mine("bolt", "questions"))).json() == {"items": []}
        stolen = _mine("bolt", "questions/access:ann@partner.test")
        assert (await person.post(stolen, json={"choice": "yes"})).status_code == 404
        # nor through the other installation's address: the session opens nothing there
        other = _mine("acme", "questions/access:ann@partner.test")
        assert (await person.post(other, json={"choice": "yes"})).status_code == 401
        assert (await person.get(_mine("acme", "questions"))).status_code == 401
    assert extension.granted == set()
    async with _person(app, acme) as person:
        assert len((await person.get(_mine("acme", "questions"))).json()["items"]) == 1


async def test_a_refused_answer_is_a_409_with_its_sentence_and_nothing_is_written(
    desk: AsyncClient, app: Any
) -> None:
    async def listed(session: Any, installation: Any, grant: Any) -> list[Any]:
        return [_question("q1"), _question("late", expires_at=utcnow() - timedelta(seconds=1))]

    async def answer(session: Any, installation: Any, grant: Any, id: str, choice: str) -> None:
        if choice == "no":
            raise RuntimeError("the store is down")
        raise extensions.AppAnswerRefused("this request was withdrawn")

    extensions.declare_app_questions("ext", listed, answer)
    made = await _made(desk, "acme")
    async with _person(app, made) as person:
        assert [q["id"] for q in (await person.get(_mine("acme", "questions"))).json()["items"]] == ["ext:q1"]
        refused = await person.post(_mine("acme", "questions/ext:q1"), json={"choice": "yes"})
        assert refused.status_code == 409, refused.text
        assert (refused.json()["code"], refused.json()["detail"]) == (
            "question_refused",
            "this request was withdrawn",
        )
        expired = await person.post(_mine("acme", "questions/ext:late"), json={"choice": "yes"})
        assert expired.status_code == 404
        broken = await person.post(_mine("acme", "questions/ext:q1"), json={"choice": "no"})
        assert broken.status_code == 500, broken.text
    assert await _audited("app.question.answered") == []


def _question(id: str, **more: Any) -> Any:
    said = {"title": "T", "text": "Text", "yes": "Yes", "no": "No", "asked_at": utcnow(), **more}
    return extensions.AppQuestion(id=id, **said)


async def test_a_failing_extension_leaves_the_account_readable(desk: AsyncClient, app: Any) -> None:
    async def breaks(session: Any, installation: Any, grant: Any) -> list[Any]:
        grant.role = "changed by the extension"  # and it fails after writing
        await session.flush()
        raise RuntimeError("the extension is down")

    async def works(session: Any, installation: Any, grant: Any) -> list[Any]:
        assert grant.role == "owner"
        return [
            _question("good", text="<b>Is it</b>\x00 so?"),
            _question("a/b"),
            _question("long", title="x" * 121),
            _question("empty", yes=" "),
            "not a question",
        ]

    async def never(*_: Any) -> None:
        raise AssertionError("never asked")

    extensions.declare_app_questions("broken", breaks, never)
    extensions.declare_app_questions("sound", works, never)
    made = await _made(desk, "acme")
    async with _person(app, made) as person:
        questions = await person.get(_mine("acme", "questions"))
        assert questions.status_code == 200, questions.text
        (only,) = questions.json()["items"]
        # Plain text: kept as written, its control characters taken out; the web draws it as text.
        assert (only["id"], only["text"]) == ("sound:good", "<b>Is it</b> so?")
        assert (await person.get(_mine("acme", "account"))).status_code == 200
    from tranibor_api.db.models import AppGrant

    assert [g.role for g in await _rows(AppGrant)] == ["owner"]


def test_a_name_is_declared_once() -> None:
    async def nothing(*_: Any) -> list[Any]:
        return []

    extensions.declare_app_questions("ext", nothing, nothing)
    extensions.declare_app_questions("ext", nothing, nothing)

    async def other(*_: Any) -> list[Any]:
        return []

    with pytest.raises(ValueError, match="already declared"):
        extensions.declare_app_questions("ext", other, nothing)
    for wrong in ("a:b", "", "A b"):
        with pytest.raises(ValueError):
            extensions.declare_app_questions(wrong, nothing, nothing)


# ───────────────────────────── the address ─────────────────────────────


def _hosts() -> None:
    verified = {HOST: "northwind"}
    tenant_host.declare_host_resolver(lambda session, host: verified.get(host))
    tenant_host.declare_org_host_resolver(lambda session, slug: HOST if slug == "northwind" else None)


async def test_the_links_of_an_app_use_the_verified_host(desk: AsyncClient) -> None:
    _hosts()
    made = await _made(desk, "acme")
    assert made["invitations"][0]["link"].startswith(f"http://{HOST}/a/northwind/acme/join#")
    invited = await desk.post(f"{APPS}/acme/invitations", json={"email": "x@client.test", "role": "owner"})
    assert invited.json()["link"].startswith(f"http://{HOST}/a/northwind/acme/join#")
    # Paths: the manifest, fetched from the verified host, is of that host.
    manifest = (await desk.get("/api/v1/public/apps/northwind/acme/manifest")).json()
    assert (manifest["start_url"], manifest["scope"]) == ("/a/northwind/acme/s", "/a/northwind/acme/")


async def test_the_links_of_an_app_never_use_an_unverified_host(desk: AsyncClient) -> None:
    tenant_host.declare_host_resolver(lambda session, host: None)
    tenant_host.declare_org_host_resolver(lambda session, slug: UNVERIFIED)
    made = await _made(desk, "acme")
    assert made["invitations"][0]["link"].startswith(f"{INSTANCE}/a/northwind/acme/join#")
    invited = await desk.post(f"{APPS}/acme/invitations", json={"email": "x@client.test", "role": "owner"})
    assert invited.json()["link"].startswith(f"{INSTANCE}/a/northwind/acme/join#")


async def test_an_organisations_host_answers_for_its_own_apps_only(desk: AsyncClient) -> None:
    await _made(desk, "acme")
    public = "/api/v1/public/apps/northwind/acme"
    owners = {HOST: "northwind", "apps.other.example": "southwind"}
    tenant_host.declare_host_resolver(lambda session, host: owners.get(host))

    async def answers(host: str) -> list[int]:
        headers = {"X-Forwarded-Host": host}
        read = [await desk.get(public + path, headers=headers) for path in ("", "/manifest", "/icon")]
        wrong = {"token": "x" * 40}
        return [
            r.status_code for r in (*read, await desk.post(f"{public}/join", json=wrong, headers=headers))
        ]

    known = await answers(HOST)
    assert known[:3] == [200, 200, 200]
    assert await answers("nobody-proved.example") == known  # the instance's, as for the console
    refused = await answers("apps.other.example")
    assert refused == [404] * 4
    # In the words of an app that does not exist.
    told = (await desk.get(public, headers={"X-Forwarded-Host": "apps.other.example"})).json()["detail"]
    unknown = (await desk.get("/api/v1/public/apps/northwind/none")).json()["detail"]
    assert told == unknown.replace("none", "acme")


async def test_a_session_of_one_host_is_not_one_of_another(desk: AsyncClient, app: Any) -> None:
    _hosts()
    made = await _made(desk, "acme")
    async with _person(app, made, base=f"http://{HOST}") as person:
        cookies = list(person.cookies.jar)
        assert [(c.name, c.domain, c.domain_specified) for c in cookies] == [("tranibor_app", HOST, False)]
        assert (await person.get(_mine("acme", "account"))).status_code == 200
        elsewhere = await person.get(f"http://other.northwind.example{_mine('acme', 'account')}")
        assert elsewhere.status_code == 401, elsewhere.text


# ───────────────────────────── the look ─────────────────────────────


async def test_the_look_is_the_installation_then_the_organisation_then_the_default(
    desk: AsyncClient, app: Any
) -> None:
    from tranibor_api.theme import effective_tokens

    asked: list[str | None] = []

    def provider(session: Any, org: str | None) -> dict[str, Any]:
        asked.append(org)
        return sample()

    declare_theme_provider(provider)
    plain = await _made(desk, "acme")
    own = await _made(desk, "bolt", look={"colour": "#7a1f1f"})
    themed = effective_tokens(sample(), "light")["primary"]
    logo = sample()["logo"]

    for answer, colour in ((plain, themed), (own, "#7a1f1f")):
        slug = answer["slug"]
        look = {"colour": colour, "logo": logo}
        assert (await desk.get(f"/api/v1/public/apps/northwind/{slug}")).json()["look"] == look
        manifest = (await desk.get(f"/api/v1/public/apps/northwind/{slug}/manifest")).json()
        assert manifest["theme_color"] == colour
        async with _person(app, answer) as person:
            assert (await person.get(f"/api/v1/me/apps/northwind/{slug}")).json()["look"] == look
    assert set(asked) == {"northwind"}
    # What the partner's console reads of a customer is what was set for it.
    assert (await desk.get(f"{APPS}/acme")).json().get("look") in ({}, None)


async def test_an_edition_may_give_the_apps_a_look_of_their_own(desk: AsyncClient, app: Any) -> None:
    console, apps = sample(), sample()
    apps["logo"] = "/api/v1/theme-assets/partner.svg"
    apps["footer"] = {"text": "Run by the partner"}
    answers: list[dict[str, Any] | None] = [apps]
    declare_theme_provider(lambda session, org: console)
    declare_app_theme_provider(lambda session, org: answers[0])
    made = await _made(desk, "acme")
    edition.declare(edition.ENTERPRISE, features=frozenset({"app_attribution"}))
    read = "/api/v1/public/apps/northwind/acme"
    assert (await desk.get(read)).json()["look"]["logo"] == apps["logo"]
    async with _person(app, made) as person:
        assert (await person.get(_mine("acme", "account"))).json()["attribution"] == "Run by the partner"
    assert (await desk.get("/api/v1/theme", params={"org": "northwind"})).json()["logo"] == console["logo"]
    # None is the platform's look: the console's never comes back through an app.
    answers[0] = None
    assert (await desk.get(read)).json()["look"] == {"colour": None, "logo": None}


def test_only_one_extension_gives_the_apps_their_look() -> None:
    declare_app_theme_provider(first := lambda session, org: None)
    declare_app_theme_provider(first)
    with pytest.raises(RuntimeError, match="already declared"):
        declare_app_theme_provider(lambda session, org: None)
    with pytest.raises(TypeError):
        declare_app_theme_provider("theme")


async def test_a_theme_that_fails_leaves_the_app_open_with_the_default_look(desk: AsyncClient) -> None:
    def broken(session: Any, org: str | None) -> dict[str, Any]:
        raise RuntimeError("the theme store is down")

    declare_theme_provider(broken)
    await _made(desk, "acme")
    read = await desk.get("/api/v1/public/apps/northwind/acme")
    assert read.status_code == 200 and read.json()["look"] == {"colour": None, "logo": None}


@pytest.mark.parametrize(
    ("features", "footer", "line"),
    [
        (frozenset(), {"text": "Operated by Sample"}, "Runs on Tranibor"),
        (frozenset({"app_attribution"}), {"text": "Operated by Sample"}, "Operated by Sample"),
        (frozenset({"app_attribution"}), None, None),
    ],
)
async def test_the_line_of_the_account_screen(
    desk: AsyncClient,
    app: Any,
    features: frozenset[str],
    footer: dict[str, str] | None,
    line: str | None,
) -> None:
    theme = sample()
    theme.pop("footer")
    if footer:
        theme["footer"] = footer
    declare_theme_provider(lambda session, org: theme)
    made = await _made(desk, "acme")
    edition.declare(edition.ENTERPRISE, features=features)
    async with _person(app, made) as person:
        assert (await person.get(_mine("acme", "account"))).json()["attribution"] == line


# ───────────────────────────── customers are counted ─────────────────────────────


async def _figures(client: AsyncClient) -> Any:
    report = await client.get(f"{ORG}/usage", params={"months": 1})
    assert report.status_code == 200, report.text
    return report.json()["months"][-1]["figures"]


async def test_the_month_counts_the_installed_apps_that_were_not_suspended(desk: AsyncClient) -> None:
    from tranibor_api.db.models import AppInstallation
    from tranibor_api.db.session import session_scope

    assert (await _figures(desk))["installed_apps"] == 0
    for slug in ("acme", "bolt", "cole", "dune"):
        await kit.make(desk, slug)
    assert (await desk.patch(f"{APPS}/bolt", json={"status": "suspended"})).status_code == 200
    assert (await desk.delete(f"{APPS}/dune")).status_code == 204
    async with session_scope(orgs="*") as session:
        cole = (
            await session.execute(select(AppInstallation).where(AppInstallation.slug == "cole"))
        ).scalar_one()
        cole.suspended_at = utcnow() - timedelta(days=45)  # suspended the whole month
    # acme, bolt (suspended today: it was not yesterday) and dune (removed today)
    assert (await _figures(desk))["installed_apps"] == 3


async def test_a_closed_month_does_not_gain_a_count(desk: AsyncClient) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.models.usage import UsageMonthRow
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import organisation_usage

    await kit.make(desk, "acme")
    now = utcnow()
    last = (now.replace(day=1) - timedelta(days=1)).date().replace(day=1)
    (organisation,) = await _rows(Organization, Organization.slug == "northwind")
    frozen = {"active_people": 2, "departments": {"minimum": 5, "shown": [], "other": 0}}
    async with session_scope(orgs="*") as session:
        session.add(
            UsageMonthRow(
                org_id=organisation.id,
                month=last,
                recorded_from=now - timedelta(days=60),
                closed_at=now,
                figures=frozen,
            )
        )
    async with session_scope(orgs="*") as session:
        report = await organisation_usage(session, organisation, 2, now)
    closed = report.months[0]
    assert closed.state == "closed" and closed.figures is not None
    assert closed.figures.installed_apps is None
    assert "installed_apps" not in closed.figures.model_dump(mode="json")
