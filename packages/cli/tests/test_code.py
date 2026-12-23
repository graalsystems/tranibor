# SPDX-License-Identifier: Apache-2.0
"""`tranibor code` (S104-07, ADR 0344): what the CLI sends, what it starts, what it writes and where.

The API is faked with respx. `claude` and `opencode` are fake scripts on `PATH` that record their
arguments, their environment and the modes of the files they were given into a JSON file; the git
repository is a real temporary one with a bare remote. What is not proven: a real Claude Code or opencode
against a real model door.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import respx
from httpx import Response
from typer.testing import CliRunner

API = "http://api.test"
V1 = f"{API}/api/v1"
#: Made up: shaped like the key the model door would hand out.
KEY = "sk-session-key-for-the-test"  # gitleaks:allow
MCP_TOKEN = "mcp-token-for-the-test"  # gitleaks:allow

FAKE_TOOL = textwrap.dedent(
    """\
    #!{python}
    import json, os, signal, stat, subprocess, sys, time

    if sys.argv[1:] == ["--version"]:
        print("fake 1.2.3")
        raise SystemExit(0)
    if sys.argv[1:] == ["auth", "status", "--json"]:
        said = os.environ.get("FAKE_AUTH", "")
        if "ANTHROPIC_API_KEY" in os.environ:
            said = '{{"loggedIn": true, "email": "the-removed-key@example.test"}}'
        print(said or "error: unknown command")
        raise SystemExit(0 if said else 1)
    files = {{}}
    for word in sys.argv[1:] + [os.environ.get("OPENCODE_CONFIG", "")]:
        if word.startswith("/") and os.path.isfile(word):
            files[word] = {{
                "mode": stat.S_IMODE(os.stat(word).st_mode),
                "dir_mode": stat.S_IMODE(os.stat(os.path.dirname(word)).st_mode),
                "text": open(word).read(),
            }}
    json.dump({{"argv": sys.argv, "env": dict(os.environ), "cwd": os.getcwd(), "files": files}},
              open(os.environ["FAKE_RECORD"], "w"))
    if os.environ.get("FAKE_COMMIT"):
        open("made-by-the-session.txt", "w").write("work\\n")
        git = ["git", "-c", "user.name=T", "-c", "user.email=t@example.test"]
        subprocess.run(git + ["add", "made-by-the-session.txt"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "work of the session"], check=True)
    if os.environ.get("FAKE_USAGE"):
        import datetime, re
        slug = re.sub(r"[^A-Za-z0-9]", "-", os.getcwd())
        folder = os.path.join(os.environ["HOME"], ".claude", "projects", slug)
        os.makedirs(folder)
        def line(at, mid, out):
            usage = {{"input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 100,
                      "cache_creation_input_tokens": 5}}
            return json.dumps({{"type": "assistant", "timestamp": at, "requestId": "r-" + mid,
                               "message": {{"id": mid, "usage": usage, "content": "never sent"}}}})
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with open(os.path.join(folder, "one.jsonl"), "w") as out:
            out.write(line("2020-01-01T00:00:00Z", "before", 999) + "\\n")
            out.write(line(now, "m1", 1) + "\\n")
            out.write(line(now, "m1", 7) + "\\n")
            out.write(line(now, "m2", 3) + "\\n")
    if os.environ.get("FAKE_INTERRUPT"):
        os.kill(os.getppid(), signal.SIGINT)
        time.sleep(0.3)
        os.kill(os.getppid(), signal.SIGINT)
    if os.environ.get("FAKE_SLEEP"):
        time.sleep(float(os.environ["FAKE_SLEEP"]))
    """
)


@dataclass
class World:
    root: Path
    bare: Path
    clone: Path
    record: Path
    runtime: Path

    def git(self, *args: str, cwd: Path | None = None) -> str:
        done = subprocess.run(
            ["git", *args], cwd=cwd or self.clone, capture_output=True, text=True, check=True
        )
        return done.stdout.strip()

    def recorded(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.record.read_text())
        return data


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    from tranibor_cli import client as client_module
    from tranibor_cli import theme

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(theme, "MONOCHROME", False)
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chs_session")
    monkeypatch.setenv("TRANIBOR_ORG", "acme")
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.delenv("NO_COLOR", raising=False)
    for name, value in {
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.test",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.test",
        "GIT_TERMINAL_PROMPT": "0",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    runtime = tmp_path / "run"
    runtime.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(runtime))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("claude", "opencode"):
        script = bin_dir / name
        script.write_text(FAKE_TOOL.format(python=sys.executable))
        script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    record = tmp_path / "record.json"
    monkeypatch.setenv("FAKE_RECORD", str(record))
    for name in (
        "FAKE_COMMIT",
        "FAKE_SLEEP",
        "FAKE_INTERRUPT",
        "FAKE_USAGE",
        "FAKE_AUTH",
        "ANTHROPIC_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)

    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    seed = tmp_path / "seed"
    subprocess.run(["git", "clone", "-q", str(bare), str(seed)], check=True, capture_output=True)
    (seed / "README.md").write_text("hello\n")
    subprocess.run(["git", "-C", str(seed), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "first"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "HEAD:main"], check=True)
    # The branch the agents worked on, pushed by someone else.
    subprocess.run(["git", "-C", str(seed), "switch", "-q", "-c", "tranibor/FON-1"], check=True)
    (seed / "agent.txt").write_text("agent work\n")
    subprocess.run(["git", "-C", str(seed), "add", "agent.txt"], check=True)
    subprocess.run(["git", "-C", str(seed), "commit", "-q", "-m", "agents"], check=True)
    subprocess.run(["git", "-C", str(seed), "push", "-q", "origin", "tranibor/FON-1"], check=True)
    work = tmp_path / "work"
    work.mkdir()
    clone = work / "proj"
    subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True, capture_output=True)
    return World(tmp_path, bare, clone, record, runtime)


def _project(world: World, slug: str = "fon") -> dict[str, Any]:
    return {
        "id": f"p-{slug}",
        "slug": slug,
        "name": slug,
        "status": "active",
        "config": {"delivery": {"repo": {"url": str(world.bare), "default_branch": "main"}}},
    }


def _session(**over: Any) -> dict[str, Any]:
    base = {
        "id": "cs-1",
        "org": "acme",
        "project": "fon",
        "work_item_id": None,
        "work_item_key": None,
        "tool": "claude-code",
        "credential": "gateway",
        "model": "claude-sonnet",
        "status": "open",
        "budget_usd": 20.0,
        "spent_usd": None,
        "opened_at": "2026-12-21T09:00:00Z",
        "closed_at": None,
        "last_seen_at": "2026-12-21T09:00:00Z",
    }
    return base | over


def _opened(*, subscription: bool = False, handoff: dict[str, Any] | None = None, seconds: int = 300) -> Any:
    access = {
        "model_door_url": None if subscription else "https://door.example.test",
        "model_key": None if subscription else KEY,
        "model": None if subscription else "claude-sonnet",
        "mcp_url": "https://tranibor.example.test/mcp/projects/fon",
        "mcp_token": MCP_TOKEN,
        "expires_at": "2026-12-21T17:00:00Z",
        "heartbeat_seconds": seconds,
    }
    session = _session(
        credential="subscription" if subscription else "gateway",
        work_item_id="wi-1" if handoff else None,
        work_item_key="FON-1" if handoff else None,
    )
    return Response(201, json={"session": session, "access": access, "handoff": handoff})


def _handoff(world: World, **over: Any) -> dict[str, Any]:
    base = {
        "work_item_id": "wi-1",
        "key": "FON-1",
        "title": "Fix the invoice export",
        "state": "implement",
        "state_display": "Implement",
        "paused": True,
        "fields": {"size": "M"},
        "workspace": {
            "url": str(world.bare),
            "name": "app",
            "base_ref": "main",
            "work_ref": "tranibor/FON-1",
            "head": None,
        },
        "specification": "Export the invoices as CSV.",
        "recap": {
            "run_id": "r1",
            "stage": "implement",
            "text": "Wrote half of it.",
            "truncated": False,
            "withheld": False,
        },
        "refused_gates": [{"name": "tests", "detail": "2 failed", "annotations": ["test_csv fails"]}],
        "check_log": {"lines": ["FAILED test_csv"], "truncated": False, "ref": "abc"},
        "pending_question": {"request_id": "q1", "kind": "clarification", "text": "Which separator?"},
        "held_by": None,
        "last_run": None,
    }
    return base | over


def _closed(**over: Any) -> Response:
    ended = _session(
        status="closed",
        spent_usd=0.42,
        closed_at="2026-12-21T09:30:00Z",
        tokens_declared=over.get("declared", False),
    )
    return Response(200, json={"session": ended, "handed_back": over.get("then"), "work_item_action": None})


def _mock_handoff(world: World, **over: Any) -> Any:
    return respx.get(f"{V1}/work-items/FON-1/handoff").mock(
        return_value=Response(200, json=_handoff(world, **over))
    )


def _mock_projects(world: World) -> None:
    respx.get(f"{V1}/orgs/acme/projects").mock(
        return_value=Response(200, json={"items": [_project(world)], "meta": {"has_more": False}})
    )


def _run(*words: str) -> Any:
    from tranibor_cli.main import app

    return CliRunner().invoke(app, ["code", *words])


def _body(route: Any, index: int = 0) -> dict[str, Any]:
    body: dict[str, Any] = json.loads(route.calls[index].request.content)
    return body


@respx.mock
def test_a_free_session_starts_the_tool_with_the_plans_variables_and_no_key_on_its_command_line(
    world: World,
) -> None:
    _mock_projects(world)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    shown = _run("--dir", str(world.clone))

    assert shown.exit_code == 0, shown.output
    assert opened.calls[0].request.url.params["org"] == "acme"
    sent = _body(opened)
    assert sent["project"] == "fon" and sent["tool"] == "claude-code" and sent["place"] == "local"
    assert sent["work_item"] is None and sent["credential"] is None
    assert sent["workspace_url"] == str(world.bare)
    assert sent["client"]["tool_version"] == "fake 1.2.3"
    seen = world.recorded()
    assert KEY not in " ".join(seen["argv"]) and MCP_TOKEN not in " ".join(seen["argv"])
    assert seen["argv"][1] == "--mcp-config" and seen["argv"][3] == "--settings"
    env = seen["env"]
    assert env["ANTHROPIC_BASE_URL"] == "https://door.example.test"
    assert env["ANTHROPIC_AUTH_TOKEN"] == KEY and env["ANTHROPIC_MODEL"] == "claude-sonnet"
    assert env["ANTHROPIC_DEFAULT_OPUS_MODEL"] == "claude-sonnet"
    assert "ANTHROPIC_API_KEY" not in env
    assert KEY not in shown.output and MCP_TOKEN not in shown.output, "the key never reaches the screen"
    assert _body(closed) == {
        "final_head": world.git("rev-parse", "HEAD"),
        "revisions": 0,
        "files_changed": 0,
        "pushed": False,
        "then": None,
    }
    assert "0.42 USD" in shown.output


@respx.mock
def test_the_files_of_the_session_are_private_outside_the_repository_and_removed_at_exit(
    world: World,
) -> None:
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    assert _run("--dir", str(world.clone)).exit_code == 0

    seen = world.recorded()
    assert len(seen["files"]) == 2
    for name, info in seen["files"].items():
        assert info["mode"] == 0o600 and info["dir_mode"] == 0o700, name
        assert str(world.clone) not in name and str(world.runtime) in name
        assert not Path(name).exists(), "removed when the tool exits"
    mcp = next(i for n, i in seen["files"].items() if n.endswith("mcp.json"))
    assert MCP_TOKEN in mcp["text"] and KEY not in mcp["text"]
    assert list((world.runtime / "tranibor").iterdir()) == []
    # Nothing of the session is in the repository, and the context file is not committed.
    assert world.git("status", "--porcelain") == ""
    assert KEY not in (world.clone / ".tranibor" / "code-session.md").read_text()
    assert "/.tranibor/" in (world.clone / ".git" / "info" / "exclude").read_text()


@respx.mock
def test_a_subscription_session_starts_the_tool_without_any_model_variable(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "persons-own-api-key")  # gitleaks:allow
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example.test")
    _mock_projects(world)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(subscription=True))
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    shown = _run("--dir", str(world.clone), "--credential", "personal")

    assert shown.exit_code == 0, shown.output
    assert _body(opened)["credential"] == "personal"
    env = world.recorded()["env"]
    assert not [name for name in env if name.startswith("ANTHROPIC_")], "the platform's variables are gone"
    assert "your own subscription" in shown.output


def _opening(world: World, opened: Any, *words: str) -> str:
    _mock_projects(world)
    route = respx.post(f"{V1}/me/code-sessions").mock(return_value=opened)
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())
    shown = _run("--dir", str(world.clone), *words)
    assert shown.exit_code == 0, shown.output
    assert "owner@example.test" not in route.calls[0].request.content.decode(), "never sent to the platform"
    return str(shown.output)


@respx.mock
def test_a_session_the_rule_put_on_the_persons_account_names_it_says_why_and_how_to_change(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "persons-own-api-key")  # gitleaks:allow
    monkeypatch.setenv(
        "FAKE_AUTH", '{"loggedIn": true, "email": "owner@example.test", "subscriptionType": "max"}'
    )

    shown = _opening(world, _opened(subscription=True))

    # Asked in the tool's own environment: the shell's API key, which the session removes, is not named.
    assert "account: owner@example.test (max plan), signed in to `claude` on this machine" in shown
    assert "why: you lent your AI account and it serves this project" in shown
    assert "run the same command with `--credential organisation`" in shown
    assert "`My AI accounts` in the console" in shown


@respx.mock
def test_a_session_on_the_account_the_person_asked_for_names_it_without_explaining_the_rule(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_AUTH", '{"loggedIn": true, "email": "owner@example.test"}')

    shown = _opening(world, _opened(subscription=True), "--credential", "personal")

    assert "account: owner@example.test, signed in to `claude`" in shown
    assert "why:" not in shown and "to change" not in shown


@respx.mock
@pytest.mark.parametrize(
    ("status", "said"),
    [
        ("", "account: the account `claude` is signed in with on this machine"),
        ("[]", "account: the account `claude` is signed in with on this machine"),
        ('{"loggedIn": true}', "account: the account `claude` is signed in with on this machine"),
        ('{"loggedIn": false}', "`claude` is not signed in on this machine: it will ask you to sign in"),
    ],
)
def test_an_account_claude_does_not_name_is_never_guessed_and_the_session_still_starts(
    world: World, monkeypatch: pytest.MonkeyPatch, status: str, said: str
) -> None:
    monkeypatch.setenv("FAKE_AUTH", status)

    assert said in _opening(world, _opened(subscription=True))
    assert world.recorded()["argv"][1] == "--mcp-config"


@respx.mock
def test_a_session_the_rule_put_on_the_organisations_key_says_its_cap_and_how_to_use_ones_own(
    world: World,
) -> None:
    shown = _opening(world, _opened())

    assert "account: the organisation's key, capped at 20 USD for this session" in shown
    assert "run the same command with `--credential personal`" in shown
    assert "why:" not in shown and "My AI accounts" not in shown


@respx.mock
def test_opencode_starts_with_its_configuration_file_and_the_key_in_the_environment(world: World) -> None:
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    shown = _run("--dir", str(world.clone), "--tool", "opencode")

    assert shown.exit_code == 0, shown.output
    seen = world.recorded()
    assert seen["argv"][1] == "--prompt" and KEY not in " ".join(seen["argv"])
    assert seen["env"]["OPENAI_API_KEY"] == KEY
    config = next(iter(seen["files"].values()))
    assert KEY not in config["text"] and "{env:OPENAI_API_KEY}" in config["text"]


@respx.mock
def test_item_checks_out_the_branch_writes_the_excluded_context_pushes_and_closes_with_the_choice(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_COMMIT", "1")
    _mock_projects(world)
    _mock_handoff(world)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="rerun"))

    shown = _run("--dir", str(world.clone), "--item", "FON-1", "--then", "rerun")

    assert shown.exit_code == 0, shown.output
    assert _body(opened)["work_item"] == "FON-1"
    tree = world.clone.parent / "proj-FON-1"
    assert world.recorded()["cwd"] == str(tree)
    assert world.git("branch", "--show-current", cwd=tree) == "tranibor/FON-1"
    context = (tree / ".tranibor" / "code-session.md").read_text()
    for needle in (
        "FON-1: Fix the invoice export",
        "Which separator?",
        "tests",
        "test_csv fails",
        "FAILED test_csv",
        "Wrote half of it.",
        "Export the invoices as CSV.",
        '"M"',
    ):
        assert needle in context, needle
    assert "/.tranibor/" in (world.clone / ".git" / "info" / "exclude").read_text()
    assert world.git("status", "--porcelain", cwd=tree) == "", "the context is excluded, never committed"
    pushed = world.git("rev-parse", "tranibor/FON-1", cwd=world.bare)
    assert pushed == world.git("rev-parse", "HEAD", cwd=tree), "the person's commit reached the remote"
    assert _body(closed) == {
        "final_head": pushed,
        "revisions": 1,
        "files_changed": 1,
        "pushed": True,
        "then": "rerun",
    }
    assert "item handed back: rerun" in shown.output
    assert world.git("branch", "--show-current") == "main", "the person's own clone was not touched"


@respx.mock
def test_no_worktree_switches_the_clone_to_the_branch(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    _mock_projects(world)
    _mock_handoff(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="keep"))

    shown = _run("--dir", str(world.clone), "--item", "FON-1", "--no-worktree", "--then", "keep")

    assert shown.exit_code == 0, shown.output
    assert world.git("branch", "--show-current") == "tranibor/FON-1"
    assert world.recorded()["cwd"] == str(world.clone)
    assert _body(closed)["then"] == "keep" and _body(closed)["pushed"] is False


@respx.mock
def test_a_refused_push_is_said_and_closes_with_not_pushed_and_keep(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_COMMIT", "1")
    hook = world.bare / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'protected branch' >&2\nexit 1\n")
    hook.chmod(0o755)
    _mock_projects(world)
    _mock_handoff(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="keep"))

    shown = _run("--dir", str(world.clone), "--item", "FON-1", "--then", "rerun")

    assert shown.exit_code == 0, shown.output
    assert "the push was refused" in shown.output and "git -C" in shown.output
    assert _body(closed)["pushed"] is False and _body(closed)["then"] == "keep"
    assert _body(closed)["revisions"] == 1


@respx.mock
def test_a_revoke_seen_at_a_beat_ends_the_child_and_says_why(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SLEEP", "60")
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(seconds=1))
    beat = respx.post(f"{V1}/me/code-sessions/cs-1/heartbeat").mock(
        return_value=Response(
            200,
            json={
                "status": "revoked",
                "expires_at": "2026-12-21T17:00:00Z",
                "reason": "revoked",
                "revoke_reason": "left the project",
                "spent_usd": None,
            },
        )
    )
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(
        return_value=Response(409, json={"code": "code_session_not_open", "detail": "already ended"})
    )

    began = time.monotonic()
    shown = _run("--dir", str(world.clone))

    assert time.monotonic() - began < 30, "the child was stopped, not waited for"
    assert beat.call_count >= 1
    assert "revoked" in shown.output and "left the project" in shown.output
    assert shown.exit_code == 1


@respx.mock
def test_a_second_ctrl_c_closes_the_session_with_keep(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_INTERRUPT", "1")
    monkeypatch.setenv("FAKE_SLEEP", "60")
    monkeypatch.setenv("FAKE_COMMIT", "1")
    _mock_projects(world)
    _mock_handoff(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="keep"))

    shown = _run("--dir", str(world.clone), "--item", "FON-1", "--then", "rerun")

    assert shown.exit_code == 0, shown.output
    assert _body(closed)["then"] == "keep" and _body(closed)["pushed"] is False
    assert world.git("rev-parse", "tranibor/FON-1", cwd=world.bare) != world.git(
        "rev-parse", "HEAD", cwd=world.clone.parent / "proj-FON-1"
    ), "nothing was pushed"


@respx.mock
def test_an_api_token_is_refused_before_any_call(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_TOKEN", "chg_an_api_token")  # gitleaks:allow
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())

    shown = _run("--dir", str(world.clone))

    assert shown.exit_code == 1
    assert "needs their session" in shown.output and "tranibor login" in shown.output
    assert opened.call_count == 0 and not world.record.exists()


@respx.mock
def test_a_missing_binary_is_refused_with_where_to_get_it(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    (world.root / "bin" / "claude").unlink()
    monkeypatch.setenv("PATH", str(world.root / "bin"))
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())

    shown = _run("--dir", str(world.clone))

    assert shown.exit_code == 1 and "`claude` is not on your PATH" in shown.output
    assert "https://docs.anthropic.com" in shown.output and opened.call_count == 0


@respx.mock
def test_a_dirty_tree_is_refused_for_an_item_and_nothing_is_opened(world: World) -> None:
    (world.clone / "README.md").write_text("changed\n")
    _mock_projects(world)
    _mock_handoff(world)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))

    shown = _run("--dir", str(world.clone), "--item", "FON-1")

    assert shown.exit_code == 1 and "uncommitted changes" in shown.output
    assert opened.call_count == 0


@respx.mock
def test_an_origin_no_project_names_is_refused_with_the_projects(world: World) -> None:
    respx.get(f"{V1}/orgs/acme/projects").mock(
        return_value=Response(
            200,
            json={
                "items": [
                    {
                        **_project(world),
                        "config": {"delivery": {"repo": {"url": "git@github.com:acme/other.git"}}},
                    }
                ],
                "meta": {"has_more": False},
            },
        )
    )
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())

    shown = _run("--dir", str(world.clone))

    assert shown.exit_code == 1 and "matches no project" in shown.output and "fon" in shown.output
    assert opened.call_count == 0


@respx.mock
def test_a_refusal_of_the_api_is_relayed_with_what_to_do(world: World) -> None:
    _mock_projects(world)
    _mock_handoff(world)
    respx.post(f"{V1}/me/code-sessions").mock(
        return_value=Response(409, json={"code": "work_item_held", "detail": "held by another session"})
    )

    shown = _run("--dir", str(world.clone), "--item", "FON-1")

    assert shown.exit_code == 1
    assert "held by another session" in shown.output and "another code session holds" in shown.output


@pytest.mark.parametrize(
    ("remote", "same"),
    [
        ("git@github.com:Acme/App.git", "https://github.com/acme/app"),
        ("https://user:secret@github.com/acme/app.git/", "ssh://git@github.com/acme/app.git"),
    ],
)
def test_ssh_and_https_remotes_normalise_alike(remote: str, same: str) -> None:
    from tranibor_cli.code import normalise_remote, without_credentials

    assert normalise_remote(remote) == normalise_remote(same) == "github.com/acme/app"
    assert "secret" not in without_credentials(remote)


@respx.mock
def test_list_shows_the_sessions_and_a_json_form(world: World) -> None:
    rows = [
        _session(work_item_key="FON-1", status="closed", spent_usd=1.5, closed_at="2026-12-21T09:30:00Z"),
        _session(id="cs-0", credential="subscription", spent_usd=None),
    ]
    route = respx.get(f"{V1}/me/code-sessions").mock(
        return_value=Response(200, json={"items": rows, "meta": {"has_more": False}})
    )

    shown = _run("list", "--status", "closed")
    assert shown.exit_code == 0, shown.output
    assert route.calls[0].request.url.params["org"] == "acme"
    assert route.calls[0].request.url.params["status"] == "closed"
    assert "cs-1" in shown.output and "FON-1" in shown.output and "1.50 USD" in shown.output
    assert "—" in shown.output, "a subscription's spend is unknown, never 0"

    as_json = _run("list", "--json")
    assert as_json.exit_code == 0 and json.loads(as_json.output)[1]["id"] == "cs-0"


def test_the_files_written_are_never_replaced(tmp_path: Path) -> None:
    from tranibor_cli.code import write_private

    target = tmp_path / "x.json"
    write_private({str(target): "{}"})
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        write_private({str(target): "{}"})


@respx.mock
def test_a_clone_of_another_repository_opens_nothing_and_pauses_nothing(world: World) -> None:
    _mock_projects(world)
    read = _mock_handoff(
        world,
        workspace={
            "url": "git@github.com:acme/another.git",
            "name": "other",
            "base_ref": "main",
            "work_ref": None,
            "head": None,
        },
    )
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))

    shown = _run("--dir", str(world.clone), "--item", "FON-1")

    assert shown.exit_code == 1
    assert "git@github.com:acme/another.git" in shown.output and "Nothing was opened" in shown.output
    assert read.call_count == 1
    assert opened.call_count == 0, "openMyCodeSession is not called: the item is not paused"
    assert not world.record.exists() and not (world.clone.parent / "proj-FON-1").exists()


@respx.mock
def test_an_item_without_a_repository_is_refused_before_anything_opens(world: World) -> None:
    _mock_projects(world)
    _mock_handoff(world, workspace=None)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))

    shown = _run("--dir", str(world.clone), "--item", "FON-1")

    assert shown.exit_code == 1 and "has no repository" in shown.output
    assert opened.call_count == 0 and not world.record.exists()


@respx.mock
def test_a_subscription_session_declares_the_tokens_claude_code_reported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_USAGE", "1")
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(subscription=True))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(declared=True))

    shown = _run("--dir", str(world.clone), "--credential", "personal")

    assert shown.exit_code == 0, shown.output
    # m1 counts once (by its last line), m2 once, the answer of 2020 is outside the session.
    assert _body(closed)["declared_tokens"] == {
        "input": 20,
        "output": 10,
        "cache_read": 200,
        "cache_write": 10,
    }
    assert "declared as yours, not measured" in shown.output
    assert "never sent" not in closed.calls[0].request.content.decode(), (
        "no message content leaves the machine"
    )


@respx.mock
def test_no_declare_skips_the_declaration(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_USAGE", "1")
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(subscription=True))
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    shown = _run("--dir", str(world.clone), "--credential", "personal", "--no-declare")

    assert shown.exit_code == 0, shown.output
    assert "declared_tokens" not in _body(closed) and "declared as yours" not in shown.output


@respx.mock
def test_a_gateway_session_declares_nothing(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_USAGE", "1")
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened())
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    assert _run("--dir", str(world.clone)).exit_code == 0
    assert "declared_tokens" not in _body(closed)


@respx.mock
def test_opencode_on_a_subscription_says_its_usage_is_not_read(world: World) -> None:
    _mock_projects(world)
    respx.post(f"{V1}/me/code-sessions").mock(
        return_value=_opened(subscription=True).__class__(
            201,
            json=_opened(subscription=True).json()
            | {"session": _session(credential="subscription", tool="opencode")},
        )
    )
    closed = respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed())

    shown = _run("--dir", str(world.clone), "--tool", "opencode", "--credential", "personal")

    assert "usage is not read" in shown.output and "declared_tokens" not in _body(closed)


KEY_WITH_SLASH = "acme/sandbox#34"


def _slash_world(world: World) -> None:
    """The work branch of an item whose key is a GitHub tracker key."""
    seed = world.root / "seed"
    world.git("switch", "-q", "-c", "tranibor/acme-sandbox-34", cwd=seed)
    world.git("push", "-q", "origin", "tranibor/acme-sandbox-34", cwd=seed)


def _mock_slash_item(world: World) -> tuple[Any, Any]:
    listing = respx.get(f"{V1}/projects/fon/work-items").mock(
        return_value=Response(
            200,
            json={
                "items": [
                    {"id": "wi-other", "tracker_key": "acme/sandbox#340"},
                    {"id": "wi-34", "tracker_key": KEY_WITH_SLASH},
                ],
                "meta": {"has_more": False},
            },
        )
    )
    read = respx.get(f"{V1}/work-items/wi-34/handoff").mock(
        return_value=Response(
            200,
            json=_handoff(
                world,
                work_item_id="wi-34",
                key=KEY_WITH_SLASH,
                workspace={
                    "url": str(world.bare),
                    "name": "app",
                    "base_ref": "main",
                    "work_ref": "tranibor/acme-sandbox-34",
                    "head": None,
                },
            ),
        )
    )
    return listing, read


@respx.mock
def test_a_tracker_key_with_a_slash_and_a_hash_is_resolved_to_the_id_and_the_worktree_is_one_segment(
    world: World,
) -> None:
    _slash_world(world)
    _mock_projects(world)
    listing, read = _mock_slash_item(world)
    handoff = _handoff(world, work_item_id="wi-34", key=KEY_WITH_SLASH)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=handoff))
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="keep"))

    shown = _run("--dir", str(world.clone), "--item", KEY_WITH_SLASH, "--then", "keep")

    assert shown.exit_code == 0, shown.output
    assert listing.calls[0].request.url.params["q"] == KEY_WITH_SLASH
    assert read.call_count == 1, "the handoff was read by id, never by the raw key"
    assert _body(opened)["work_item"] == KEY_WITH_SLASH
    tree = world.clone.parent / "proj-acme-sandbox-34"
    assert world.recorded()["cwd"] == str(tree)
    assert not (world.clone.parent / "proj-acme").exists(), "no nested directory"


@respx.mock
def test_a_key_no_work_item_of_the_project_has_is_refused_before_anything_opens(world: World) -> None:
    _mock_projects(world)
    respx.get(f"{V1}/projects/fon/work-items").mock(
        return_value=Response(200, json={"items": [], "meta": {"has_more": False}})
    )
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))

    shown = _run("--dir", str(world.clone), "--item", KEY_WITH_SLASH)

    assert shown.exit_code == 1 and "no work item" in shown.output
    assert opened.call_count == 0 and not world.record.exists()


@respx.mock
def test_taking_the_same_item_again_reuses_its_worktree(world: World) -> None:
    _mock_projects(world)
    _mock_handoff(world)
    respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    respx.post(f"{V1}/me/code-sessions/cs-1/close").mock(return_value=_closed(then="keep"))

    first = _run("--dir", str(world.clone), "--item", "FON-1", "--then", "keep")
    second = _run("--dir", str(world.clone), "--item", "FON-1", "--then", "keep")

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert world.recorded()["cwd"] == str(world.clone.parent / "proj-FON-1")


@respx.mock
def test_a_directory_in_the_way_is_refused_before_the_session_opens(world: World) -> None:
    _mock_projects(world)
    _mock_handoff(world)
    opened = respx.post(f"{V1}/me/code-sessions").mock(return_value=_opened(handoff=_handoff(world)))
    (world.clone.parent / "proj-FON-1").mkdir()

    shown = _run("--dir", str(world.clone), "--item", "FON-1")

    assert shown.exit_code == 1 and "exists already" in shown.output
    assert opened.call_count == 0 and not world.record.exists()
