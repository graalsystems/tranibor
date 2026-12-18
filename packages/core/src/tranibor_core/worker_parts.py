# SPDX-License-Identifier: Apache-2.0
"""The worker seam (ADR 0181, round D): the durable code an extension adds to the orchestrator's workers.

A trade whose work outlives a request (a deployment that soaks, a build that runs for an hour)
needs Temporal workflows and activities. Until round D the core's workers carried only the core's, so the
`software-delivery` plugin's workflow had to live in the orchestrator. An extension now declares its own from
its `tranibor.plugins` entry point:

    declare_worker_parts("software-delivery", provide)

`provide` is a callable with no argument that returns `WorkerParts`. Only the worker calls it, when it
builds its workers (and the test and replay tools that stand for it): the API, which loads the same
extensions, never imports an extension's Temporal code, and neither does a process that only validates
workflows.

The names are the history's: a workflow is known to Temporal by `@workflow.defn(name=...)` and an
activity by `@activity.defn(name=...)`, and those are recorded in every history, so an extension that
takes over a workflow the core used to carry keeps its names, and every archived history replays with the
extension installed. **A name the core or another extension already registers stops the worker**
(`tranibor_orchestrator.extension_parts`): Temporal would serve one of the two without a word.

Two rules an extension's code follows, both learnt the hard way (`test_worker_seam.py`):

- its entry point imports none of its Temporal code; `provide` does, when the worker calls it. The worker's
  own modules load the extensions when they are imported, so an entry point that imported them back would
  be a circular import;
- a workflow module imports the orchestrator's helpers (`tranibor_orchestrator.workflows.scheduling`,
  `activity_names`) inside `workflow.unsafe.imports_passed_through()`, as the core's workflows do: imported
  inside the sandbox, the orchestrator's package pulls in its activities, which the sandbox refuses.

This module depends on the standard library only: an extension's `register()` imports it in every process
that loads extensions.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class ProvisioningStep:
    """A step a template's provisioning names (`steps:` of its `manifest.yaml`) that an extension runs.

    - `run(params, bundle, settings)`: the step's parameters, the project's bundle (its adapters, its
      configuration) and the worker's settings; returns the line the console shows. It is replayed when a
      provisioning resumes, so it creates nothing twice (ADR 0008);
    - `remediation`: what a person does when it fails, shown beside the failure."""

    run: Callable[[dict[str, Any], Any, Any], Awaitable[str]]
    remediation: str = ""


@dataclass(frozen=True, slots=True)
class WorkerParts:
    """What an extension adds to the workers.

    - `workflows`: workflow classes, registered on the `orchestrator` queue, where every workflow runs;
    - `activities`: activity functions, registered on the `orchestrator` queue (which carries everything)
      and on the queue `queues` names for them;
    - `queues`: activity name -> the specialised queue that carries it (`executor`, `tracker`, `memory`).
      An activity absent from it runs on the queue of the workflow that calls it;
    - `provisioning_steps`: step name -> the step a template's provisioning names, run by the core's
      `run_provision_step` activity. A name the core or another extension runs is refused.
    - `on_start`: called once with the worker's Temporal client when the workers of the `orchestrator` queue
      run, for what an upgrade must do to the plugin's running workflows. Every worker calls it at every
      start, so it does nothing the second time; a failure is logged and the worker goes on.
    """

    workflows: Sequence[Any] = ()
    activities: Sequence[Any] = ()
    queues: Mapping[str, str] = field(default_factory=dict)
    provisioning_steps: Mapping[str, ProvisioningStep] = field(default_factory=dict)
    on_start: Callable[[Any], Awaitable[Any]] | None = None


Provide = Callable[[], WorkerParts]

_PROVIDERS: dict[str, Provide] = {}


def declare_worker_parts(plugin: str, provide: Provide) -> None:
    """Called by an extension when it loads. Idempotent: a second call for the same plugin replaces the
    first (the API loads the extensions twice)."""
    if not plugin or not isinstance(plugin, str):
        raise ValueError("a plugin's worker parts are declared under the plugin's name")
    if not callable(provide):
        raise TypeError(f"`provide` is a callable that returns WorkerParts, not {type(provide).__name__}")
    _PROVIDERS[plugin] = provide


def declared_worker_parts() -> dict[str, Provide]:
    """plugin -> its `provide`, in the order the extensions declared them."""
    return dict(_PROVIDERS)


def forget(plugin: str) -> None:
    """Drop what `plugin` declared (a test that installed an extension does it after)."""
    _PROVIDERS.pop(plugin, None)
