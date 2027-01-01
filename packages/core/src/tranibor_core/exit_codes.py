# SPDX-License-Identifier: Apache-2.0
"""Exit codes of the runner (docs/plan/02 §2.2).

`0` means "result posted", whatever the status of the stage: the orchestrator decides what
follows. Any other code is an infrastructure failure, replayed once.

They live in the core because two sides read them: the runner, which exits with them, and the
executor, which must say WHY a pod died when the runner could not post it itself (a run of the
HR scenario, on 06/10, said only "Job has reached the specified backoff limit").
"""

from __future__ import annotations

from enum import IntEnum

#: The reason of the result the orchestrator records for a run that ended `PLATFORM_UNAVAILABLE` (#3233): a
#: platform error before the agent started, which gives its step's attempt back. A run that ended
#: `CLONE_UNREACHABLE` is closed with it too.
PLATFORM_ERROR = "platform_error"


class Exit(IntEnum):
    OK = 0
    INPUT_NOT_FOUND = 10
    #: The `StageInput` the API served does not validate against the runner's contract: most often a runner
    #: older than the API, which forbids a key it does not know (#1431). Not a missing input.
    INPUT_INVALID = 11
    CLONE_FAILED = 20
    AGENT_UNREACHABLE = 30
    #: The platform's internal API answered 5xx, or could not be reached, through every try of a start-up
    #: call (the egress token, the step's input) (#3233): the agent never started, and the orchestrator does
    #: not count the run as one of its step's attempts (`PLATFORM_ERROR`).
    PLATFORM_UNAVAILABLE = 35
    #: The repository's host could not be reached (a cut connection, a timeout, a proxy that did not answer)
    #: through every try of the clone or the fetch, so the agent never started: like `PLATFORM_UNAVAILABLE`,
    #: the orchestrator gives the step's attempt back (`PLATFORM_ERROR`). A refusal of the forge
    #: (authentication, no such repository) stays `CLONE_FAILED`, and counts.
    CLONE_UNREACHABLE = 36
    INVALID_RESULT = 40
    #: A skill of the agent is missing, or does not have the digest the run expects (ADR 0033).
    SKILLS_INVALID = 50
    #: A declared input does not hash to the digest the platform recorded (ADR 0049).
    INPUTS_INVALID = 60
    #: A knowledge base of the agent was not delivered, or not with the digest the run expects (ADR 0051).
    KNOWLEDGE_INVALID = 51
    #: The gateway refused the run's key: its budget is spent (S27-01). The result is posted.
    BUDGET_EXCEEDED = 70
    #: A run on its person's own subscription reached a runner that neither its person's outpost started
    #: (`TRANIBOR_RUN_PLACE=outpost:<id>`) nor the platform's executor for a subscription that person lent to
    #: it (`platform`, ADR 0297): refused before anything of it starts (ADR 0264 §2).
    SUBSCRIPTION_OFF_RUNNER = 75
    #: The vendor's CLI of a run on its person's own subscription is signed out (ACP `auth_required`, or its
    #: "Please run /login"): the result is posted, `subscription_login_required` (ADR 0264 §8, S89-22).
    SUBSCRIPTION_SIGNED_OUT = 76
    #: The plan of a run on its person's own subscription is at its usage limit (a synthetic message of the
    #: vendor's CLI): the result is posted, `subscription_limit` (ADR 0264 §8, S89-23).
    SUBSCRIPTION_LIMIT = 77
    #: The step of a run on its person's own subscription names a launch command other than its backend's own
    #: adapter, which runs the vendor's published CLI: refused before any agent starts, so that nothing the
    #: step chose runs with its person's token (ADR 0264 §5, S89-22).
    SUBSCRIPTION_FOREIGN_COMMAND = 78
    #: The context reduction the run requires did not start, and the policy says `fail` (ADR 0055).
    CONTEXT_UNAVAILABLE = 80
    #: The kernel cannot confine the agent and the deployment says `enforce` (ADR 0094).
    CONFINEMENT_UNAVAILABLE = 90
    #: The deployment says the agent runs in its own container and the runner found no launcher
    #: there: it never starts the agent as its own child instead (ADR 0146 §9).
    AGENT_ISOLATION_UNAVAILABLE = 100
    #: A file the runner writes into the agent's tree stands behind a link or a second name the agent left
    #: (a workspace kept across a person's answer): the runner follows neither and stops (S65-04b).
    WORKSPACE_UNSAFE = 110
    #: `TRANIBOR_FAKES` is on and `TRANIBOR_ENV` is staging or prod: the runner does not start (S80-03).
    FAKES_IN_PRODUCTION = 120
    #: The egress gate (S80-07f): a direct connection out of the pod still succeeded at its deadline,
    #: so the pod's egress NetworkPolicy is not in force and nothing the agent controls is started.
    #: The gate's exit, read on its init container (`tranibor_core.egress_gate`).
    EGRESS_OPEN = 115

    @property
    def explanation(self) -> str:
        return {
            Exit.OK: "result posted",
            Exit.INPUT_NOT_FOUND: "StageInput not found, or result already posted",
            Exit.INPUT_INVALID: (
                "the StageInput does not validate against this runner's contract: is the runner (or the job "
                "image built FROM it) older than the API?"
            ),
            Exit.CLONE_FAILED: "could not clone the repository",
            Exit.AGENT_UNREACHABLE: "agent backend unreachable",
            Exit.PLATFORM_UNAVAILABLE: "the platform's internal API did not answer before the agent started",
            Exit.CLONE_UNREACHABLE: "the repository's host could not be reached before the agent started",
            Exit.INVALID_RESULT: "invalid result after repair attempts",
            Exit.SKILLS_INVALID: "skill missing, or its digest does not match",
            Exit.INPUTS_INVALID: "an input artifact does not match its digest",
            Exit.KNOWLEDGE_INVALID: "knowledge base missing, or its digest does not match",
            Exit.BUDGET_EXCEEDED: "the gateway refused the run's key: its budget is spent",
            Exit.SUBSCRIPTION_OFF_RUNNER: (
                "a subscription run runs only at its person's own outpost, or on the platform when lent to it"
            ),
            Exit.SUBSCRIPTION_SIGNED_OUT: "the vendor's CLI is signed out of its person's subscription",
            Exit.SUBSCRIPTION_LIMIT: "its person's subscription is at its usage limit",
            Exit.SUBSCRIPTION_FOREIGN_COMMAND: "a subscription run's agent is its backend's adapter only",
            Exit.CONTEXT_UNAVAILABLE: "the context reduction the policy requires did not start",
            Exit.CONFINEMENT_UNAVAILABLE: "confinement required, the kernel cannot confine the agent",
            Exit.AGENT_ISOLATION_UNAVAILABLE: "the agent's own container is required and has no launcher",
            Exit.WORKSPACE_UNSAFE: "a link or a second name in the workspace stands where the runner writes",
            Exit.FAKES_IN_PRODUCTION: "the fakes are on in staging or prod: the runner refuses to start",
            Exit.EGRESS_OPEN: "the pod still reached the outside directly: its egress policy is not in force",
        }[self]


def explanation(code: int | None) -> str | None:
    """What an exit code says, if it is one of ours; `None` otherwise."""
    if code is None:
        return None
    try:
        return Exit(code).explanation
    except ValueError:
        return None
