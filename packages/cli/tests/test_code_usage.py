# SPDX-License-Identifier: Apache-2.0
"""The usage Claude Code reports, read from its transcripts in a temporary home (S104-09)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from tranibor_cli.code_usage import claude_code_usage, project_slug, transcripts_dir

START = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
END = START + timedelta(hours=1)


def _line(at: datetime, mid: str, **usage: int) -> str:
    counters = {
        "input_tokens": 1,
        "output_tokens": 2,
        "cache_read_input_tokens": 30,
        "cache_creation_input_tokens": 4,
    } | usage
    entry: dict[str, Any] = {
        "type": "assistant",
        "timestamp": at.isoformat().replace("+00:00", "Z"),
        "requestId": f"req-{mid}",
        "message": {"id": mid, "usage": counters, "content": [{"text": "secret"}]},
    }
    return json.dumps(entry)


def _write(path: Path, *lines: str, mtime: datetime | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    if mtime is not None:
        os.utime(path, (mtime.timestamp(), mtime.timestamp()))


def test_the_slug_is_what_claude_code_makes_of_a_directory() -> None:
    assert project_slug(Path("/home/user/my.repo_x")) == "-home-user-my-repo-x"
    assert transcripts_dir(Path("/a/b"), Path("/h")) == Path("/h/.claude/projects/-a-b")
    assert transcripts_dir(Path("/a/b"), Path("/h"), "/cfg") == Path("/cfg/projects/-a-b")


def test_the_answers_of_the_window_are_summed_once_each(tmp_path: Path) -> None:
    where = Path("/home/user/repo")
    folder = transcripts_dir(where, tmp_path)
    inside = START + timedelta(minutes=5)
    _write(
        folder / "one.jsonl",
        _line(START - timedelta(minutes=1), "early", output_tokens=900),
        _line(inside, "a", output_tokens=1),
        _line(inside, "a", output_tokens=5),  # the same answer, written again by its last block
        _line(inside, "b"),
        _line(END + timedelta(minutes=1), "late", output_tokens=900),
        "not json at all",
        json.dumps({"type": "user", "timestamp": inside.isoformat(), "message": {"content": "hi"}}),
    )
    _write(folder / "one" / "subagents" / "agent-x.jsonl", _line(inside, "sub", input_tokens=7))
    assert claude_code_usage(where, START, END, home=tmp_path) == {
        "input": 1 + 1 + 7,
        "output": 5 + 2 + 2,
        "cache_read": 90,
        "cache_write": 12,
    }


def test_a_file_untouched_since_the_start_is_not_read(tmp_path: Path) -> None:
    where = Path("/home/user/repo")
    folder = transcripts_dir(where, tmp_path)
    _write(folder / "old.jsonl", _line(START + timedelta(minutes=1), "x"), mtime=START - timedelta(days=1))
    assert claude_code_usage(where, START, END, home=tmp_path) is None


def test_nothing_found_is_none_never_zero(tmp_path: Path) -> None:
    assert claude_code_usage(Path("/nowhere"), START, END, home=tmp_path) is None
    where = Path("/home/user/repo")
    _write(transcripts_dir(where, tmp_path) / "e.jsonl", "")
    assert claude_code_usage(where, START, END, home=tmp_path) is None


def test_a_naive_window_is_read_as_utc(tmp_path: Path) -> None:
    where = Path("/home/user/repo")
    _write(transcripts_dir(where, tmp_path) / "n.jsonl", _line(START + timedelta(minutes=1), "n"))
    found = claude_code_usage(where, START.replace(tzinfo=None), END.replace(tzinfo=None), home=tmp_path)
    assert found is not None and found["input"] == 1
