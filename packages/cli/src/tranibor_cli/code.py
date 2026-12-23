# SPDX-License-Identifier: Apache-2.0
"""`tranibor code`: open a code session, start the person's coding CLI on it, hand an item back (ADR 0344).

The platform mints the session's access (a key for the organisation's model door, or nothing on a person's own
subscription, and an MCP token) and the CLI starts `claude` or `opencode` on the person's machine with it.
The tool runs in the foreground with the terminal; a thread beats every `heartbeat_seconds` and stops the
tool when the platform ended the session (revoked, expired). With `--item`, the work item's branch is
checked out, the platform's handoff is written to `.tranibor/code-session.md`, and at the end the person's
own commits are pushed with the person's own forge credentials and the item is handed back (`rerun`,
`resume` or `keep`).

Where the secrets are (ADR 0344 §4, §7): the model key is in the tool's environment only; the MCP token is
in a file of a private directory (mode 0700, files 0600) that is removed when the tool exits; neither is in
the repository, in the profile, in a command line or on the screen. What a local session does not guarantee is
written in `docs/site/use/code.md`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
import typer
from rich.table import Table
from rich.text import Text
from tranibor_core.code_launch import (
    CONTEXT_FILE,
    CodeLaunch,
    CodeLaunchError,
    CodeLaunchInput,
    plan_launch,
)

from . import __version__
from .client import ApiError, Client, NoOrganisationError
from .code_usage import claude_code_usage
from .decide import SIGN_IN, clean

TOOLS = ("claude-code", "opencode")
CREDENTIALS = ("organisation", "personal")
GIT = "git"
THENS = ("rerun", "resume", "keep")
#: The binary each tool starts, and where to get it.
BINARIES = {
    "claude-code": ("claude", "https://docs.anthropic.com/en/docs/claude-code"),
    "opencode": ("opencode", "https://opencode.ai"),
}
#: A surface session of the person (`tranibor login`) starts with this; an API token does not (`chg_`).
SESSION_PREFIX = "chs_"
#: The grace a tool gets to leave after SIGTERM before it is killed.
KILL_AFTER_S = 10.0
#: What the CLI tells a person when the API refuses to open, by the problem's code (the API's own message
#: comes first).
HINTS = {
    "code_session_requires_session": SIGN_IN,
    "code_sessions_off": "an administrator of the organisation turns code sessions on in its settings",
    "work_item_run_in_flight": "stop the item's run first, with a reason, then repeat",
    "work_item_held": "another code session holds this item: it is handed back when that session ends",
    "work_item_closed": "a closed work item is not taken over",
    "model_door_not_configured": "the organisation's key needs the platform's model door: ask the platform's "
    "administrators, or use `--credential personal` with a lent AI account",
    "budget_spent": "the project's or the organisation's budget leaves nothing for a session",
}

code_app = typer.Typer(
    help="Open a coding session of your own CLI on a project, or take a work item over (`--item`).",
    invoke_without_command=True,
    no_args_is_help=False,
)


class CodeError(RuntimeError):
    """A readable reason the session cannot go on."""


@dataclass
class Plan:
    """What `tranibor code` decided before it opened anything."""

    org: str
    project: str
    tool: str
    item: str | None
    credential: str | None
    model: str | None
    clone: Path
    origin: str
    no_worktree: bool
    then: str | None
    #: On a subscription session of claude-code, declare the tokens the tool reported at close (S104-09).
    declare: bool = True


@dataclass
class Outcome:
    """What the tool's run came to, for the end of the session."""

    interrupts: int = 0
    abandoned: bool = False
    #: Set by the heartbeat when the platform ended the session: what it said.
    ended: str | None = None
    beat_failures: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


# ───────────────────────────── git, as the person's own ─────────────────────────────


