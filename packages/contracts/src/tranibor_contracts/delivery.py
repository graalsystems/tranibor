# SPDX-License-Identifier: Apache-2.0
"""The `delivery` sections: what the core's contracts carry for the `software-delivery` plugin (ADR 0181,
round C2).

A stage input's repository and the project's commands, a stage result's branch and commits, a project's
repositories and GitOps, a policy's diff bounds and merge approval: they are software delivery's, not
the core's. Each lives in a `delivery` section that the plugin owns. Every model here says so
(`__plugin__`), the schemas mark the same sections `x-plugin: software-delivery`, and neither is on the
core's frozen surfaces: the vocabulary guard does not read this module, as it does not read a
node marked `x-plugin`.

The section is the one place these values live: the former fields beside it left with the window
`C2-delivery` (closed early, 2026-11-23). A project or a policy that still writes one is refused, naming
the section that holds it (`refuse_former_project`, `refuse_former_policy`). What still reads the former
spellings of a stage input or a stage result, which recorded Temporal histories carry, is
`tranibor_contracts.recorded`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from . import wire
from .approval import ApprovalRule
from .workflow import Slug

#: The plugin that owns the sections of this module.
PLUGIN = "software-delivery"

#: The prefix of the branch a work item's agents push to, when the repository's configuration states none.
BRANCH_PREFIX = f"{wire.NAME}/"
#: The work item's number in the name of its branch (`tranibor/123-slug`), for the trackers whose keys are
#: numbers. The former `choregos/123-slug` stays read: a project keeps the prefix its configuration states,
#: and every project created before the default moved states the former one.
WORK_ITEM_BRANCH = re.compile(rf"(?:{wire.NAME}|{wire.FORMER_NAME})/(?P<number>\d+)")


def work_item_number(branch: str | None) -> str | None:
    """`123` for `tranibor/123-slug`, `None` for a branch that names no work item by its number."""
    match = WORK_ITEM_BRANCH.search(branch or "")
    return match.group("number") if match else None


#: The most repositories one work item's scope holds (ADR 0275 §1): a stage input that lists more is refused.
MAX_SCOPE = 10

#: A member's access (ADR 0275 §4): `write` is cloned, changed and pushed; `read` is cloned and never pushed.
Access = Literal["write", "read"]

#: A stage result's evidence of software delivery, as named measured facts (`evidence.facts`, ADR 0056):
#: what the runner measures after a step (the tests, the checks, the diff), `facts.<name>` in `measured`.
EVIDENCE_FACTS: tuple[str, ...] = (
    "tests_passed",
    "tests_run",
    "tests_failed",
    "coverage_delta",
    "lint",
    "typecheck",
    "security_scan",
    "diff_files",
    "diff_lines",
)

#: The kinds of file a step's own commits change, as the runner classifies them (ADR 0329 §1).
CHANGE_KINDS: tuple[str, ...] = ("code", "tests", "docs")

#: The measured outputs that say which kinds of file a step changed (ADR 0329 §1): `changed_code`,
#: `changed_tests`, `changed_docs`. The runner writes each as a measured fact (`evidence.facts`, listed in
#: `measured`); the platform hands them to a transition's `when` as outputs of the step. An agent cannot
#: write them: a workflow may not declare them in `outputs`, and a value an agent wrote is dropped.
CHANGED_OUTPUTS: tuple[str, ...] = tuple(f"changed_{kind}" for kind in CHANGE_KINDS)

#: Folders whose files are tests, wherever they sit in the tree.
_TEST_FOLDERS = frozenset({"test", "tests", "__tests__", "spec", "specs", "e2e", "testdata", "test_data"})
#: File names of tests, by the conventions of the common languages.
_TEST_NAME = re.compile(
    r"^(test_.+\.py|.+_test\.(py|go|rb|exs|dart)|conftest\.py"
    r"|.+\.(test|spec)\.[cm]?[jt]sx?|.+_spec\.rb|.+Tests?\.(java|kt|kts|scala|cs|swift))$"
)
#: Folders whose files are documentation.
_DOC_FOLDERS = frozenset({"doc", "docs", "documentation"})
#: Extensions of prose: documentation wherever it sits (`.txt` is left out: `requirements.txt` is code).
_DOC_SUFFIXES = (".md", ".mdx", ".markdown", ".rst", ".adoc", ".asciidoc")
#: Prose files named by convention, bare or in `.txt` (`security.py` stays code).
_DOC_NAMES = frozenset({"readme", "changelog", "changes", "license", "licence", "notice", "authors",
                        "contributing", "copying", "security"})  # fmt: skip


def change_kind(path: str) -> str:
    """The kind of a changed file (ADR 0329 §1): `docs`, `tests` or `code`, by these rules in order.

    1. Prose is `docs` wherever it sits: an extension of `_DOC_SUFFIXES`, or a conventional name
       (`README`, `CHANGELOG`, `LICENSE`, ..., bare or in `.txt`).
    2. A test is `tests`: under a folder of tests (`tests/`, `__tests__/`, `spec/`, `e2e/`, ...), or named
       as one (`test_*.py`, `*_test.go`, `*.test.ts`, `*.spec.js`, `*Test.java`, `conftest.py`, ...).
    3. Anything under a folder of documentation (`docs/`, `doc/`) is `docs`.
    4. Everything else is `code`: sources, configuration, lock files, pipelines, images. What the rules do
       not recognise is taken as code, so a workflow that re-tests on code re-tests on it."""
    parts = [part for part in path.replace("\\", "/").split("/") if part]
    if not parts:
        return "code"
    name = parts[-1]
    lowered = name.lower()
    named = lowered in _DOC_NAMES or (lowered.endswith(".txt") and lowered[:-4] in _DOC_NAMES)
    if lowered.endswith(_DOC_SUFFIXES) or named:
        return "docs"
    if any(part.lower() in _TEST_FOLDERS for part in parts[:-1]) or _TEST_NAME.match(name):
        return "tests"
    if any(part.lower() in _DOC_FOLDERS for part in parts[:-1]):
        return "docs"
    return "code"


def changed_kinds(paths: list[str]) -> dict[str, bool]:
    """`{changed_code, changed_tests, changed_docs}` for the files a step changed (ADR 0329 §1): each true
    when at least one file is of its kind. No file: all three false."""
    kinds = {change_kind(path) for path in paths}
    return {f"changed_{kind}": kind in kinds for kind in CHANGE_KINDS}


def _is_none(value: Any) -> bool:
    """A field added later is not written while it holds its default (`exclude_if`), so a document that
    does not use it is written byte for byte as before it and a reader built before the field still reads
    it. A field-level rule, not a wrap serializer: the served OpenAPI keeps each section's typed shape."""
    return value is None


