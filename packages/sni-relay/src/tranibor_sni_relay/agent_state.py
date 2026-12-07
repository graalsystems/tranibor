# SPDX-License-Identifier: Apache-2.0
"""What the installation's relay agent keeps between runs: its key, whom it is paired as, that it is alive.

Three files in one directory the agent's container owns (`/var/lib/tranibor-relay-agent`, a named volume
the backup never holds, ADR 0242 §7):

- `agent.key`: the agent's Ed25519 private key, PKCS#8 PEM, mode 0600. Made on first use and never
  written anywhere else; the relay holds only its public half, bound to an id at the pairing.
- `enrollment.json`: the relay's origin, the id the relay drew and the installation's hostname. Written
  when a pairing is approved, removed by `forget`.
- `connected`: touched while the control session is up, so a healthcheck and `tranibor local status` can
  say whether the agent is connected without asking the relay.

Every write is a temporary file renamed over its target, so a crash leaves the old file or the new one.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import BaseModel, ConfigDict, ValidationError
from tranibor_contracts.relay import RELAY_HOSTNAME_PATTERN, RELAY_ID_PATTERN

KEY_FILE: Final = "agent.key"
ENROLLMENT_FILE: Final = "enrollment.json"
HEARTBEAT_FILE: Final = "connected"
#: How long a heartbeat counts as "connected": three of the agent's beats.
HEARTBEAT_EVERY_S: Final = 10.0
HEARTBEAT_FRESH_S: Final = 3 * HEARTBEAT_EVERY_S


class AgentStateError(Exception):
    """A file of the state is not what the agent wrote."""


class Enrollment(BaseModel):
    """Whom the relay knows this installation as."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    relay: str
    id: str
    hostname: str

    def validated(self) -> Enrollment:
        if not re.fullmatch(RELAY_ID_PATTERN, self.id) or not re.fullmatch(
            RELAY_HOSTNAME_PATTERN, self.hostname
        ):
            raise AgentStateError("the enrollment holds an id or a hostname the contract refuses")
        if not self.hostname.startswith(f"{self.id}."):
            raise AgentStateError("the enrollment's hostname is not the id's")
        return self


@dataclass(frozen=True)
class AgentState:
    """The agent's directory."""

    directory: Path

    @property
    def key_path(self) -> Path:
        return self.directory / KEY_FILE

    @property
    def enrollment_path(self) -> Path:
        return self.directory / ENROLLMENT_FILE

    @property
    def heartbeat_path(self) -> Path:
        return self.directory / HEARTBEAT_FILE

    def _write(self, path: Path, data: bytes) -> None:
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
            temporary.replace(path)
        except BaseException:
            with contextlib.suppress(OSError):
                temporary.unlink()
            raise

    def key(self) -> Ed25519PrivateKey:
        """The agent's key; made, at mode 0600, when there is none."""
        try:
            loaded = serialization.load_pem_private_key(self.key_path.read_bytes(), password=None)
        except FileNotFoundError:
            made = Ed25519PrivateKey.generate()
            self._write(
                self.key_path,
                made.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                ),
            )
            return made
        except (ValueError, TypeError) as unreadable:
            raise AgentStateError(f"{self.key_path} is not a private key") from unreadable
        if not isinstance(loaded, Ed25519PrivateKey):
            raise AgentStateError(f"{self.key_path} is not an Ed25519 key")
        return loaded

    def enrollment(self) -> Enrollment | None:
        try:
            raw = self.enrollment_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        try:
            return Enrollment.model_validate(json.loads(raw)).validated()
        except (ValueError, ValidationError) as broken:
            raise AgentStateError(f"{self.enrollment_path} is not an enrollment") from broken

    def enroll(self, enrollment: Enrollment) -> None:
        self._write(
            self.enrollment_path,
            (json.dumps(enrollment.validated().model_dump(), indent=2) + "\n").encode(),
        )

    def forget(self) -> None:
        """Drops the enrollment and the key: the next pairing is another installation to the relay."""
        for path in (self.enrollment_path, self.key_path, self.heartbeat_path):
            with contextlib.suppress(FileNotFoundError):
                path.unlink()

    def beat(self) -> None:
        self._write(self.heartbeat_path, b"")

    def stopped(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.heartbeat_path.unlink()

    def connected(self, *, now: float | None = None) -> bool:
        """Whether the control session was up within the last `HEARTBEAT_FRESH_S` seconds."""
        try:
            age = (time.time() if now is None else now) - self.heartbeat_path.stat().st_mtime
        except FileNotFoundError:
            return False
        return age <= HEARTBEAT_FRESH_S
