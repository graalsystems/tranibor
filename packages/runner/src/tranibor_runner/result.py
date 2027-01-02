# SPDX-License-Identifier: Apache-2.0
"""Read, validate and repair `.tranibor/result.json`.

The agent writes this file; the runner validates it against the contract, asks for a repair
if needed, then completes it with what it **measured** (evidence, artifacts, diagnostics).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from tranibor_contracts import (
    CHECKED_TYPES,
    STAGE_RESULT_SCHEMA,
    UNASKED_DECISION_ERROR,
    ArtifactDisplay,
    Artifacts,
    Diagnostics,
    Evidence,
    StageResult,
    StageStatus,
    coerce_value,
    unasked_decision,
    unrecommended_error,
    unrecommended_questions,
)
from tranibor_contracts.open_lists import STORED
from tranibor_contracts.stage import refused_schema
from tranibor_core import matches_any
from tranibor_core.subscription_stop import disowned

from . import run_dir, safe_files
from .dod import merge_evidence

#: The runner loads none of the deployment's extensions, so it cannot know the values they declare in the
#: contracts' open lists (a finding's `type`, ADR 0181): it reads one that matches the list's pattern, as a
#: stored document's, and the platform, which loads them, judges it.
UNJUDGED = {STORED: True}


@dataclass(slots=True)
class ResultLoad:
    """Outcome of an attempt to read the result."""

    result: StageResult | None
    error: str | None = None
    raw: str | None = None
    #: What a usable result still lacks (a question's recommended option, LEARNING-49; the question of a
    #: `needs_human` result that asks none, LEARNING-173): the runner asks the agent for it while it has
    #: repairs left, then keeps the result as it is rather than fail the step.
    nudge: str | None = None

    @property
    def ok(self) -> bool:
        return self.result is not None


def load_result(
    path: Path,
    declared: list[str] | None = None,
    files: list[str] | None = None,
    displays: dict[str, ArtifactDisplay] | None = None,
    denied: list[str] | None = None,
) -> ResultLoad:
    """Read and validate the file. Every error is worded to be sent back to the agent.

    `declared`: the outputs the transition declares. A `done` result that omits one
    goes back to repair (S22-12): on the dev tenant, on 09/10, a triage returned
    a `triage` output (JSON as text) instead of `size` and `risk`, and the `outputs_in` guard
    escalated a ticket that was, in fact, triageable.

    `denied`: the policy's `scope.deny_paths`. A `done` result whose `allowed_paths` names a path one of
    them forbids goes back to repair (LEARNING-184): no run may ever write it, so a specification that
    plans it promises a file the implementation's write is reverted for."""
    # `path` is `<workspace>/.tranibor/result.json`: opened from the workspace, no link followed (S65-04b).
    try:
        raw = safe_files.read_text(path.parent.parent, path.relative_to(path.parent.parent))
    except FileNotFoundError:
        return ResultLoad(None, error=f"`{path.name}` is missing: write it before you finish.{_former(path)}")
    except safe_files.LinkRefusedError as exc:
        return ResultLoad(
            None, error=f"`{path.name}` is a link, or sits behind one: write a regular file. ({exc.path})"
        )
    except (OSError, UnicodeDecodeError) as exc:
        return ResultLoad(None, error=f"`{path.name}` cannot be read: {exc}")
    if not raw.strip():
        return ResultLoad(None, error=f"`{path.name}` is empty.", raw=raw)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        return ResultLoad(
            None, error=f"invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}", raw=raw
        )
    if not isinstance(payload, dict):
        return ResultLoad(None, error="the document must be a JSON object.", raw=raw)
    if (refusal := refused_schema(payload)) is not None:
        return ResultLoad(None, error=refusal, raw=raw)
    payload.setdefault("schema", STAGE_RESULT_SCHEMA)
    _drop_empty_facts(payload)
    try:
        parsed = StageResult.model_validate(payload, context=UNJUDGED)
    except ValidationError as exc:
        return ResultLoad(None, error=_explain(exc), raw=raw)
    missing = _missing_outputs(parsed, declared or [])
    if missing:
        expected = ", ".join(f"`{name}`" for name in declared or [])
        error = (
            f"`outputs` lacks {', '.join(f'`{name}`' for name in missing)}: this step declares "
            f"{expected}, each a key of `outputs` of its own — not nested in another output."
        )
        if not payload.get("outputs"):
            # What a call cut at the output limit looks like (tranibor#2807): the short keys survive.
            error = (
                "the result carries no `outputs` at all — if your answer was long, it was probably cut "
                f"before it: write the long deliverable with `write_output`, or shorten it. {error}"
            )
        return ResultLoad(None, error=error, raw=raw)
    # A value off its declared type goes back like a missing one (ADR 0129 §10).
    off_type = _off_type(parsed, displays or {})
    if off_type:
        return ResultLoad(
            None, error="\n".join(["`outputs` holds a value of the wrong kind:", *off_type]), raw=raw
        )
    # `files`: the deliverables a `done` step declares (ADR 0049), expected beside this file in
    # `.tranibor/outputs/`. A missing one goes back to the agent like a missing output.
    workspace = path.parent.parent
    absent = [
        name for name in files or [] if not safe_files.is_regular(workspace, run_dir.path("outputs") / name)
    ]
    if absent and parsed.status is StageStatus.DONE:
        return ResultLoad(
            None,
            error=(
                f"missing file(s) in `.tranibor/outputs/`: {', '.join(f'`{name}`' for name in absent)}. "
                "This step declares them as deliverables: write each file there, then rewrite the result."
            ),
            raw=raw,
        )
    forbidden = _forbidden_scope(parsed, denied or [])
    if forbidden:
        return ResultLoad(None, error="\n".join(forbidden), raw=raw)
    # A choice laid out without the agent's pick (LEARNING-49) is asked again, never held against the step:
    # an agent whose instructions predate `recommended` still gets its question to the person.
    unrecommended = unrecommended_questions(parsed.questions)
    nudge = unrecommended_error(unrecommended) if unrecommended else None
    # A `needs_human` result that asks nothing is asked the same way (LEARNING-173): its request carried the
    # summary alone, with no option and no recommendation, and the person read a wall of prose.
    if unasked_decision(parsed):
        nudge = UNASKED_DECISION_ERROR
    # Only the runner says a run's subscription stopped it (ADR 0264 §8): an agent's own result never does,
    # on a gateway run or on a subscription run, for an ACP agent, a hosted agent or a prompt step alike.
    return ResultLoad(disowned(parsed), raw=raw, nudge=nudge)


