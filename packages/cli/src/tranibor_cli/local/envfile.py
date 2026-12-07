# SPDX-License-Identifier: Apache-2.0
"""The two env files compose reads (`secrets.env`, `release.env`): written once, read back by name."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
#: A value written bare: nothing a dotenv reader could take for syntax.
BARE = re.compile(r"[A-Za-z0-9_:+/=.@-]*")


def quote(value: str) -> str:
    """One value as compose's dotenv reads it back unchanged: bare when it can be, else double-quoted with
    its newlines as `\\n` (compose expands them; a PEM key is the case)."""
    if BARE.fullmatch(value):
        return value
    if any(c in value for c in '"\\$\r'):
        raise ValueError("a value an env file cannot hold unchanged")
    return '"' + value.replace("\n", "\\n") + '"'


def render(values: Mapping[str, str], *, header: str = "") -> str:
    lines = [f"# {line}".rstrip() for line in header.splitlines()]
    for name, value in values.items():
        if not NAME.fullmatch(name):
            raise ValueError(f"{name!r} is no variable name")
        lines.append(f"{name}={quote(value)}")
    return "\n".join(lines) + "\n"


def names_in(text: str) -> dict[str, str]:
    """`NAME=value` lines of a file, by name (comments and blanks skipped; quotes stripped, `\\n` expanded).

    Enough to tell what a file sets, never to be compose's reader: compose has the last word."""
    found: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").lstrip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not NAME.fullmatch(name):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1].replace("\\n", "\n")
        elif len(value) >= 2 and value[0] == value[-1] == "'":
            value = value[1:-1]
        found[name] = value
    return found


def write_private(path: Path, text: str, *, mode: int = 0o600, replace: bool = False) -> None:
    """`text` into `path` at `mode` from its first byte (never a moment at the umask's), refusing to replace
    a file that exists unless `replace` says so (then through a temporary file and a rename)."""
    flags = os.O_WRONLY | os.O_CREAT | (0 if replace else os.O_EXCL)
    target = path.with_name(path.name + ".tmp") if replace else path
    if replace:
        target.unlink(missing_ok=True)
        flags |= os.O_EXCL
    fd = os.open(target, flags, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    if replace:
        os.replace(target, path)
