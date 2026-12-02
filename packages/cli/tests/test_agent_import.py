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
    "ignored": ["access"], "risk": None, "content": "sha256:1", "applicable": True,
}  # fmt: skip
PLUGIN = {**ITEM, "shape": "plugin", "path": "plugin.yaml", "gate": "second_person", "applicable": False}
DIGEST = "sha256:" + "d" * 64
PREVIEW = {
    "repo": "https://github.com/acme/agents", "ref": "main", "sha": SHA, "path": "",
    "digest": DIGEST, "items": [ITEM, PLUGIN],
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


@respx.mock
def test_a_repository_is_previewed_then_applied_with_its_commit_and_digest() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    applied = respx.post(f"{BASE}/apply").respond(201, json={"slug": "triage"})
    code, out = _run("https://github.com/acme/agents", "--ref", "main")
    assert code == 0, out
    assert "created agent triage" in out and "ignored, computed by the platform: access" in out
    assert "not created here" in out
    body = json.loads(applied.calls.last.request.content)
    assert (body["sha"], body["digest"], body["item"]) == (SHA, PREVIEW["digest"], "agents/a.yaml")


@respx.mock
def test_dry_run_creates_nothing() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    apply = respx.post(f"{BASE}/apply")
    code, _ = _run("https://github.com/acme/agents", "--dry-run")
    assert code == 0 and not apply.called


@respx.mock
def test_a_moved_source_is_reported_and_nothing_is_created() -> None:
    respx.post(f"{BASE}/preview").respond(200, json=PREVIEW)
    respx.post(f"{BASE}/apply").respond(409, json={"title": "conflict", "detail": "the source changed"})
    code, out = _run("https://github.com/acme/agents")
    assert code != 0 and "changed" in out


@respx.mock
def test_a_file_is_uploaded_as_a_document(tmp_path: Path) -> None:
    file = tmp_path / "a.yaml"
    file.write_text("kind: AgentExport\n")
    respx.post(f"{BASE}/preview").respond(200, json={**PREVIEW, "repo": None, "sha": None, "items": [ITEM]})
    applied = respx.post(f"{BASE}/apply").respond(201, json={"slug": "triage"})
    code, out = _run(str(file), "--slug", "triage-2")
    assert code == 0, out
    body = json.loads(applied.calls.last.request.content)
    assert body["document"] == "kind: AgentExport\n" and body["slug"] == "triage-2" and "sha" not in body


def test_something_else_is_refused() -> None:
    code, out = _run("nowhere")
    assert code != 0 and "neither a file" in out