def _former(path: Path) -> str:
    """A hint when the agent wrote its result under the run directory's former name, which no runner reads
    since 0.34.0 (ADR 0226, R9a): an agent built on an agent SDK before 0.30.0 does."""
    former = Path(".choregos") / path.name
    if not safe_files.is_regular(path.parent.parent, former):
        return ""
    return f" `{former.as_posix()}` is not read since 0.34.0: write `{run_dir.path(path.name).as_posix()}`."


def _drop_empty_facts(payload: dict[str, Any]) -> None:
    """A fact without a value states nothing: it is dropped, never held against the result (S62-05).

    On the prod tenant, on 2026-11-09, a triage wrote `"facts": {"duplicate_of": null}` next to its
    outputs ("no duplicate"); the contract keeps a fact to a word, a number or a boolean, so the
    whole result was refused, the repair asked again, and the ticket (FON-277) failed its triage
    for a remark about nothing. A `null` fact is removed here, where the agent's file is read; a
    fact of any other wrong kind still goes back to the agent."""
    evidence = payload.get("evidence")
    if not isinstance(evidence, dict):
        return
    facts = evidence.get("facts")
    if isinstance(facts, dict):
        kept = {name: value for name, value in facts.items() if value is not None}
        evidence["facts"] = kept or None


def _missing_outputs(parsed: StageResult, declared: list[str]) -> list[str]:
    """The declared outputs that a `done` result does not write. A step that does not finish,
    a question or a failure, does not have to return them."""
    if parsed.status is not StageStatus.DONE:
        return []
    written = parsed.outputs.model_dump(exclude_none=True)
    return [name for name in declared if written.get(name) in (None, "", [], {})]


def _forbidden_scope(parsed: StageResult, denied: list[str]) -> list[str]:
    """What a `done` result's `allowed_paths` names that the policy forbids, worded for the agent, or nothing.

    On an operator's production instance (2026-12-20, LEARNING-177), a specification listed
    `deploy/app/templates/secrets-check.yaml` while the policy denies `**/secrets*.yaml`: the spec was
    approved, the implementation wrote the file, the runner reverted it, and the step asked a person for a
    scope change the policy could never grant. An entry is judged as the guards judge a written path
    (`matches_any`); a pattern entry (`deploy/**`) a deny only overlaps is left alone, since the guard still
    refuses the denied files under it."""
    if parsed.status is not StageStatus.DONE or not denied:
        return []
    hits = [
        (path, pattern)
        for path in parsed.outputs.allowed_paths or []
        if (pattern := next((p for p in denied if matches_any(path, [p])), None)) is not None
    ]
    if not hits:
        return []
    return [
        "`outputs.allowed_paths` names paths the project's policy forbids (scope.deny_paths), whatever the "
        "scope: no run could ever write them.",
        *[f"- `{path}` (forbidden by `{pattern}`)" for path, pattern in hits],
        "Name each file so that no forbidden pattern matches it, or drop it from the plan. If the work "
        "truly needs it, finish with `needs_human` and say so: only a change of the policy can allow it.",
    ]