def _git(args: list[str], cwd: Path) -> str:
    """A git command's output; a refusal is a `CodeError` with git's own words."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [GIT, *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        raise CodeError("git is not installed or not on your PATH") from exc
    if done.returncode != 0:
        raise CodeError(f"git {' '.join(args[:2])}: {(done.stderr or done.stdout).strip()}")
    return done.stdout.strip()


def _git_ok(args: list[str], cwd: Path) -> bool:
    """A git command that talks to the forge: the terminal is inherited, so the person's own credential helper
    or passphrase prompt works. True when it succeeded."""
    try:
        return subprocess.run([GIT, *args], cwd=cwd, check=False).returncode == 0  # noqa: S603
    except FileNotFoundError:
        return False


def normalise_remote(url: str) -> str:
    """`host/owner/repo` of an SSH or HTTPS remote: lower-case, no credentials, no `.git`, no final slash."""
    text = url.strip()
    scp = re.match(r"^(?:[^@/\s]+@)?([^:/\s]+):(?!//)(.+)$", text)
    if scp and "://" not in text:
        host, path = scp.group(1), scp.group(2)
    else:
        rest = re.sub(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", "", text)
        rest = rest.split("@", 1)[1] if "@" in rest.split("/", 1)[0] else rest
        host, _, path = rest.partition("/")
        host = host.split(":", 1)[0]
    path = path.strip("/").removesuffix(".git").strip("/")
    return f"{host}/{path}".lower()


def without_credentials(url: str) -> str:
    """The remote as it is declared to the platform: a password or token in an HTTPS remote never leaves."""
    return re.sub(r"^([a-zA-Z][a-zA-Z0-9+.-]*://)[^/@]*@", r"\1", url.strip())


def project_remotes(project: dict[str, Any]) -> list[str]:
    """The URLs of every repository a project declares."""
    delivery = (project.get("config") or {}).get("delivery") or {}
    urls = [
        (delivery.get("repo") or {}).get("url"),
        *((r or {}).get("url") for r in delivery.get("repositories") or []),
    ]
    return [str(u) for u in urls if u]


# ───────────────────────────── the checks before anything is opened ─────────────────────────────


def _fail(message: str) -> None:
    from . import main

    main.fail(message)


def _client() -> Client:
    from . import main

    return main.client()


def _org(api: Client, org: str | None) -> str:
    try:
        return api.profile.organisation(org)
    except NoOrganisationError as exc:
        _fail(str(exc))
        raise


def _require_binary(tool: str) -> None:
    binary, link = BINARIES[tool]
    if shutil.which(binary) is None:
        _fail(f"`{binary}` is not on your PATH: install {tool} first ({link}), then repeat")


def _require_person_session(api: Client) -> None:
    """The refusal of `decision_requires_session`, said before any call: a pasted API token is not you."""
    if not api.profile.token.startswith(SESSION_PREFIX):
        _fail(
            "a code session is the person's own gesture: it needs their session (the console, or "
            f"`tranibor login`), not an API token (code_session_requires_session)\n  {SIGN_IN}"
        )


def _clone_of(directory: Path) -> tuple[Path, str]:
    """The clone's top directory and its `origin`."""
    if not directory.is_dir():
        raise CodeError(f"{directory} is not a directory")
    try:
        top = Path(_git(["rev-parse", "--show-toplevel"], directory))
    except CodeError as exc:
        raise CodeError(
            f"{directory} is not inside a git repository: run it from a clone of the project's repository"
        ) from exc
    try:
        origin = _git(["remote", "get-url", "origin"], top)
    except CodeError as exc:
        raise CodeError(
            "this clone has no `origin` remote: it cannot be matched with a project's repository"
        ) from exc
    return top, origin


def _project_for(projects: list[dict[str, Any]], origin: str, named: str | None) -> dict[str, Any]:
    here = normalise_remote(origin)

    def names(project: dict[str, Any]) -> list[str]:
        return [normalise_remote(u) for u in project_remotes(project)]

    if named is not None:
        project = next((p for p in projects if p["slug"] == named), None)
        if project is None:
            raise CodeError(f"no project `{named}` in this organisation: {_listing(projects)}")
        if project_remotes(project) and here not in names(project):
            raise CodeError(
                f"this clone's origin ({without_credentials(origin)}) is not a repository of `{named}` "
                f"({', '.join(project_remotes(project))}): run it from a clone of one of them"
            )
        return project
    matching = [p for p in projects if here in names(p)]
    if len(matching) == 1:
        return matching[0]
    why = "names several projects" if matching else "matches no project"
    raise CodeError(
        f"this clone's origin ({without_credentials(origin)}) {why}: pass --project <slug>. "
        f"{_listing(matching or projects)}"
    )


def _listing(projects: list[dict[str, Any]]) -> str:
    return "Projects: " + (", ".join(p["slug"] for p in projects) or "none")


def _dirty(clone: Path) -> bool:
    return bool(_git(["status", "--porcelain"], clone))


# ───────────────────────────── the session's directory and files ─────────────────────────────


@contextmanager
def private_directory() -> Iterator[Path]:
    """A directory of the session only (mode 0700, under `$XDG_RUNTIME_DIR` or the user's cache), removed at
    exit whatever happens: the MCP token is in a file of it."""
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    base = (
        Path(runtime) / "tranibor"
        if runtime and Path(runtime).is_dir()
        else Path.home() / ".cache" / "tranibor"
    )
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = Path(tempfile.mkdtemp(prefix="code-", dir=base))
    path.chmod(0o700)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def write_private(files: dict[str, str]) -> None:
    """Each file with mode 0600, created, never replaced: a file that is there is not ours."""
    for name, text in files.items():
        descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)


# ───────────────────────────── the handoff, as a file the tool reads ─────────────────────────────


def _fence(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"~+", text)), default=0)
    mark = "~" * max(4, longest + 1)
    return f"{mark}\n{text}\n{mark}"