#: One path pattern of the Git LFS objects a repository's runner downloads (#3254), as `git lfs fetch
#: --include` reads it: the runner joins them with commas, so a pattern holds none.
LfsPattern = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^,]+$")]
#: The patterns of `lfs_fetch`, `*` for every LFS object.
LfsPatterns = Annotated[list[LfsPattern], Field(min_length=1, max_length=50)]


class _Section(BaseModel):
    """Base: unknown fields are refused, like the schemas; each section is the plugin's."""

    model_config = ConfigDict(extra="forbid")
    __plugin__ = PLUGIN


# --- The stage contracts ---------------------------------------------------------------------------


class Repository(_Section):
    """The repository a stage works on. **Absent** for a project without a repository: the runner then
    prepares an empty directory, clones nothing, pushes nothing, and the guarantees that read a diff
    refuse for lack of matter (ADR 0012, limit no. 1)."""

    url: str
    base_branch: str
    work_branch: str
    clone_depth: int = Field(default=50, ge=1)
    #: The Git LFS objects the runner downloads (#3254), the project's `lfs_fetch`; absent: none, the LFS
    #: files stay pointers and the agent's task lists them.
    lfs_fetch: LfsPatterns | None = Field(default=None, exclude_if=_is_none)


class Commands(_Section):
    """The project's commands the runner runs after a step."""

    test: str | None = None
    lint: str | None = None
    typecheck: str | None = None


class ScopeMember(Repository):
    """One repository of a work item's scope as a stage input carries it (ADR 0275 §3-4): the fields of
    `Repository`, its name in the project, its access and the directory it is cloned into, relative to
    the workspace's root.

    A scope of several repositories clones each into `<root>/<path>/`, `path` being the member's name; a
    scope of one is cloned at the root itself, `path` `.` (what `repositories_of` gives for a stage input
    without `repositories`)."""

    name: Slug
    access: Access = "write"
    path: str = Field(pattern=r"^(\.|[a-z0-9][a-z0-9-]{0,62})$")
    #: The member's own DoD commands (ADR 0275 §3, #2915), as its repository declares them in the
    #: project: read first in its directory, then the stage's `commands`. `None`, and not written, when
    #: it declares none.
    commands: Commands | None = Field(default=None, exclude_if=_is_none)


