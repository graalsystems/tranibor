# SPDX-License-Identifier: Apache-2.0
"""The pages a partner ships an app with (S112-72): what they show is what the platform takes.

`docs/apps.md` holds a whole plugin, one file a block (its first line names the file) and a last block of
optional keys (`# app`). Both are written to a folder and given to `tranibor plugin validate`. The other two
pages are held to what they name: commands, operations of the contract, labels of the console.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
import yaml
from tranibor_cli.main import app as cli
from typer.testing import CliRunner

from .test_site_build_integrate import _cli_problem

ROOT = Path(__file__).resolve().parents[2]
PAGES = [ROOT / "docs" / name for name in ("apps.md", "app-customer.md", "app-phone.md")]
APPS = PAGES[0].read_text(encoding="utf-8")
FENCE = re.compile(r"^```([a-z]*)\n(.*?)^```$", re.M | re.S)
NAMED = re.compile(r"\A(?:# file: (\S+)|<!-- file: (\S+) -->)\n")
SCHEMA = json.loads((ROOT / "packages/contracts/schemas/app.schema.json").read_text(encoding="utf-8"))


def _files() -> dict[str, str]:
    found = {}
    for _, block in FENCE.findall(APPS):
        if named := NAMED.match(block):
            found[named.group(1) or named.group(2)] = block[named.end() :]
    return found


def _extras() -> str:
    (block,) = [block for _, block in FENCE.findall(APPS) if block.startswith("# app\n")]
    return str(block)


def _write(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def _validate(folder: Path) -> tuple[int, str]:
    result = CliRunner().invoke(cli, ["plugin", "validate", str(folder)])
    return result.exit_code, result.output


def test_every_yaml_block_of_the_three_pages_is_one_of_the_example() -> None:
    """A block that no test reads would be YAML nobody validated."""
    for page in PAGES:
        for language, block in FENCE.findall(page.read_text(encoding="utf-8")):
            if language in ("yaml", "yml"):
                assert page.name == "apps.md", page.name
                assert NAMED.match(block) or block.startswith("# app\n"), block[:80]


def test_the_example_is_a_valid_plugin_with_no_warning(tmp_path: Path) -> None:
    code, said = _validate(_write(tmp_path, _files()))
    assert code == 0, said
    assert "!" not in said, said


def test_the_optional_keys_are_valid_on_the_example(tmp_path: Path) -> None:
    files = _files()
    files["apps/desk.yaml"] += _extras()
    code, said = _validate(_write(tmp_path, files))
    assert code == 0, said


def test_the_example_data_is_written_from_it(tmp_path: Path) -> None:
    """`app example --force`, as the page says, on the page's own files."""
    folder = _write(tmp_path, _files())
    result = CliRunner().invoke(cli, ["app", "example", str(folder), "--force"])
    assert result.exit_code == 0, result.output
    assert yaml.safe_load((folder / "examples/apps/desk.yaml").read_text(encoding="utf-8"))["items"]


def test_what_the_example_sends_is_listed_as_leaving() -> None:
    """`validate` says nothing of an operation left out of `needs`: the message would wait in the console."""
    files = _files()
    needed = {
        (need["name"], operation)
        for need in yaml.safe_load(files["apps/desk.yaml"])["needs"]["connectors"]
        for operation in need["operations"]
    }
    called = {
        (effect["with"]["connector"], effect["with"]["operation"])
        for name, text in files.items()
        if "/workflows/" in name
        for transition in yaml.safe_load(text)["transitions"]
        for effect in (transition.get("action") or {}).get("effects", [])
    }
    assert called and called <= needed


def test_the_example_holds_every_block_type() -> None:
    document = yaml.safe_load(_files()["apps/desk.yaml"])
    shown = {block["type"] for screen in document["screens"] for block in screen["blocks"]}
    assert shown == set(SCHEMA["$defs"]["block"]["properties"]["type"]["enum"])


@pytest.mark.parametrize(("label", "name"), [("**Icons:**", "icon"), ("**Formats:**", "format")])
def test_a_list_of_the_page_is_the_schema_s(label: str, name: str) -> None:
    sentence = APPS.split(label, 1)[1].split(".", 1)[0]
    assert re.findall(r"`(\w+)`", sentence) == SCHEMA["$defs"][name]["enum"]


def test_the_commands_parse() -> None:
    commands = [
        line.split("#")[0].strip()
        for page in PAGES
        for language, block in FENCE.findall(page.read_text(encoding="utf-8"))
        if language == "sh"
        for line in block.splitlines()
        if line.startswith("tranibor ")
    ]
    assert commands
    assert [found for c in commands if (found := _cli_problem(shlex.split(c)))] == []


def test_the_operations_named_are_the_contract_s() -> None:
    paths = yaml.safe_load((ROOT / "packages/contracts/openapi.yaml").read_text(encoding="utf-8"))["paths"]
    served = {
        (method.upper(), re.sub(r"\{[^}]+\}", "{}", path)) for path, item in paths.items() for method in item
    }
    named = re.findall(r"`(GET|POST|PATCH|DELETE) (/\S+)`", PAGES[1].read_text(encoding="utf-8"))
    assert named
    for method, path in named:
        assert (method, re.sub(r"\{[^}]+\}", "{}", "/orgs/{org}" + path)) in served, f"{method} {path}"


def test_the_buttons_named_are_the_console_s() -> None:
    catalogues = sorted((ROOT / "apps/web/src/lib/i18n/messages").glob("apps*.en.ts"))
    messages = "".join(path.read_text(encoding="utf-8") for path in catalogues)
    for label in (
        "Add a customer",
        "What is missing",
        "Let it run once the person decided",
        "Invite myself",
        "People of the app",
        "Update customers",
        "See what would change",
        "Go back",
        "Export this customer's data",
        "Remove this customer",
        "Settings for apps",
    ):
        assert f"**{label}**" in PAGES[1].read_text(encoding="utf-8"), label
        assert label in messages, label
