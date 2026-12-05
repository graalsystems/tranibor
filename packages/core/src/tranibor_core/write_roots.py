# SPDX-License-Identifier: Apache-2.0
"""The folders a person's native run may write beyond its own (ADR 0262 §10, ADR 0094; S89-52).

The machine's policy names them (`runs.write_roots`); the daemon hands them to the runner, which gives them
to Landlock. Both ends ask the same question of a folder, so it lives here: a root is an absolute path, and
it is never the user's home, a link to it, or a folder that holds it, because one write rule on any of those
is the whole of the user's files (`.ssh`, `.bashrc`, the vendor CLI's token). Name a folder inside it.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Final

MAX_WRITE_ROOT_LENGTH: Final = 4096


def write_root_fault(
    root: str, home: str | None = None, protected: Iterable[str | os.PathLike[str]] = ()
) -> str | None:
    """Why `root` may not be a write root of this machine, or None. Links are followed first: a name that
    leads to the home is the home. `protected` are the daemon's own files and folders (its policy file, its
    state directory): a root that is one, holds one or lies inside one is refused too, since a write rule
    there lets the agent rewrite the policy or the journal that decides first."""
    if not root or "\0" in root or len(root) > MAX_WRITE_ROOT_LENGTH:
        return "a folder is a path of at most 4096 characters"
    if not os.path.isabs(root):
        return f"`{root}` is not an absolute path: name the folder in full"
    where = Path(os.path.realpath(root))
    own = Path(os.path.realpath(home if home is not None else Path.home()))
    if where == own:
        return f"`{root}` is the user's home itself: name a folder inside it"
    if where in own.parents:
        return f"`{root}` holds the user's home: name a folder inside it, not one above"
    for item in protected:
        guarded = Path(os.path.realpath(item))
        if where == guarded or where in guarded.parents or guarded in where.parents:
            return f"`{root}` is, holds or lies inside `{item}`, which the daemon keeps for itself"
    return None