def _unique(values: list[str]) -> list[str]:
    """The values written more than once, sorted."""
    return sorted({value for value in values if values.count(value) > 1})


#: A work item's size, as a policy's tables by size name it (`budgets.ticket_usd`, `max_diff_*`).
SizeName = Literal["S", "M", "L", "XL"]


class DiffBound(_Section):
    """What a stage input tells the agent of the bound on the work item's diff (`delivery.diff_bound`):
    the files and lines `diff_size_max` holds the whole change to, for the work item's size, and the
    files it does not count. Absent when the work item's workflow declares no such bound."""

    files: int = Field(ge=0)
    lines: int = Field(ge=0)
    size: SizeName | None = Field(default=None, exclude_if=_is_none)
    exclude: list[str] = Field(default_factory=list)


class StageDelivery(_Section):
    """A stage input's `delivery` section.

    `repositories` is the work item's scope when it holds **several** repositories (ADR 0275), and only
    then: a scope of one is `repo` alone, written byte for byte as before the field existed. When
    `repositories` is present, `repo` is still there and is its **lead** member (the project's primary
    when it is a member, else the first), the one whose branch and change request a reader of a single
    repository sees; the scope is `repositories`, never `repo` alone. A runner built before the field
    refuses a stage input that carries it (`extra=forbid`): loud, and correct, since it would change one
    repository of several."""

    repo: Repository | None = None
    repositories: list[ScopeMember] | None = Field(
        default=None, min_length=2, max_length=MAX_SCOPE, exclude_if=_is_none
    )
    commands: Commands = Field(default_factory=Commands)
    #: The bound on the work item's diff the agent is told (`DiffBound`); absent, and not written, when
    #: the workflow declares none or the step clones nothing.
    diff_bound: DiffBound | None = Field(default=None, exclude_if=_is_none)
    #: The head of the work branch when the step's previous run ended (ADR 0329 §2): the commit that run
    #: judged. `git diff <it>..HEAD` is what changed since. Absent, and not written, on a step's first run.
    previous_run_head: str | None = Field(default=None, min_length=1, exclude_if=_is_none)

    @model_validator(mode="after")
    def _the_scope_is_coherent(self) -> StageDelivery:
        if self.repositories is None:
            return self
        if self.repo is None:
            raise ValueError(
                "`delivery.repositories` without `delivery.repo`: `repo` is the scope's lead member"
            )
        if twice := _unique([m.name for m in self.repositories]):
            raise ValueError(f"a scope names {', '.join(f'`{n}`' for n in twice)} twice")
        if twice := _unique([_same_url(m.url) for m in self.repositories]):
            raise ValueError(f"a scope holds one repository twice: {', '.join(twice)}")
        if twice := _unique([m.path for m in self.repositories]):
            raise ValueError(f"two members are cloned into {', '.join(f'`{p}`' for p in twice)}")
        if any(m.path == "." for m in self.repositories):
            raise ValueError("a scope of several repositories clones each into its own directory, never `.`")
        if elsewhere := [m.name for m in self.repositories if m.path != m.name]:
            # Allowed paths, diffs and gates read `<name>/...`: a member cloned under another member's name
            # would take that member's rules (a write rule landing in a read-only member's directory).
            raise ValueError(
                f"{', '.join(f'`{n}`' for n in elsewhere)} not cloned into the directory of its name: "
                "a member of a scope of several repositories is cloned into `<root>/<name>/`"
            )
        lead = next((m for m in self.repositories if _as_repository(m) == self.repo), None)
        if lead is None:
            raise ValueError(
                "`delivery.repo` is not a member of `delivery.repositories`: it is the lead member"
            )
        if lead.access != "write":
            raise ValueError(
                f"the lead member `{lead.name}` is read-only: `delivery.repo` is the repository a reader "
                "of a single repository pushes to, a member the work item may change"
            )
        return self


def _as_repository(member: ScopeMember) -> Repository:
    """A member as the `repo` of a stage input would write it."""
    return Repository.model_validate(member.model_dump(exclude={"name", "access", "path", "commands"}))


