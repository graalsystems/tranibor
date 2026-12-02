"""CLI fixtures: no test meets the version check (S62-08) unless it asks for it."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from tranibor_testkit import cli_width

try:  # pytest-textual-snapshot 1.0 names the extension `_file_extension`; syrupy 5+ reads `file_extension`
    from pytest_textual_snapshot import SVGImageExtension

    SVGImageExtension.file_extension = "svg"

    # Rich prefixes every class and id of an exported SVG with `terminal-<adler32 of the drawn segments>`:
    # a number that moves with state no eye can see (style metadata, an offset), so two renders that look
    # the same carried two ids and a snapshot written on one commit failed on the next. Both sides of the
    # comparison drop the number: what a snapshot pins is the picture.
    _SVG_ID = re.compile(r"terminal-\d+-")

    def _without_the_id(text: Any) -> Any:
        return _SVG_ID.sub("terminal-", text) if isinstance(text, str) else text

    _serialize = SVGImageExtension.serialize
    # syrupy 5 names the reader `read_snapshot_data_from_location`, syrupy 4 (under pytest-textual-snapshot
    # 1.1.0, the version the lock holds since #2592) `_read_snapshot_data_from_location`: patch whichever
    # this environment has, or the conftest fails to load and takes the whole CLI suite with it.
    _READER = next(
        name
        for name in ("read_snapshot_data_from_location", "_read_snapshot_data_from_location")
        if hasattr(SVGImageExtension, name)
    )
    _read = getattr(SVGImageExtension, _READER)

    def _serialize_without_the_id(self: Any, data: Any, **kwargs: Any) -> Any:
        return _without_the_id(_serialize(self, data, **kwargs))

    def _read_without_the_id(self: Any, **kwargs: Any) -> Any:
        return _without_the_id(_read(self, **kwargs))

    SVGImageExtension.serialize = _serialize_without_the_id
    setattr(SVGImageExtension, _READER, _read_without_the_id)
except ImportError:  # the plugin is a test dependency of the workspace's snapshots only
    pass

OPENAPI = Path(__file__).resolve().parents[3] / "packages" / "contracts" / "openapi.yaml"


@pytest.fixture(autouse=True)
def _no_real_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    # `client.CONFIG_PATH` is read from the environment when the module is first imported: a suite that
    # imports it at collection (the workspace's) would freeze the developer's real profile for the ones
    # that import it later. A suite that wants a profile file points `CONFIG_PATH` at its own.
    from tranibor_cli import client

    monkeypatch.setattr(client, "CONFIG_PATH", tmp_path / "no-profile.json")
    # The former profile (ADR 0226 R5) is read only beside the default one; never the developer's either.
    monkeypatch.setattr(client, "FORMER_CONFIG_PATH", tmp_path / "no-former-profile.json")
    # Everything else derived from the home directory (profile, version-check cache, tokens) too (#1777).
    home = tmp_path_factory.mktemp("home")  # not under `tmp_path`: tests list that directory
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    monkeypatch.delenv("TRANIBOR_CONFIG", raising=False)


#: The width every CLI test's output is drawn at, whatever the terminal that runs the suite (#2280).
TEST_COLUMNS = cli_width.TEST_COLUMNS


@pytest.fixture(autouse=True)
def _a_terminal_width_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
    # A console built while `COLUMNS` was set keeps that width for good: each test gives every CLI console
    # back the width of the environment (`tranibor_testkit.cli_width`, shared with the API suite, #2356).
    cli_width.cli_consoles_follow_the_environment(monkeypatch)


@pytest.fixture(autouse=True)
def _currency_read_afresh() -> None:
    # The organisation's currency is read once a process (S67-25): each test reads it again.
    from tranibor_cli import money

    money.forget()


@pytest.fixture(autouse=True)
def _no_version_check(monkeypatch: pytest.MonkeyPatch) -> None:
    # The check reads `GET /edition` once a process and writes under ~/.cache: the suites mock
    # their own routes and must not write there. `test_self_update.py` turns it back on.
    monkeypatch.setenv("TRANIBOR_NO_VERSION_CHECK", "1")


@pytest.fixture(scope="session")
def contract() -> Any:
    """`contract(name, payload)`: the payload a test's fake API serves, validated against `openapi.yaml`'s
    schema of that name, so a fake cannot drift from what the platform answers (ADR 0005)."""
    import jsonschema
    import yaml
    from referencing import Registry, Resource
    from referencing.jsonschema import DRAFT202012

    document = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    registry = Registry().with_resource("openapi.yaml", Resource.from_contents(document, DRAFT202012))

    def check(name: str, payload: Any) -> Any:
        schema = {"$ref": f"openapi.yaml#/components/schemas/{name}"}
        jsonschema.Draft202012Validator(schema, registry=registry).validate(payload)
        return payload

    return check
