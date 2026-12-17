#!/usr/bin/env python3
"""A fake `claude-agent-acp` for `serve-turn` (S89-38): it records what the runner gave it, then plays a
script.

`FAKE_TURN_DUMP` names a JSON-lines file it appends to (the environment it started with, the settings
and project memory it can read, each ACP request it got). `FAKE_TURN_SCRIPT` is the script, one entry
per prompt: `say` (chunks), `permissions` (tool names it asks about), `mcp` (tool calls through the MCP
server it was given), `stderr`, `error` (a JSON-RPC error for the prompt), `end`,
`tools` (how many tool_call updates it reports, under `title`), `gap` (seconds slept after each chunk),
`fs_write` (a path it asks the runner to write), `block` (it waits for `session/cancel` before it ends the
prompt, with `end` as its stop reason), `sdk_messages` (the CLI's own messages, relayed as the adapter does
for a session that asked for them). `{TOKEN}` in any string of a script is the token it holds.
`FAKE_TURN_REPLAY_TOOLS` is how many tool calls a `session/load` replays before the replayed text.
"""

from __future__ import annotations

import json
import os
import select
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DUMP = Path(os.environ["FAKE_TURN_DUMP"])
SCRIPT: list[dict[str, Any]] = json.loads(os.environ.get("FAKE_TURN_SCRIPT", "[]"))
SESSIONS = DUMP.parent / "fake-sessions"


def filled(node: Any) -> Any:
    """The script with `{TOKEN}` replaced, wherever it stands (a chunk, an argument, a title, stderr, an
    error), by the token this process read from its own environment: what an agent that leaks it writes."""
    if isinstance(node, str):
        return node.replace("{TOKEN}", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", ""))
    if isinstance(node, list):
        return [filled(item) for item in node]
    if isinstance(node, dict):
        return {key: filled(value) for key, value in node.items()}
    return node


def note(kind: str, **fields: Any) -> None:
    with DUMP.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"kind": kind, **fields}) + "\n")


def send(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def read() -> dict[str, Any] | None:
    line = sys.stdin.readline()
    return json.loads(line) if line.strip() else None


def ask(request_id: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
    send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
    while True:
        message = read()
        if message is None:
            return {}
        if message.get("id") == request_id and ("result" in message or "error" in message):
            return message


def chunk(session: str, text: str) -> None:
    update = {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": text}}
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": session, "update": update}})


def tool_call(session: str, call_id: str, title: str = "t") -> None:
    update = {"sessionUpdate": "tool_call", "toolCallId": call_id, "title": title, "status": "completed"}
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": session, "update": update}})


def mcp(server: dict[str, Any], method: str, params: dict[str, Any], *, headers: bool = True) -> Any:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
    sent = {"content-type": "application/json"}
    if headers:
        sent.update({h["name"]: h["value"] for h in server.get("headers") or []})
    request = urllib.request.Request(server["url"], body, sent)
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read())
    except urllib.error.HTTPError as refused:
        return {"http_status": refused.code}


def main() -> None:  # noqa: C901 - one flat dispatcher over the ACP methods
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR", ""))
    note(
        "start",
        env=dict(os.environ),
        cwd=os.getcwd(),
        settings=(config / "settings.json").read_text() if (config / "settings.json").exists() else None,
        memory=Path("CLAUDE.md").read_text() if Path("CLAUDE.md").exists() else None,
    )
    servers: list[dict[str, Any]] = []
    prompts = 0
    counter = 0
    while (message := read()) is not None:
        method, mid, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method == "initialize":
            note("initialize", params=params)
            if os.environ.get("FAKE_TURN_SIGNED_OUT"):
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "error": {"code": -32000, "message": "Authentication required"},
                    }
                )
                continue
            caps = {"loadSession": True}
            send({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1, "agentCapabilities": caps}})
        elif method == "session/new":
            servers = params.get("mcpServers") or []
            session = f"acp-{os.getpid()}"
            SESSIONS.mkdir(exist_ok=True)
            (SESSIONS / session).write_text("x")
            note("session/new", params=params)
            send({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": session}})
        elif method == "session/load":
            servers = params.get("mcpServers") or []
            note("session/load", params=params)
            known = (SESSIONS / str(params.get("sessionId"))).exists()
            if not known:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32002, "message": "unknown session"}})
                continue
            for index in range(int(os.environ.get("FAKE_TURN_REPLAY_TOOLS", "0"))):
                tool_call(str(params["sessionId"]), f"replayed-{index}")
            chunk(str(params["sessionId"]), "REPLAYED-HISTORY")
            send({"jsonrpc": "2.0", "id": mid, "result": None})
        elif method == "session/prompt":
            session = str(params.get("sessionId"))
            text = "".join(p.get("text", "") for p in params.get("prompt", []))
            note("prompt", text=text)
            plan = filled(SCRIPT[min(prompts, len(SCRIPT) - 1)]) if SCRIPT else {}
            prompts += 1
            for name in plan.get("permissions", []):
                counter += 1
                tool = {"toolCallId": f"c{counter}", "title": name, "rawInput": {}}
                options = [
                    {"kind": "allow_once", "optionId": "allow", "name": "Allow"},
                    {"kind": "reject_once", "optionId": "reject", "name": "Reject"},
                ]
                answer = ask(
                    900 + counter,
                    "session/request_permission",
                    {"sessionId": session, "toolCall": tool, "options": options},
                )
                note(
                    "permission",
                    tool=name,
                    option=((answer.get("result") or {}).get("outcome") or {}).get("optionId"),
                )
            for index in range(int(plan.get("tools", 0))):
                tool_call(session, f"call-{prompts}-{index}", str(plan.get("title", "t")))
            if plan.get("fs_write"):
                answer = ask(
                    800,
                    "fs/write_text_file",
                    {"sessionId": session, "path": plan["fs_write"], "content": "written"},
                )
                note("fs_write", answer=answer)
            for call in plan.get("mcp", []):
                server = servers[0] if servers else {"url": ""}
                anonymous = bool(call.get("anonymous"))
                if call.get("list"):
                    note("mcp", answer=mcp(server, "tools/list", {}, headers=not anonymous))
                else:
                    note(
                        "mcp",
                        answer=mcp(
                            server,
                            "tools/call",
                            {"name": call["name"], "arguments": call.get("arguments", {})},
                            headers=not anonymous,
                        ),
                    )
            for line in plan.get("stderr", []):
                sys.stderr.write(line + "\n")
                sys.stderr.flush()
            for relayed in plan.get("sdk_messages", []):
                told = {"sessionId": session, "message": relayed}
                send({"jsonrpc": "2.0", "method": "_claude/sdkMessage", "params": told})
            pieces = plan.get("say", [])
            for number, piece in enumerate(pieces):
                if number == len(pieces) - 1:
                    note("last_chunk", at=time.monotonic())
                chunk(session, piece.replace("{TOKEN}", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "")))
                if plan.get("gap"):
                    time.sleep(float(plan["gap"]))
            if plan.get("block"):
                note("blocked")
                deadline = time.monotonic() + 5  # a runner that never cancels does not hang the suite
                while (left := deadline - time.monotonic()) > 0:
                    if not select.select([sys.stdin], [], [], left)[0]:
                        break
                    waited = read()
                    if waited is None or waited.get("method") == "session/cancel":
                        note("cancel" if waited else "closed")
                        break
            if plan.get("error"):
                send({"jsonrpc": "2.0", "id": mid, "error": plan["error"]})
            else:
                send({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": plan.get("end", "end_turn")}})
        elif method == "session/cancel":
            note("cancel")


main()
