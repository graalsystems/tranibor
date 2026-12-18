# SPDX-License-Identifier: Apache-2.0
"""Ask's `make` task (ADR 0309 §5, S97-08): what the API, the workers and the job image share.

`make` is a task of the house assistant, run as ADR 0239 runs research: a work item in the person's own space,
started by their gesture (`POST /me/conversations/{id}/jobs` with a person session) or by a proposal of the
assistant they confirmed (`run_task`, `confirm: proposal`). Its workflow (`plugins/ask/workflows/make.yaml`)
is ONE job step (ADR 0056): the command `tranibor-make` in the job image `make`, built FROM the render check's
image, itself FROM the release's runner (ADR 0202's pattern), which adds pandas, openpyxl, python-pptx,
python-docx and XlsxWriter to the render check's Chromium, LibreOffice and Poppler.

The script it runs is the assistant's, written in the discussion and confirmed by the person with the request:
the job holds no model, so it holds no gateway key and reaches no host at all (`closed_job`). The discussion's
files are handed to the work item (ADR 0201), so the script reads their bytes in `inputs/`; it writes what it
makes in `out/`. The job reports what it made and read in its `made` output, and its own exit code is the
job's status: a script that fails is a make that reports it, not a job that crashed.

What it made comes back as revisions of the person's artifacts in the discussion (ADR 0295), each opened by
the render check (S97-04) before the discussion is told, and each keeping beside it the **recipe** that made
it (`Recipe`): the script, the request, the inputs by name and digest, and the job image that ran. Running the
recipe again on the same inputs makes the next version (S97-11, the API's `services/make_again.py`).

A recipe may name **tools** (ADR 0334 §1, §2, S102-02): operations of the connectors its owner reaches in
Ask (ADR 0282), `{connector, operations}`, at most `MAX_TOOL_CONNECTORS` connectors and
`MAX_TOOL_OPERATIONS` operations. Its script then calls them through the tool bridge the runner serves the
job on a Unix socket (`TOOLS_SOCKET_VARIABLE`): the script still holds no token, no address and no network,
and the API offers the run exactly the named operations its owner may call in Ask, at most `MAX_TOOL_CALLS`
calls, each journaled with the origin `recipe` and the recipe's script digest."""

from __future__ import annotations

import re
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

from .recipe_parameters import PARAMS_FILE, ParametersError, checked

#: The house assistant's task, and the name of its job image in `TRANIBOR_JOB_IMAGES`.
TASK: Final = "make"
JOB_IMAGE: Final = "make"
#: The program the job step runs in that image.
COMMAND: Final = "tranibor-make"
#: The inline output the job writes: what it made and what it read (`made.json` of the job's contract).
MADE: Final = "made"
#: The longest script and request a make takes (the workflow's `metadata.inputs` say the same).
SCRIPT_CHARS: Final = 60_000
QUESTION_CHARS: Final = 2_000
#: The types a made file may have, by its extension: a page, Office files, a table, a PDF.
MADE_TYPES: Final = frozenset({"html", "pptx", "docx", "xlsx", "csv", "pdf"})
#: How many files one make delivers, and the size of one (a person's revision, a page).
MAX_MADE: Final = 10
MAX_MADE_BYTES: Final = 10 * 1024 * 1024
MAX_PAGE_BYTES: Final = 2 * 1024 * 1024
#: The pod of a make: pandas, LibreOffice and a browser want more than a step's default.
CPU: Final = "2"
MEMORY: Final = "3Gi"
#: How long the script may run, in the job's step (`max_minutes` of the workflow's job actor).
MAX_MINUTES: Final = 10
#: The most of the script's output the person and the model are told when it fails.
ERROR_CHARS: Final = 2_000
#: What a recipe may name of its owner's connectors (ADR 0334 §1): connectors, and operations over them all.
MAX_TOOL_CONNECTORS: Final = 8
MAX_TOOL_OPERATIONS: Final = 32
#: The most tool calls one make run makes (ADR 0334 §8), whatever its policy's cap says.
MAX_TOOL_CALLS: Final = 2_000
#: The variable that gives the job's command the path of the tool bridge's Unix socket (ADR 0334 §2): set by
#: the runner for a recipe that names tools, passed on to the script, never an address and never a token.
TOOLS_SOCKET_VARIABLE: Final = "TRANIBOR_TOOLS_SOCKET"
#: Where, in the run directory, the runner writes the generated client package the script imports.
TOOLS_CLIENT_DIR: Final = "tools"
#: The separator of a tool's name, `<connector>__<operation>` (the broker's `SEPARATOR`).
TOOL_SEPARATOR: Final = "__"

_DIGEST = re.compile(r"@(sha256:[0-9a-f]{64})$")


def closed_job(image: str | None, make_image: str | None) -> bool:
    """Whether a job step runs the `make` image: its network is then empty, its repository not cloned and no
    host the organisation opened for its runners implied. `image` is the reference the step resolved,
    `make_image` the reference `TRANIBOR_JOB_IMAGES` maps `make` to."""
    return image is not None and make_image is not None and image == make_image


def image_digest(reference: str | None) -> str | None:
    """The digest a job image's reference pins (`…@sha256:<hex>`), or `None` for a reference by tag."""
    if not reference:
        return None
    found = _DIGEST.search(reference)
    return found.group(1) if found else None


