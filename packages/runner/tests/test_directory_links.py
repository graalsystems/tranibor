"""A link in place of a directory is refused on every kernel the runner runs on.

Linux answers `ENOTDIR` to `O_DIRECTORY | O_NOFOLLOW` on a link to a directory. gVisor opens what the link
names. The runner asked for both flags, so its refusals held on Linux and not in a gVisor sandbox. These
tests give `os.open` gVisor's answer; the `hosted-gvisor` CI job runs this file on the real one.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import tranibor_runner
from tranibor_runner import hosted_workspace, safe_files

SECRET = "not the step's"


@pytest.fixture(autouse=True)
def gvisor(monkeypatch: pytest.MonkeyPatch) -> None:
    """`os.open` as gVisor answers: `O_NOFOLLOW` does nothing beside `O_DIRECTORY`."""
    real = os.open

    def opened(path: Any, flags: int, mode: int = 0o777, *, dir_fd: int | None = None) -> int:
        if flags & os.O_DIRECTORY:
            flags &= ~os.O_NOFOLLOW
        return real(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", opened)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A workspace whose `folder` is a link to a directory outside it."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "notes.md").write_text(SECRET, encoding="utf-8")
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "folder").symlink_to(elsewhere, target_is_directory=True)
    return workspace


@pytest.mark.parametrize(
    "gesture",
    [
        lambda root: safe_files.read_bytes(root, "folder/notes.md"),
        lambda root: safe_files.write_text(root, "folder/notes.md", "changed"),
        lambda root: safe_files.write_text(root, "folder/new.md", "added"),
        lambda root: safe_files.chmod(root, "folder/notes.md", 0o600),
        lambda root: safe_files.remove(root, "folder/notes.md"),
        lambda root: safe_files.regular_files(root, "folder"),
    ],
    ids=["read", "write", "create", "chmod", "remove", "list"],
)
def test_nothing_is_reached_through_a_linked_folder(tree: Path, gesture: Callable[[Path], object]) -> None:
    with pytest.raises(safe_files.LinkRefusedError):
        gesture(tree)
    elsewhere = tree.parent / "elsewhere"
    assert [path.name for path in elsewhere.iterdir()] == ["notes.md"]
    assert (elsewhere / "notes.md").read_text(encoding="utf-8") == SECRET


def test_a_folder_swapped_for_a_link_is_not_copied_back(tree: Path, tmp_path: Path) -> None:
    """The hosted container swaps the folder after the runner listed it: the copy stops at the open."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    with pytest.raises(OSError) as refused:
        hosted_workspace._write(tree, checkout, "folder/notes.md", hosted_workspace._Entry("file"))
    assert refused.value.errno == errno.ELOOP
    assert not (checkout / "folder" / "notes.md").exists()


def test_what_is_not_a_directory_is_refused_without_waiting(tmp_path: Path) -> None:
    (tmp_path / "file").write_text("", encoding="utf-8")
    os.mkfifo(tmp_path / "pipe")  # opened without `O_NONBLOCK`, it would wait for a writer
    for name in ("file", "pipe"):
        with pytest.raises(NotADirectoryError):
            safe_files.open_directory(tmp_path / name)


def test_a_directory_opens(tmp_path: Path) -> None:
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "file").write_text("", encoding="utf-8")
    fd = safe_files.open_directory(tmp_path / "folder")
    try:
        assert os.listdir(fd) == ["file"]
    finally:
        os.close(fd)


def test_the_runner_never_asks_for_the_flag_gvisor_answers_otherwise() -> None:
    package = Path(tranibor_runner.__file__).parent
    asking = [
        str(path.relative_to(package))
        for path in package.rglob("*.py")
        if "os.O_DIRECTORY" in path.read_text(encoding="utf-8")
    ]
    assert asking == [], "open a directory with `safe_files.open_directory`"