def _off_type(parsed: StageResult, displays: dict[str, ArtifactDisplay]) -> list[str]:
    """What is wrong with the typed outputs of a `done` result, one line per output, for the agent."""
    if parsed.status is not StageStatus.DONE:
        return []
    written = parsed.outputs.model_dump(exclude_none=True)
    problems: list[str] = []
    for name, display in displays.items():
        if name not in written or display.type not in CHECKED_TYPES:
            continue
        try:
            coerce_value(display, written[name])
        except ValueError as error:
            problems.append(f"- `{name}`: {error}.")
    return problems


def _explain(exc: ValidationError) -> str:
    lines = [f"the result does not follow the `{STAGE_RESULT_SCHEMA}` contract:"]
    for error in exc.errors()[:8]:
        location = ".".join(str(part) for part in error["loc"]) or "(root)"
        lines.append(f"- `{location}`: {error['msg']}")
    return "\n".join(lines)


def repair_prompt(load: ResultLoad, path: Path) -> str:
    """Message sent to the agent so that it fixes its result."""
    if load.ok and load.nudge:
        return "\n".join(
            [
                f"Your file `{path.name}` is usable, but one thing is missing:",
                "",
                load.nudge,
                "",
                "Rewrite the file with it; change nothing else.",
            ]
        )
    return "\n".join(
        [
            f"Your file `{path.name}` cannot be used.",
            "",
            load.error or "unknown reason",
            "",
            "Rewrite it entirely, with no comment around it, with at least:",
            "```json",
            json.dumps(
                {
                    "schema": STAGE_RESULT_SCHEMA,
                    "status": "done",
                    "summary": "what you did, in one sentence",
                    "evidence": {"facts": {"tests_passed": True, "tests_run": 0}},
                },
                indent=2,
                ensure_ascii=False,
            ),
            "```",
        ]
    )


def fallback_result(reason: str, summary: str) -> StageResult:
    """Result produced by the runner when the agent could not produce a valid one."""
    return StageResult(status=StageStatus.FAILED, summary=summary, reason=reason)


def _declares_no_test_ran(evidence: Evidence) -> bool:
    """Whether the agent alone says so: a measured red stays red, even when no test could be counted."""
    return evidence.value("tests_run") == 0 and not (
        evidence.is_measured("tests_passed") or evidence.is_measured("tests_run")
    )


def complete_result(
    result: StageResult,
    *,
    measured: Evidence,
    artifacts: Artifacts,
    diagnostics: Diagnostics,
    scope_blocked: list[str] | None = None,
    read_only: bool = False,
) -> StageResult:
    """Complete the agent's result with what the runner observed.

    Red tests fail the step, except a `read_only` one (ADR 0119): it could not change the tree they ran
    on. The evidence still says they are red, and the transition's guarantees judge it.

    Tests that did not run are not red tests: an agent that declares `tests_passed: false` with `tests_run: 0`
    while the platform measured neither says it ran none (a reviewer in a sandbox without the toolchain). The
    step keeps its status, the evidence stays as declared, and `evidence_present` still refuses it.

    Measured evidence overrides declared evidence: this is the mechanism that prevents
    an agent from claiming the tests pass when they fail.
    """
    data: dict[str, Any] = result.model_dump(by_alias=True)
    data["evidence"] = merge_evidence(result.evidence, measured).model_dump()
    merged_artifacts = result.artifacts.model_dump()
    for key, value in artifacts.model_dump().items():
        if value in (None, [], {}):
            continue
        if key in ("reports", "delivery"):
            # The runner's branch wins over the agent's, whose commits stay when the runner has none.
            found = (
                {k: v for k, v in value.items() if v not in (None, [], {})} if key == "delivery" else value
            )
            merged_artifacts[key] = {**(merged_artifacts.get(key) or {}), **found}
        else:
            merged_artifacts[key] = value
    data["artifacts"] = merged_artifacts
    data["diagnostics"] = diagnostics.model_dump()

    completed = StageResult.model_validate(data, context=UNJUDGED)
    if scope_blocked:
        completed.status = StageStatus.BLOCKED
        completed.reason = "scope"
        completed.summary = (
            f"{completed.summary} — {len(scope_blocked)} out-of-scope file(s) "
            f"that could not be reverted: {', '.join(scope_blocked[:5])}"
        )
    elif (
        completed.status is StageStatus.DONE
        and completed.evidence.value("tests_passed") is False
        and not _declares_no_test_ran(completed.evidence)
        and not read_only
    ):
        completed.status = StageStatus.FAILED
        completed.reason = "tests"
        completed.summary = f"{completed.summary} — the repository's tests fail"
    return completed


def write_result(path: Path, result: StageResult) -> None:
    root = path.parent.parent
    safe_files.write_text(
        root,
        path.relative_to(root),
        json.dumps(result.model_dump(mode="json", by_alias=True), indent=2, ensure_ascii=False) + "\n",
    )
