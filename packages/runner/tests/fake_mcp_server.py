# SPDX-License-Identifier: Apache-2.0
"""A minimal stdio MCP server with one tool, `validate_result`, for tests with a real agent binary.

Run as `python fake_mcp_server.py <log file>`: every `tools/call` it serves is appended to the log.
"""

from __future__ import annotations

import json
import sys


def main() -> None:
    log = sys.argv[1] if len(sys.argv) > 1 else None
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:
            continue
        if method == "initialize":
            result = {
                "protocolVersion": msg["params"].get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "platform", "version": "0"},
            }
        elif method == "tools/list":
            result = {
                "tools": [
                    {
                        "name": "validate_result",
                        "description": "Validate the stage's result.",
                        "inputSchema": {"type": "object", "properties": {}},
                    }
                ]
            }
        elif method == "tools/call":
            if log:
                with open(log, "a") as f:
                    f.write(json.dumps(msg["params"]) + "\n")
            result = {"content": [{"type": "text", "text": "valid"}], "isError": False}
        else:
            result = {}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