class RecipeInput(BaseModel):
    """One file the script read: the discussion's file it came from, its name in `inputs/`, its digest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    #: The discussion's file (ADR 0237) it was. A rerun reads the discussion's newest file of the same name.
    file_id: str | None = None
    #: Its name in `inputs/`, which is the name of the file handed to the make's work item (ADR 0201 §4).
    name: str = Field(min_length=1, max_length=128)
    #: The file's name as the person gave it.
    filename: str = Field(min_length=1, max_length=255)
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    size: int = Field(ge=0)


#: A connector's or an operation's name as a recipe may name it: what the model APIs accept in a tool's name.
_TOOL_PART = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$"


class RecipeTool(BaseModel):
    """The operations of one connector a recipe's script calls (ADR 0334 §1): read through the person's own
    reach in Ask, never more."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connector: str = Field(pattern=_TOOL_PART)
    operations: list[str] = Field(min_length=1, max_length=MAX_TOOL_OPERATIONS)

    @field_validator("connector")
    @classmethod
    def _one_name(cls, connector: str) -> str:
        if TOOL_SEPARATOR in connector:
            raise ValueError(f"a connector's name holds no `{TOOL_SEPARATOR}`")
        return connector

    @field_validator("operations")
    @classmethod
    def _names(cls, operations: list[str]) -> list[str]:
        for operation in operations:
            if re.fullmatch(_TOOL_PART, operation) is None:
                raise ValueError(f"`{operation[:80]}` is not an operation's name")
        if len(set(operations)) != len(operations):
            raise ValueError("an operation is named once")
        return operations


def _bounded(tools: list[RecipeTool]) -> list[RecipeTool]:
    """A recipe's tools within ADR 0334 §1: each connector once, `MAX_TOOL_CONNECTORS` connectors and
    `MAX_TOOL_OPERATIONS` operations at most."""
    if len({t.connector for t in tools}) != len(tools):
        raise ValueError("a connector is named once")
    if len(tools) > MAX_TOOL_CONNECTORS:
        raise ValueError(f"a recipe names {MAX_TOOL_CONNECTORS} connectors at most")
    if sum(len(t.operations) for t in tools) > MAX_TOOL_OPERATIONS:
        raise ValueError(f"a recipe names {MAX_TOOL_OPERATIONS} operations at most")
    return tools


_TOOLS = TypeAdapter(list[RecipeTool])


def recipe_tools(value: Any) -> list[RecipeTool]:
    """The tools a make's `tools` field names (`[]` when it names none); `ValueError` when it is not a list of
    `{connector, operations}` within the bounds."""
    if value is None:
        return []
    return _bounded(_TOOLS.validate_python(value))


def tool_names(tools: list[RecipeTool]) -> list[str]:
    """`<connector>__<operation>`, the name each named operation is called by, in the recipe's order."""
    return [f"{t.connector}{TOOL_SEPARATOR}{operation}" for t in tools for operation in t.operations]


class Recipe(BaseModel):
    """What made a revision (ADR 0309 §5): kept beside it, outside its digest, so that the same script can run
    again on the same inputs in the same image and make its next version (S97-11).

    The inputs are named by their discussion's file and name, and by their digests: a rerun reads the same
    documents as they are now (the newest file of each name), refused when one is gone or unreadable."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    #: The person's request, in their words.
    question: str = Field(min_length=1, max_length=QUESTION_CHARS)
    script: str = Field(min_length=1, max_length=SCRIPT_CHARS)
    script_digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    inputs: list[RecipeInput] = Field(default_factory=list, max_length=20)
    #: The reference of the job image that ran it, as the step resolved it, and the digest it pins (`None`
    #: for an image mapped by tag, which a rerun cannot promise to find again).
    image: str = Field(min_length=1, max_length=500)
    image_digest: str | None = Field(default=None, pattern=r"^sha256:[0-9a-f]{64}$")
    #: The work item and the run that made it: the inputs' bytes are the work item's handed files.
    work_item_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=128)
    #: The file of `out/` this revision is.
    output: str = Field(min_length=1, max_length=128)
    #: The operations its script calls through the tool bridge (ADR 0334 §1); none for a recipe that reads
    #: only its files, and for every recipe kept before S102-02.
    tools: list[RecipeTool] = Field(default_factory=list)

    @field_validator("tools")
    @classmethod
    def _bounded_tools(cls, tools: list[RecipeTool]) -> list[RecipeTool]:
        return _bounded(tools)

    #: The form of the script's parameters (ADR 0334 §5, S102-05): a JSON Schema in the closed subset
    #: `tranibor_core.recipe_parameters` reads, a table included; `None` for a recipe without a form.
    parameters: dict[str, Any] | None = None
    #: The values it ran with, which the script read in `params.json`: beside the script, outside it and its
    #: digest. The values its next run takes are its owner's current ones (`artifact_heads.recipe_params`).
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _values_fit_the_form(self) -> Recipe:
        try:
            checked(self.parameters, self.params)
        except ParametersError as refused:
            raise ValueError(str(refused)) from refused
        return self


__all__ = [
    "COMMAND",
    "CPU",
    "ERROR_CHARS",
    "JOB_IMAGE",
    "MADE",
    "MADE_TYPES",
    "MAX_MADE",
    "MAX_MADE_BYTES",
    "MAX_MINUTES",
    "MAX_PAGE_BYTES",
    "MAX_TOOL_CALLS",
    "MAX_TOOL_CONNECTORS",
    "MAX_TOOL_OPERATIONS",
    "MEMORY",
    "PARAMS_FILE",
    "QUESTION_CHARS",
    "SCRIPT_CHARS",
    "TASK",
    "TOOLS_CLIENT_DIR",
    "TOOLS_SOCKET_VARIABLE",
    "TOOL_SEPARATOR",
    "Recipe",
    "RecipeInput",
    "RecipeTool",
    "closed_job",
    "image_digest",
    "recipe_tools",
    "tool_names",
]
