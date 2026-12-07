# SPDX-License-Identifier: Apache-2.0
"""A person's own runner in the suite's scene (S89-17, ADR 0262): the fixture's project made Ada's personal
space, with the policy that places its runs on her runner, and her runner in its organisation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

#: How the work owner is named to whoever sees the run.
OWNER = "Ada Lovelace"


async def ada_s_space_and_runner(setup: Any) -> tuple[str, str]:
    """The fixture's project made Ada's personal space (ADR 0134), with the policy that places its runs on her
    runner (`sandbox.personal_runner`, S89-18), and Ada's runner in its organisation (ADR 0262 §1). Returns
    her id and her runner's."""
    from tranibor_api.db.models import Outpost, PolicyDef, Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope() as session:
        row = (
            await session.execute(
                select(PolicyDef).where(
                    PolicyDef.project_id == setup.project_id, PolicyDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        policy = policy_model(row).model_dump(mode="json", exclude_none=True)
        policy["sandbox"]["personal_runner"] = {"placement": "required", "credential": ["subscription"]}
        # Masking is on by default (S91-07) and a subscription run never crosses the gateway that masks.
        policy["sandbox"]["llm_security_analyzer"] = False
        row.json_doc = policy
        ada = User(email="ada@northwind.dev", display_name=OWNER)
        session.add(ada)
        await session.flush()
        project = await session.get(Project, setup.project_id)
        assert project is not None
        project.kind, project.owner_user_id = "personal", ada.id
        runner = Outpost(
            org_id=project.org_id,
            slug="personal-0123456789ab",
            display_name="Ada's runner",
            capabilities=["runs"],
            owner_user_id=ada.id,
        )
        session.add(runner)
        await session.flush()
        return str(ada.id), str(runner.id)


__all__ = ["OWNER", "ada_s_space_and_runner"]
