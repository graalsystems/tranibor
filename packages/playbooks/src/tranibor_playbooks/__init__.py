# SPDX-License-Identifier: Apache-2.0
"""Tranibor playbooks: one prompt per role, rendered with Jinja2, versioned and evaluated.

Invariants shared by every role (docs/plan/02 §2.5): write `.tranibor/result.json`,
never widen the scope without `request_scope_change`, report with `report_finding`,
stop and `ask_human` rather than guess.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

ROLES_DIR = Path(__file__).parent / "roles"


# Playbooks supplied by the DEPLOYMENT, in addition to the package's own: directories separated
# by `:` in `TRANIBOR_PLAYBOOKS_DIR`. This is what makes the engine usable outside software: a
# `sourcing` or `case_review` role has no business in this package, but the rest of the machine
# (states, transitions, budgets, guarantees, memory) does not change from one domain to another.
# Two forms are accepted, because a ConfigMap mounts a tree badly:
#   <dir>/<role>.md          (flat file, one ConfigMap key)
#   <dir>/<role>/prompt.md   (same shape as the package's roles)
# A deployment role wins over the package's: that is how `implement` is adapted to a house
# without rewriting the platform.
def extra_roles_dirs() -> list[Path]:
    raw = os.environ.get("TRANIBOR_PLAYBOOKS_DIR", "")
    return [Path(p) for p in raw.split(":") if p.strip()] + [d for d, _ in _DECLARED_DIRS]


#: The playbook directories extensions declared, each with its plugin (ADR 0181, round C0): after the
#: deployment's, so a deployment still adapts a plugin's role as it adapts the package's.
_DECLARED_DIRS: list[tuple[Path, str]] = []


def declare_roles_dir(directory: Path, *, plugin: str) -> list[str]:
    """Add a plugin's playbook directory (same two forms as `TRANIBOR_PLAYBOOKS_DIR`), and return the
    roles it holds. Use `tranibor_core.stage_roles.declare_stage_roles`, which also declares the roles
    in the contract's open list."""
    if not directory.is_dir():
        raise FileNotFoundError(
            f"the playbook directory of the plugin `{plugin}` does not exist: {directory}"
        )
    if (directory, plugin) not in _DECLARED_DIRS:
        _DECLARED_DIRS.append((directory, plugin))
        _env.cache_clear()
    return roles_in(directory)


def forget_roles_dirs(plugin: str) -> None:
    """Drop what `plugin` declared (a test that installed an extension does it after)."""
    _DECLARED_DIRS[:] = [(d, p) for d, p in _DECLARED_DIRS if p != plugin]
    _env.cache_clear()


def roles_in(directory: Path) -> list[str]:
    """The roles a playbook directory holds: `<role>.md` and `<role>/prompt.md`."""
    flat = {p.stem for p in directory.glob("*.md") if not p.name.startswith("_")}
    nested = {p.parent.name for p in directory.glob("*/prompt.md")}
    return sorted(flat | nested)


#: The core's roles, each with its playbook in `roles/`. A plugin's roles are its own (`declare_roles_dir`):
#: the software-delivery roles `fix_ci`, `address_review`, `release_notes`, `verify_prod` left this list
#: for the `software-delivery` plugin (ADR 0181, S83-12), with their playbooks.
KNOWN_ROLES = (
    "triage",
    "refine",
    "plan",
    "implement",
    "verify",
    "review",
    # A request that delivers no code (ADR 0110): the brief a person approves, then the deliverable.
    "brief",
    "deliver",
)

__version__ = "0.1.0"


def _search_dirs() -> list[str]:
    # The deployment's directories FIRST: the first one found wins.
    return [str(d) for d in extra_roles_dirs()] + [str(ROLES_DIR), str(ROLES_DIR.parent)]


@lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(_search_dirs()),
        undefined=StrictUndefined,
        autoescape=select_autoescape(enabled_extensions=(), default=False),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )


