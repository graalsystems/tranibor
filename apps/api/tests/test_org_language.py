"""The organisation's console language (ADR 0241, #2398).

`PATCH /orgs/{org}` with `language`: `en` or `fr`, `null` to follow each person's browser again; stored
under `settings["language"]`, shown in `GET /orgs`, audited in `org.update`. A person's own choice in the
console wins over it; the organisation's decides for a person who chose none.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

ORG = "/api/v1/orgs"


async def _shown(client: AsyncClient) -> Any:
    (organisation,) = (await client.get(ORG)).json()["items"]
    return organisation["language"]


async def test_an_organisation_speaks_none_until_it_chooses(client: AsyncClient, admin: str) -> None:
    assert await _shown(client) is None


async def test_an_organisation_chooses_french_and_goes_back_to_the_browsers(
    client: AsyncClient, admin: str
) -> None:
    chosen = await client.patch(f"{ORG}/northwind", json={"language": "fr"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["language"] == "fr"
    assert await _shown(client) == "fr"
    unchanged = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert unchanged.json()["language"] == "fr", "absent leaves the choice as it is"
    reset = await client.patch(f"{ORG}/northwind", json={"language": None})
    assert reset.json()["language"] is None
    assert await _shown(client) is None


async def test_a_language_the_catalogue_does_not_hold_is_refused(client: AsyncClient, admin: str) -> None:
    refused = await client.patch(f"{ORG}/northwind", json={"language": "de"})
    assert refused.status_code == 422


async def test_only_its_administrator_chooses_the_organisation_s_language(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from .conftest import login

    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    refused = await client.patch(f"{ORG}/northwind", json={"language": "fr"})
    assert refused.status_code == 403, refused.text
    await login(client, "admin@northwind.dev")
    assert await _shown(client) is None
