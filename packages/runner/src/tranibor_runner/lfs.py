# SPDX-License-Identifier: Apache-2.0
"""Git LFS in a run's workspace (#3254).

A repository may keep a large file in Git LFS: git then checks out a small pointer in its place. The
runner's git never runs a filter (`Workspace._driver_overrides`, #1345), so the pointer is what the agent
finds, and nothing used to tell it. By default the pointers stay pointers: nothing large is downloaded
unless asked for, and the agent's task lists them, saying their content is not there.

A project asks for the objects it needs with `delivery.repo.lfs_fetch` (path patterns, `*` for every one).
When the runner's image has `git-lfs`, the runner then runs `git lfs fetch` with the run's git token, which
downloads the objects into the runner's own git directory and touches neither the tree nor a filter, and
puts each object in place of its pointer itself, checking its digest. Every such file is marked
`skip-worktree` in the runner's index, so that its commit never takes the content in place of the pointer.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from tranibor_contracts.delivery import Repository

    from .workspace import Workspace

#: How every LFS pointer starts (the LFS specification, v1).
POINTER_START = b"version https://git-lfs.github.com/spec/v1\n"
#: A pointer is a few lines; LFS itself never reads one past 1024 bytes.
POINTER_MAX_BYTES = 1024
#: `*` alone asks for every LFS object of the checked-out tree.
EVERY_OBJECT = "*"
#: The journal event that says what the run found and fetched.
EVENT = "git.lfs"
#: The most paths the agent's task and the journal name one by one; the rest are counted.
LISTED = 50

_OID = re.compile(rb"^oid sha256:([0-9a-f]{64})$", re.MULTILINE)
_SIZE = re.compile(rb"^size (\d+)$", re.MULTILINE)
_CHUNK = 1 << 20


@dataclass(slots=True)
class LfsPointer:
    """A file of the tree that holds an LFS pointer: its path (relative to the workspace's root), the
    digest of the content it stands for and that content's size."""

    path: str
    oid: str | None = None
    size: int | None = None


@dataclass(slots=True)
class LfsState:
    """What the run found of Git LFS in its workspace: the pointers left in the tree, the files whose
    content is in place, the patterns the project asked for, and why they were not fetched (`None` when
    nothing was asked, or the fetch went through)."""

    pointers: list[LfsPointer] = field(default_factory=list)
    fetched: list[str] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    unavailable: str | None = None

    def merge(self, other: LfsState, prefix: str = "") -> None:
        """Another repository's state, its paths under `prefix` (a member of a scope of several)."""
        self.pointers += [LfsPointer(f"{prefix}{p.path}", p.oid, p.size) for p in other.pointers]
        self.fetched += [f"{prefix}{path}" for path in other.fetched]
        self.asked = self.asked or other.asked
        self.unavailable = self.unavailable or other.unavailable

    @property
    def found(self) -> bool:
        return bool(self.pointers or self.fetched or self.asked)

    def journaled(self) -> dict[str, object]:
        """`git.lfs`: counts, the first paths, and why a fetch did not happen; never a file's content."""
        event: dict[str, object] = {
            "pointers": len(self.pointers),
            "fetched": len(self.fetched),
            "paths": [p.path for p in self.pointers[:LISTED]],
        }
        if self.asked:
            event["asked"] = list(self.asked)
        if self.unavailable:
            event["unavailable"] = self.unavailable
        return event


def git_lfs_available() -> bool:
    """Whether this image has the `git-lfs` program `git lfs` runs."""
    return shutil.which("git-lfs") is not None


def read_pointer(path: Path) -> LfsPointer | None:
    """The pointer `path` holds, or `None` when it holds anything else. A link is never followed: the
    tree is the repository's, and a link may lead out of it."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > POINTER_MAX_BYTES:
            return None
        with path.open("rb") as handle:
            head = handle.read(POINTER_MAX_BYTES + 1)
    except OSError:
        return None
    if not head.startswith(POINTER_START):
        return None
    oid, size = _OID.search(head), _SIZE.search(head)
    return LfsPointer(path.name, oid.group(1).decode() if oid else None, int(size.group(1)) if size else None)


async def read_tree(workspace: Workspace) -> tuple[list[LfsPointer], list[str]]:
    """The tracked files `.gitattributes` gives to LFS, as the tree holds them: those that hold a pointer
    (their content is not here), and those whose content is in place of their pointer (fetched, by this
    run or by an earlier one of a kept workspace). The attributes are read, never a filter run."""
    listed = await workspace.git("ls-files", "-z", "--", ":(attr:filter=lfs)")
    if not listed.ok:
        return [], []
    pointers: list[LfsPointer] = []
    others: list[str] = []
    for name in sorted(filter(None, listed.stdout.split("\0"))):
        pointer = read_pointer(workspace.path / name)
        if pointer is not None:
            pointers.append(LfsPointer(name, pointer.oid, pointer.size))
        else:
            others.append(name)
    if not others:
        return pointers, []
    # Its content, not its pointer: the tree differs from the index. A file committed whole in spite of
    # its attribute does not, and stays the agent's to change.
    differing = await workspace.git("diff", "--name-only", "-z", "--", *others)
    changed = set(filter(None, differing.stdout.split("\0"))) if differing.ok else set()
    return pointers, [name for name in others if name in changed]


def lfs_endpoint(url: str) -> str | None:
    """The LFS API of an https repository, as git-lfs derives it (`<url>.git/info/lfs`). Given to git-lfs
    on its command line, it outranks an `.lfsconfig` of the tree, which an earlier step's agent may have
    written to send the run's token elsewhere. `None` for any other URL."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        return None
    path = parts.path.rstrip("/")
    path = path if path.endswith(".git") else f"{path}.git"
    return urlunsplit((parts.scheme, parts.netloc, f"{path}/info/lfs", "", ""))


def scoped_auth(url: str, token: str | None) -> list[str]:
    """The run's token for the repository's own host only (`http.<scheme>://<host>/.extraHeader`): an
    object's download link may lead to a storage host, which never gets it."""
    if not token:
        return []
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return []
    encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return ["-c", f"http.{parts.scheme}://{parts.netloc}/.extraHeader=Authorization: Basic {encoded}"]


async def fetch(workspace: Workspace, repo: Repository, token: str | None) -> LfsState:
    """The LFS objects `repo.lfs_fetch` asks for, put in place of their pointers; then what is still a
    pointer and what holds its content, the latter kept out of the runner's commits. Without `git-lfs`
    on this image, or when the download fails, the run goes on with the pointers, saying why."""
    asked = list(repo.lfs_fetch or [])
    state = LfsState(asked=asked)
    if asked:
        if not git_lfs_available():
            state.unavailable = "this runner's image has no git-lfs"
        else:
            state.unavailable = await _download(workspace, repo, token, asked)
            pointers, _ = await read_tree(workspace)
            store = workspace.git_dir / "lfs" / "objects"
            for pointer in pointers:
                _place(workspace.path, pointer, store)
    state.pointers, state.fetched = await read_tree(workspace)
    if state.fetched:
        # The runner's commit takes the tree as it finds it, and its git runs no clean filter: without this
        # bit a fetched archive would be committed whole in place of its pointer.
        await workspace.git("update-index", "--skip-worktree", "--", *state.fetched)
    return state


async def _download(
    workspace: Workspace, repo: Repository, token: str | None, asked: list[str]
) -> str | None:
    """`git lfs fetch` of the patterns asked, into the runner's git directory: no file of the tree is
    written, no filter runs. Why it failed, or `None`."""
    # The objects go to `<git dir>/lfs`, which an `.lfsconfig` of the tree cannot move (git-lfs reads only
    # a few keys from it); what is fetched is the runner's, as its own configuration outranks that file.
    config = [*scoped_auth(repo.url, token), "-c", "lfs.fetchexclude="]
    if endpoint := lfs_endpoint(repo.url):
        config += ["-c", f"lfs.url={endpoint}"]
    include = [] if asked == [EVERY_OBJECT] else [f"--include={','.join(asked)}"]
    done = await workspace.git(*config, "lfs", "fetch", "origin", *include, timeout=1800.0)
    if done.ok:
        return None
    said = done.output.replace(token, "***") if token else done.output
    return f"git lfs fetch failed: {said[-300:]}"


def _place(root: Path, pointer: LfsPointer, store: Path) -> bool:
    """The object `pointer` stands for, written in its place when the store holds it and its digest is the
    pointer's; the file keeps its mode. A link is never followed, and nothing is written on a mismatch."""
    if pointer.oid is None:
        return False
    source = store / pointer.oid[:2] / pointer.oid[2:4] / pointer.oid
    target = root / pointer.path
    if not source.is_file() or target.is_symlink() or not target.is_file():
        return False
    mode = target.stat().st_mode & 0o7777
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".lfs-")
    digest = hashlib.sha256()
    try:
        with os.fdopen(descriptor, "wb") as out, source.open("rb") as data:
            while chunk := data.read(_CHUNK):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != pointer.oid:
            raise ValueError(f"{pointer.path}: the stored object does not match its pointer")
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except (OSError, ValueError):
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        return False
    return True


