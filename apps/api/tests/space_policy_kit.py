"""Writing a project's policy in a test, a member's space included (ADR 0348 §6, S105-05).

Outside a personal installation nobody edits a space's policy through `PUT /projects/{id}/policy`: the
organisation's space policy is derived into it. A test about what a policy does to a turn or a run (a guard,
a cap, memory, the network) sets it where the derivation does, as the next active version of the space's
row; any other project's is written through the route, as its editor would."""

from __future__ import annotations

from httpx import AsyncClient


async def put_policy(client: AsyncClient, project_id: str, text: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import PolicyDef, Project
    from tranibor_api.db.session import in_platform_scope, session_scope
    from tranibor_api.services.spaces import is_space
    from tranibor_core.policy import parse_policy

    async with session_scope(orgs="*") as session, in_platform_scope(session):
        project = await session.get(Project, project_id)
        assert project is not None, project_id
        if is_space(project):
            policy = parse_policy(text)
            current = (
                await session.execute(
                    select(PolicyDef).where(PolicyDef.project_id == project_id, PolicyDef.is_active.is_(True))
                )
            ).scalar_one_or_none()
            version = policy.metadata.version
            if current is not None:
                current.is_active = False
                version = max(version, current.version + 1)
            session.add(
                PolicyDef(
                    project_id=project_id,
                    name=policy.metadata.name,
                    version=version,
                    yaml=text,
                    json_doc=policy.model_dump(mode="json", exclude_none=True),
                    is_active=True,
                )
            )
            return
    saved = await client.put(f"/api/v1/projects/{project_id}/policy", json={"yaml": text})
    assert saved.status_code == 200, saved.text