def handoff_markdown(handoff: dict[str, Any] | None, session: dict[str, Any]) -> str:
    """The context file: the work item's handoff as markdown, or the session's own words when it has none."""
    lines = ["# Code session", ""]
    lines.append(f"- Project: {session['project']}")
    lines.append(f"- Tool: {session['tool']}")
    lines.append("")
    if handoff is None:
        lines += ["This session is on the project alone: no work item was handed over.", ""]
        return "\n".join(lines)
    key = handoff.get("key") or handoff["work_item_id"]
    lines = [f"# {key}: {handoff['title']}", ""]
    lines.append(f"- State: {handoff['state_display']} (`{handoff['state']}`)")
    workspace = handoff.get("workspace")
    if workspace:
        lines.append(f"- Repository: {workspace['name']} ({workspace['url']})")
        lines.append(f"- Base branch: {workspace['base_ref']}")
        lines.append(f"- Work branch: {workspace.get('work_ref') or 'none was pushed yet'}")
    lines += [
        "",
        "This work item is paused and held by your code session: no agent runs on it meanwhile.",
        "",
    ]
    question = handoff.get("pending_question")
    if question:
        lines += ["## Pending question", "", f"({question['kind']}) {question['text']}", ""]
    gates = handoff.get("refused_gates") or []
    if gates:
        lines += ["## Gates that refused", ""]
        for gate in gates:
            lines.append(f"- **{gate['name']}**: {gate['detail']}")
            lines.extend(f"  - {note}" for note in gate.get("annotations") or [])
        lines.append("")
    log = handoff.get("check_log")
    if log and log.get("lines"):
        note = " (cut: the beginning is missing)" if log.get("truncated") else ""
        lines += [f"## CI log, last lines{note}", "", _fence("\n".join(log["lines"])), ""]
    recap = handoff.get("recap")
    if recap:
        lines += [f"## What the last run did (stage {recap['stage']})", ""]
        if recap.get("withheld"):
            lines.append("The project's policy keeps this recap from you.")
        else:
            lines.append(recap["text"] + (" (cut)" if recap.get("truncated") else ""))
        lines.append("")
    if handoff.get("specification"):
        lines += ["## Specification", "", str(handoff["specification"]), ""]
    fields = handoff.get("fields") or {}
    if fields:
        lines += ["## Fields", ""]
        lines.extend(
            f"- {name}: {json.dumps(value, ensure_ascii=False)}" for name, value in sorted(fields.items())
        )
        lines.append("")
    return "\n".join(lines)


def _exclude(workdir: Path) -> None:
    """`/.tranibor/` in `.git/info/exclude` (shared by the worktrees): the context is never committed."""
    path = Path(_git(["rev-parse", "--git-path", "info/exclude"], workdir))
    path = path if path.is_absolute() else workdir / path
    path.parent.mkdir(parents=True, exist_ok=True)
    present = path.read_text(encoding="utf-8") if path.exists() else ""
    if "/.tranibor/" not in present.splitlines():
        with path.open("a", encoding="utf-8") as handle:
            handle.write(("" if present.endswith("\n") or not present else "\n") + "/.tranibor/\n")


def write_context(workdir: Path, handoff: dict[str, Any] | None, session: dict[str, Any]) -> None:
    _exclude(workdir)
    target = workdir / CONTEXT_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(handoff_markdown(handoff, session), encoding="utf-8")


def prepare_branch(plan: Plan, handoff: dict[str, Any], key: str) -> tuple[Path, str]:
    """Where the tool runs for `--item`: the work branch in a worktree beside the clone (or switched to in
    the clone with `--no-worktree`). Returns the directory and the branch."""
    workspace = handoff.get("workspace")
    if not workspace:
        raise CodeError("the project has no repository for this work item: there is no branch to take over")
    if normalise_remote(workspace["url"]) != normalise_remote(plan.origin):
        raise CodeError(
            f"this work item's repository is {workspace['url']} but this clone's origin is "
            f"{without_credentials(plan.origin)}: run it from a clone of the former"
        )
    base = str(workspace["base_ref"])
    branch = workspace.get("work_ref") or f"tranibor/{key}"
    if workspace.get("work_ref"):
        if not _git_ok(["fetch", "origin", branch], plan.clone):
            raise CodeError(f"`git fetch origin {branch}` failed: nothing was checked out")
        start = f"origin/{branch}"
    else:
        if not _git_ok(["fetch", "origin", base], plan.clone):
            raise CodeError(f"`git fetch origin {base}` failed: nothing was checked out")
        start = f"origin/{base}"
    exists = _git_ok_quiet(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], plan.clone)
    if plan.no_worktree:
        args = ["switch", branch] if exists else ["switch", "-c", branch, "--track", start]
        _git(args, plan.clone)
        return plan.clone, branch
    target = worktree_path(plan.clone, key)
    if target.exists():
        if is_worktree_on(plan.clone, target, branch):
            return target, branch
        raise CodeError(refusal_of_existing(target, branch))
    args = (
        ["worktree", "add", str(target), branch]
        if exists
        else ["worktree", "add", "-b", branch, str(target), start]
    )
    _git(args, plan.clone)
    return target, branch