class MemberBranch(_Section):
    """What a step pushed in one member of a scope of several repositories (ADR 0275 §5): its branch, and
    the commit at its head when the runner knows it."""

    name: Slug
    branch: str
    head: str | None = None


class ResultDelivery(_Section):
    """A stage result's `delivery` section: the branch the step pushed and its commits.

    For a scope of several repositories, `repositories` holds one entry per member the step pushed to;
    `branch` and `commits` stay the lead member's (the stage input's `repo`), so that a reader of a single
    repository reads what it read before. Absent, and not written, for a scope of one."""

    branch: str | None = None
    commits: list[str] = Field(default_factory=list)
    repositories: list[MemberBranch] | None = Field(default=None, max_length=MAX_SCOPE, exclude_if=_is_none)

    @model_validator(mode="after")
    def _one_entry_per_member(self) -> ResultDelivery:
        if self.repositories and (twice := _unique([m.name for m in self.repositories])):
            raise ValueError(f"a stage result names {', '.join(f'`{n}`' for n in twice)} twice")
        return self


def repository_of(stage_input: Any) -> Repository | None:
    """The repository a stage works on, from its `delivery` section."""
    section = stage_input.delivery
    return section.repo if section is not None else None


def repositories_of(section: StageDelivery | None) -> list[ScopeMember]:
    """The members of a stage's scope (ADR 0275), from a stage input's `delivery` section: its
    `repositories` when it lists several, else `repo` as the one member, cloned at the root (`.`), named
    after its URL and written to; empty when the stage clones nothing.

    The name of a scope of one is its URL's last segment, not necessarily its name in the project (a stage
    input of one repository carries none): count the members, or read a scope of several's names, but do
    not match a scope of one against `merge_order`, a project's names or a change set's rows by it."""
    if section is None or section.repo is None:
        return []
    if section.repositories is not None:
        return list(section.repositories)
    return [ScopeMember(**section.repo.model_dump(), name=name_of_url(section.repo.url), path=".")]


def commands_of(stage_input: Any) -> Commands:
    """The project's commands, from the `delivery` section."""
    section = stage_input.delivery
    return section.commands if section is not None else Commands()


def without_commands(stage_input: Any) -> Any:
    """The same stage input with every project command set to the empty string: what the runner checks
    with when no repository was cloned."""
    section = stage_input.delivery or StageDelivery()
    blank = section.model_copy(update={"commands": Commands(test="", lint="", typecheck="")})
    return stage_input.model_copy(update={"delivery": blank})


def branch_of(artifacts: Any) -> str | None:
    """A stage result's branch, from its `delivery` section."""
    section = artifacts.delivery
    return section.branch if section is not None else None


def commits_of(artifacts: Any) -> list[str]:
    """A stage result's commits, from its `delivery` section."""
    section = artifacts.delivery
    return list(section.commits) if section is not None else []


# --- The project ------------------------------------------------------------------------------------


class RepoConfig(_Section):
    #: The repository's name in its project (ADR 0124): what a work item's `fields.repository` names.
    #: Optional on the primary `repo`, named after the last segment of its URL when absent.
    name: Slug | None = None
    url: str
    default_branch: str = "main"
    language: Literal["python", "node", "go", "java", "dotnet", "rust", "other"] | None = None
    clone_depth: int = Field(default=50, ge=1)
    #: The Git LFS objects a run downloads into its workspace (#3254): path patterns as `git lfs fetch
    #: --include` reads them, `*` for every one. Absent: none, the LFS files stay pointers.
    lfs_fetch: LfsPatterns | None = Field(default=None, exclude_if=_is_none)
    branch_prefix: str = BRANCH_PREFIX
    test_command: str | None = None
    lint_command: str | None = None
    typecheck_command: str | None = None


def commands_of_repository(configured: RepoConfig | None) -> Commands:
    """The commands a project's repository declares (`test_command`, `lint_command`, `typecheck_command`)."""
    if configured is None:
        return Commands()
    return Commands(
        test=configured.test_command, lint=configured.lint_command, typecheck=configured.typecheck_command
    )


class NamedRepository(RepoConfig):
    """Another repository of the project (ADR 0124): a work item works on it when its
    `fields.repository` names it. The fields of `RepoConfig`, its `name` required.

        delivery:
          repositories:
            - name: diamctl
              url: https://github.com/acme/diamctl.git
              test_command: make test
    """

    name: Slug
    #: `write` (the default): a work item may change it. `read`: cloned for the agent to read, never pushed
    #: and never given a change request (ADR 0275 §4).
    access: Access = Field(default="write", exclude_if=lambda value: value == "write")


