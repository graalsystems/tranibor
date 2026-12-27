# SPDX-License-Identifier: Apache-2.0
"""What maintains the organisation reaches a confidential project too (ADR 0372 §4, `confidential.MAINTAINS`):
a person's erasure, a subject's, and the revocation of a runner, played by people who have no role there.

`test_confidential_writes.py` guards the list of those routes; here the list is what makes them work: each
scene fails when its route leaves it.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_contracts import Role
from tranibor_core import utcnow

from .kits import outpost_daemon as daemon_kit
from .kits import outpost_runs as runs_kit
from .kits import outposts as outposts_kit
from .kits.assistant_data import _conversation, _resolved, plugin_copy
from .kits.assistant_memory import ISIN, SUBJECT, _assistant, _open
from .test_agent_sessions import Upstream, upstream
from .test_confidential_projects import ADMIN, CONTRIBUTOR, KEY, ORG, SLUG, clients, payroll

__all__ = ["clients", "payroll", "upstream"]  # fixtures, used by name

ASSISTANT = "investment-assistant"


@pytest.fixture(autouse=True)
def door(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outposts and personal runners on, before the application is built: it mounts their routes then."""
    daemon_kit.key_wrapper(monkeypatch)
    outposts_kit.switch_on(monkeypatch)
    outposts_kit.configure(monkeypatch, personal_runners="on")


@pytest.fixture
def both_erasures(tmp_path: Path) -> Iterator[Path]:
    yield from plugin_copy(tmp_path, "by_user, by_subject")


async def _said_there(boss: AsyncClient, project_id: str) -> str:
    """A discussion with an assistant that `CONTRIBUTOR` held on the project before they lost their role on
    it, about a subject. Its id."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    conversation = await _open(await _assistant(boss), CONTRIBUTOR)
    await _resolved(conversation, messages=True)
    async with session_scope(orgs="*") as session:
        moved = update(AgentSessionRecord).where(AgentSessionRecord.id == conversation)
        await session.execute(moved.values(project_id=project_id))
    return conversation


async def test_a_person_erases_what_they_said_there(
    clients: dict[str, AsyncClient], payroll: dict[str, str], both_erasures: Path, upstream: Upstream
) -> None:
    conversation = await _said_there(clients[ADMIN], payroll["project"])
    person = clients[CONTRIBUTOR]
    assert (await person.get(f"/api/v1/projects/{payroll['project']}")).status_code == 404
    erased = await person.delete(f"/api/v1/me/assistants/{ORG}/{ASSISTANT}")
    assert erased.status_code == 200, erased.text
    assert erased.json()["conversations"] == 1 and SLUG not in erased.text
    assert await _conversation(conversation) is None


async def test_a_subject_is_erased_from_what_was_said_there(
    clients: dict[str, AsyncClient], payroll: dict[str, str], both_erasures: Path, upstream: Upstream
) -> None:
    conversation = await _said_there(clients[ADMIN], payroll["project"])
    erased = await clients[ADMIN].post(
        f"/api/v1/orgs/{ORG}/assistants/{ASSISTANT}/erasure", json={"mode": "erase", "subject": SUBJECT}
    )
    assert erased.status_code == 200, erased.text
    assert SLUG not in erased.text
    left = await _conversation(conversation)
    assert left is None or (ISIN not in str(left.messages) and ISIN not in str(left.title))


async def _person_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


@pytest.mark.parametrize(
    ("email", "route"),
    [
        (CONTRIBUTOR, "/me/runners/{org}/revocation"),
        (ADMIN, "/orgs/{org}/outposts/{outpost}/revoke"),
    ],
)
async def test_a_revoked_runner_gives_back_the_run_it_held_there(
    clients: dict[str, AsyncClient],
    payroll: dict[str, str],
    email: str,
    route: str,
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    person = clients[CONTRIBUTOR]
    daemon = await runs_kit.runner_daemon(person)
    runner = await runs_kit.runner_of(await _person_id(CONTRIBUTOR))
    team = await runs_kit.a_team_run(
        CONTRIBUTOR, work_owner=CONTRIBUTOR, executed_at=f"outpost:{runner.id}", credential="subscription"
    )
    await runs_kit.offer(team)
    assert [run["id"] for run in (await runs_kit.handed(daemon, person))["runs"]] == [team.id]
    async with session_scope(orgs="*") as session:
        moved = update(Run).where(Run.id == team.id)
        await session.execute(moved.values(project_id=payroll["project"], status="running"))
    path = route.format(org=ORG, outpost=runner.slug)
    revoked = await clients[email].post(f"/api/v1{path}")
    assert revoked.status_code == 200, revoked.text
    assert SLUG not in revoked.text
    closed = await runs_kit.run_row(team.id)
    assert closed.status == "failed"


async def test_the_code_sessions_of_an_organisation_leave_it_out_without_the_filter(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    """The administrator's list says so itself: a session that was not armed reads no more."""
    from tranibor_api.db.models import CodeSession, Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import Page
    from tranibor_api.rbac import Principal
    from tranibor_api.services import code_sessions

    now = utcnow()
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        open_one = Project(org_id=organisation.id, slug="open-one", name="Open", config={})
        session.add(open_one)
        await session.flush()
        for project_id in (open_one.id, payroll["project"]):
            session.add(
                CodeSession(
                    org_id=organisation.id,
                    project_id=project_id,
                    user_id=payroll["person"],
                    tool="claude-code",
                    credential="gateway",
                    opened_at=now,
                    expires_at=now + timedelta(hours=8),
                    last_seen_at=now,
                )
            )

    async def listed(confidential: dict[str, str]) -> set[str]:
        reader = Principal(
            user_id="u", email=ADMIN, org_roles={ORG: Role.ORG_ADMIN}, confidential=confidential
        )
        async with session_scope(orgs="*") as session:
            organisation = (await session.execute(select(Organization))).scalar_one()
            page = await code_sessions.list_org(
                session, reader, organisation, Page(), project=None, person=None, status=None
            )
            return {str(item.model_dump(mode="json")) for item in page.items}

    assert len(await listed({})) == 2, "both are there"
    (shown,) = await listed({KEY: payroll["project"]})
    assert "open-one" in shown and SLUG not in shown
