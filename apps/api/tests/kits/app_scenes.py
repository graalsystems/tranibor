"""A customer of the app `field-desk` with its workflows, its person and their session, and the rows a test
of a screen or of a gesture puts there (S112-25, S112-26)."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from starlette.requests import Request
from tranibor_contracts import artifact_digest, inline_bytes
from tranibor_core.dsl.parser import parse_workflow

FIXTURE = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "plugins" / "field-desk"
WORKFLOWS = FIXTURE / "templates" / "field-desk" / "workflows"


_NUMBERS = itertools.count(1)


def _manifest() -> dict[str, Any]:
    return dict(yaml.safe_load((FIXTURE / "apps" / "field-desk.yaml").read_text(encoding="utf-8")))


@dataclass
class Scene:
    """One customer of the app and the person who opens it."""

    org_id: str
    project_id: str
    installation_id: str
    app: str
    digest: str
    user_id: str
    headers: dict[str, str]
    workflows: dict[str, str] = field(default_factory=dict)
    org: str = "northwind"

    def url(self, path: str = "") -> str:
        return f"/api/v1/me/apps/{self.org}/{self.app}{path}"


async def _scene(
    app_slug: str = "acme",
    *,
    document: dict[str, Any] | None = None,
    role: str = "owner",
    time_zone: str = "Europe/Paris",
    language: str = "en",
    settings: dict[str, Any] | None = None,
    org: str = "northwind",
    email: str | None = None,
) -> Scene:
    """What `installApp` and `joinApp` will make: a project with the template's workflows, an installation,
    a person with a grant and an app session."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppGrant, AppInstallation, Organization, Project, User, WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    digest = f"sha256:{next(_NUMBERS):064d}"
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org))
        ).scalar_one_or_none()
        if organisation is None:
            organisation = Organization(slug=org, name=org.title())
            session.add(organisation)
            await session.flush()
        slug = f"c-{app_slug}"
        project = Project(
            org_id=organisation.id,
            slug=slug,
            name=app_slug,
            status="active",
            config={"slug": slug, "org": org},
            confidential=True,
            default_workflow="request",
        )
        session.add(project)
        await session.flush()
        workflows = {}
        for path in sorted(WORKFLOWS.glob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            model, _ = parse_workflow(text)
            row = WorkflowDef(
                project_id=project.id,
                name=model.metadata.name,
                version=1,
                yaml=text,
                json_doc=model.model_dump(mode="json", by_alias=True, exclude_none=True),
                checksum=path.name,
            )
            session.add(row)
            await session.flush()
            workflows[model.metadata.name] = row.id
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=app_slug,
            plugin="field-desk",
            app_name="field-desk",
            plugin_version="1.0.0",
            plugin_digest=digest,
            customer=app_slug.title(),
            status="ready",
            language=language,
            time_zone=time_zone,
            settings=settings or {"trade_name": "Acme *works*", "vat_rate": 10},
        )
        user = User(email=email or f"{app_slug}@example.org", display_name=app_slug)
        session.add_all([installation, user])
        await session.flush()
        session.add(
            AppGrant(org_id=organisation.id, installation_id=installation.id, user_id=user.id, role=role)
        )
        opened = await open_app_session(
            session,
            user,
            installation_id=installation.id,
            client="browser",
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        value = app_session_value(opened, get_settings())
        scene = Scene(
            organisation.id,
            project.id,
            installation.id,
            app_slug,
            digest,
            user.id,
            {"Authorization": f"Bearer cha_{value}"},
            workflows,
            org,
        )
    document = document or _manifest()
    plugin_files._apps[(scene.org_id, digest, "field-desk")] = plugin_files.AppFiles(
        document=document, texts=document.get("texts") or {}, pages={}, icon=b""
    )
    return scene


async def _add(row: Any) -> str:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(row)
        await session.flush()
        return str(row.id)


async def _set(model: Any, row_id: str, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(model, row_id)
        for name, value in values.items():
            setattr(row, name, value)


async def _item(
    scene: Scene,
    workflow: str = "request",
    state: str = "open",
    fields: dict[str, Any] | None = None,
    *,
    key: str | None = None,
    **more: Any,
) -> str:
    from tranibor_api.db.models import WorkItem

    key = key or f"{scene.app}-{next(_NUMBERS)}"
    return await _add(
        WorkItem(
            project_id=scene.project_id,
            tracker_key=key,
            title=f"Title {key}",
            state=state,
            workflow_def_id=scene.workflows.get(workflow),
            fields=fields or {},
            **more,
        )
    )


async def _ask(
    scene: Scene, item: str, transition: str, *, kind: str = "approval", payload: Any = None, **more: Any
) -> str:
    from tranibor_api.db.models import HumanRequest

    return await _add(
        HumanRequest(
            work_item_id=item,
            project_id=scene.project_id,
            transition_id=transition,
            kind=kind,
            payload=payload or {},
            requested_at=more.pop("requested_at", datetime.now(UTC)),
            **more,
        )
    )


async def _output(
    scene: Scene,
    item: str,
    name: str,
    content: Any,
    *,
    version: int = 1,
    type_: str = "markdown",
    media_type: str = "text/markdown",
    run_id: str = "run-1",
    digest: str | None = None,
) -> str:
    from tranibor_api.db.models import ArtifactRecord

    data = inline_bytes(content)
    return await _add(
        ArtifactRecord(
            org_id=scene.org_id,
            work_item_id=item,
            name=name,
            version=version,
            type=type_,
            kind="document",
            media_type=media_type,
            digest=digest or artifact_digest(data),
            size=len(data),
            content=content,
            run_id=run_id,
        )
    )


TASK = {
    "form": {
        "type": "object",
        "required": ["message"],
        "properties": {"message": {"type": "string", "title": "Message"}},
    },
    "choices": [
        {
            "transition_id": "t-approve",
            "kind": "task",
            "form": {
                "type": "object",
                "required": ["message"],
                "properties": {"message": {"type": "string", "title": "Message"}},
            },
        },
        {"transition_id": "t-drop", "kind": "approval"},
    ],
}


async def _reminder(scene: Scene, fields: dict[str, Any] | None = None, **more: Any) -> tuple[str, str]:
    """A reminder drafted, its invoice and its text written, the owner asked."""
    item = await _item(
        scene,
        "reminder",
        "drafted",
        fields if fields is not None else {"client": "Camille", "amount": 480, "due_on": "2026-12-12"},
        **more,
    )
    await _output(scene, item, "message", "A kind reminder.")
    await _output(scene, item, "invoice", "%PDF-1.4", type_="markdown", media_type="application/pdf")
    return item, await _ask(scene, item, "t-approve", kind="task", payload=TASK)
