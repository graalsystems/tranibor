# SPDX-License-Identifier: Apache-2.0
"""Adapter errors: every external failure is named and carries a `retry_after`."""

from __future__ import annotations

from tranibor_core import ChoregosError
from tranibor_core.agent_isolation import AGENT_ISOLATION_UNAVAILABLE
from tranibor_core.hosted import UNSUPPORTED_CLUSTER


class AdapterError(ChoregosError):
    """Base of the adapter errors."""


class UpstreamError(AdapterError):
    """An external service refused or failed."""

    def __init__(
        self,
        service: str,
        message: str,
        *,
        retry_after: int | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(f"[{service}] {message}")
        self.service = service
        self.retry_after = retry_after
        self.status_code = status_code


class NotReachableError(UpstreamError):
    """The tool works and refuses THIS person (a bot not installed for them, a number that left): trying
    again changes nothing, so a notice goes to the person's next channel at once (ADR 0294 §1)."""


class HeadMovedError(UpstreamError):
    """The pull request's head is not the commit the merge named: nothing was merged (ADR 0171).

    `expected` is the commit the caller named, `actual` the head the forge holds when it could be
    read. The same merge would be refused the same way: the caller judges the new head, it does not
    retry."""

    def __init__(self, service: str, *, expected: str, actual: str | None = None) -> None:
        where = f"is at {actual}" if actual else "has moved"
        super().__init__(
            service,
            f"the pull request's head {where}, not at {expected}: nothing was merged",
            status_code=409,
        )
        self.expected = expected
        self.actual = actual


class MergeConflictError(UpstreamError):
    """The forge will not merge the pull request: its branch conflicts with the base branch. Nothing was
    merged. The same merge would be refused the same way until the base branch is merged into the work
    branch and the conflicts are resolved: the caller routes the work item back, it does not retry."""

    def __init__(self, service: str, *, base: str | None = None, detail: str = "") -> None:
        against = f"the base branch `{base}`" if base else "its base branch"
        super().__init__(
            service,
            f"the pull request conflicts with {against}: nothing was merged"
            + (f" ({detail})" if detail else ""),
            status_code=405,
        )
        self.base = base


class ConfigurationError(AdapterError):
    """A connector configuration that is incomplete or inconsistent."""


class UnsupportedClusterError(ConfigurationError):
    """The cluster cannot run what the run asks for: a hosted agent's native sidecar below
    Kubernetes 1.29 (S41-16). Retrying changes nothing until the cluster is upgraded."""

    code = UNSUPPORTED_CLUSTER


class AgentIsolationRefusedError(ConfigurationError):
    """The deployment runs every agent in a container of its own (ADR 0146) and this executor cannot
    start one: refused before anything reaches its backend, never run with the agent beside the runner."""

    code = AGENT_ISOLATION_UNAVAILABLE


class RuntimeClassRefusedError(ConfigurationError):
    """The project policy asks for a sandboxed runtime (`sandbox.runtime`) that the deployment's RuntimeClass
    is not (finding #2349): refused at the run's start, never a pod naming a class the cluster lacks. No
    code of its own: it reaches the workflow as `executor_configuration_refused`, as the warm pool's
    RuntimeClass refusal does, and the work item escalates with the sentence (S38-13e)."""
