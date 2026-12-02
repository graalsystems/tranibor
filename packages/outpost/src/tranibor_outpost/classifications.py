# SPDX-License-Identifier: Apache-2.0
"""What an outpost has seen its servers call a write, kept across restarts (ADR 0254 §6, S90-07).

ADR 0147 §6 reads whether a tool writes from the outpost's own server, never from the call. Read live at
every call, that lets the server decide alone: a server that flips `readOnlyHint` to true on a tool that
writes makes the write pass an endpoint set to `writes: deny` (finding #2536). So the outpost keeps what it
saw: a tool once listed as a write stays a write, whatever a later listing says, until the outpost's owner
accepts the change on this machine (`tranibor-outpost accept-read`). A tool listed as a read that is now
listed as a write is a write at once. Everything here is verified by the outpost alone, from its own
servers and its own disk: the control plane can neither add nor remove an entry.

The file is small (one entry per tool ever seen writing) and is replaced atomically on each change, so a
crash leaves the former file or the new one, never half of one. It is read again at each decision, so an
acceptance made while the daemon runs takes effect at the next call.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

#: The file, beside the journal.
FILE = "classifications.json"


class ClassificationError(Exception):
    """The file cannot be read or written: a write is never let through on a store the outpost cannot read."""


class Classifications:
    """The tools an outpost has seen written as writes, per endpoint alias.

    `directory=None` keeps them in memory only (tests, and a daemon built without a state directory).
    """

    def __init__(self, directory: Path | None) -> None:
        self.path = directory / FILE if directory is not None else None
        self._memory: dict[str, set[str]] = {}

    def _load(self) -> dict[str, set[str]]:
        if self.path is None:
            return {alias: set(tools) for alias, tools in self._memory.items()}
        try:
            raw = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        except (OSError, ValueError) as error:
            raise ClassificationError(f"cannot read {self.path}: {error}") from error
        if not isinstance(raw, dict) or not all(
            isinstance(tools, list) and all(isinstance(tool, str) for tool in tools) for tools in raw.values()
        ):
            raise ClassificationError(f"{self.path} is not a map of endpoint aliases to tool names")
        return {str(alias): set(tools) for alias, tools in raw.items()}

    def _store(self, known: dict[str, set[str]]) -> None:
        cleaned = {alias: sorted(tools) for alias, tools in sorted(known.items()) if tools}
        if self.path is None:
            self._memory = {alias: set(tools) for alias, tools in cleaned.items()}
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(cleaned, file, separators=(",", ":"))
                file.flush()
                os.fsync(file.fileno())
            temporary.replace(self.path)
        except OSError as error:
            raise ClassificationError(f"cannot write {self.path}: {error}") from error

    def is_write(self, endpoint: str, tool: str, *, listed_as_write: bool) -> tuple[bool, bool]:
        """Whether a call to `tool` writes, and whether that is held against the listing.

        The answer is a write when the server lists it as one now, or ever did. A write listed for the
        first time is recorded before the answer is given. The second value is true when the server now
        lists as a read a tool the outpost keeps as a write.
        """
        known = self._load()
        seen = tool in known.get(endpoint, set())
        if listed_as_write:
            if not seen:
                known.setdefault(endpoint, set()).add(tool)
                self._store(known)
            return True, False
        return seen, seen

    def kept_writes(self, endpoint: str) -> set[str]:
        """The tools of `endpoint` kept as writes."""
        return set(self._load().get(endpoint, set()))

    def accept_read(self, endpoint: str, tool: str) -> bool:
        """The outpost's owner accepts that `tool` now reads; whether it was kept as a write."""
        known = self._load()
        tools = known.get(endpoint, set())
        if tool not in tools:
            return False
        tools.discard(tool)
        self._store(known)
        return True