def name_of_url(url: str) -> str:
    """The name a repository gets from its URL's last segment, as a slug: `.../Infra.git` → `infra`.

    `primary` when nothing of the segment is left: a slug cannot be empty."""
    last = url.strip().removesuffix("/").removesuffix(".git").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    slug = re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]", "-", last.lower())).strip("-")[:63].strip("-")
    return slug or "primary"


def _same_url(url: str) -> str:
    """A URL as two declarations of the same repository compare: no `.git`, no trailing slash, no case."""
    return url.strip().removesuffix("/").removesuffix(".git").lower()


class GitopsConfig(_Section):
    repo_url: str | None = None
    path_prefix: str = "apps"
    apps: list[str] = Field(default_factory=list)


class ProjectDelivery(_Section):
    """A project's `delivery` section: its repositories and its GitOps.

    The repository is **optional**: a trade that processes case files, qualifies profiles or drafts
    letters has none (limit no. 1 of ADR 0012). Without one the agent works in an empty directory,
    nothing is cloned or pushed, and the guarantees that read a diff refuse, having nothing to read."""

    repo: RepoConfig | None = None
    #: The project's other repositories (ADR 0124): `repo` stays the primary, the one a work item that
    #: names none works on. Refused without `repo`, with two equal names (the primary's included) and
    #: with two names for one URL.
    repositories: list[NamedRepository] = Field(default_factory=list)
    #: The repositories a work item that names none in `fields.repository` works on (ADR 0275 §1): `all`
    #: of the project's (the default), or its `primary` alone, as before ADR 0275. A project that holds
    #: more than `MAX_SCOPE` repositories and does not set it works on its primary alone
    #: (`effective_work_item_scope`); setting `all` there is refused.
    work_item_scope: Literal["all", "primary"] = Field(default="all", exclude_if=lambda value: value == "all")
    #: The order a change set of several repositories is merged in (ADR 0275 §7), by name. A member not
    #: listed merges after the listed ones, in the default order (the others in declaration order, the
    #: primary last). Refused with a name the project does not hold, or a name written twice.
    merge_order: list[str] | None = Field(default=None, exclude_if=_is_none)
    #: What a pull request the platform opens carries when its repository is public, or its visibility
    #: cannot be read (ADR 0402): `short` (the default) the work item's key, a summary, the release notes
    #: and the link to the work item; `full` the specification, the plan and the reviews, a choice the
    #: console words as what it is. A private repository is not concerned.
    pull_request_body: Literal["short", "full"] = Field(
        default="short", exclude_if=lambda value: value == "short"
    )
    gitops: GitopsConfig | None = None

    @model_validator(mode="after")
    def _repositories_named_once(self) -> ProjectDelivery:
        """ADR 0124 §1: the primary is explicit, a name designates one repository, a URL has one name.
        ADR 0275 §7: the merge order names the project's repositories, each once."""
        if self.merge_order is not None:
            known = self.repository_names()
            if unknown := [n for n in self.merge_order if n not in known]:
                raise ValueError(
                    f"`delivery.merge_order` names {', '.join(f'`{n}`' for n in unknown)}, which the project "
                    f"does not hold (its repositories: {', '.join(known) or 'none'})"
                )
            if twice := _unique(self.merge_order):
                raise ValueError(f"`delivery.merge_order` names {', '.join(f'`{n}`' for n in twice)} twice")
        if (
            "work_item_scope" in self.model_fields_set
            and self.work_item_scope == "all"
            and len(self.repository_names()) > MAX_SCOPE
        ):
            count = len(self.repository_names())
            raise ValueError(
                f"`delivery.work_item_scope: all` on a project of {count} repositories: a work item "
                f"changes at most {MAX_SCOPE} (ADR 0275 §1); set it to `primary`, or leave it out and "
                "name the repositories each work item changes in its `fields.repository`"
            )
        if not self.repositories:
            return self
        if self.repo is None:
            raise ValueError(
                "`delivery.repositories` without `delivery.repo`: the primary repository is the one a work "
                "item that names none works on, declare it in `delivery.repo`"
            )
        names = self.repository_names()
        if twice := sorted({n for n in names if names.count(n) > 1}):
            hint = (
                f" (the primary is named `{self.primary_name}` after its URL: give `repo.name`)"
                if self.repo.name is None and self.primary_name in twice
                else ""
            )
            raise ValueError(f"two repositories named {', '.join(f'`{n}`' for n in twice)}{hint}")
        urls = [_same_url(r.url) for r in (self.repo, *self.repositories)]
        if twice_url := sorted({u for u in urls if urls.count(u) > 1}):
            raise ValueError(f"one repository under two names: {', '.join(twice_url)}")
        return self

    @property
    def effective_work_item_scope(self) -> Literal["all", "primary"]:
        """`work_item_scope` as a work item that names no repository reads it: `primary` for a project of
        more than `MAX_SCOPE` repositories that leaves it out, whose default `all` would hold more than a
        scope may (ADR 0275 §1); an explicit `all` there is refused at validation."""
        if "work_item_scope" not in self.model_fields_set and len(self.repository_names()) > MAX_SCOPE:
            return "primary"
        return self.work_item_scope

    @property
    def has_repo(self) -> bool:
        """Does the project have a repository? Everything that talks to git goes through here."""
        return self.repo is not None

    @property
    def primary_name(self) -> str | None:
        """The primary repository's name (ADR 0124): `repo.name`, else its URL's last segment."""
        if self.repo is None:
            return None
        return self.repo.name or name_of_url(self.repo.url)

    def repository_names(self) -> list[str]:
        """Every repository's name, the primary's first; empty for a project without a repository."""
        if self.repo is None:
            return []
        return [str(self.primary_name), *(r.name for r in self.repositories)]

    def repository_named(self, name: str | None) -> RepoConfig | None:
        """The repository `name` designates, the primary for `None`; `None` when the project holds none
        by that name."""
        if self.repo is None:
            return None
        if name is None or name == self.primary_name:
            return self.repo
        return next((r for r in self.repositories if r.name == name), None)

    @property
    def repo_url(self) -> str:
        """The repository URL. Raises if the project has none: the caller must have checked.

        Returning an empty string would clone "nothing" and fail three layers further on, on a
        message that would not mention the missing repository."""
        if self.repo is None:
            raise ValueError("the project has no repository (`delivery.repo`)")
        return self.repo.url

    def branch_for(self, key: str, slug_hint: str = "", repo: RepoConfig | None = None) -> str:
        """Deterministic branch name for a work item, with the prefix of the repository it works on
        (`repo`, ADR 0124; the primary when not given)."""
        target = repo or self.repo
        if target is None:
            raise ValueError("the project has no repository (`delivery.repo`)")
        number = key.rsplit("#", 1)[-1] if "#" in key else key.replace("/", "-")
        suffix = f"-{slug_hint}" if slug_hint else ""
        return f"{target.branch_prefix}{number}{suffix}"


