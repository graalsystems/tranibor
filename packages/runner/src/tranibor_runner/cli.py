# SPDX-License-Identifier: Apache-2.0
"""Runner CLI: `tranibor-runner run`, and a few diagnostic commands."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Annotated

import typer
from tranibor_core import telemetry
from tranibor_core.account_check import CHECK_COMMAND, parse_check_run_id
from tranibor_core.hosted import parse_turn_run_id
from tranibor_core.production import FakesInProductionError, refuse_fakes_in_this_environment
from tranibor_core.render_check import CHECK_COMMAND as RENDER_CHECK_COMMAND

from .assignment import AssignmentServer
from .backends import backend_version, known_backends
from .check_subscription import check_subscription
from .config import RunnerSettings, get_settings, reset_settings_cache
from .exits import Exit
from .runner import Runner, RunOutcome

app = typer.Typer(
    add_completion=False,
    help="Tranibor runner: runs an agent step and publishes its StageResult.",
)

#: The name the runner gives itself when it refuses to start.
PROCESS = "runner"


@app.callback()
def _refuse_fakes_in_production() -> None:
    """No command starts on the fakes in staging and prod (S80-03): under `TRANIBOR_FAKES` the
    egress control only warns. The orchestrator tells every run its `TRANIBOR_ENV`."""
    _stop_on_fakes_in_production()


def _stop_on_fakes_in_production() -> None:
    try:
        refuse_fakes_in_this_environment(PROCESS)
    except FakesInProductionError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(int(Exit.FAKES_IN_PRODUCTION)) from None


@app.command()
def run(
    run_id: Annotated[str, typer.Option("--run-id", envvar="TRANIBOR_RUN_ID")] = "",
    api_url: Annotated[str, typer.Option("--api-url", envvar="TRANIBOR_API_URL")] = "",
    workspace: Annotated[Path | None, typer.Option("--workspace")] = None,
    write_result_url: Annotated[Path | None, typer.Option("--write-result-url")] = None,
    write_status: Annotated[Path | None, typer.Option("--write-status")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="do not push the branch")] = False,
) -> None:
    """Run the step designated by `--run-id` and exit with the documented code (§2.2)."""
    reset_settings_cache()
    settings = get_settings()
    if run_id:
        settings.run_id = run_id
    if api_url:
        settings.api_url = api_url
    if workspace is not None:
        settings.workspace = workspace
    settings.dry_run = settings.dry_run or dry_run

    # Traces only when the deployment names a collector (ADR 0018); flushed before the pod ends.
    telemetry.configure_tracing("choregos-runner")
    try:
        outcome = asyncio.run(Runner(settings).run())
    except BaseException:
        _tell_the_agents_container(1)  # what Python exits with on an uncaught exception
        raise
    finally:
        telemetry.shutdown_tracing()
    status = str(outcome.result.status) if outcome.result else "failed"
    typer.echo(
        json.dumps(
            {
                "run_id": settings.run_id,
                "exit": int(outcome.exit_code),
                "explanation": outcome.exit_code.explanation,
                "status": status,
                "summary": outcome.result.summary if outcome.result else outcome.detail,
            },
            ensure_ascii=False,
        )
    )
    # Tekton results: the orchestrator reads them if the runner could not post.
    if write_status is not None:
        write_status.write_text(status, encoding="utf-8")
    if write_result_url is not None:
        # Empty on purpose (#410): nothing uploads a `result.json`, and a URL that leads nowhere
        # is worse than none. A result the runner could not post is read from its journal.
        write_result_url.write_text("", encoding="utf-8")
    _tell_the_agents_container(int(outcome.exit_code))
    raise typer.Exit(int(outcome.exit_code))


def _tell_the_agents_container(code: int) -> None:
    """Where the platform ends a run only once every container has ended (a Container Apps job, ADR 0227
    §2), the executor names a file in the exchange directory: the runner writes its exit code there and
    the agent's launcher, watching for it (`--until-file`), ends too."""
    import os

    done = os.environ.get("TRANIBOR_RUNNER_DONE_FILE", "")
    if done:
        with contextlib.suppress(OSError):
            Path(done).write_text(str(code), encoding="utf-8")


