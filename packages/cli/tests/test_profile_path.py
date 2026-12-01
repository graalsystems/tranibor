"""The CLI's profile is `~/.config/tranibor/config.json`; the former one is no longer read (ADR 0226 R5).

ADR 0226 R5 read the former profile when the new one was absent, through 0.31.x. Since 0.32.0 it is
never read: a CLI with only the former file is not signed in, and says so once.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx
from httpx import Response
from tranibor_cli import client as client_module
from tranibor_cli.client import Profile
from typer.testing import CliRunner

API = "http://api.test"
#: The module's own values, read at import: the suite's fixtures point them at temporary files later.
DEFAULT, FORMER_PATH = client_module.DEFAULT_CONFIG_PATH, client_module.FORMER_CONFIG_PATH
FORMER = {"api_url": "http://former.test", "token": "chg_former", "org": "acme"}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home whose profile is the default one: `TRANIBOR_CONFIG` names nothing."""
    default = tmp_path / ".config" / "tranibor" / "config.json"
    monkeypatch.setattr(client_module, "DEFAULT_CONFIG_PATH", default)
    monkeypatch.setattr(
        client_module, "FORMER_CONFIG_PATH", tmp_path / ".config" / "choregos" / "config.json"
    )
    monkeypatch.setattr(client_module, "CONFIG_PATH", default)
    monkeypatch.setattr(client_module, "_SAID", set())
    for name in ("TRANIBOR_API_URL", "TRANIBOR_TOKEN", "TRANIBOR_ORG"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _write(path: Path, data: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_the_profile_s_place_is_named_tranibor() -> None:
    assert DEFAULT.parts[-3:] == (".config", "tranibor", "config.json")
    assert FORMER_PATH.parts[-3:] == (".config", "choregos", "config.json")


def test_the_former_profile_is_not_read_and_is_said_once(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(client_module.FORMER_CONFIG_PATH, FORMER)
    assert client_module.profile_path() is None
    assert Profile.load() == Profile(api_url="http://localhost:8000", token="", org="")
    Profile.load()
    said = capsys.readouterr().err
    assert said.count("is no longer read") == 1, said
    assert str(client_module.FORMER_CONFIG_PATH) in said and "tranibor login" in said


def test_nothing_is_said_without_a_former_profile(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert Profile.load().token == ""
    assert capsys.readouterr().err == ""


def test_nothing_is_said_when_the_new_profile_is_there(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(client_module.FORMER_CONFIG_PATH, FORMER)
    _write(client_module.DEFAULT_CONFIG_PATH, {**FORMER, "token": "chg_new"})
    assert client_module.profile_path() == client_module.DEFAULT_CONFIG_PATH
    assert Profile.load().token == "chg_new"
    assert capsys.readouterr().err == ""


def test_a_file_named_by_the_variable_is_never_swapped_for_the_former_one(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(client_module.FORMER_CONFIG_PATH, FORMER)
    monkeypatch.setattr(client_module, "CONFIG_PATH", home / "elsewhere.json")
    assert client_module.profile_path() is None
    assert Profile.load().token == ""


@respx.mock
def test_login_writes_the_new_profile_and_leaves_the_former_untouched(home: Path) -> None:
    from tranibor_cli.main import app

    _write(client_module.FORMER_CONFIG_PATH, {**FORMER, "api_url": API})
    before = client_module.FORMER_CONFIG_PATH.read_bytes()
    respx.get(f"{API}/api/v1/me").mock(return_value=Response(200, json={"email": "v@example.test"}))
    respx.get(f"{API}/api/v1/orgs").mock(return_value=Response(200, json={"items": [], "next_cursor": None}))
    result = CliRunner().invoke(app, ["login", "--api-url", API, "--token", "chg_new"])
    assert result.exit_code == 0, result.output
    written = json.loads(client_module.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    # The former profile's organisation is not carried over: its file is not read.
    assert written == {"api_url": API, "token": "chg_new", "org": ""}
    assert client_module.FORMER_CONFIG_PATH.read_bytes() == before
