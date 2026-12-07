# SPDX-License-Identifier: Apache-2.0
"""Where a personal installation keeps its data, and what is in that directory (ADR 0242 §7, ADR 0243 §2)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

DATA_DIR_ENV = "TRANIBOR_DATA_DIR"
DEFAULT_PORT = 8700
#: The data directory: others may pass through it (mode 0711), never list it. The containers read `owner.pub`
#: and the extracted bundle through bind mounts as users of their own, and a bind mount keeps the host's
#: permissions: a directory nobody else can traverse would stop them. Every secret is a file at mode 0600.
DIRECTORY_MODE = 0o711


def default_data_dir(environ: dict[str, str] | None = None, platform: str | None = None) -> Path:
    """`$TRANIBOR_DATA_DIR`, else the OS's own place: XDG on Linux, Application Support, `%LOCALAPPDATA%`."""
    env = os.environ if environ is None else environ
    if env.get(DATA_DIR_ENV):
        return Path(env[DATA_DIR_ENV]).expanduser()
    system = platform or sys.platform
    home = Path(env.get("HOME") or Path.home())
    if system == "darwin":
        return home / "Library" / "Application Support" / "Tranibor"
    if system.startswith("win"):
        return Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / "Tranibor"
    return Path(env.get("XDG_DATA_HOME") or home / ".local" / "share") / "tranibor"


@dataclass(frozen=True)
class Layout:
    """The files of a data directory."""

    root: Path

    @property
    def secrets_env(self) -> Path:
        return self.root / "secrets.env"

    @property
    def release_env(self) -> Path:
        return self.root / "release.env"

    @property
    def migrated_by(self) -> Path:
        """The release that last migrated the data (once its stack was healthy): no older CLI starts it."""
        return self.root / "migrated-by"

    @property
    def owner_key(self) -> Path:
        return self.root / "owner.key"

    @property
    def owner_pub(self) -> Path:
        return self.root / "owner.pub"

    @property
    def settings(self) -> Path:
        return self.root / "local.json"

    @property
    def relay_pairing(self) -> Path:
        """What `relay enable` shows while the owner has not entered the code (`local-status` reads it)."""
        return self.root / "relay-pairing.json"

    @property
    def bundle(self) -> Path:
        """The bundle extracted from the CLI: the compose file and what it mounts, rewritten at each `up`."""
        return self.root / "bundle"

    @property
    def compose_file(self) -> Path:
        return self.bundle / "compose.yaml"

    @property
    def runner_dir(self) -> Path:
        """The personal runner's own directory (ADR 0243 §3-§4): binary, policy, state, pid and log. Private
        (mode 0700): its state holds the runner's identity key and the person's subscription token."""
        return self.root / "runner"

    @property
    def runner_binary(self) -> Path:
        return self.runner_dir / "bin" / "tranibor-outpost"

    @property
    def runner_installed(self) -> Path:
        """What was installed: the stack's version and the digest the manifest named for it."""
        return self.runner_dir / "installed.json"

    @property
    def runner_policy(self) -> Path:
        return self.runner_dir / "policy.yaml"

    @property
    def runner_state(self) -> Path:
        return self.runner_dir / "state"

    @property
    def runner_audit(self) -> Path:
        return self.runner_dir / "audit.jsonl"

    @property
    def runner_pid(self) -> Path:
        return self.runner_dir / "runner.pid"

    @property
    def runner_log(self) -> Path:
        return self.runner_dir / "runner.log"

    @property
    def runner_token(self) -> Path:
        """The one-time enrolment token, for the seconds `enrol --token-file` reads it (then removed)."""
        return self.runner_dir / "enrolment.token"

    @property
    def backups(self) -> Path:
        """Where backups go unless `local.json` names another place: beside the data, so the same disk."""
        return self.root / "backups"

    def initialised(self) -> bool:
        return all(p.is_file() for p in (self.secrets_env, self.owner_key, self.owner_pub, self.settings))


@dataclass(frozen=True)
class Settings:
    """What is not secret and `init` was told: the owner's address and the loopback port."""

    owner_email: str
    loopback_port: int = DEFAULT_PORT
    #: The relay's own host (an https origin) and the installation's name there, once `relay enable` paired.
    relay_url: str | None = None
    relay_hostname: str | None = None
    #: Where backups go, when the person moved them off the data directory (`local.json`, `backup_dir`).
    backup_dir: str | None = None

    @property
    def url(self) -> str:
        """The loopback door's address: the owner's own, whatever the relay says."""
        return f"http://127.0.0.1:{self.loopback_port}"

    @property
    def relay_enabled(self) -> bool:
        return self.relay_url is not None and self.relay_hostname is not None

    @property
    def public_url(self) -> str:
        """What the console calls itself (`TRANIBOR_PUBLIC_URL`): the relay door's name, else the loopback."""
        return f"https://{self.relay_hostname}" if self.relay_enabled else self.url


def read_settings(layout: Layout) -> Settings:
    data = json.loads(layout.settings.read_text(encoding="utf-8"))
    relay = data.get("relay") or {}
    return Settings(
        owner_email=str(data["owner_email"]),
        loopback_port=int(data.get("loopback_port", DEFAULT_PORT)),
        relay_url=str(relay["url"]) if relay.get("url") else None,
        relay_hostname=str(relay["hostname"]) if relay.get("hostname") else None,
        backup_dir=str(data["backup_dir"]) if data.get("backup_dir") else None,
    )


def write_settings(layout: Layout, settings: Settings) -> None:
    """`local.json`, replaced whole: what `init` was told, and the relay once paired. No secret is in it."""
    document: dict[str, object] = {
        "owner_email": settings.owner_email,
        "loopback_port": settings.loopback_port,
    }
    if settings.relay_enabled:
        document["relay"] = {"url": settings.relay_url, "hostname": settings.relay_hostname}
    layout.settings.write_text(json.dumps(document) + "\n", encoding="utf-8")
