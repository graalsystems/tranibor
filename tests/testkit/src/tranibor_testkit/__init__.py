# SPDX-License-Identifier: Apache-2.0
"""The test kit of the core's suites (ADR 0181, round D, S83-05l).

The API's and the orchestrator's suites set their scene with fixtures (an application on a fresh database,
a project, a work item, a Temporal test server and the workers of each queue) and helpers (a scripted
stage result, a workflow started, a state waited for). A first-party plugin's tests need the same scene: a
software delivery test that moved to `plugins/software-delivery/tests` runs on the fixtures it ran on. The
kit is that scene, in a package both import:

- `tranibor_testkit.api`: the API suite's fixtures (`app`, `client`, `org`, `admin`, `project`, `pg_app`,
  `github`, `login`), which `apps/api/tests/conftest.py` re-exports;
- `tranibor_testkit.orchestrator`: the orchestrator suite's (`setup`, `temporal_env`, `worker_factory`,
  `stage_result`, `refine_result`), which `apps/orchestrator/tests/conftest.py` re-exports, and the
  interpreter's helpers (`scripted`, `start`, `wait_state`, `wait_until`, `runs`);
- `tranibor_testkit.sqlite` and `tranibor_testkit.postgres`: a database per test;
- `tranibor_testkit.workflows`: `CORE_SIMPLE`, `default-simple`'s front half on the core's gates, and
  `use_workflow`, which gives it (or any workflow) to the orchestrator's `setup` project, so a test of a
  core mechanism runs the same with or without the plugins' extensions (S83-05n);
- `tranibor_testkit.templates`: the conformance checks of a shipped template, which the core's suite holds
  every template to but the software delivery ones, and the `software-delivery` plugin's suite holds those
  to (S83-05n).
- `tranibor_testkit.knowledge_seeded`: the seeded knowledge corpus, its labels and `SeededJudge`, a fake
  judge that answers from them (S88-04, ADR 0246 §11).

A suite's `conftest.py` makes the fixtures its own with `from tranibor_testkit.api import *`. The kit is a
development dependency of the workspace, never one of the published images.
"""
