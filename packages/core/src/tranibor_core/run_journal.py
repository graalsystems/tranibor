# SPDX-License-Identifier: Apache-2.0
"""Who writes which lines of a run's journal (ADR 0173).

A run's journal has two authors. The run writes what it did: its ACP log, what its runner mounted,
refused or stored, the calls of its tools. The platform writes what it decided about the run: the
verdict of each guarantee (`gate.outcome`), the memories it left out (`memory.skipped`). Both land
in the same table and are read on the same page, and the console's guarantees panel reads the
platform's lines as the platform's word.

So the two are told apart by their type, in one place, here:

- a type under one of `PLATFORM_PREFIXES` is the platform's, and only the platform writes it;
- the run's own door (`POST /internal/runs/{id}/events`) refuses a batch that carries one
  (`platform_written`): a run that could write `gate.outcome` would be writing its own verdicts.

A line the platform adds to a run's journal takes its type from this module, so that a new one cannot
be written outside the reserved namespace without a test saying so
(`tests/architecture/test_run_journal_authors.py`).
"""

from __future__ import annotations

#: The verdict of one guarantee on the run, as the orchestrator judged it (ADR 0171 for its commit).
GATE_OUTCOME = "gate.outcome"
#: The first annotation of a verdict on the CI of a step that could not run every test (ADR 0312, S99-05):
#: the map reads it; `UNRUN_TESTS_PARTIAL` with it says the CI will not be read and the verdict is partial.
UNRUN_TESTS_MARK = "unrun_tests"
UNRUN_TESTS_PARTIAL = "partial"
#: Beside a pending `ci_green`: the pull request carries no check of the project's own CI.
NO_CHECKS_MARK = "no_checks"

#: A memory the platform left out of the run's context, and why.
MEMORY_SKIPPED = "memory.skipped"

#: Where the platform placed the run, on which credential and for whom, before it started: the line
#: ADR 0262 §7 calls `run.placement`. Under a namespace of its own, since `run.` is the run's (`run.result`).
RUN_PLACEMENT = "placement.decided"

#: An agent's `mcp_servers` entry names a profile that opened no tool for this run, and why (ADR 0224 §4).
PROFILE_UNBOUND = "profile.unbound"

#: The tools of a profile entry the cap left out of this run (`<instance>__<tool>`).
PROFILE_CAPPED = "profile.capped"

#: A forge token the platform minted for the run and must revoke when it ends (a GitLab project access
#: token, #1289): the forge, the repository and the connector, never the token.
GIT_TOKEN_MINTED = "credential.git_token_minted"  # noqa: S105 - a journal type, not a secret

#: That token revoked at the run's end, or the reason it could not be.
GIT_TOKEN_REVOKED = "credential.git_token_revoked"  # noqa: S105 - a journal type, not a secret

#: The types the platform writes in a run's journal.
PLATFORM_EVENTS: frozenset[str] = frozenset(
    {
        GATE_OUTCOME,
        GIT_TOKEN_MINTED,
        GIT_TOKEN_REVOKED,
        MEMORY_SKIPPED,
        PROFILE_UNBOUND,
        PROFILE_CAPPED,
        RUN_PLACEMENT,
    }
)

#: The namespaces those types live in. Reserved whole, not type by type: a line the platform adds
#: later under one of them is refused from a run before anyone thinks of it.
PLATFORM_PREFIXES: tuple[str, ...] = ("credential.", "gate.", "memory.", "profile.", "placement.")


def platform_written(event_type: str) -> bool:
    """Whether a journal line of this type is the platform's to write, never a run's.

    Read as a reader would match it at its most lenient: surrounding blanks and case do not make a
    reserved type someone else's.
    """
    return event_type.strip().lower().startswith(PLATFORM_PREFIXES)


__all__ = [
    "GATE_OUTCOME",
    "GIT_TOKEN_MINTED",
    "GIT_TOKEN_REVOKED",
    "MEMORY_SKIPPED",
    "PLATFORM_EVENTS",
    "PLATFORM_PREFIXES",
    "PROFILE_CAPPED",
    "PROFILE_UNBOUND",
    "RUN_PLACEMENT",
    "platform_written",
]
