# SPDX-License-Identifier: Apache-2.0
"""A scriptable repository starter (ADR 0005, ADR 0309 §8): the fake of `RepositoryStarter`.

No forge: it records the repositories it was asked to start, answers a repository beside the starter, and
gives the same answer to a call with a key it has already seen (ADR 0008). A test or the demo can make the
next start fail. `TRANIBOR_FAKES=1` uses the one `current_fake_repository_starter()` returns.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tranibor_core.applications import RepositoryStartError, StartedRepository, repository_url


@dataclass
class FakeRepositoryStarter:
    #: Each start as it was asked: the starter, the name, the description and the key.
    started: list[dict[str, str]] = field(default_factory=list)
    _by_key: dict[str, StartedRepository] = field(default_factory=dict)
    _failures: list[str] = field(default_factory=list)

    def fail_next(self, message: str) -> None:
        """The next start is refused with `message`."""
        self._failures.append(message)

    async def start(self, *, starter: str, name: str, description: str, key: str) -> StartedRepository:
        if key in self._by_key:
            return StartedRepository(self._by_key[key].url, created=False)
        if self._failures:
            raise RepositoryStartError(self._failures.pop(0))
        self.started.append({"starter": starter, "name": name, "description": description, "key": key})
        self._by_key[key] = StartedRepository(repository_url(starter, name))
        return self._by_key[key]


_CURRENT: list[FakeRepositoryStarter] = []


def current_fake_repository_starter() -> FakeRepositoryStarter:
    """The fake of `TRANIBOR_FAKES=1`: one, scripted by the tests and the demo."""
    if not _CURRENT:
        _CURRENT.append(FakeRepositoryStarter())
    return _CURRENT[0]


def reset_fake_repository_starter() -> FakeRepositoryStarter:
    """A new one, for a test that scripts it from nothing."""
    _CURRENT.clear()
    return current_fake_repository_starter()


__all__ = [
    "FakeRepositoryStarter",
    "RepositoryStartError",
    "current_fake_repository_starter",
    "reset_fake_repository_starter",
]