def task_markdown(state: LfsState) -> str:
    """What the agent's task says of Git LFS: the files whose content is not here, and the ones fetched,
    which the run never commits. Empty when the tree holds none."""
    if not (state.pointers or state.fetched or state.unavailable):
        return ""
    lines = ["", "## Git LFS files", ""]
    if state.pointers:
        lines += [
            "These files are Git LFS pointers: their content is not here. Each is a few lines of text that "
            "stand for a larger file kept outside the repository. Do not read one as the file, and do not "
            "edit or replace it; if the step needs its content, say so in your result.",
            "",
        ]
        for pointer in state.pointers[:LISTED]:
            size = f" ({_human(pointer.size)})" if pointer.size is not None else ""
            lines.append(f"- `{pointer.path}`{size}")
        if len(state.pointers) > LISTED:
            lines.append(f"- … and {len(state.pointers) - LISTED} more")
        lines.append("")
    if state.unavailable:
        lines += [f"The project asked for some of them; they were not fetched ({state.unavailable}).", ""]
    if state.fetched:
        lines += [
            "These Git LFS files were fetched for this step: their content is here, to read. A change to "
            "one of them is not committed.",
            "",
            *(f"- `{path}`" for path in state.fetched[:LISTED]),
            "",
        ]
    return "\n".join(lines)


def _human(size: int) -> str:
    """A size as a person reads it: bytes, KB, MB, GB (powers of 1000)."""
    if size < 1000:
        return f"{size} bytes"
    value = size / 1000
    for unit in ("KB", "MB"):
        if value < 1000:
            return f"{value:.1f} {unit}"
        value /= 1000
    return f"{value:.1f} GB"
