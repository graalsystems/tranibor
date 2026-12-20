"""The Teams application that carries the organisation's bot: what Teams checks on upload."""

from __future__ import annotations

import io
import json
import struct
import zipfile

import pytest
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.notices import NoticeSpec
from tranibor_adapters.notify.teams_package import SITE, teams_package

BOT = {"app_id": "11111111-2222-3333-4444-555555555555", "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"}


def _open(console: str = "https://console.example") -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(teams_package(BOT, console).content))


def test_the_manifest_names_the_bot_and_stays_within_the_limits_of_teams() -> None:
    archive = _open("https://console.example/")
    assert archive.namelist() == ["manifest.json", "color.png", "outline.png"]
    manifest = json.loads(archive.read("manifest.json"))
    assert manifest["id"] == BOT["app_id"]
    bot = {"botId": BOT["app_id"], "scopes": ["personal", "team"], "isNotificationOnly": True}
    assert manifest["bots"] == [bot]
    assert manifest["developer"]["websiteUrl"] == "https://console.example"
    assert len(manifest["name"]["short"]) <= 30 and len(manifest["description"]["short"]) <= 80
    assert [part.isdigit() for part in manifest["version"].split(".")] == [True] * 3


def test_a_bot_added_to_a_team_declares_the_channel_features_teams_now_requires() -> None:
    manifest = json.loads(_open().read("manifest.json"))
    assert manifest["supportsChannelFeatures"] == "tier1"
    assert tuple(int(part) for part in manifest["manifestVersion"].split(".")) >= (1, 25)
    assert manifest["$schema"].endswith(f"/v{manifest['manifestVersion']}/MicrosoftTeams.schema.json")
    assert "supportedChannelTypes" not in manifest


@pytest.mark.parametrize(("icon", "side"), [("color.png", 192), ("outline.png", 32)])
def test_the_icons_have_the_size_teams_asks_for(icon: str, side: int) -> None:
    data = _open().read(icon)
    assert data.startswith(b"\x89PNG") and struct.unpack(">II", data[16:24]) == (side, side)


def test_an_installation_without_https_names_the_product_s_site() -> None:
    manifest = json.loads(_open("http://localhost:3000").read("manifest.json"))
    assert {manifest["developer"][k] for k in ("websiteUrl", "privacyUrl", "termsOfUseUrl")} == {SITE}


def test_one_connector_gives_the_same_file_twice() -> None:
    assert teams_package(BOT, "https://a.example").content == teams_package(BOT, "https://a.example").content


def test_a_bot_that_is_no_guid_is_refused() -> None:
    with pytest.raises(ConfigurationError):
        teams_package({**BOT, "app_id": "bot"}, "https://a.example")


def test_a_provider_declares_its_package_whole() -> None:
    with pytest.raises(ValueError, match="package"):
        NoticeSpec("Acme", "email", package_name="acme.zip")
