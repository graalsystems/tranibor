# SPDX-License-Identifier: Apache-2.0
"""The house assistant `ask` in every organisation, `@members`, and the resolution of a discussion (S63-51).

ADR 0236: the bundled plugin `ask` is installed STARTED for the audience `@members` in every
organisation (new, and existing ones at start-up), stopped on a regulated deployment
(`TRANIBOR_ASK_INSTALL_STOPPED`), and an administrator's stop or uninstall is final.
`POST /me/conversations` names what a discussion is about and the platform resolves the assistant: the
organisation's default for the scope, the house assistant, the first ready assistant of the person, or an
honest 409 `no_assistant_available`.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import FIXTURE as INVESTMENT
from .kits.assistant_install import MARKET, NEWS, _bind, _connector, _install, _member
from .kits.assistant_rights import ME, _as

ORG = "/api/v1/orgs/northwind"
ASK = Path(__file__).resolve().parents[3] / "plugins" / "ask"  # the real bundled plugin (S63-50)
MEMBER = "member@northwind.dev"
ADMIN = "admin@northwind.dev"


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    """The image's baked plugin directory, holding `ask` and the investment assistant."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(ASK, root / "ask" / "0.1.0")
    shutil.copytree(INVESTMENT, root / "investment-assistant" / "0.1.0")
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


async def _reconcile() -> list[tuple[str, str]]:
    from tranibor_api.services import ask_install

    return await ask_install.reconcile_all()


async def _ask(client: AsyncClient, org: str = "northwind") -> dict[str, Any] | None:
    await as_user(client, ADMIN)
    items = (await client.get(f"/api/v1/orgs/{org}/assistants")).json()["items"]
    return next((i for i in items if i["plugin"] == "ask"), None)


