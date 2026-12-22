"""A knowledge base's properties, edited from its page (OR-1222-knowledge-page): its name and its description.

`PATCH /orgs/{org}/knowledge/{slug}` already took both; what it could not do was remove a description (an
explicit `null` was read as "unchanged") or refuse a name of blanks. Both are the edit form's daily gestures.
"""

from __future__ import annotations

from httpx import AsyncClient
from sqlalchemy import select

from .conftest import login
from .kits.knowledge import BASE, create_base


async def _updates() -> list[dict[str, object]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        query = select(AuditLog).where(AuditLog.action == "knowledge.update")
        return [dict(row.payload) for row in (await session.execute(query)).scalars()]


async def test_a_curator_renames_a_base_and_rewrites_its_description(client: AsyncClient, admin: str) -> None:
    await create_base(client, "brand", description="Old words.")
    changed = await client.patch(
        f"{BASE}/brand", json={"name": "  Brand book  ", "description": "  How we write and draw.  "}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["name"] == "Brand book", "the name is kept without its surrounding blanks"
    assert changed.json()["description"] == "How we write and draw."
    read = (await client.get(f"{BASE}/brand")).json()
    assert (read["name"], read["description"]) == ("Brand book", "How we write and draw.")
    assert read["slug"] == "brand", "the slug is the base's address: renaming never moves it"
    assert [u["changes"] for u in await _updates()] == [["description", "name"]]


async def test_a_null_or_blank_description_removes_it_and_an_absent_one_keeps_it(
    client: AsyncClient, admin: str
) -> None:
    await create_base(client, "brand", description="Kept.")
    kept = await client.patch(f"{BASE}/brand", json={"name": "Brand"})
    assert kept.status_code == 200 and kept.json()["description"] == "Kept.", "absent: unchanged"
    removed = await client.patch(f"{BASE}/brand", json={"description": None})
    assert removed.status_code == 200, removed.text
    assert removed.json()["description"] is None, "an explicit null removes the description"
    assert (await client.get(f"{BASE}/brand")).json()["description"] is None
    await client.patch(f"{BASE}/brand", json={"description": "Back."})
    blank = await client.patch(f"{BASE}/brand", json={"description": "   "})
    assert blank.status_code == 200 and blank.json()["description"] is None, "blank is no description"


async def test_a_name_of_blanks_is_refused_like_an_empty_one(client: AsyncClient, admin: str) -> None:
    await create_base(client, "brand")
    for name in ("", "   "):
        refused = await client.patch(f"{BASE}/brand", json={"name": name})
        assert refused.status_code == 422, (name, refused.text)
    assert (await client.get(f"{BASE}/brand")).json()["name"] == "Brand"
    assert await _updates() == [], "a refused edit leaves no audit event"


async def test_a_member_who_cannot_edit_the_base_cannot_remove_its_description(
    client: AsyncClient, admin: str
) -> None:
    await create_base(client, "brand", description="Kept.")
    member = {"email": "dev@northwind.dev", "role": "contributor"}
    await client.post("/api/v1/orgs/northwind/members", json=member)
    await login(client, "dev@northwind.dev")
    for body in ({"description": None}, {"description": "Mine now."}, {"name": "Mine"}):
        refused = await client.patch(f"{BASE}/brand", json=body)
        assert refused.status_code == 403, (body, refused.text)
    await login(client, "admin@northwind.dev")
    assert (await client.get(f"{BASE}/brand")).json()["description"] == "Kept."
