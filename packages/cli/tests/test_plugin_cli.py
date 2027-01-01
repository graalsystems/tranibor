# SPDX-License-Identifier: Apache-2.0
"""`tranibor plugin validate / pack / index` (ADR 0093, S43-02): offline, exit 1 with every problem."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml
from tranibor_cli.main import app
from typer.testing import CliRunner

HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"
runner = CliRunner()


def test_validate_prints_the_digest() -> None:
    result = runner.invoke(app, ["plugin", "validate", str(HELLO)])
    assert result.exit_code == 0, result.output
    assert "hello 1.0.0 sha256:" in result.output


def test_validate_fails_on_an_invalid_plugin(tmp_path: Path) -> None:
    copy = tmp_path / "hello"
    shutil.copytree(HELLO, copy)
    server = copy / "servers" / "hello.yaml"
    server.write_text(server.read_text().replace("@sha256:", ":1.0.0#"))
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 1
    assert "servers/hello.yaml:image" in result.output


def test_validate_warns_about_a_knowledge_base_no_template_ships(tmp_path: Path) -> None:
    """S51-06: an agent reading a base the plugin does not ship loads, with a warning."""
    copy = tmp_path / "hello"
    shutil.copytree(HELLO, copy)
    agent = copy / "agents" / "greeter.yaml"
    doc = yaml.safe_load(agent.read_text())
    doc["agent"]["spec"]["knowledge"] = [{"slug": "greeting-docs"}]
    agent.write_text(yaml.safe_dump(doc))
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 0, result.output
    assert "! agent `greeter` reads the knowledge base `greeting-docs`" in " ".join(result.output.split())


def test_validate_accepts_an_eval_case_with_fields(tmp_path: Path) -> None:
    """S51-10: `cases/0/input: Additional properties are not allowed ('fields' was unexpected)` no more."""
    copy = tmp_path / "hello"
    shutil.copytree(HELLO, copy)
    suite = copy / "evals" / "greeter.yaml"
    document = yaml.safe_load(suite.read_text())
    tracker = {"kind": "jira", "key": "FON-270", "reporter": {"display_name": "Ada Lovelace"}}
    document["cases"] = [{"name": "filed", "input": {"title": "Hi", "fields": {"tracker": tracker}}}]
    suite.write_text(yaml.safe_dump(document, sort_keys=False))
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 0, result.output
    assert "hello 1.0.0 sha256:" in result.output


def test_pack_is_reproducible_and_validates_back(tmp_path: Path) -> None:
    first, second = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    assert runner.invoke(app, ["plugin", "pack", str(HELLO), "-o", str(first)]).exit_code == 0
    assert runner.invoke(app, ["plugin", "pack", str(HELLO), "--output", str(second)]).exit_code == 0
    assert first.read_bytes() == second.read_bytes()
    result = runner.invoke(app, ["plugin", "validate", str(first)])
    assert result.exit_code == 0, result.output


def test_index_writes_a_source_index(tmp_path: Path) -> None:
    out = tmp_path / "index.yaml"
    args = ["plugin", "index", str(HELLO.parent), "-o", str(out), "--oci-repository", "ghcr.io/acme/plugins"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    doc = yaml.safe_load(out.read_text())
    assert doc["kind"] == "PluginIndex"
    assert doc["plugins"]["hello"]["versions"]["1.0.0"]["oci"] == "ghcr.io/acme/plugins/hello:1.0.0"


def test_index_needs_a_location(tmp_path: Path) -> None:
    result = runner.invoke(app, ["plugin", "index", str(HELLO.parent), "-o", str(tmp_path / "i.yaml")])
    assert result.exit_code == 1
    assert not (tmp_path / "i.yaml").exists()


ASSISTANT_PLUGIN = HELLO.parent / "investment-assistant"


def test_validate_accepts_a_plugin_that_ships_an_assistant() -> None:
    """S63-01 (ADR 0133): `contents.assistants` is part of a plugin."""
    result = runner.invoke(app, ["plugin", "validate", str(ASSISTANT_PLUGIN)])
    assert result.exit_code == 0, result.output
    assert "investment-assistant 0.1.0 sha256:" in result.output


def test_validate_refuses_an_assistant_with_the_path_of_the_field(tmp_path: Path) -> None:
    """S63-01: a write need without approval is refused, and the problem names the file and the field."""
    copy = tmp_path / "investment-assistant"
    shutil.copytree(ASSISTANT_PLUGIN, copy)
    manifest = copy / "assistants" / "investment-assistant.yaml"
    doc = yaml.safe_load(manifest.read_text())
    doc["tools"][4]["approval"] = "none"
    manifest.write_text(yaml.safe_dump(doc))
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 1
    assert "assistants/investment-assistant.yaml:tools/4/approval" in result.output


# -- profiles (ADR 0224, S86-02) ---------------------------------------------------------------------------

PROFILES = HELLO.parent.parent / "profiles"


def test_validate_checks_a_server_against_the_profile_it_implements(tmp_path: Path) -> None:
    ok = runner.invoke(app, ["plugin", "validate", str(PROFILES / "shelf"), "--profiles-from", str(PROFILES)])
    assert ok.exit_code == 0, ok.output
    assert "shelf 1.0.0 sha256:" in ok.output
    copy = tmp_path / "shelf"
    shutil.copytree(PROFILES / "shelf", copy)
    server = copy / "servers" / "shelf.yaml"
    server.write_text(
        server.read_text().replace("name: list_notes\n  access: read", "name: list_notes\n  access: write")
    )
    refused = runner.invoke(
        app, ["plugin", "validate", str(copy), "--profiles-from", str(PROFILES / "notes")]
    )
    assert refused.exit_code == 1
    assert "`list_notes` of `notes/notes@1` is a read of the profile, declared `write`" in " ".join(
        refused.output.split()
    )


def test_validate_says_what_it_could_not_check_without_the_other_plugins_profiles() -> None:
    result = runner.invoke(app, ["plugin", "validate", str(PROFILES / "shelf")])
    assert result.exit_code == 0, result.output
    assert "not checked, no --profiles-from: notes/notes@1" in " ".join(result.output.split())


def test_validate_refuses_a_profile_outside_the_subset(tmp_path: Path) -> None:
    copy = tmp_path / "notes"
    shutil.copytree(PROFILES / "notes", copy)
    profile = copy / "profiles" / "notes.yaml"
    doc = yaml.safe_load(profile.read_text())
    doc["tools"][0]["output"]["oneOf"] = [{"type": "string"}]
    profile.write_text(yaml.safe_dump(doc))
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 1
    assert "profiles/notes.yaml" in result.output and "oneOf" in result.output


def test_validate_refuses_a_key_with_nothing_after_it(tmp_path: Path) -> None:
    """S112-74: `{ title: When, and why }` is two keys for YAML, and a form's schema takes any."""
    desk = HELLO.parent / "field-desk"
    copy = tmp_path / "field-desk"
    shutil.copytree(desk, copy)
    workflow = copy / "templates" / "field-desk" / "workflows" / "request.yaml"
    text = workflow.read_text().replace(
        "town: { type: string, title: Town }", "town: { type: string, title: Town, and why }"
    )
    workflow.write_text(text)
    result = runner.invoke(app, ["plugin", "validate", str(copy)])
    assert result.exit_code == 1, result.output
    assert "request.yaml: the key `and why`" in " ".join(result.output.split())