#: The fields of a project the section holds since ADR 0181 C2: a document that writes one at its
#: root is refused, naming the section.
PROJECT_FIELDS = ("repo", "repositories", "gitops")


def refuse_former_project(data: Any) -> Any:
    """A project that writes a former field at its root is refused, naming where it lives now."""
    if isinstance(data, dict) and (found := [name for name in PROJECT_FIELDS if name in data]):
        raise ValueError(
            ", ".join(f"`{name}`" for name in found)
            + " moved to the `delivery` section of the project (`delivery."
            + found[0]
            + "`, ADR 0181): the software-delivery plugin's"
        )
    return data


def stage_section(repo: Repository | None, configured: RepoConfig | None) -> StageDelivery | None:
    """A stage input's `delivery` section: what the runner clones (`repo`, `None` when it clones
    nothing), and the commands it measures after the stage, those of the repository the work item works
    on (`configured`); `None` for a project without software."""
    commands = commands_of_repository(configured)
    if repo is None and not commands.model_dump(exclude_none=True):
        return None
    return StageDelivery(repo=repo, commands=commands)


# --- The policy -------------------------------------------------------------------------------------


#: A bound on a diff: one number for every size, or one number per size (`{S: 800, M: 1500, L: 3000}`).
SizedBound = Annotated[int, Field(ge=1)] | dict[SizeName, Annotated[int, Field(ge=1)]]