def playbook_path(role: str) -> Path:
    for directory in extra_roles_dirs():
        for candidate in (directory / f"{role}.md", directory / role / "prompt.md"):
            if candidate.exists():
                return candidate
    path = ROLES_DIR / role / "prompt.md"
    if not path.exists():
        extra = ", ".join(str(d) for d in extra_roles_dirs()) or "none"
        raise FileNotFoundError(
            f"unknown playbook: {role} (package roles: {', '.join(KNOWN_ROLES)}; "
            f"deployment directories: {extra})"
        )
    return path


def playbook_source(role: str) -> str:
    return playbook_path(role).read_text(encoding="utf-8")


def render_playbook(role: str, **variables: Any) -> str:
    """Render a role's prompt: the deployment's if it supplies one, the package's otherwise."""
    path = playbook_path(role)  # raises if the role is unknown
    template = _env().get_template(_template_name(path, role))
    defaults: dict[str, Any] = {
        "ticket": {},
        "spec": "",
        "plan_markdown": "",
        #: The inputs declared by the transition, by name (`{{ inputs.profiles }}`).
        "inputs": {},
        "allowed_paths": [],
        "context": None,
        "project": None,
        #: The production indicator sources the run can read (S22-48); empty = none configured.
        "production_indicators": [],
        "output_contract": OUTPUT_CONTRACT,
        "invariants": INVARIANTS,
    }
    return template.render({**defaults, **variables})


#: What a preview shows in place of what only a run knows: the console shows the prompt a role's
#: built-in agent receives, with each part a run fills in named, not invented.
PREVIEW_VARIABLES: dict[str, Any] = {
    "ticket": {
        "key": "<work item key>",
        "title": "<work item title>",
        "body": "<work item description>",
    },
    "spec": "<the approved specification, when the work item has one>",
    "plan_markdown": "<the plan, when the work item has one>",
    "allowed_paths": ["<the work item's allowed paths>"],
    "production_indicators": ["<the production indicator sources the run can read>"],
}


def playbook_origin(role: str) -> str:
    """`deployment` when `TRANIBOR_PLAYBOOKS_DIR` supplies the role's prompt, `plugin` when a plugin's
    extension does (`declare_roles_dir`), `package` otherwise."""
    path = playbook_path(role)
    if path.is_relative_to(ROLES_DIR):
        return "package"
    if any(path.is_relative_to(directory) for directory, _ in _DECLARED_DIRS):
        return "plugin"
    return "deployment"


def preview_playbook(role: str) -> str:
    """A role's prompt as a run receives it, with what only a run knows shown as `<placeholders>`."""
    return render_playbook(role, **PREVIEW_VARIABLES)


#: What a role's prompt says that `frame` adds after a registry agent's instructions: written there
#: too, it would reach the agent twice.
_FRAMED_LINES = ("{{ output_contract }}", "## Invariants", "{{ invariants }}")


def playbook_instructions(role: str) -> str:
    """A role's prompt as a registry agent's instructions: what "register" gives a built-in agent, so
    the registered agent starts from what it ran and its author edits that, not an empty page.

    The instructions are rendered in a sandbox with no file loader and framed afterwards (ADR 0033):
    the shared fragment is written in place of its `include`, and the frame's own parts — the output
    contract, the invariants — are left to the frame.
    """
    path = playbook_path(role)  # raises if the role is unknown
    source = path.read_text(encoding="utf-8")
    base = (ROLES_DIR / "_base.md").read_text(encoding="utf-8")
    for directory in extra_roles_dirs():
        if (directory / "_base.md").exists():
            base = (directory / "_base.md").read_text(encoding="utf-8")
            break
    source = source.replace('{% include "_base.md" %}', base.rstrip("\n"))
    lines = [line for line in source.splitlines() if line.strip() not in _FRAMED_LINES]
    text = "\n".join(lines)
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    return text.strip() + "\n"