@app.command("await-assignment")
def await_assignment(
    port: Annotated[int, typer.Option("--port", envvar="TRANIBOR_ASSIGNMENT_PORT")] = 8765,
    workspace: Annotated[Path | None, typer.Option("--workspace")] = None,
) -> None:
    """Warm sandbox (ADR 0016): wait for ONE assignment on `--port`, then run that stage."""
    outcome, settings = asyncio.run(_serve_then_run(port, workspace))
    status = str(outcome.result.status) if outcome.result else "failed"
    typer.echo(
        json.dumps(
            {
                "run_id": settings.run_id,
                "exit": int(outcome.exit_code),
                "explanation": outcome.exit_code.explanation,
                "status": status,
                "summary": outcome.result.summary if outcome.result else outcome.detail,
            },
            ensure_ascii=False,
        )
    )
    raise typer.Exit(int(outcome.exit_code))


async def _serve_then_run(port: int, workspace: Path | None) -> tuple[RunOutcome, RunnerSettings]:
    """Listens until the executor pushes this sandbox's run; the token then lives in this
    process only. The port stays open during the run so that a repeated push of the SAME run
    is answered, and any other run refused."""
    import os

    server = AssignmentServer(port=port)
    # The public key first, on its own line: the executor reads it through the API server
    # (`pods/log`) and seals the run to it. Nothing but this pod can open what it then pushes.
    print(server.key_line, flush=True)
    await server.start()
    try:
        assignment = await server.wait()
        # The run's environment (proxy, model, deployment-wide credentials) applies to this
        # process and to the agent it starts, as a pod's `env` would have.
        os.environ.update(assignment.env)
        # The assignment may be what says this is staging or prod, or what turns the fakes on.
        _stop_on_fakes_in_production()
        reset_settings_cache()
        settings = get_settings()
        settings.run_id = assignment.run_id
        settings.api_url = assignment.api_url
        settings.run_token = assignment.run_token
        if workspace is not None:
            settings.workspace = workspace
        if parse_check_run_id(settings.run_id) is not None:
            # A person's AI account to ask, not a stage (ADR 0306): an assignment names no command, its id
            # says it.
            return RunOutcome(await check_subscription(settings)), settings
        if parse_turn_run_id(settings.run_id) is not None:
            # A turn of a discussion on the account its person lent (ADR 0307): the same.
            from .serve_turn import serve_turn as serve

            return RunOutcome(await serve(settings)), settings
        # The collector's address, if any, came with the assignment's environment.
        telemetry.configure_tracing("choregos-runner")
        return await Runner(settings).run(), settings
    finally:
        telemetry.shutdown_tracing()
        await server.close()


@app.command("launcher")
def launcher(
    port: Annotated[int, typer.Option("--port", envvar="TRANIBOR_RUNNER_LAUNCHER_PORT")] = 8766,
    host: Annotated[str, typer.Option("--host", envvar="TRANIBOR_RUNNER_LAUNCHER_HOST")] = "127.0.0.1",
    until_file: Annotated[
        str,
        typer.Option(
            "--until-file",
            envvar="TRANIBOR_RUNNER_LAUNCHER_UNTIL_FILE",
            help="end once this file exists (the runner writes it when it is done)",
        ),
    ] = "",
) -> None:
    """The agent's container (ADR 0146): start, on the runner's request, the agent and the project's
    checks. Holds no credential and starts nothing until it is asked."""
    # Imported here: the module is standard-library only and must stay loadable alone.
    from .launcher import serve

    asyncio.run(serve(host=host, port=port, until=until_file))


