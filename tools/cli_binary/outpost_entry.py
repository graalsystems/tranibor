"""The native `tranibor-outpost` binary's entry point (S89-26): the daemon, and the runner it starts.

One file holds both programs of a person's runner (ADR 0262). `tranibor-outpost <command>` is the daemon
(`tranibor_outpost.cli`: `enrol`, `run`, `doctor`, `personal`). `tranibor-outpost runner <command>` is the
runner (`tranibor_runner.cli`, the `tranibor-runner` of a Python install): in native mode the daemon starts it
as a process of its own, with the agent its child (ADR 0262 §10), and a machine without Python runs it from
the same file. `runner` is no command of the daemon, so the two never meet.

A binary has no `PYTHONUTF8` to set: its streams are made UTF-8 here, as the CLI's entry point does.
"""

from __future__ import annotations

import sys

#: The first word that hands the rest of the command line to the runner.
RUNNER = "runner"


def program(argv: list[str]) -> tuple[str, list[str]]:
    """Which program a command line is for, `daemon` or `runner`, and the words it is given."""
    if argv[:1] == [RUNNER]:
        return "runner", argv[1:]
    return "daemon", argv


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").lower().replace("-", "")
        if stream is not None and encoding != "utf8" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    which, words = program(sys.argv[1:])
    if which == "runner":
        sys.argv = ["tranibor-runner", *words]
        from tranibor_runner.cli import main as runner

        runner()
        return
    sys.argv = [sys.argv[0], *words]
    from tranibor_outpost.cli import main as daemon

    daemon()


if __name__ == "__main__":
    main()
