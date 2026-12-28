"""What the contract of apps changes in the API already served (S112-10): the two organisation settings, and
the inputs declared before anything honours them, which are refused rather than ignored."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from tranibor_api.schemas.projects import OperationPatch, ProjectOperationPut
from tranibor_api.schemas.push import PushSubscriptionCreate
from tranibor_api.schemas.usage import UsageDepartments, UsageDoors, UsageFigures
from tranibor_core.app_settings import app_pages_of, apps_transcription_model_of

from .conftest import login

ORG = "/api/v1/orgs"


@pytest.mark.parametrize("model", [OperationPatch, ProjectOperationPut])
def test_after_person_is_refused_until_it_is_served(model: type[Any]) -> None:
    with pytest.raises(ValidationError, match="S112-66"):
        model.model_validate({"policy": "after_person"})
    assert model.model_validate({"policy": "approval"}).policy == "approval"


async def test_a_trigger_that_appends_is_accepted_and_kept(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    trigger = {"name": "mail", "workflow": "default-simple", "title": "x", "when_open": "append"}
    address = f"/api/v1/projects/{project['id']}"
    config = (await client.get(address)).json()["config"]
    saved = await client.patch(address, json={"config": {**config, "triggers": [trigger]}})
    assert saved.status_code == 200, saved.text
    (kept,) = (await client.get(address)).json()["config"]["triggers"]
    assert kept["when_open"] == "append"


async def test_a_schedule_s_time_zone_is_accepted_and_kept(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    schedule = {"name": "morning", "cron": "0 8 * * *", "time_zone": "Europe/Paris", "title": "x"}
    address = f"/api/v1/projects/{project['id']}"
    config = (await client.get(address)).json()["config"]
    saved = await client.patch(address, json={"config": {**config, "schedules": [schedule]}})
    assert saved.status_code == 200, saved.text
    (kept,) = (await client.get(address)).json()["config"]["schedules"]
    assert kept["time_zone"] == "Europe/Paris"
    unknown = {**schedule, "time_zone": "Mars/Olympus"}
    refused = await client.patch(address, json={"config": {**config, "schedules": [unknown]}})
    assert refused.status_code == 422, refused.text


async def test_the_organisation_s_settings_for_apps(client: AsyncClient, admin: str) -> None:
    async def shown() -> tuple[Any, Any]:
        (organisation,) = (await client.get(ORG)).json()["items"]
        return organisation["app_pages"], organisation["apps_transcription_model"]

    assert await shown() == ("on", None)
    chosen = await client.patch(
        f"{ORG}/northwind", json={"app_pages": "off", "apps_transcription_model": "speech-1"}
    )
    assert chosen.status_code == 200, chosen.text
    assert await shown() == ("off", "speech-1")
    await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert await shown() == ("off", "speech-1"), "a request without the fields leaves them"
    back = await client.patch(f"{ORG}/northwind", json={"app_pages": None, "apps_transcription_model": None})
    assert back.status_code == 200
    assert await shown() == ("on", None)
    for body in ({"app_pages": "maybe"}, {"apps_transcription_model": ""}):
        assert (await client.patch(f"{ORG}/northwind", json=body)).status_code == 422, body


async def test_only_its_administrator_changes_them(client: AsyncClient) -> None:
    await login(client, "nobody@example.com")
    for body in ({"app_pages": "off"}, {"apps_transcription_model": "speech-1"}):
        assert (await client.patch(f"{ORG}/northwind", json=body)).status_code == 403, body


def test_a_stored_value_that_is_no_choice_opens_no_page() -> None:
    assert app_pages_of(None) == "on" == app_pages_of({"apps.pages": "on"})
    assert app_pages_of({"apps.pages": "ON"}) == "off" == app_pages_of({"apps.pages": True})
    assert apps_transcription_model_of({"apps.transcription_model": 3}) is None


def test_usage_says_nothing_of_apps_until_they_are_counted() -> None:
    departments = UsageDepartments.model_construct()
    said = UsageFigures(departments=departments).model_dump(warnings=False)
    assert "app_people" not in said and "installed_apps" not in said
    assert UsageDoors().app == 0
    counted = UsageFigures(departments=departments, app_people=2, installed_apps=0)
    assert counted.model_dump(warnings=False)["installed_apps"] == 0


def test_a_device_may_ask_for_the_two_app_notices() -> None:
    body = {"endpoint": "https://push.example/x", "keys": {"p256dh": "a", "auth": "b"}, "device_name": "p"}
    asked = PushSubscriptionCreate.model_validate({**body, "kinds": ["app_decisions", "phone_outbox"]})
    assert asked.kinds == ["app_decisions", "phone_outbox"]