@app.command("serve-session")
def serve_session(
    run_id: Annotated[str, typer.Option("--run-id", envvar="TRANIBOR_RUN_ID")] = "",
    api_url: Annotated[str, typer.Option("--api-url", envvar="TRANIBOR_API_URL")] = "",
) -> None:
    """A hosted session's pod (S41-11): serve the session's turns until it ends."""
    from .serve_session import serve_session as serve

    reset_settings_cache()
    settings = get_settings()
    if run_id:
        settings.run_id = run_id
    if api_url:
        settings.api_url = api_url
    code = asyncio.run(serve(settings))
    typer.echo(json.dumps({"run_id": settings.run_id, "exit": int(code), "explanation": code.explanation}))
    raise typer.Exit(int(code))


@app.command("serve-turn")
def serve_turn(
    run_id: Annotated[str, typer.Option("--run-id", envvar="TRANIBOR_RUN_ID")] = "",
    api_url: Annotated[str, typer.Option("--api-url", envvar="TRANIBOR_API_URL")] = "",
) -> None:
    """One conversation turn on its person's own subscription (S89-38). The run token and the vendor's token
    come from the environment, never from arguments."""
    from .serve_turn import serve_turn as serve

    reset_settings_cache()
    settings = get_settings()
    if run_id:
        settings.run_id = run_id
    if api_url:
        settings.api_url = api_url
    code = asyncio.run(serve(settings))
    typer.echo(json.dumps({"run_id": settings.run_id, "exit": int(code), "explanation": code.explanation}))
    raise typer.Exit(int(code))


@app.command(CHECK_COMMAND)
def check_subscription_command(
    run_id: Annotated[str, typer.Option("--run-id", envvar="TRANIBOR_RUN_ID")] = "",
    api_url: Annotated[str, typer.Option("--api-url", envvar="TRANIBOR_API_URL")] = "",
) -> None:
    """Ask a person's lent subscription whether it answers (ADR 0306). The check's token and the vendor's
    come from the environment, never from arguments."""
    reset_settings_cache()
    settings = get_settings()
    if run_id:
        settings.run_id = run_id
    if api_url:
        settings.api_url = api_url
    code = asyncio.run(check_subscription(settings))
    typer.echo(json.dumps({"run_id": settings.run_id, "exit": int(code), "explanation": code.explanation}))
    raise typer.Exit(int(code))


@app.command(RENDER_CHECK_COMMAND)
def render_check_command(
    run_id: Annotated[str, typer.Option("--run-id", envvar="TRANIBOR_RUN_ID")] = "",
    api_url: Annotated[str, typer.Option("--api-url", envvar="TRANIBOR_API_URL")] = "",
) -> None:
    """Open a revision before it is delivered, in this pod with no network, and say what it showed (ADR 0309
    §6). The check's token comes from the environment, never from arguments."""
    from .render_check import render_check

    reset_settings_cache()
    settings = get_settings()
    if run_id:
        settings.run_id = run_id
    if api_url:
        settings.api_url = api_url
    code = asyncio.run(render_check(settings))
    typer.echo(json.dumps({"run_id": settings.run_id, "exit": int(code), "explanation": code.explanation}))
    raise typer.Exit(int(code))


@app.command()
def backends() -> None:
    """List the known ACP backends and the versions pinned in the image."""
    for name in known_backends():
        typer.echo(f"{name:<14} {backend_version(name) or '—'}")


@app.command()
def validate(path: Annotated[Path | None, typer.Argument()] = None) -> None:
    """Validate a `result.json` against the contract, with readable errors. Without a path: the
    workspace's `.tranibor/result.json`, else the former `.choregos/result.json` (ADR 0226, R9a)."""
    from .result import load_result
    from .run_dir import found

    load = load_result(path if path is not None else found(Path.cwd(), "result.json"))
    if load.ok and load.result is not None:
        typer.echo(f"valid — status={load.result.status}: {load.result.summary}")
        raise typer.Exit(0)
    typer.echo(load.error or "invalid", err=True)
    raise typer.Exit(int(Exit.INVALID_RESULT))


def main() -> None:
    app()


if __name__ == "__main__":
    main()