async def _settings(slug: str = "northwind") -> dict[str, Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        return dict(found.settings or {})


async def _set_setting(key: str, value: Any, slug: str = "northwind") -> None:
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = (await session.execute(select(Organization).where(Organization.slug == slug))).scalar_one()
        found.settings = {**(found.settings or {}), key: value}
        flag_modified(found, "settings")


# ───────────────────────────── installation ─────────────────────────────


async def test_a_new_organisation_gets_ask_started_for_every_member(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    from tranibor_api import edition
    from tranibor_api.services import org_setup

    edition.declare(edition.ENTERPRISE, features=frozenset({"multi-org"}))
    try:
        created = await client.post("/api/v1/orgs", json={"slug": "fresh", "name": "Fresh"})
        assert created.status_code == 201, created.text
    finally:
        edition.reset()
    await org_setup.drain()  # installed after the answer (OR-1204-18)
    house = await _ask(client, "fresh")
    assert house is not None, "the organisation was created without its house assistant"
    assert (house["status"], house["audience_groups"], house["owner_groups"]) == ("ready", ["@members"], [])
    assert house["stopped"] is None


async def test_an_existing_organisation_gets_ask_started_by_the_reconcile(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    assert await _ask(client) is None
    assert await _reconcile() == [("northwind", "installed")]
    house = await _ask(client)
    assert house is not None
    assert (house["status"], house["audience_groups"], house["owner_groups"]) == ("ready", ["@members"], [])
    assert house["stopped"] is None
    assert (await _settings())["ask"]["started"] is True
    assert await _reconcile() == [("northwind", "decided")], "a second pass changes nothing"


async def test_an_organisation_without_the_plugin_is_retried_not_marked(
    client: AsyncClient, admin: str, org: str
) -> None:
    assert await _reconcile() == [("northwind", "unavailable")]
    assert "ask" not in await _settings(), "no marker: the next start-up tries again"


async def test_a_regulated_deployment_installs_ask_stopped(
    client: AsyncClient, admin: str, org: str, offline: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import config
    from tranibor_api.services import ask_install

    # the real signal: the deployment's environment variable, read through Settings
    monkeypatch.setenv("TRANIBOR_ASK_INSTALL_STOPPED", "true")
    regulated = config.Settings()
    assert regulated.ask_install_stopped is True
    assert config.Settings.model_fields["ask_install_stopped"].default is False, "started unless declared"
    assert await ask_install.reconcile_all(regulated) == [("northwind", "installed")]
    house = await _ask(client)
    assert house is not None
    assert (house["status"], house["audience_groups"]) == ("suspended", ["@members"])
    assert house["stopped"] is not None
    assert (await _settings())["ask"]["started"] is False


async def test_an_administrators_stop_is_respected_after_a_restart(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    await _reconcile()
    stopped = await client.post(f"{ORG}/assistants/ask/stop", json={"reason": "not yet"})
    assert stopped.status_code == 200, stopped.text
    assert await _reconcile() == [("northwind", "decided")]
    house = await _ask(client)
    assert house is not None and house["stopped"] is not None
    resumed = await client.post(f"{ORG}/assistants/ask/resume")
    assert resumed.status_code == 200, resumed.text
    await _reconcile()
    after = await _ask(client)
    assert after is not None and after["stopped"] is None, "a restart never stops nor starts it again"


async def test_an_uninstall_is_respected_forever(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    await _reconcile()
    removed = await client.delete(f"{ORG}/assistants/ask")
    assert removed.status_code == 204, removed.text
    assert await _reconcile() == [("northwind", "decided")]
    assert await _ask(client) is None, "the platform does not bring it back"


# ───────────────────────────── @members ─────────────────────────────


async def test_members_includes_an_administrator_and_a_member_and_excludes_the_others(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _reconcile()
    await add_member(client, MEMBER, "contributor")
    for email in (ADMIN, MEMBER):
        person = await _as(app, email)
        slugs = [a["slug"] for a in (await person.get(f"{ME}/assistants")).json()["items"]]
        assert "ask" in slugs, f"{email} holds a role in the organisation and must reach Ask"


def test_members_excludes_a_person_without_a_role_here_and_a_person_of_another_organisation() -> None:
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.rbac import Permission, Principal, Role
    from tranibor_api.services.assistant_access import holds

    row = AssistantInstallation(audience_groups=["@members"], owner_groups=[])
    here = Principal(user_id="u1", email="a@x", org_roles={"northwind": Role.ORG_ADMIN})
    member = Principal(user_id="u2", email="b@x", org_roles={"northwind": Role.CONTRIBUTOR})
    elsewhere = Principal(
        user_id="u3", email="c@x", org_roles={"second": Role.ORG_ADMIN}, groups=["investors"]
    )
    nobody = Principal(user_id="u4", email="d@x")
    use = Permission.ASSISTANT_USE
    assert holds(here, use, "northwind", row), "administrators are members"
    assert holds(member, use, "northwind", row)
    assert not holds(elsewhere, use, "northwind", row), "a role in another organisation is no role here"
    assert not holds(nobody, use, "northwind", row)
    listed = AssistantInstallation(audience_groups=["investors"], owner_groups=[])
    assert not holds(member, use, "northwind", listed), "`@members` is not implied by another audience"


async def test_members_is_an_audience_and_never_an_owner(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    await _reconcile()
    refused = await client.patch(f"{ORG}/assistants/ask", json={"owner_groups": ["@members"]})
    assert refused.status_code == 422, refused.text
    unknown = await client.patch(f"{ORG}/assistants/ask", json={"audience_groups": ["@everyone"]})
    assert unknown.status_code == 422, unknown.text
    kept = (await client.get(f"{ORG}/assistants/ask")).json()
    assert (kept["owner_groups"], kept["audience_groups"]) == ([], ["@members"])


# ───────────────────────────── the resolution ─────────────────────────────

OPEN = f"{ME}/conversations"


async def _investment(client: AsyncClient, audience: list[str]) -> None:
    await as_user(client, ADMIN)
    assert (
        await client.post(
            f"{ORG}/plugins/install",
            json={"source": "offline", "name": "investment-assistant", "version": "0.1.0"},
        )
    ).status_code == 201
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    assert (await _install(client, audience_groups=audience)).status_code == 201
    await _bind(client, "news", "news-feed")
    await _bind(client, "market_data", "markets")


async def test_the_house_assistant_answers_when_no_default_is_set(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _reconcile()
    await _investment(client, ["investors"])
    await _member(client, MEMBER, ["investors"])
    person = await _as(app, MEMBER)
    opened = await person.post(OPEN, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"


async def test_a_ready_default_in_the_audience_wins_over_the_house_assistant(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _reconcile()
    await _investment(client, ["investors"])
    assert (
        await client.put(f"{ORG}/assistant-defaults", json={"organisation": "investment-assistant"})
    ).status_code == 200
    await _member(client, MEMBER, ["investors"])
    person = await _as(app, MEMBER)
    opened = await person.post(OPEN, json={})
    assert opened.json()["assistant"] == "investment-assistant"
    await _member(client, "other@northwind.dev", [])
    outsider = await _as(app, "other@northwind.dev")
    fallback = await outsider.post(OPEN, json={})
    assert fallback.json()["assistant"] == "ask", "a default the person is not in the audience of is skipped"


async def test_a_default_that_is_not_ready_is_skipped_and_one_cannot_be_set(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _reconcile()
    await _investment(client, ["investors"])
    await client.put(f"{ORG}/assistant-defaults", json={"organisation": "investment-assistant"})
    stopped = await client.post(f"{ORG}/assistants/investment-assistant/stop", json={"reason": "check"})
    assert stopped.status_code == 200, stopped.text
    await _member(client, MEMBER, ["investors"])
    person = await _as(app, MEMBER)
    assert (await person.post(OPEN, json={})).json()["assistant"] == "ask"
    refused = await client.put(f"{ORG}/assistant-defaults", json={"project": "investment-assistant"})
    assert refused.status_code == 422, "a stopped assistant is not ready"


async def test_the_first_ready_assistant_of_the_audience_answers_without_a_house_assistant(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _investment(client, ["investors"])
    await _member(client, MEMBER, ["investors"])
    person = await _as(app, MEMBER)
    opened = await person.post(OPEN, json={})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "investment-assistant"


async def test_no_assistant_is_an_honest_conflict_with_a_code(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    empty = await person.post(OPEN, json={})
    assert empty.status_code == 409, empty.text
    assert empty.json()["code"] == "no_assistant_available"


async def test_reuse_latest_open_returns_the_same_discussion_within_a_day(
    client: AsyncClient, admin: str, org: str, offline: Path, app: Any
) -> None:
    await _reconcile()
    await add_member(client, MEMBER, "contributor")
    person = await _as(app, MEMBER)
    first = await person.post(OPEN, json={"reuse": "latest_open"})
    assert first.status_code == 201, first.text
    again = await person.post(OPEN, json={"reuse": "latest_open"})
    assert (again.status_code, again.json()["id"]) == (200, first.json()["id"])
    fresh = await person.post(OPEN, json={})
    assert fresh.status_code == 201 and fresh.json()["id"] != first.json()["id"], "without `reuse`, a new one"
    # another focus is another discussion
    from sqlalchemy import update
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        await session.execute(update(AgentSessionRecord).values(last_activity_at=utcnow().replace(year=2020)))
    stale = await person.post(OPEN, json={"reuse": "latest_open"})
    assert stale.status_code == 201, "nothing was active in the last 24 hours"


async def test_uninstalling_an_assistant_clears_the_default_that_named_it(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    await _investment(client, ["investors"])
    assert (
        await client.put(f"{ORG}/assistant-defaults", json={"project": "investment-assistant"})
    ).status_code == 200
    removed = await client.delete(f"{ORG}/assistants/investment-assistant")
    assert removed.status_code == 204, removed.text
    assert (await client.get(f"{ORG}/assistant-defaults")).json()["project"] is None


# ───────────────────────── the house assistant follows the core (S63-159, ADR 0352) ─────────────────────────


def _older_ask(root: Path, version: str) -> None:
    """A copy of the bundled `ask` that says it is `version`: what an organisation installed long ago."""
    shutil.copytree(ASK, root / "ask" / version)
    manifest = root / "ask" / version / "plugin.yaml"
    text = manifest.read_text(encoding="utf-8")
    shipped = _shipped()
    assert f"version: {shipped}" in text
    manifest.write_text(text.replace(f"version: {shipped}", f"version: {version}", 1), encoding="utf-8")


def _shipped() -> str:
    import yaml

    return str(yaml.safe_load((ASK / "plugin.yaml").read_text(encoding="utf-8"))["metadata"]["version"])


async def _plugin_row() -> Any:
    from sqlalchemy import select
    from tranibor_api.db.models import OrgPlugin
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = (await session.execute(select(OrgPlugin).where(OrgPlugin.name == "ask"))).scalar_one()
        return found.version, found.installed_by


@pytest.fixture
def old_install(offline: Path) -> Path:
    """The organisation first met the core when it shipped `ask` 0.3.0 only."""
    shutil.rmtree(offline / "ask" / "0.1.0")
    _older_ask(offline, "0.3.0")
    return offline


async def _ship_current(root: Path) -> None:
    shutil.copytree(ASK, root / "ask" / "current")


async def test_an_ask_older_than_the_core_ships_is_upgraded_keeping_what_the_organisation_set(
    client: AsyncClient, admin: str, org: str, old_install: Path
) -> None:
    assert await _reconcile() == [("northwind", "installed")]
    assert (await _plugin_row())[0] == "0.3.0"
    overrides = {"budget": {"per_user_month_usd": 3}}
    patched = await client.patch(f"{ORG}/assistants/ask", json={"policy_overrides": overrides})
    assert patched.status_code == 200, patched.text
    stopped = await client.post(f"{ORG}/assistants/ask/stop", json={"reason": "not yet"})
    assert stopped.status_code == 200, stopped.text
    assert await _reconcile() == [("northwind", "decided")], "nothing newer is shipped yet"

    await _ship_current(old_install)
    assert await _reconcile() == [("northwind", "upgraded")]
    assert (await _plugin_row())[0] == _shipped()
    house = (await client.get(f"{ORG}/assistants/ask")).json()
    assert house["policy_overrides"] == overrides, "the organisation's overrides survive"
    assert house["stopped"] is not None, "a stopped Ask stays stopped"
    assert house["audience_groups"] == ["@members"]
    assert await _reconcile() == [("northwind", "decided")], "a second pass changes nothing"
    audit = await _audit_actions()
    assert audit.count("assistant.house_upgraded") == 1


async def _audit_actions() -> list[str]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return [a for (a,) in (await session.execute(select(AuditLog.action))).all()]


async def test_an_ask_an_administrator_upgraded_without_a_hold_is_still_followed(
    client: AsyncClient, admin: str, org: str, old_install: Path
) -> None:
    """Production's shape: default, `offline`, `installed_by` a person. A routine upgrade is no hold."""
    await _reconcile()
    _older_ask(old_install, "0.3.5")
    moved = await client.post(f"{ORG}/plugins/ask/upgrade", json={"version": "0.3.5"})
    assert moved.status_code == 200, moved.text
    assert (await _plugin_row()) == ("0.3.5", ADMIN), "installed by a person"
    await _ship_current(old_install)
    assert await _reconcile() == [("northwind", "upgraded")]
    assert (await _plugin_row())[0] == _shipped()


async def test_a_held_ask_is_never_moved_until_the_hold_is_released(
    client: AsyncClient, admin: str, org: str, old_install: Path
) -> None:
    await _reconcile()
    _older_ask(old_install, "0.3.5")
    held = await client.post(f"{ORG}/plugins/ask/upgrade", json={"version": "0.3.5", "hold": True})
    assert held.status_code == 200, held.text
    assert (await _settings())["ask"]["held_version"] == "0.3.5"
    await _ship_current(old_install)
    assert await _reconcile() == [("northwind", "decided")]
    assert (await _plugin_row())[0] == "0.3.5", "a held Ask is never moved"
    released = await client.post(f"{ORG}/plugins/ask/upgrade", json={"version": "0.3.5", "hold": False})
    assert released.status_code == 200, released.text
    assert "held_version" not in (await _settings())["ask"]
    assert await _reconcile() == [("northwind", "upgraded")]
    assert (await _plugin_row())[0] == _shipped()


async def test_a_hold_is_for_ask_alone(client: AsyncClient, admin: str, org: str, offline: Path) -> None:
    await _investment(client, ["investors"])
    refused = await client.post(f"{ORG}/plugins/investment-assistant/upgrade", json={"hold": True})
    assert refused.status_code == 422, refused.text


async def test_a_newer_ask_is_never_downgraded_and_a_new_major_is_left_to_an_administrator(
    client: AsyncClient, admin: str, org: str, offline: Path
) -> None:
    await _reconcile()
    assert (await _plugin_row())[0] == _shipped()
    shutil.rmtree(offline / "ask" / "0.1.0")
    _older_ask(offline, "0.2.0")
    assert await _reconcile() == [("northwind", "decided")], "the supply is older: no downgrade"
    assert (await _plugin_row())[0] == _shipped()
    shutil.rmtree(offline / "ask" / "0.2.0")
    _older_ask(offline, "1.0.0")
    assert await _reconcile() == [("northwind", "decided")], "another major is an administrator's gesture"
    assert (await _plugin_row())[0] == _shipped()


async def test_an_uninstalled_ask_is_not_brought_back_by_a_newer_one(
    client: AsyncClient, admin: str, org: str, old_install: Path
) -> None:
    await _reconcile()
    assert (await client.delete(f"{ORG}/assistants/ask")).status_code == 204
    await _ship_current(old_install)
    assert await _reconcile() == [("northwind", "decided")]
    assert await _ask(client) is None
