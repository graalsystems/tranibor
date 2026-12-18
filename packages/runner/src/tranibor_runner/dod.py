# SPDX-License-Identifier: Apache-2.0
"""The "definition of done" loop: tests, lint, typing, and a bounded re-prompt if it is red.

This is the mechanism that turns "the agent says it is finished" into "the repository's commands
pass". The number of iterations comes from the project's policy.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tranibor_contracts import Evidence, EvidenceCheck, StageInput
from tranibor_contracts.delivery import Commands, commands_of
from tranibor_contracts.stage import MAX_CHECKS

from .launcher import Launcher
from .workspace import CommandResult, run_command

MAX_OUTPUT_CHARS = 4000

LANGUAGE_DEFAULTS: dict[str, dict[str, str]] = {
    "python": {"test": "make test", "lint": "make lint", "typecheck": "make typecheck"},
    "node": {
        "test": "npm test --silent",
        "lint": "npm run lint --silent",
        "typecheck": "npm run typecheck --silent",
    },
    "go": {"test": "go test ./...", "lint": "golangci-lint run", "typecheck": "go vet ./..."},
    "java": {"test": "./gradlew test", "lint": "./gradlew check", "typecheck": ""},
    "dotnet": {"test": "dotnet test", "lint": "dotnet format --verify-no-changes", "typecheck": ""},
}


@dataclass(slots=True)
class CheckOutcome:
    name: str
    command: str
    ok: bool
    skipped: bool = False
    output: str = ""

    @property
    def status(self) -> str:
        if self.skipped:
            return "skipped"
        return "ok" if self.ok else "failed"


@dataclass
class DodReport:
    """Result of one complete verification pass."""

    checks: list[CheckOutcome] = field(default_factory=list)
    iterations: int = 0

    @property
    def ok(self) -> bool:
        return all(check.ok or check.skipped for check in self.checks)

    def failures(self) -> list[CheckOutcome]:
        return [check for check in self.checks if not check.ok and not check.skipped]

    def get(self, name: str) -> CheckOutcome | None:
        return next((check for check in self.checks if check.name == name), None)

    #: {name: true/false} for the facts MEASURED by a command (the project's `dod.facts`).
    facts: dict[str, bool] = field(default_factory=dict)
    #: The tests run and failed across the members of a scope of several repositories, summed (ADR 0275
    #: §3); `None`: read from the `tests` check's output, the one repository's.
    test_counts: dict[str, int] | None = None

    def evidence(self) -> Evidence:
        """What this pass measured, as named facts (ADR 0056): the tests, lint and typecheck of the
        software-delivery plugin's `EVIDENCE_FACTS` (ADR 0181 C2), and the project's `dod.facts`."""
        tests = self.get("tests")
        lint = self.get("lint")
        typecheck = self.get("typecheck")
        counts = (
            self.test_counts
            if self.test_counts is not None
            else _parse_test_counts(tests.output if tests else "")
        )
        checked: dict[str, str | int | bool | None] = {
            "tests_passed": None if tests is None or tests.skipped else tests.ok,
            "tests_run": counts.get("run"),
            "tests_failed": counts.get("failed"),
            # What the declared command found and did not execute (ADR 0312 §1): absent when it says none.
            "tests_skipped": counts.get("skipped") or None,
            "tests_not_run": counts.get("not_run") or None,
            "lint": lint.status if lint else None,
            "typecheck": typecheck.status if typecheck else None,
        }
        facts: dict[str, str | int | float | bool] = {
            name: value for name, value in checked.items() if value is not None
        }
        facts.update(self.facts)
        # `None` and not `{}` when nothing is measured: `merge_evidence` only overwrites the
        # non-`None`, so an empty dictionary would erase the agent's facts.
        return Evidence(facts=facts or None)

    def prompt_for_repair(self) -> str:
        """Message sent to the agent when the verifications fail."""
        blocks = [
            "The repository's checks fail. Fix the cause, without widening the scope.",
            "",
        ]
        for failure in self.failures():
            blocks += [
                f"### {failure.name} — `{failure.command}`",
                "```",
                _truncate(failure.output),
                "```",
                "",
            ]
        blocks.append("Then run the commands again yourself to check, and update `.tranibor/result.json`.")
        return "\n".join(blocks)


def commands_for(stage_input: StageInput, workspace: Path, member: str | None = None) -> dict[str, str]:
    """Repository commands: the project's first, otherwise the language's conventions.

    `member`: the directory of a member of a scope of several repositories (ADR 0275 §3). The commands its
    own repository declares (`ScopeMember.commands`, #2915) come first, each one, then the stage's."""
    # The software-delivery plugin's `delivery` section (ADR 0181 C2).
    commands = commands_of(stage_input)
    own = _member_commands(stage_input, member)
    defaults = LANGUAGE_DEFAULTS.get(_detect_language(workspace), {})
    return {
        "tests": _command(_first(own.test, commands.test), defaults.get("test", "")),
        "lint": _command(_first(own.lint, commands.lint), defaults.get("lint", "")),
        "typecheck": _command(_first(own.typecheck, commands.typecheck), defaults.get("typecheck", "")),
    }


def _member_commands(stage_input: StageInput, member: str | None) -> Commands:
    """The commands the member cloned into `member` declares; none for the root or an unknown directory."""
    section = stage_input.delivery
    if member is None or section is None:
        return Commands()
    found = next((m for m in section.repositories or [] if m.path == member), None)
    return found.commands if found is not None and found.commands is not None else Commands()


def _first(own: str | None, stage: str | None) -> str | None:
    return own if own is not None else stage


#: A project command set to this skips the check (S59-04): a repository without a type checker is not
#: sent to `make typecheck`, a target it lacks, which failed every step and sent agents to "fix" it.
NO_COMMAND = "-"


def _command(declared: str | None, default: str) -> str:
    if declared is not None and declared.strip() == NO_COMMAND:
        return ""
    return declared or default


def _detect_language(workspace: Path) -> str:
    markers = {
        "python": ("pyproject.toml", "setup.py", "requirements.txt"),
        "node": ("package.json",),
        "go": ("go.mod",),
        "java": ("build.gradle", "pom.xml"),
        "dotnet": ("global.json",),
    }
    for language, files in markers.items():
        if any((workspace / name).exists() for name in files):
            return language
    return "other"


async def run_checks(
    stage_input: StageInput,
    workspace: Path,
    *,
    timeout: float = 1800.0,
    launcher: Launcher | None = None,
    env: dict[str, str] | None = None,
    members: Sequence[str] = (),
) -> DodReport:
    """Run tests, lint and typing. A missing command is `skipped`, never `ok`.

    With a `launcher` they run in the agent's container (ADR 0146 §6), with `env` on top of the
    runner's own credential-free environment: they execute the code the agent wrote, and the runner
    starts nothing it could have written.

    `members`: the directories, under `workspace`, of the repositories of a scope of several (ADR 0275
    §3) the step may change. The commands then run in each, each check passing only when it passes in
    every one, and the project's facts at the root."""
    report = DodReport()
    if members:
        ran = [
            (folder, await _run_commands(stage_input, workspace / folder, timeout, launcher, env, folder))
            for folder in members
        ]
        report.checks.extend(_across(ran))
        report.test_counts = _summed_counts(ran)
    else:
        report.checks.extend(await _run_commands(stage_input, workspace, timeout, launcher, env))
    await _measure_facts(stage_input, workspace, report, timeout=timeout, launcher=launcher, env=env)
    return report


async def _run_commands(
    stage_input: StageInput,
    workspace: Path,
    timeout: float,
    launcher: Launcher | None,
    env: dict[str, str] | None,
    member: str | None = None,
) -> list[CheckOutcome]:
    """The repository commands, in `workspace` (the directory of `member`, for a scope of several)."""
    checks: list[CheckOutcome] = []
    for name, command in commands_for(stage_input, workspace, member).items():
        if not command:
            checks.append(CheckOutcome(name=name, command="", ok=False, skipped=True))
            continue
        result: CommandResult = await run_command(
            command, cwd=workspace, timeout=timeout, launcher=launcher, env=env
        )
        checks.append(CheckOutcome(name=name, command=command, ok=result.ok, output=_truncate(result.output)))
    return checks


def _across(ran: list[tuple[str, list[CheckOutcome]]]) -> list[CheckOutcome]:
    """One check per name across the members: skipped when every member skips it, passing when it passes
    in every member that runs it. Its command says where each ran (`cd <member> && …`), as the agent
    reproduces it from the root; its output is the failing members', each under its name, or every
    member's when none fails."""
    names = list(dict.fromkeys(check.name for _, checks in ran for check in checks))
    combined: list[CheckOutcome] = []
    for name in names:
        done = [(folder, c) for folder, checks in ran for c in checks if c.name == name and not c.skipped]
        if not done:
            combined.append(CheckOutcome(name=name, command="", ok=False, skipped=True))
            continue
        shown = [(folder, c) for folder, c in done if not c.ok] or done
        combined.append(
            CheckOutcome(
                name=name,
                command=" ; ".join(f"cd {folder} && {c.command}" for folder, c in done),
                ok=all(c.ok for _, c in done),
                output=_truncate("\n".join(f"[{folder}]\n{c.output}" for folder, c in shown)),
            )
        )
    return combined


def _summed_counts(ran: list[tuple[str, list[CheckOutcome]]]) -> dict[str, int]:
    """The tests run and failed, summed over the members whose test output says them."""
    total: dict[str, int] = {}
    for _, checks in ran:
        tests = next((c for c in checks if c.name == "tests" and not c.skipped), None)
        for key, value in _parse_test_counts(tests.output if tests else "").items():
            total[key] = total.get(key, 0) + value
    return total


async def _measure_facts(
    stage_input: StageInput,
    workspace: Path,
    report: DodReport,
    *,
    timeout: float,
    launcher: Launcher | None = None,
    env: dict[str, str] | None = None,
) -> None:
    """Run the `dod.facts` commands: exit code 0 = true.

    This is what separates `evidence_facts` from a story. Before, a business fact ("the finding
    is resolved", "the identity document is there") was written by the agent, so believable and not
    verifiable. A command, on the other hand, can be replayed.

    The facts live at the root of the project configuration, not under `repo`: a project without
    a repository must be able to prove something (ADR 0012).
    """
    for name, command in stage_input.project.fact_commands.items():
        if not command.strip():
            continue
        outcome = await run_command(command, cwd=workspace, timeout=timeout, launcher=launcher, env=env)
        report.facts[name] = outcome.ok
        report.checks.append(
            CheckOutcome(
                name=f"fait:{name}",
                command=command,
                ok=outcome.ok,
                output=_truncate(outcome.output),
            )
        )


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-limit // 2 :]
    return f"{head}\n… (output truncated) …\n{tail}"


def _parse_test_counts(output: str) -> dict[str, int]:
    """Extract "N passed, M failed" from the most common test outputs."""
    import re

    # Jest's and vitest's lines of files and suites count no test: "3 passed" there is three files.
    output = "\n".join(line for line in output.splitlines() if not re.match(r"\s*Test (Files|Suites)", line))
    counts: dict[str, int] = {}
    passed = re.search(r"(\d+)\s+passed", output)
    failed = re.search(r"(\d+)\s+failed", output)
    ran = re.search(r"Ran\s+(\d+)\s+tests?", output) or re.search(r"Tests:\s+(\d+)", output)
    ok_go = re.search(r"^ok\s", output, re.M)
    if passed:
        counts["run"] = int(passed.group(1)) + (int(failed.group(1)) if failed else 0)
    elif ran:
        counts["run"] = int(ran.group(1))
    elif ok_go:
        counts["run"] = output.count("\nok ") + (1 if output.startswith("ok ") else 0)
    if failed:
        counts["failed"] = int(failed.group(1))
    elif "run" in counts:
        counts["failed"] = 0
    counts.update(_not_run_counts(output))
    return counts


def _not_run_counts(output: str) -> dict[str, int]:
    """The tests the command found and did not execute (ADR 0312 §1): `skipped` as the test runner says it
    (pytest's and jest's "N skipped", unittest's "skipped=N", go's "--- SKIP", JUnit's "Skipped: N"), and
    `not_run`, those plus what pytest deselected. Empty when the output names none: a step that ran its
    whole suite says nothing more than before."""
    import re

    skipped = sum(int(n) for n in re.findall(r"(\d+)\s+skipped", output))
    skipped = skipped or sum(int(n) for n in re.findall(r"skipped=(\d+)", output))
    skipped = skipped or len(re.findall(r"^\s*--- SKIP:", output, re.M))
    junit = re.findall(r"Skipped:\s+(\d+)", output)
    skipped = skipped or (int(junit[-1]) if junit else 0)
    deselected = sum(int(n) for n in re.findall(r"(\d+)\s+deselected", output))
    counts: dict[str, int] = {}
    if skipped:
        counts["skipped"] = skipped
    if skipped + deselected:
        counts["not_run"] = skipped + deselected
    return counts


def merge_evidence(base: Evidence, measured: Evidence) -> Evidence:
    """The evidence measured by the runner wins over what the agent declared.

    `facts` merges **by key**, not as a block: the agent may name five facts of which only one is
    measured by a command. Overwriting the whole dictionary would lose the other four, and the
    loss would be silent, which is the worse of the two.
    """
    data: dict[str, Any] = base.model_dump()
    # What the platform measured, fact by fact (ADR 0045): the console says "observed" for
    # those, "declared" for the rest. The agent's list is ignored: it cannot call itself
    # measured.
    measured_fields: set[str] = set()
    for field_name, value in measured.model_dump().items():
        if value is None or field_name == "measured":
            continue
        if field_name == "facts" and isinstance(value, dict):
            merged_facts = dict(data.get("facts") or {})
            merged_facts.update(value)
            data["facts"] = merged_facts
            measured_fields.update(f"facts.{key}" for key in value)
            continue
        if field_name == "checks" and isinstance(value, list):
            # By name, as the facts (ADR 0316): what the runner ran replaces the agent's check of that name.
            ran = {check["name"]: check for check in value}
            kept = [check for check in data.get("checks") or [] if check["name"] not in ran]
            data["checks"] = kept + list(ran.values())
            measured_fields.update(f"checks.{name}" for name in ran)
            continue
        data[field_name] = value
        measured_fields.add(field_name)
    data["measured"] = sorted(measured_fields)
    if data.get("checks") and len(data["checks"]) > MAX_CHECKS:
        # The runner's own come last and are kept: the agent's first ones give way.
        data["checks"] = data["checks"][-MAX_CHECKS:]
    return Evidence.model_validate(data)


#: The repository commands' checks, by the name `DodReport` gives them, with the label a person reads.
CODE_CHECKS: dict[str, str] = {"tests": "Tests", "lint": "Lint", "typecheck": "Type check"}


def with_code_checks(evidence: Evidence) -> Evidence:
    """The repository commands' results as checks (ADR 0316 §2), once the diff is measured: only when the
    work item's code differs from its base branch (`diff_files` > 0). On an unchanged tree the tests
    measured the base branch, not this work item: their facts stay, for the guarantees that read them
    (an "already fixed" proof is green tests on an unchanged tree), but nothing says the step checked
    something. A check an agent declared under one of these names gives way to the runner's."""
    if not evidence.is_measured("diff_files") or not evidence.value("diff_files"):
        return evidence
    ran: list[EvidenceCheck] = []
    run, failed = evidence.value("tests_run"), evidence.value("tests_failed")
    if evidence.is_measured("tests_passed") or evidence.is_measured("tests_run"):
        total = run if isinstance(run, int) and not isinstance(run, bool) else None
        failures = failed if isinstance(failed, int) and not isinstance(failed, bool) else 0
        green = evidence.value("tests_passed") is not False and not failures
        # Tests the command found and could not run here (ADR 0312 §1): partial, a warning rather than ✓.
        not_run = evidence.value("tests_not_run")
        skipped = not_run if isinstance(not_run, int) and not isinstance(not_run, bool) else 0
        ran.append(
            EvidenceCheck(
                name="tests",
                label=CODE_CHECKS["tests"],
                outcome="failed" if not green else "warning" if skipped else "passed",
                total=total,
                passed=max(0, total - failures) if total is not None else None,
                detail=f"{skipped} not run here" if skipped else None,
            )
        )
    for name in ("lint", "typecheck"):
        status = evidence.value(name)
        if evidence.is_measured(name) and status in ("ok", "failed"):
            ran.append(
                EvidenceCheck(
                    name=name, label=CODE_CHECKS[name], outcome="passed" if status == "ok" else "failed"
                )
            )
    if not ran:
        return evidence
    merged = merge_evidence(evidence, Evidence(checks=ran))
    # `merge_evidence` rebuilds `measured` from the measured side only: the facts' entries come back.
    merged.measured = sorted({*(evidence.measured or []), *(merged.measured or [])})
    return merged