def frame(
    instructions: str, language: str | None = None, finding_types: Sequence[OfferedFindingType] = ()
) -> str:
    """A registry agent's instructions, followed by the frame it cannot change (ADR 0033).

    An agent's author writes what to DO; how to answer the platform — the output contract, the
    invariants — is not theirs to decide. The one thing of the frame the author chooses is the
    language a person reads (`language`, ADR 0126): absent or `en`, the frame is today's, byte for byte.
    `finding_types` are the run's, when its workflow declares some (ADR 0217): see `output_contract`.
    """
    return (
        f"{instructions.rstrip()}\n\n---\n\n"
        "## What the platform requires (this frame cannot be changed)\n\n"
        f"{invariants_in(language)}\n\n{output_contract(finding_types)}\n"
    )


#: The English name of the languages an agent's author is likely to pick (ADR 0126). A tag missing
#: here still works: the frame names it by its tag.
LANGUAGE_NAMES: dict[str, str] = {
    "ar": "Arabic",
    "cs": "Czech",
    "da": "Danish",
    "de": "German",
    "el": "Greek",
    "en": "English",
    "en-GB": "British English",
    "en-US": "American English",
    "es": "Spanish",
    "fi": "Finnish",
    "fr": "French",
    "fr-CA": "Canadian French",
    "he": "Hebrew",
    "hi": "Hindi",
    "hu": "Hungarian",
    "id": "Indonesian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "nb": "Norwegian",
    "nl": "Dutch",
    "pl": "Polish",
    "pt": "Portuguese",
    "pt-BR": "Brazilian Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sv": "Swedish",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
    "zh": "Chinese",
}


def language_name(language: str) -> str:
    """How the frame names a language: its English name, else `the language tagged `xx``."""
    return LANGUAGE_NAMES.get(language) or f"the language tagged `{language}`"


#: The line of `INVARIANTS` a language replaces (a test fails if they drift apart).
_ENGLISH_OUTPUT = (
    "- Write in English everything a person will read — the summary, the documents you produce, your\n"
    "  questions, your findings — even when the work item, its fields or its names are in another language."
)


def invariants_in(language: str | None = None) -> str:
    """The invariants, with the output written in `language` (ADR 0126); `INVARIANTS` itself when the
    language is absent or `en`. What a machine reads does not change language: the result's keys,
    identifiers and enum values stay as the contract writes them."""
    if language is None or language == "en":
        return INVARIANTS
    line = (
        f"- Write in {language_name(language)} everything a person will read — the summary, the documents\n"
        "  you produce, your questions, your findings — even when the work item, its fields or its names\n"
        "  are in another language. What a machine reads stays as specified: the keys, the identifiers,\n"
        "  the enum values of the result contract (`status`, `type`, `severity`) and the shape of\n"
        "  `.tranibor/result.json`."
    )
    return INVARIANTS.replace(_ENGLISH_OUTPUT, line)


def _template_name(path: Path, role: str) -> str:
    """The name the Jinja loader expects, relative to one of the search directories."""
    for directory in _search_dirs():
        try:
            return str(path.relative_to(directory))
        except ValueError:
            continue
    return f"{role}/prompt.md"


INVARIANTS = """- Write `.tranibor/result.json`, conforming to the contract, before you finish.
- Write in English everything a person will read — the summary, the documents you produce, your
  questions, your findings — even when the work item, its fields or its names are in another language.
- Never widen the scope yourself: call `request_scope_change(paths, justification)`.
- A problem out of scope is reported with `report_finding(...)`; it is not fixed. A problem of the
  platform you run on rather than of the project (the workspace you were given, the runner, a tool
  missing from the sandbox, a token refused) is of type `platform`.
- Prefer `ask_human(question)` to an assumption that commits the product.
- Conventional commits (`fix(orders): …`), one commit per intent.
- Touch no OTHER file under `.tranibor/**`: `result.json` is the only output there that
  belongs to you; the rest is the run's configuration.
- Check `search_memory(query)` before any architecture decision."""

