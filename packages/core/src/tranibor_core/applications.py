# SPDX-License-Identifier: Apache-2.0
"""An application is software (ADR 0309 §8, S97-10): what the API, the house assistant and the fakes share.

Past an artifact with data (ADR 0314), what a person asks for is an application: several related tables, a
write to another system, readers outside the organisation, or an uptime someone answers for. The house
assistant then proposes an application instead of an artifact, and says which of those four made it one
(`CRITERIA`, `reason`). Confirmed by the person, a repository is started from the organisation's **starter**
(a template repository started from the design system, named by the installation's configuration,
`CONFIG_KEY`), a work item of a workflow that delivers code (`delivers_code`) is created in a project the
person chose and may write to, and the person keeps an artifact that links to both (`link_markdown`): Tranibor
hosts none of its code.

Starting the repository is the one write to a forge here: a `RepositoryStarter`. The platform ships its fake
(`tranibor_adapters.fakes.repository_starter`, ADR 0005) and GitHub's (`tranibor_adapters.github.
repository_starter`, a template repository's `generate`); on another forge, the work item says the repository
is to be started from the starter by a person."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final, Protocol

from tranibor_contracts import Workflow

#: The four reasons of ADR 0309 §8, each as the sentence a person reads. The keys are what a proposal names.
CRITERIA: Final[dict[str, str]] = {
    "related_tables": "several related tables",
    "writes_elsewhere": "a write to another system",
    "outside_readers": "readers outside the organisation",
    "uptime": "an uptime someone answers for",
}
#: The house assistant's tool that proposes an application (`conversation_applications` in the API): a suite
#: of conversation evals names it as the chat does.
APPLICATION_TOOL: Final = "propose_application"
#: The key of an assistant installation's configuration that names the starter (`config_schema` of `ask`).
CONFIG_KEY: Final = "application_starter"
#: The connector kind a workflow's agent works through when it delivers code (ADR 0181 C1).
CODE: Final = "scm"
#: A repository's name: what a forge takes, and what a link artifact's name is made of.
NAME_PATTERN: Final = r"^[a-z0-9][a-z0-9-]{0,62}$"
REQUIREMENTS_MAX: Final = 30
REQUIREMENT_CHARS: Final = 500
BECAUSE_CHARS: Final = 500

_NAME = re.compile(NAME_PATTERN)
#: `https://<host>/<owner>/<repository>`, nothing after it but `.git` or a slash.
_REPOSITORY = re.compile(
    r"^https://([A-Za-z0-9.-]+(?::[0-9]+)?)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$"
)


def checked_starter(value: object) -> str | None:
    """The starter's URL as the platform names it (`https://<host>/<owner>/<repository>`, no `.git`), or
    `None` for anything that is not the address of one repository over HTTPS."""
    if not isinstance(value, str):
        return None
    found = _REPOSITORY.fullmatch(value.strip())
    if found is None or found.group(2) in (".", "..") or found.group(3) in (".", ".."):
        return None
    return f"https://{found.group(1)}/{found.group(2)}/{found.group(3)}"


def checked_name(value: object) -> str | None:
    """A repository's name a proposal may give: lowercase letters, digits and dashes."""
    return value if isinstance(value, str) and _NAME.fullmatch(value) else None


def repository_url(starter: str, name: str) -> str:
    """Where the application's repository is started: beside the starter, under the same owner."""
    host_and_owner, _, _ = starter.rpartition("/")
    return f"{host_and_owner}/{name}"


def checked_criteria(values: object) -> list[str] | None:
    """The §8 criteria a proposal names, each once, in the order of `CRITERIA`; `None` when it names none or
    one that is not one of them."""
    if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
        return None
    if any(v not in CRITERIA for v in values):
        return None
    return [key for key in CRITERIA if key in values]


def _joined(parts: Sequence[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def reason(criteria: Iterable[str], because: str) -> str:
    """The sentence a proposal carries: which criteria of ADR 0309 §8 made it an application, and what in the
    discussion met them, in the assistant's words."""
    said = _joined([CRITERIA[c] for c in criteria])
    why = " ".join(because.split()).rstrip(".")
    return f"An application rather than an artifact, because it needs {said}: {why}."


def delivers_code(workflow: Workflow) -> bool:
    """Whether a workflow delivers code: one of its agents works through source control (`needs: [scm]`)."""
    return any(CODE in (getattr(actor, "needs", None) or []) for actor in workflow.actors.values())


@dataclass(frozen=True)
class StartedRepository:
    """A repository a starter started: its address, and whether this call made it (`False`: it was there)."""

    url: str
    created: bool = True


class RepositoryStartError(RuntimeError):
    """The forge refused to start the repository: nothing was started. `code` names why, for the problem
    document the API answers (`repository_refused` unless the forge's implementation says better)."""

    def __init__(self, message: str, code: str = "repository_refused") -> None:
        super().__init__(message)
        self.code = code


class RepositoryStarter(Protocol):
    """Starts a repository from a template repository. `key` makes it idempotent (ADR 0008): a second call
    with the same key answers the repository the first started."""

    async def start(self, *, starter: str, name: str, description: str, key: str) -> StartedRepository: ...


def _plain(text: str) -> str:
    """A requirement or a reason as one line of prose: no backtick, so the artifact holds no code span."""
    return " ".join(text.replace("`", "'").split())


def link_markdown(  # noqa: PLR0913 - what the link says, keyword-only
    *,
    name: str,
    repository: str,
    started: bool,
    starter: str,
    work_item: str,
    work_item_url: str,
    project: str,
    said: str,
    requirements: Sequence[str],
) -> str:
    """The artifact the person keeps: links to the repository and the work item, the reason and the
    requirements. It holds no code, and nothing of the application but where it lives."""
    state = (
        f"[{repository}]({repository}), started from the starter [{starter}]({starter})."
        if started
        else f"{repository}, to be started from the starter [{starter}]({starter}): no forge was written to."
    )
    lines = [
        f"# The application {name}",
        "",
        _plain(said),
        "",
        f"- **Repository**: {state}",
        f"- **Delivered by**: [{work_item}]({work_item_url}), in the project {project}.",
        "",
        "Its code lives in its repository, and is delivered by its work item; this page only links to them.",
        "",
        "## Requirements",
        "",
        *[f"- {_plain(r)}" for r in requirements],
    ]
    return "\n".join(lines) + "\n"


__all__ = [
    "APPLICATION_TOOL",
    "BECAUSE_CHARS",
    "CODE",
    "CONFIG_KEY",
    "CRITERIA",
    "NAME_PATTERN",
    "REQUIREMENTS_MAX",
    "REQUIREMENT_CHARS",
    "RepositoryStartError",
    "RepositoryStarter",
    "StartedRepository",
    "checked_criteria",
    "checked_name",
    "checked_starter",
    "delivers_code",
    "link_markdown",
    "reason",
    "repository_url",
]