#: The files a diff's size does not count when a policy names none (`delivery.scope.diff_exclude`): what a
#: tool writes back for the change, not what a person reads. A lock file regenerated by one dependency
#: can weigh more than the change itself.
DEFAULT_DIFF_EXCLUDE: tuple[str, ...] = (
    "**/*.lock",
    "**/uv.lock",
    "**/package-lock.json",
    "**/pnpm-lock.yaml",
    "**/yarn.lock",
    "**/poetry.lock",
    "**/Cargo.lock",
    "**/go.sum",
)

#: The platform's diff bounds when a policy writes none: `(files, lines)`.
DEFAULT_MAX_DIFF = (60, 3000)


def bound_for_size(value: SizedBound, size: str | None, default: int) -> int:
    """The bound `value` sets for a work item of `size`. A number holds for every size. A table by size
    gives the size's entry; a work item without a size, or one whose size the table leaves out, takes the
    table's `M`, else `default`: what a budget by size does (`PolicyEngine.budget_ticket`)."""
    if isinstance(value, int):
        return value
    table: dict[str, int] = {str(name): number for name, number in value.items()}
    key = size or "M"
    return int(table.get(key, table.get("M", default)))


class AppliedBound(NamedTuple):
    """The bound a `diff_size_max` declaration holds a work item to, and where each number comes from:
    `workflow` (the declaration's own params) or `policy` (`delivery.scope.max_diff_*`)."""

    files: int
    lines: int
    files_from: Literal["workflow", "policy"]
    lines_from: Literal["workflow", "policy"]


def declared_bound(
    params: Mapping[str, Any], policy: tuple[int, int] | None, size: str | None
) -> AppliedBound:
    """The `(files, lines)` a `diff_size_max` declaration holds a work item of `size` to.

    A number the declaration writes wins over the policy's for that declaration: a workflow that holds a
    hotfix to 300 lines, or an audit step to no change at all (`files: 0`), keeps doing so whatever the
    project's policy allows. A declaration that names no file count takes the policy's `policy` (already
    resolved for the size) for the files, and for the lines unless it names them. One that names a file
    count and no lines holds no bound on lines that matters (100 000), as since the gate exists. Each
    number may be a table by size, as in the policy. Where each number comes from is said
    (`AppliedBound`), for the verdict to name it."""
    if "files" not in params and "n" not in params and policy is not None:
        files: Any = policy[0]
        files_from: Literal["workflow", "policy"] = "policy"
        lines: Any = params.get("lines", policy[1])
        lines_from: Literal["workflow", "policy"] = "workflow" if "lines" in params else "policy"
    else:
        files, files_from = params.get("files", params.get("n", DEFAULT_MAX_DIFF[0])), "workflow"
        lines, lines_from = params.get("lines", 100_000), "workflow"
    return AppliedBound(
        bound_for_size(_sized(files), size, DEFAULT_MAX_DIFF[0]),
        bound_for_size(_sized(lines), size, DEFAULT_MAX_DIFF[1]),
        files_from,
        lines_from,
    )


def _sized(value: Any) -> SizedBound:
    """A declaration's number, or its table by size, as written in YAML (a string number is read)."""
    if isinstance(value, Mapping):
        return {str(k): int(v) for k, v in value.items()}  # type: ignore[misc]
    return int(value)


class DiffBounds(_Section):
    """A policy's bounds on a diff (`delivery.scope`).

    `max_diff_files` and `max_diff_lines` are a number for every size, or a table by size (`{S: 800,
    L: 4000}`) read as `budgets.ticket_usd` is (`bound_for_size`). `diff_exclude` names the files the
    count leaves out; absent, the platform's `DEFAULT_DIFF_EXCLUDE`; `[]` counts every file."""

    max_diff_files: SizedBound = DEFAULT_MAX_DIFF[0]
    max_diff_lines: SizedBound = DEFAULT_MAX_DIFF[1]
    diff_exclude: list[Annotated[str, Field(min_length=1)]] | None = Field(default=None, exclude_if=_is_none)

    def for_size(self, size: str | None) -> tuple[int, int]:
        """`(files, lines)` for a work item of `size`."""
        return (
            bound_for_size(self.max_diff_files, size, DEFAULT_MAX_DIFF[0]),
            bound_for_size(self.max_diff_lines, size, DEFAULT_MAX_DIFF[1]),
        )

    def excluded(self) -> list[str]:
        """The patterns of the files a diff's size leaves out."""
        return list(DEFAULT_DIFF_EXCLUDE if self.diff_exclude is None else self.diff_exclude)


class DeliveryApprovals(_Section):
    """A policy's approval of a merge."""

    merge: ApprovalRule | None = None


