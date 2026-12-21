# SPDX-License-Identifier: Apache-2.0
"""The tokens Claude Code reports for a session on the person's own subscription (S104-09, ADR 0344).

A session on the lent account mints no key, so the platform sees no token. Claude Code writes, for each model
answer, a `usage` object in its transcripts (`~/.claude/projects/<cwd slug>/**/*.jsonl`). At close the CLI
adds those of the answers given between the session's start and its end and *declares* the sum: it is the
person's word, never a measure, and never money (a subscription costs the organisation nothing).

Only the `usage` object, the `timestamp` and the answer's identity are read from a line: no message content is
ever kept, let alone sent. Pure functions: the home directory and the window are arguments.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

#: The four counters of the contract's `CodeSessionTokens`, from the names Claude Code writes.
_FIELDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cache_read_input_tokens",
    "cache_write": "cache_creation_input_tokens",
}


def project_slug(directory: Path) -> str:
    """The folder name Claude Code gives a working directory: every character that is not a letter or a digit
    becomes a dash (`/home/user/repo` is `-home-user-repo`)."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(directory))


def transcripts_dir(directory: Path, home: Path, config_dir: str | None = None) -> Path:
    """Where Claude Code keeps the transcripts of a working directory: under `CLAUDE_CONFIG_DIR` when the
    person set one, else `~/.claude`."""
    base = Path(config_dir) if config_dir else home / ".claude"
    return base / "projects" / project_slug(directory)


def _moment(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def claude_code_usage(
    directory: Path,
    started: datetime,
    ended: datetime,
    *,
    home: Path | None = None,
    config_dir: str | None = None,
) -> dict[str, int] | None:
    """The tokens Claude Code answered with in `directory` between `started` and `ended`, as the contract's
    `CodeSessionTokens`; `None` when nothing was found (no transcript, or none in the window).

    A file whose last write is before the start is skipped without being read. Within a file an answer counts
    when its own timestamp is in the window. Claude Code writes the same answer once per content block, so an
    answer (message id and request id) counts once, by its last line."""
    folder = transcripts_dir(
        directory,
        home if home is not None else Path.home(),
        config_dir if config_dir is not None else os.environ.get("CLAUDE_CONFIG_DIR"),
    )
    if not folder.is_dir():
        return None
    began, finished = _aware(started), _aware(ended)
    answers: dict[tuple[str, str], dict[str, int]] = {}
    for path in sorted(folder.rglob("*.jsonl")):
        try:
            if datetime.fromtimestamp(path.stat().st_mtime, UTC) < began:
                continue
            _read(path, began, finished, answers)
        except OSError:
            continue
    if not answers:
        return None
    return {name: sum(usage[name] for usage in answers.values()) for name in _FIELDS}


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _read(
    path: Path, began: datetime, finished: datetime, answers: dict[tuple[str, str], dict[str, int]]
) -> None:
    with path.open(encoding="utf-8", errors="replace") as lines:
        for number, line in enumerate(lines):
            if '"usage"' not in line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") if isinstance(entry, dict) else None
            if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
                continue
            usage = message["usage"]
            at = _moment(entry.get("timestamp"))
            if at is None or not began <= at <= finished:
                continue
            identity = (str(message.get("id") or f"{path}:{number}"), str(entry.get("requestId") or ""))
            answers[identity] = {
                name: max(int(usage.get(field) or 0), 0) if isinstance(usage.get(field), int | float) else 0
                for name, field in _FIELDS.items()
            }