def safe_segment(key: str) -> str:
    """One safe path segment for a work item's key: `acme/sandbox#34` has a `/` and a `#`."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", key).strip(".") or "item"


def worktree_path(clone: Path, key: str) -> Path:
    return clone.parent / f"{clone.name}-{safe_segment(key)}"


def is_worktree_on(clone: Path, target: Path, branch: str) -> bool:
    """True when `target` is a worktree of this clone with `branch` checked out."""
    done = subprocess.run(  # noqa: S603
        [GIT, "worktree", "list", "--porcelain"], cwd=clone, capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        return False
    here: str | None = None
    for line in done.stdout.splitlines():
        if line.startswith("worktree "):
            here = line[len("worktree ") :]
        elif (
            line == f"branch refs/heads/{branch}"
            and here is not None
            and Path(here).resolve() == target.resolve()
        ):
            return True
    return False


def refusal_of_existing(target: Path, branch: str) -> str:
    return (
        f"{target} exists already and is not a worktree of this clone on {branch}: remove it "
        "(`git worktree remove`) or use --no-worktree"
    )


def _git_ok_quiet(args: list[str], cwd: Path) -> bool:
    done = subprocess.run([GIT, *args], cwd=cwd, capture_output=True, check=False)  # noqa: S603
    return done.returncode == 0


# ─────────────────────── the tool, and the thread that watches the session ───────────────────────


def _version_of(binary: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603
            [binary, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    first = (done.stdout or done.stderr).strip().splitlines()
    return first[0][:64] if first else None


def _tool_env(launch: CodeLaunch) -> dict[str, str]:
    """The environment the tool starts in: the person's, without what the launch removes."""
    return {k: v for k, v in os.environ.items() if k not in set(launch.unset)} | launch.env