class PolicyDelivery(_Section):
    """A policy's `delivery` section: its diff bounds and its merge approval."""

    scope: DiffBounds = Field(default_factory=DiffBounds)
    approvals: DeliveryApprovals = Field(default_factory=DeliveryApprovals)
    #: The release train left the contract (ADR 0302, S58-30c): `policy.schema.json` has no such field. A
    #: policy stored with one still loads, whatever it says, and nothing it says is applied
    #: (`policy.release_train_ignored`); it is never written back.
    release_train: dict[str, Any] = Field(default_factory=dict, exclude=True)


# --- The organisation's policy ceiling ---------------------------------------------------------------


class CeilingDiffBounds(_Section):
    """The organisation's caps on a policy's diff bounds (`delivery.scope`): a cap left out leaves the
    project free."""

    max_diff_files: int | None = Field(default=None, ge=1)
    max_diff_lines: int | None = Field(default=None, ge=1)


class CeilingDelivery(_Section):
    """The `delivery` section of an organisation's policy ceiling (S83-13): it caps the policy's section of
    the same name, field by field (`tranibor_core.policy_ceiling`)."""

    scope: CeilingDiffBounds = Field(default_factory=CeilingDiffBounds)


#: The fields of a ceiling the section holds since S83-13, as (section, name).
CEILING_FIELDS: tuple[tuple[str, str], ...] = (("scope", "max_diff_files"), ("scope", "max_diff_lines"))


def refuse_former_ceiling(data: Any) -> Any:
    """A ceiling that caps a former field is refused, naming where it lives now."""
    if not isinstance(data, dict):
        return data
    found = [
        f"{parent}.{name}"
        for parent, name in CEILING_FIELDS
        if isinstance(data.get(parent), dict) and name in data[parent]
    ]
    if found:
        raise ValueError(
            ", ".join(f"`{path}`" for path in found)
            + " moved to the `delivery` section of the policy ceiling (`delivery."
            + found[0]
            + "`, ADR 0181): the software-delivery plugin's"
        )
    return data


#: The fields of a policy the section holds since ADR 0181 C2, as (section, name): `None` for the root.
POLICY_FIELDS: tuple[tuple[str | None, str], ...] = (
    ("scope", "max_diff_files"),
    ("scope", "max_diff_lines"),
    ("approvals", "merge"),
)


def refuse_former_policy(data: Any) -> Any:
    """A policy that writes a former field is refused, naming where it lives now."""
    if not isinstance(data, dict):
        return data
    found = [
        f"{parent}.{name}" if parent else name
        for parent, name in POLICY_FIELDS
        if (name in data if parent is None else isinstance(data.get(parent), dict) and name in data[parent])
    ]
    if found:
        raise ValueError(
            ", ".join(f"`{path}`" for path in found)
            + " moved to the `delivery` section of the policy (`delivery."
            + found[0]
            + "`, ADR 0181): the software-delivery plugin's"
        )
    return data


__all__ = [
    "BRANCH_PREFIX",
    "CEILING_FIELDS",
    "CHANGED_OUTPUTS",
    "CHANGE_KINDS",
    "DEFAULT_DIFF_EXCLUDE",
    "DEFAULT_MAX_DIFF",
    "EVIDENCE_FACTS",
    "MAX_SCOPE",
    "PLUGIN",
    "POLICY_FIELDS",
    "PROJECT_FIELDS",
    "WORK_ITEM_BRANCH",
    "Access",
    "AppliedBound",
    "CeilingDelivery",
    "CeilingDiffBounds",
    "Commands",
    "DeliveryApprovals",
    "DiffBound",
    "DiffBounds",
    "GitopsConfig",
    "MemberBranch",
    "NamedRepository",
    "PolicyDelivery",
    "ProjectDelivery",
    "RepoConfig",
    "Repository",
    "ResultDelivery",
    "ScopeMember",
    "SizeName",
    "SizedBound",
    "StageDelivery",
    "bound_for_size",
    "branch_of",
    "change_kind",
    "changed_kinds",
    "commands_of",
    "commands_of_repository",
    "commits_of",
    "declared_bound",
    "name_of_url",
    "refuse_former_ceiling",
    "refuse_former_policy",
    "refuse_former_project",
    "repositories_of",
    "repository_of",
    "stage_section",
    "without_commands",
    "work_item_number",
]
