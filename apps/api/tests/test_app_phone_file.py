# SPDX-License-Identifier: Apache-2.0
"""Where the phone application's file is (S112-57): three settings, given in `PublicApp.phone`."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from tranibor_api.config import Settings, get_settings

from .kits.app_people import a_customer as _customer

DIGEST = "0f" * 32
URL = "https://files.example.com/tranibor-phone-direct-1.2.3.apk"
SET = {"phone_apk_url": URL, "phone_apk_sha256": DIGEST, "phone_apk_version": "1.2.3"}


async def test_a_server_that_names_no_file_offers_no_application(client: AsyncClient, admin: str) -> None:
    customer = await _customer("north")
    read = await client.get(f"/api/v1/public/apps/northwind/{customer.app}")
    assert read.status_code == 200, read.text
    assert "phone" not in read.json()


async def test_the_app_gives_the_file_its_digest_and_its_version(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    customer = await _customer("north")
    for name, value in SET.items():
        monkeypatch.setattr(get_settings(), name, value)
    read = await client.get(f"/api/v1/public/apps/northwind/{customer.app}")
    assert read.status_code == 200, read.text
    assert read.json()["phone"] == {"url": URL, "sha256": DIGEST, "version": "1.2.3"}


def test_the_three_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in SET.items():
        monkeypatch.setenv(f"TRANIBOR_{name.upper()}", value.upper() if name.endswith("256") else value)
    settings = Settings(_env_file=None)
    assert (settings.phone_apk_url, settings.phone_apk_version) == (URL, "1.2.3")
    assert settings.phone_apk_sha256 == DIGEST  # as `sha256sum` writes it


@pytest.mark.parametrize(
    "change",
    [
        {"phone_apk_url": ""},
        {"phone_apk_sha256": ""},
        {"phone_apk_version": ""},
        {"phone_apk_url": "http://files.example.com/a.apk"},
        {"phone_apk_url": "javascript:alert(1)"},
        {"phone_apk_sha256": "0f" * 31},
        {"phone_apk_version": "latest"},
    ],
)
def test_a_half_or_wrong_offer_stops_the_start(change: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="TRANIBOR_PHONE_APK"):
        Settings(_env_file=None, **{**SET, **change})
