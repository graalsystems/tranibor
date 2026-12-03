"""`tranibor agent import` (S91-27): preview, then apply what the preview pinned."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx
from typer.testing import CliRunner

API = "http://api.test"
BASE = f"{API}/api/v1/orgs/acme/agent-imports"
SHA = "a" * 40
ITEM = {
    "shape": "declarative_agent", "path": "agents/a.yaml", "name": "triage", "gate": "one_administrator",
    "why": "text", "notes": ["names the tool `jira.search`: it stays closed"], "problem": None,
    "ignored": ["access"], "risk": None, "content": "sha256:1", "applicable": True, "outcome": "creates",
}  # fmt: skip
PLUGIN = {
    **ITEM,
    "shape": "plugin",
    "path": "plugin.yaml",
    "gate": "second_person",
    "applicable": False,
    "outcome": "waits",
}
SKILL = {**ITEM, "shape": "skill", "path": "skills/x", "applicable": False, "outcome": "listed"}
DIGEST = "sha256:" + "d" * 64
PREVIEW = {
    "url": "https://github.com/acme/agents", "ref": "main", "sha": SHA, "path": "",
    "digest": DIGEST, "items": [ITEM, PLUGIN, SKILL],
}  # fmt: skip


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"api_url": API, "token": "chg_x", "org": "acme"}))
    import tranibor_cli.client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", path)


def _run(*args: str) -> tuple[int, str]:
    from tranibor_cli.main import app

    result = CliRunner().invoke(app, ["agent", "import", *args])
    return result.exit_code, result.output


RESULT = {
    "created": [
        {"path": "agents/a.yaml", "shape": "declarative_agent", "ref": "triage", "detail": "created"}
    ],
    "waiting": [
        {
            "path": "plugin.yaml", "shape": "plugin", "ref": "acme", "detail": "install requested",
            "waits_for": "a second administrator", "request": "r1",
        }
    ],
    "refused": [{"path": "skills/x", "shape": "skill", "ref": None, "detail": "refused: a script"}],
}  # fmt: skip


@respx.mock
def test_every_gated_item_is_applied_and_the_answer_is_told_item_by_item() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    applied = respx.post(f"{BASE}/apply-items").respond(200, json=RESULT)
    code, out = _run("https://github.com/acme/agents", "--ref", "main")
    assert code == 0, out
    assert "created declarative_agent triage" in out and "waiting plugin acme" in out
    assert "waits for: a second administrator" in out and "refused skill skills/x" in out
    assert "ignored, computed by the platform: access" in out and "not created here" in out
    body = json.loads(applied.calls.last.request.content)
    assert (body["sha"], body["digest"]) == (SHA, DIGEST)
    assert body["items"] == ["agents/a.yaml", "plugin.yaml"]


@respx.mock
def test_item_is_repeatable_and_narrows_what_is_applied() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    applied = respx.post(f"{BASE}/apply-items").respond(200, json=RESULT)
    code, out = _run("https://github.com/acme/agents", "--item", "plugin.yaml")
    assert code == 0, out
    assert json.loads(applied.calls.last.request.content)["items"] == ["plugin.yaml"]


@respx.mock
def test_slug_keeps_the_single_item_route() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    single = respx.post(f"{BASE}/apply").respond(201, json={"slug": "triage-2"})
    code, out = _run("https://github.com/acme/agents", "--item", "agents/a.yaml", "--slug", "triage-2")
    assert code == 0 and "created agent triage-2" in out, out
    assert json.loads(single.calls.last.request.content)["item"] == "agents/a.yaml"
    code, out = _run("https://github.com/acme/agents", "--slug", "x")
    assert code != 0 and "one item" in out


@respx.mock
def test_dry_run_creates_nothing() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    apply = respx.post(f"{BASE}/apply-items")
    code, _ = _run("https://github.com/acme/agents", "--dry-run")
    assert code == 0 and not apply.called


@respx.mock
def test_a_moved_source_is_reported_and_nothing_is_created() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    respx.post(f"{BASE}/apply-items").respond(409, json={"title": "conflict", "detail": "the source changed"})
    code, out = _run("https://github.com/acme/agents")
    assert code != 0 and "changed" in out


@respx.mock
def test_a_file_is_uploaded_as_a_document(tmp_path: Path) -> None:
    file = tmp_path / "a.yaml"
    file.write_text("kind: AgentExport\n")
    respx.post(f"{BASE}/preview").respond(200, json={**PREVIEW, "url": None, "sha": None, "items": [ITEM]})
    applied = respx.post(f"{BASE}/apply-items").respond(200, json=RESULT)
    code, out = _run(str(file))
    assert code == 0, out
    body = json.loads(applied.calls.last.request.content)
    assert (
        body["document"] == "kind: AgentExport\n" and body["items"] == ["agents/a.yaml"] and "sha" not in body
    )


def test_something_else_is_refused() -> None:
    code, out = _run("nowhere")
    assert code != 0 and "neither a file" in out