def _signed_in_account(launch: CodeLaunch, workdir: Path) -> str:
    """Who `claude` is signed in as on this machine, in the environment the session starts it in. Read from
    `claude auth status`, only to be shown on this terminal: it is never sent to the platform. The account
    lent to the platform may be another one, and the platform cannot tell."""
    unknown = "the account `claude` is signed in with on this machine"
    try:
        done = subprocess.run(  # noqa: S603
            [BINARIES["claude-code"][0], "auth", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            cwd=workdir,
            env=_tool_env(launch),
        )
        status = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return unknown
    if not isinstance(status, dict):
        return unknown
    if status.get("loggedIn") is False:
        return "`claude` is not signed in on this machine: it will ask you to sign in"
    if not status.get("email"):
        return unknown
    plan = f" ({clean(status['subscriptionType'])} plan)" if status.get("subscriptionType") else ""
    return f"{clean(status['email'])}{plan}, signed in to `claude` on this machine"


def _say_who_pays(plan: Plan, session: dict[str, Any], launch: CodeLaunch, workdir: Path) -> None:
    """Before the tool takes the terminal: the account the session runs on, why that one when the person did
    not choose, and how to change it (ADR 0344 §3)."""
    from . import main

    own = session["credential"] == "subscription"
    if own:
        lines = [f"account: {_signed_in_account(launch, workdir)}"]
        if plan.credential is None:
            lines.append("why: you lent your AI account and it serves this project, so it comes first")
        lines.append("the organisation pays nothing and its session budget does not apply")
        other, what = "organisation", "the organisation's key"
    else:
        cap = session.get("budget_usd")
        lines = [
            "account: the organisation's key" + (f", capped at {cap:g} USD for this session" if cap else "")
        ]
        other, what = "personal", "your own lent AI account"
    if plan.credential is None and plan.tool == "claude-code":
        lines.append(
            f"to change: leave the tool and run the same command with `--credential {other}` ({what})"
        )
    if own and plan.credential is None:
        lines.append("to change it for good: `My AI accounts` in the console says which projects it serves")
    for line in lines:
        main.console.print(f"  {line}", markup=False, highlight=False)


def _stop(child: subprocess.Popen[bytes]) -> None:
    """SIGTERM, then SIGKILL when it is still there after `KILL_AFTER_S`."""
    if child.poll() is not None:
        return
    child.terminate()
    try:
        child.wait(KILL_AFTER_S)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def _why(beat: dict[str, Any]) -> str:
    status, reason = beat["status"], beat.get("reason")
    if status == "revoked":
        given = clean(beat.get("revoke_reason") or "no reason given")
        return f"the session was revoked by an administrator or a maintainer: {given}"
    if status == "expired":
        return "the session expired" + (
            " (no heartbeat reached the platform)" if reason == "no_heartbeat" else ""
        )
    return f"the session ended ({status}{': ' + str(reason) if reason else ''})"


def _watch(
    api: Client,
    session_id: str,
    interval: float,
    child: subprocess.Popen[bytes],
    outcome: Outcome,
    done: threading.Event,
) -> None:
    """Beat every `interval` seconds; on a beat that says the session is not open, say why, stop the tool."""
    while not done.wait(interval):
        try:
            beat = api.post(f"/me/code-sessions/{session_id}/heartbeat")
        except (ApiError, httpx.HTTPError) as exc:
            # A missed beat is not an end: the platform ends a session after twenty minutes of silence.
            with outcome.lock:
                outcome.beat_failures += 1
            sys.stderr.write(f"! heartbeat not delivered ({exc}); trying again\n")
            continue
        if beat["status"] != "open":
            with outcome.lock:
                outcome.ended = _why(beat)
            sys.stderr.write(f"✗ {outcome.ended}: stopping the tool\n")
            _stop(child)
            return


def run_tool(
    launch: CodeLaunch, workdir: Path, api: Client, session_id: str, interval: float, outcome: Outcome
) -> int:
    """The tool as a child, in the foreground, its terminal inherited. Ctrl-C reaches it first (same process
    group); a second Ctrl-C ends it and the session is closed with `keep`."""
    env = _tool_env(launch)
    try:
        child = subprocess.Popen(launch.command, cwd=workdir, env=env)  # noqa: S603
    except OSError as exc:
        raise CodeError(f"`{launch.command[0]}` could not start: {exc}") from exc
    done = threading.Event()
    beats = threading.Thread(
        target=_watch, args=(api, session_id, interval, child, outcome, done), daemon=True
    )
    beats.start()

    def interrupted(_signal: int, _frame: Any) -> None:
        outcome.interrupts += 1
        if outcome.interrupts == 1:
            sys.stderr.write(
                "\n(interrupt sent to the tool; press Ctrl-C again to end the session and keep the item)\n"
            )
        else:
            outcome.abandoned = True
            threading.Thread(target=_stop, args=(child,), daemon=True).start()

    previous = (
        signal.signal(signal.SIGINT, interrupted)
        if threading.current_thread() is threading.main_thread()
        else None
    )
    try:
        while True:
            try:
                return child.wait()
            except subprocess.TimeoutExpired:  # pragma: no cover - wait() without a timeout does not raise it
                continue
    finally:
        done.set()
        beats.join(timeout=2)
        if previous is not None:
            signal.signal(signal.SIGINT, previous)


# ───────────────────────────── what the session made ─────────────────────────────


def count_work(workdir: Path, start: str) -> tuple[str | None, int, int]:
    """The commit the clone stands at, the commits since the session began and the files they changed."""
    head = _git(["rev-parse", "HEAD"], workdir)
    revisions = int(_git(["rev-list", "--count", f"{start}..HEAD"], workdir) or 0)
    files = len([line for line in _git(["diff", "--name-only", start, "HEAD"], workdir).splitlines() if line])
    return head, revisions, files


def _duration(seconds: float) -> str:
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m {sec:02d}s"


def _spend(value: Any) -> str:
    return "—" if value is None else f"{float(value):.2f} USD"


# ───────────────────────────── the command ─────────────────────────────


@code_app.callback()
def code(  # noqa: PLR0913 - the command's options
    ctx: typer.Context,
    item: Annotated[
        str | None, typer.Option("--item", help="a work item to take over: its key (FON-123) or id")
    ] = None,
    project: Annotated[
        str | None,
        typer.Option(
            "--project", help="the project's slug; the one whose repository this clone's origin names"
        ),
    ] = None,
    tool: Annotated[
        str, typer.Option("--tool", help="the coding CLI: claude-code or opencode")
    ] = "claude-code",
    credential: Annotated[
        str | None,
        typer.Option(
            "--credential",
            help="organisation (the organisation's key) or personal (your own lent AI account); "
            "when omitted, your lent account if it serves this project, else the organisation's key",
        ),
    ] = None,
    model: Annotated[
        str | None, typer.Option("--model", help="a model the organisation allows; its default otherwise")
    ] = None,
    directory: Annotated[
        Path, typer.Option("--dir", help="the clone to work in (default: the current directory)")
    ] = Path(),
    no_worktree: Annotated[
        bool,
        typer.Option(
            "--no-worktree", help="with --item, switch this clone to the branch instead of a worktree"
        ),
    ] = False,
    then: Annotated[
        str | None,
        typer.Option(
            "--then", help="with --item, what becomes of it at the end: rerun, resume or keep (no question)"
        ),
    ] = None,
    no_declare: Annotated[
        bool,
        typer.Option(
            "--no-declare",
            help="on your own subscription, do not declare the tokens claude-code reported at the end",
        ),
    ] = False,
    org: Annotated[
        str | None, typer.Option("--org", help="the organisation; the profile's otherwise")
    ] = None,
) -> None:
    """Open a code session and start your coding CLI on it.

    The platform gives the session the access it needs (the organisation's model key, or none on your own
    subscription, and the project's tools) for as long as the CLI beats. With --item, the work item's branch
    is checked out and its handoff written to `.tranibor/code-session.md`; at the end your commits are pushed
    with your own credentials and the item handed back.
    """
    if ctx.invoked_subcommand is not None:
        return
    if tool not in TOOLS:
        _fail(f"--tool is one of {', '.join(TOOLS)}")
    if credential is not None and credential not in CREDENTIALS:
        _fail(f"--credential is one of {', '.join(CREDENTIALS)}")
    if then is not None and then not in THENS:
        _fail(f"--then is one of {', '.join(THENS)}")
    if then is not None and item is None:
        _fail("--then is what becomes of a work item: it needs --item")
    if no_worktree and item is None:
        _fail("--no-worktree is for --item: without one, the session runs in the directory you give")
    _require_binary(tool)
    api = _client()
    _require_person_session(api)
    organisation = _org(api, org)
    try:
        clone, origin = _clone_of(directory.resolve())
        if item is not None and not no_worktree and _dirty(clone):
            raise CodeError(
                "this clone has uncommitted changes: commit or set them aside, or use --no-worktree "
                "(a worktree is created beside the clone for the item)"
            )
        found = _project_for(api.get_pages(f"/orgs/{organisation}/projects"), origin, project)
    except CodeError as exc:
        _fail(str(exc))
        return
    if item is not None:
        item = _check_item_repository(
            api,
            item,
            origin,
            org=organisation,
            project=str(found["slug"]),
            clone=clone,
            no_worktree=no_worktree,
        )
    plan = Plan(
        org=organisation,
        project=str(found["slug"]),
        tool=tool,
        item=item,
        credential=credential,
        model=model,
        clone=clone,
        origin=origin,
        no_worktree=no_worktree,
        then=then,
        declare=not no_declare,
    )
    raise typer.Exit(_session(api, plan))


_SAFE_KEY = re.compile(r"[A-Za-z0-9._-]+")


def _resolve_item(api: Client, item: str, org: str, project: str) -> str:
    """The id to put in a `/work-items/{id}` path. A key with a `/` or a `#` (a GitHub tracker key,
    `acme/sandbox#34`) cannot travel in a path segment, even percent-encoded (the server routes on the
    decoded path): it is looked up in the project's work items, the key as a query parameter, and the
    item's id is used instead."""
    if _SAFE_KEY.fullmatch(item):
        return item
    for row in api.get_pages(f"/projects/{project}/work-items", params={"org": org, "q": item}):
        if row.get("tracker_key") == item:
            return str(row["id"])
    _fail(f"no work item {clean(item)} in project `{project}`. Nothing was opened.")
    raise CodeError("unreachable")  # pragma: no cover


def _check_item_repository(
    api: Client,
    item: str,
    origin: str,
    *,
    org: str,
    project: str,
    clone: Path,
    no_worktree: bool,
) -> str:
    """Before anything opens: the item's handoff (a read, it opens nothing) says its repository, and the
    clone's `origin` must name it. An item with no repository cannot be taken over, and a directory in
    the way of the worktree is refused here, not after the session opened. Returns the item as typed."""
    handoff = api.get(f"/work-items/{_resolve_item(api, item, org, project)}/handoff")
    workspace = (handoff or {}).get("workspace")
    if not workspace:
        _fail(
            f"{clean(item)} has no repository: a session on a work item needs the repository its branch "
            "lives in, and the project declares none for this item. Nothing was opened."
        )
        return item
    if normalise_remote(workspace["url"]) != normalise_remote(origin):
        _fail(
            f"{clean(item)}'s repository is {clean(workspace['url'])}, but this clone's origin is "
            f"{without_credentials(origin)}: run it from a clone of the former (or pass --dir). "
            "Nothing was opened and the item is not paused."
        )
        return item
    if not no_worktree:
        key = str((handoff or {}).get("key") or item)
        branch = workspace.get("work_ref") or f"tranibor/{key}"
        target = worktree_path(clone, key)
        if target.exists() and not is_worktree_on(clone, target, branch):
            _fail(refusal_of_existing(target, branch) + ". Nothing was opened and the item is not paused.")
    return item


def _open(api: Client, plan: Plan) -> dict[str, Any]:
    from . import main

    body = {
        "project": plan.project,
        "work_item": plan.item,
        "tool": plan.tool,
        "place": "local",
        "credential": plan.credential,
        "model": plan.model,
        "workspace_url": without_credentials(plan.origin),
        "client": {"cli_version": __version__[:64], "tool_version": _version_of(BINARIES[plan.tool][0])},
    }
    try:
        opened: dict[str, Any] = api.post(
            "/me/code-sessions", params={"org": plan.org}, json=body, quiet=True
        )
    except ApiError as exc:
        hint = HINTS.get(exc.code or "")
        main.fail(str(exc) + (f"\n  {hint}" if hint else ""))
        raise
    return opened


def _session(api: Client, plan: Plan) -> int:
    from . import main

    opened = _open(api, plan)
    session, access = opened["session"], opened["access"]
    sid = str(session["id"])
    handoff = opened.get("handoff")
    started = time.monotonic()
    began = datetime.now(UTC)
    outcome = Outcome()
    workdir, branch, start = plan.clone, None, None
    work: tuple[str | None, int, int] = (None, 0, 0)
    pushed = False
    final_then: str | None = None
    paid_by = "your own subscription" if session["credential"] == "subscription" else "the organisation key"
    model_note = f", {clean(access['model'])}" if access.get("model") else ""
    key = str(handoff.get("key") or plan.item) if handoff else plan.item
    try:
        main.console.print(
            f"[green]✓[/green] code session {sid} opened on {clean(session['project'])}"
            f" ({session['tool']}, {paid_by}{model_note}); it ends {access['expires_at']} at the latest"
        )
        if plan.item:
            workdir, branch = prepare_branch(plan, handoff or {}, str(key))
            main.console.print(f"  work item {clean(str(key))}: {workdir} on {branch}")
        write_context(workdir, handoff, session)
        start = _git(["rev-parse", "HEAD"], workdir)
        with private_directory() as directory:
            launch = plan_launch(
                CodeLaunchInput(
                    tool=plan.tool,  # type: ignore[arg-type]
                    credential=session["credential"],
                    session_dir=str(directory),
                    mcp_url=access["mcp_url"],
                    mcp_token=access["mcp_token"],
                    model=access.get("model"),
                    model_door_url=access.get("model_door_url"),
                    model_key=access.get("model_key"),
                )
            )
            write_private(launch.files)
            _say_who_pays(plan, session, launch, workdir)
            code_rc = run_tool(
                launch, workdir, api_for_beats(api), sid, float(access["heartbeat_seconds"]), outcome
            )
        if code_rc not in (0, None) and outcome.ended is None and not outcome.abandoned:
            main.console.print(f"  {plan.tool} left with status {code_rc}")
        work = count_work(workdir, start)
    except (CodeError, CodeLaunchError) as exc:
        outcome.abandoned = True
        main.console.print(f"[red]✗[/red] {clean(str(exc))}")
        failed = True
    else:
        failed = False
    if plan.item and branch and not failed and outcome.ended is None and not outcome.abandoned:
        pushed, final_then = _hand_back(plan, workdir, branch, work[1])
    elif plan.item:
        final_then = "keep"
    return _close(
        api,
        Finish(
            plan,
            sid,
            outcome,
            work,
            pushed,
            final_then,
            started,
            workdir,
            branch,
            failed,
            credential=str(session["credential"]),
            began=began,
        ),
    )


def api_for_beats(api: Client) -> Client:
    """The heartbeat thread's own client: the same profile, its own connection, and no `fail` (a thread cannot
    leave the command)."""
    return Client(api.profile)


def _hand_back(plan: Plan, workdir: Path, branch: str, revisions: int) -> tuple[bool, str]:
    """Push the person's commits, with their own credentials, and ask what becomes of the item."""
    from . import main

    interactive = sys.stdin.isatty()
    pushed = False
    if _dirty(workdir):
        main.console.print("! uncommitted changes remain in the work directory: they are not pushed")
    if revisions > 0:
        agree = plan.then is not None or (
            interactive and typer.confirm(f"push {branch} to origin?", default=True)
        )
        if agree:
            if _git_ok(["push", "origin", branch], workdir):
                pushed = True
                main.console.print(f"[green]✓[/green] {branch} pushed with your own credentials")
            else:
                main.console.print(
                    f"[red]✗[/red] the push was refused: your commits stay in {workdir} on {branch}; "
                    f"the item is kept as it is. Push when you can: `git -C {workdir} push origin {branch}`"
                )
                return False, "keep"
    if plan.then is not None:
        return pushed, plan.then
    if not interactive:
        main.console.print("  not a terminal: the item is kept as it is (`--then` says otherwise)")
        return pushed, "keep"
    answer = typer.prompt(
        "what becomes of the work item? rerun (run its last stage again) / resume / keep",
        default="keep",
        show_choices=False,
    ).strip()
    while answer not in THENS:
        answer = typer.prompt(f"`{answer}` is not one of {', '.join(THENS)}", default="keep").strip()
    return pushed, answer


@dataclass
class Finish:
    """What the session came to, for its close."""

    plan: Plan
    sid: str
    outcome: Outcome
    work: tuple[str | None, int, int]
    pushed: bool
    then: str | None
    started: float
    workdir: Path
    branch: str | None
    failed: bool
    credential: str = "gateway"
    began: datetime | None = None


def _declaration(ending: Finish) -> dict[str, int] | None:
    """What this session declares at close: the tokens Claude Code reported, only on the person's own
    subscription (a gateway session's are measured), only for claude-code (opencode's usage is not read), and
    not under `--no-declare`. Says on one line what it did, or why it did not."""
    from . import main

    if ending.credential != "subscription" or not ending.plan.declare or ending.began is None:
        return None
    if ending.plan.tool != "claude-code":
        main.console.print(f"  tokens not declared: {ending.plan.tool}'s usage is not read")
        return None
    found = claude_code_usage(ending.workdir, ending.began, datetime.now(UTC))
    if found is None:
        main.console.print("  no token to declare: claude-code left no usage report for this session")
    return found


def _close(api: Client, ending: Finish) -> int:
    from . import main

    plan, sid, outcome, pushed = ending.plan, ending.sid, ending.outcome, ending.pushed
    workdir, branch, failed = ending.workdir, ending.branch, ending.failed
    then, started = ending.then, ending.started
    head, revisions, files = ending.work
    body: dict[str, Any] = {
        "final_head": head,
        "revisions": revisions,
        "files_changed": files,
        "pushed": pushed,
        "then": (then or "keep") if plan.item else None,
    }
    declared = _declaration(ending)
    if declared is not None:
        body["declared_tokens"] = declared
    elapsed = _duration(time.monotonic() - started)
    if outcome.abandoned and plan.item:
        body["then"] = "keep"
        body["pushed"] = False
    try:
        closed = api.post(f"/me/code-sessions/{sid}/close", json=body, quiet=True)
    except ApiError as exc:
        if exc.code == "code_session_not_open":
            why = f": {outcome.ended}" if outcome.ended else ""
            main.console.print(f"  the session had already ended{why}; nothing was left to close")
            if plan.item and branch:
                main.console.print(
                    f"  your work stays in {workdir} on {branch}; push it when you want: "
                    f"`git -C {workdir} push origin {branch}`"
                )
            main.console.print(f"  {elapsed}, {revisions} commit(s), {files} file(s)")
            return 1 if outcome.ended else 0
        main.console.print(f"[red]✗[/red] the session could not be closed: {exc}")
        return 1
    ended = closed["session"]
    handed = closed.get("handed_back")
    if declared is not None and ended.get("tokens_declared"):
        main.console.print(
            f"  declared as yours, not measured: {declared['input']:,} in, {declared['output']:,} out, "
            f"{declared['cache_read']:,} cache read, {declared['cache_write']:,} cache written"
        )
    main.console.print(
        f"[green]✓[/green] session closed after {elapsed}: {revisions} commit(s), {files} file(s)"
        f"{', pushed' if pushed else ''}; spend {_spend(ended.get('spent_usd'))}"
        + (f"; item handed back: {handed}" if handed else "")
    )
    return 1 if failed else 0


# ───────────────────────────── `tranibor code list` ─────────────────────────────


@code_app.command("list")
def code_list(
    status: Annotated[
        str | None, typer.Option("--status", help="only open, closed, expired, revoked or failed sessions")
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="print the sessions as a JSON array")] = False,
    org: Annotated[
        str | None, typer.Option("--org", help="the organisation; the profile's otherwise")
    ] = None,
) -> None:
    """Your code sessions, newest first."""
    from . import main

    api = _client()
    params: dict[str, Any] = {"org": _org(api, org)}
    if status:
        params["status"] = status
    rows = api.get_pages("/me/code-sessions", params=params)
    if as_json:
        sys.stdout.write(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
        return
    if not rows:
        main.console.print("no code session")
        return
    table = Table("session", "status", "project", "work item", "tool", "credential", "duration", "spend")
    for row in rows:
        end = _seconds(row.get("closed_at") or row.get("last_seen_at"), row["opened_at"])
        table.add_row(
            Text(clean(row["id"])),
            Text(clean(row["status"])),
            Text(clean(row["project"])),
            Text(clean(row.get("work_item_key") or "—")),
            Text(clean(row["tool"])),
            Text(clean(row["credential"])),
            Text(_duration(end)),
            Text(_spend(row.get("spent_usd"))),
        )
    main.console.print(table)


def _seconds(end: str | None, start: str) -> float:
    from datetime import datetime

    def parse(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    return max(0.0, (parse(end) - parse(start)).total_seconds()) if end else 0.0