_CONTRACT = """Write `.tranibor/result.json` — exactly this shape (the runner validates it against
`tranibor/StageResult/v1`; a malformed result is sent back to you for repair, and the
`validate_result` tool tells you BEFORE you finish whether yours passes):

```json
{
  "schema": "tranibor/StageResult/v1",
  "status": "done | blocked | needs_human | failed",
  "summary": "one sentence that says what was done",
  "outputs": { "<output name declared by the transition>": "text (Markdown)" },
  "evidence": {
    "facts": { "tests_passed": true, "tests_run": 0, "<fact named by the playbook>": 3, "<another>": true }
  },
  "findings": [
    { "title": "…", "type": "<<FINDING_TYPES>>",
      "severity": "low | medium | high | critical", "evidence": "path:line or output" }
  ],
  "scope_changes_requested": [ { "paths": ["…"], "justification": "…" } ],
  "questions": [ { "text": "the question, in one sentence", "options": ["…"],
                   "recommended": "one of options, word for word", "reason": "why that one" } ]
}
```

`questions`, `findings` and `scope_changes_requested` are lists of OBJECTS, never of
strings. An empty list is `[]`.

A question with options names the one you would pick in `recommended`, copied word for word
from `options`, and says why in `reason`: what it rests on, and what the others would cost.
Never mark it inside an option's label ("(default)", "(recommended)").

`needs_human` asks a person to decide: write that decision in `questions`, never only in the
summary — the person is shown the question, its options and your recommendation, not your
reasoning. When they choose between courses of action (grant a scope change or not, which
design to keep), give two options or more, `recommended` and `reason`; a question that needs a
free-text answer (a name, a value) has no options."""

#: The finding types the output contract names when the run is told none: the core's and the
#: `software-delivery` plugin's, as `report_finding` offers them by default.
DEFAULT_FINDING_TYPES = ("bug", "perf", "security", "tech-debt", "docs", "flaky-test", "ux", "platform")


class OfferedFindingType(Protocol):
    """A finding type a run may file, as the stage input's `finding_types` carries it (ADR 0217)."""

    @property
    def name(self) -> str: ...
    @property
    def title(self) -> str | None: ...
    @property
    def description(self) -> str | None: ...
    @property
    def severities(self) -> Sequence[str] | None: ...


def output_contract(finding_types: Sequence[OfferedFindingType] = ()) -> str:
    """The output contract, with the finding types the run may file (ADR 0217, amended 2026-12-20).

    Told none (a workflow that declares no type of its own), it is `OUTPUT_CONTRACT`, byte for byte. Told
    some, `type` lists them, and the ones the workflow declares are named with their title, what they mean
    and the severities they allow: a trade's own type is offered, not only accepted."""
    names = [t.name for t in finding_types] or list(DEFAULT_FINDING_TYPES)
    text = _CONTRACT.replace("<<FINDING_TYPES>>", " | ".join(names))
    own = [t for t in finding_types if t.title]
    if not own:
        return text
    lines = [
        "This work item's workflow declares finding types of its own: a problem of its trade is filed under "
        "the one that names it, in `findings` as with `report_finding`."
    ]
    for t in own:
        line = f"- `{t.name}` ({t.title})"
        if t.description:
            line += f": {t.description.strip()}"
        if t.severities:
            line += f" — severity {' or '.join(f'`{s}`' for s in t.severities)} only"
        lines.append(line)
    return text + "\n\n" + "\n".join(lines)


#: The output contract a run that is told no finding type reads (`output_contract()`).
OUTPUT_CONTRACT = output_contract()

__all__ = [
    "DEFAULT_FINDING_TYPES",
    "INVARIANTS",
    "KNOWN_ROLES",
    "LANGUAGE_NAMES",
    "OUTPUT_CONTRACT",
    "OfferedFindingType",
    "declare_roles_dir",
    "extra_roles_dirs",
    "forget_roles_dirs",
    "frame",
    "invariants_in",
    "language_name",
    "output_contract",
    "playbook_instructions",
    "playbook_origin",
    "playbook_path",
    "playbook_source",
    "preview_playbook",
    "render_playbook",
    "roles_in",
]
