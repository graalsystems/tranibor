# 0312 — A step says which tests it could not run, its sandbox starts the services they need, and a deployment check signs in with a sealed account

- **Status**: proposed, 2026-12-17 (issue #3246 and the review of a real project's work item, 2026-12-17, stream S99)
- **Amended**: 2026-12-22 (S99-06): a browser in the catalogue, and a step declares its own services
- **Concerns**: the runner's evidence (`packages/runner/src/tranibor_runner/dod.py`: `tests_skipped`,
  `tests_not_run`); the journey map and the step panel; `ProjectConfig.sandbox.services`; `StageJobSpec.services`;
  the `k8s_job` executor's pod and the routing of the `agent_sandbox` executor; the orchestrator's
  `TRANIBOR_SANDBOX_SERVICE_IMAGES`; the software-delivery plugin's `verification` connector kind; the built-in tool
  `verification_fetch` (`apps/api/src/tranibor_api/services/verification_fetch.py`); the audit action
  `verification.credential.used`

## Context

Two steps of a real project's work item, on 2026-12-17, gave a verdict on evidence that could not hold it.

1. **The tests that prove a schema change were never run by an agent** (#3246). The work item added a database
   schema; its value lies in 66 PostgreSQL tests (constraints, triggers, a migration round trip). The implement,
   test, review and security-review steps all reported `tests_run: 43, tests_failed: 0`: the repository's unit
   tests. The sandbox has no database, the integration tests skipped themselves, and nothing in the evidence said
   so. The map read "✓ 43 tests pass" and four agents approved on that. The project's CI ran all 109 and gates the
   merge; the outcome was right because the CI exists, not because the steps knew.
   - The runner reads only "N passed" and "M failed" from the test command's output (`_parse_test_counts`); a
     "66 skipped" or "12 deselected" is dropped.
   - A step's pod has nothing but the runner, the agent and the egress gate (ADR 0146): under `agent_sandbox` it
     is the chart's `SandboxTemplate`, made before any run by the warm pool, the same for every project, refusing
     any per-run difference (`AgentSandboxExecutor.start`); under `k8s_job` it is built per run in Python
     (`KubernetesJobExecutor._job`). A project's CI declares a Postgres sidecar in its own Tekton; Tranibor has no
     equivalent.
2. **The deployment check could not sign in.** The step that checks the app on dev read nothing behind the app's
   sign-in, reported the page "not observed" and fell back on the image tag. Nothing gives a step an account on the
   application it verifies:
   - a connector's secret is sealed in `org_secrets` (ADR 0058) and used by the platform, never handed to a pod
     (the broker, ADR 0034); a lent subscription is the one secret that reaches a run, into the runner's container
     only (ADR 0297);
   - the agent's container holds no credential of the run, a tested invariant (ADR 0146 §7);
   - `web_fetch` (ADR 0070) reads the web through the API, without any credential, and refuses private addresses.

## Decision

### 1. A step says how many tests it could not run, and the map shows it as partial

- The runner reads, from the output of the project's declared test command, the tests the command found and did
  not execute: pytest's and jest's "N skipped", unittest's `skipped=N`, go's `--- SKIP`, JUnit's `Skipped: N`
  (the last summary), and pytest's "N deselected". Jest's and vitest's lines of suites and files are not tests.
- The step's evidence carries them as two measured facts beside `tests_run` and `tests_failed`: `tests_skipped`
  (what the test runner calls skipped) and `tests_not_run` (skipped plus deselected). They are absent when the
  output names none: a step that ran its whole suite says nothing more than before. A scope of several
  repositories sums them, as it sums the others (ADR 0275 §3).
- A skipped test fails nothing: `tests_passed` is unchanged and no gate reads the new facts in this decision. The
  journey map says "◐ 43 run, 66 not runnable here" instead of "✓ 43 tests pass", an approving verdict on such a
  step says "✓ approved, 66 tests not run here", and the step panel and the evidence panel show the count.

### 2. A project declares the services its steps need, and the sandbox starts them beside the step

- A project declares them in its configuration: `sandbox.services: ["postgres:16"]`, a name of the platform's
  catalogue and a major version (at most four). The catalogue holds what the platform knows how to run safely
  next to a step; it starts with `postgres` (versions 13 to 18). A name outside it is refused when the
  configuration is saved.
- **The deployment decides which services it offers**, and where their images come from:
  `TRANIBOR_SANDBOX_SERVICE_IMAGES` (chart `orchestrator.runner.sandboxServices.images`) maps a catalogue name to
  the repository its pod pulls, the deployment's registry proxy (`harbor.example/dockerhub/library/postgres`); the
  tag is the declared version, never `latest`. A service the deployment does not offer is not started, the step
  runs without it and the orchestrator logs it; the step's evidence then says what did not run (§1).
- **A service is a native sidecar of the step's pod** (an init container with `restartPolicy: Always`), started
  after the egress gate and before the runner, and ready when its startup probe says so (`pg_isready`). It holds
  nothing of the run: no token, no secret, no workspace. It runs as its image's non-root user with all
  capabilities dropped, no privilege escalation, the default seccomp profile, a read-only root filesystem and
  `emptyDir` volumes for what it writes; its requests equal its limits (`sandboxServices.cpu`, `.memory`, default
  `500m` and `512Mi`). It listens on the pod's loopback only (`listen_addresses=127.0.0.1`), so it trusts
  connections without a password: nothing outside the pod reaches it, and there is no password to keep.
- **The step reads where it is** through plain variables added to the runner's environment, which the agent and
  the checks inherit: `TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5432/postgres` and the libpq variables
  `PGHOST`, `PGPORT`, `PGUSER`, `PGDATABASE`. A repository's integration tests read `TEST_DATABASE_URL`, as its
  CI's do.
- **Only an executor that builds the pod per run starts them.** `k8s_job` does. The `agent_sandbox` warm pool's
  pod is made before the run and cannot gain a container, so a run with services goes to the deployment's custom
  image executor, as a run with another image or a hosted agent's container already does
  (`runner.customImageExecutor`, `RoutingExecutor`); `agent_sandbox` alone refuses such a run, saying why. A
  deployment offers services only with that executor configured.

### 3. A project's deployment check signs in with a sealed verification account

- **A project declares the account as a connector** of the kind `verification`, type `http`, from the
  software-delivery plugin. Its configuration names the application (`base_url`), how to sign in (`auth`:
  `bearer`, `basic` with a `username`, or `header` with a `header` name) and the roles of the steps that may use
  it (`roles`, default `[verify_prod]`). Its secret (`secret`: the token or the password) is typed once through
  the existing write-only routes (`PUT /projects/{id}/connectors/verification/secrets/secret`), sealed in
  `org_secrets` under `project/<slug>/verification/secret` and never returned (ADR 0058); its writes are audited
  as `connector.secret.set` and `.clear`. No new vault and no new route: the deployment's Infisical is not used.
- **Only that project's verification step can use it, through one built-in tool**, `verification_fetch`, offered
  to a run of the project whose stage role is in the connector's `roles` and to no other: another role, another
  project, a run of a project without the connector does not see the tool, and its call answers 404 as an unknown
  tool does.
- **The platform makes the request; the pod never holds the secret.** As `web_fetch` does, the API sends the
  request (GET or HEAD), adding the account's `Authorization` or header itself. The URL must be under `base_url`
  (same scheme, host and port, a path below its path, no user-info): an agent cannot send the account to another
  host. Redirects are not followed; their `location` is returned. The host is the one a person with
  `connector:write` typed, so a private address is allowed, unlike `web_fetch`.
- **Every use is audited**: one `verification.credential.used` line in the audit log per call (the run, its role,
  the method, the URL, the answer's status, never a value), beside the run's `tranibor.tool.called` event.
- **The value never appears in what a run keeps.** The answer handed back is text, bounded like any tool result,
  with the response's `set-cookie` and `authorization` headers dropped and every occurrence of the secret (as
  typed, Base64-encoded with the user name for `basic`, and URL-encoded) replaced by `[REDACTED]` before it reaches
  the run's transcript, its events or its artifacts; the API's own logs already mask every value the store opens
  (`remember_secret`).
- **The request leaves from the API's network, directly.** The organisation's outbound proxy (ADR 0087) lists
  the web tools it applies to, and this one is not among them: the application is the project's own, often on
  an internal address the proxy does not reach. The API's egress must reach it.
- The connector's setup procedure (`connector.verification.http`, ADR 0067) says how a project adds one: it is
  shown in the console beside the form, and rendered in `docs/procedures/`.

## Consequences

- A step's evidence no longer reads as the whole suite when it is not: the reviewers and the person reading the
  map see "66 not runnable here", and a project that declares a database gets one in the steps that need it.
- The project's CI stays the gate for what the sandbox cannot run; this decision makes the gap visible, it does
  not close it for a service outside the catalogue.
- `ProjectConfig` gains `sandbox` (`contract-change`, S99-03). `StageJobSpec` gains `services` (the core's
  domain, not a contract). The facts are named facts in the open `evidence.facts`: no contract changes for them.
- A step with services runs on `k8s_job`: no warm pod, a cold start plus the database's start (a few seconds).
- A deployment that offers services admits the catalogue's images through its registry proxy; the sidecar passes
  the platform's admission rules (`tranibor-pod-security`, `forbid-latest-tag`) by construction, which the tests
  check on the rendered pod. Running it on a real cluster (gVisor included) is not proven by those tests.
- The verification account's request leaves from the API: the API's network must reach the application (on a
  cluster whose API cannot, the tool answers the connection error, and nothing else).

## Alternatives discarded

- **A sidecar in the chart's `SandboxTemplate`**: every pod of the warm pool, for every project, would carry a
  database, started before any run asked for one. Refused.
- **Any image a project names as a service**: the sidecar's user, port, probe and variables are known only for
  what the platform catalogues, and a project would choose what its namespace admits. Refused.
- **The verification account as a variable of the agent's container**: ADR 0146 §7 forbids any credential there,
  and the agent's transcript would carry what it echoes. Refused. **In the runner's container, as a lent
  subscription**: the runner would have to serve the request and scrub it, for one step's reads; the API already
  holds the sealed value and makes `web_fetch`'s requests. Refused.
- **Through the broker, as an organisation's MCP server**: the account is a project's, used by one role; the
  broker's selections and policies are an organisation's. Refused.

## Amendment (2026-12-22, S99-06): a browser in the catalogue, and a step declares its own services

A real project asked for what a person gets from an assistant that drives a browser: a step that serves the
front end it changed, opens it at a desktop and a phone width, in light and dark, looks at the captures and says
what is wrong. The runner's image has no browser and no library one needs (`libnss3` and the rest), it runs
without root, and its network opens only the package registries: the browser's own download is refused. A
browser in the runner's image would weigh on every step of every project, for the few that look at a page.

- **The catalogue gains `playwright`**: a headless Chromium (Playwright's `chromium_headless_shell`) from
  Playwright's own image (`mcr.microsoft.com/playwright`, tag `v<release>-noble`), which carries the browser,
  its libraries and its fonts. A project or a step declares `playwright:<release>`, Playwright 1.50 or later
  (`playwright:1.66.1`). Only the browser runs: the image's Node and its other browsers are never started.
- **The step drives it over the Chrome DevTools Protocol**, on the pod's loopback (`--remote-debugging-address=
  127.0.0.1`, port 9222), told by `BROWSER_CDP_URL=http://127.0.0.1:9222`. Any client reaches it whatever its
  own version (Playwright's `chromium.connect_over_cdp`, Puppeteer, plain CDP): the step installs the client
  from the package registry it already reaches, without the browser's download. The page the step serves on the
  loopback is reachable from the browser, as the pod's containers share it.
- **It runs as the other services do**: Playwright's `pwuser` (1001), read-only root, every capability dropped,
  no privilege escalation, `/tmp` its only writable place (an `emptyDir`; `HOME` points there). Chromium's own
  sandbox needs namespaces such a container does not get, so it runs with `--no-sandbox`: the pod is its sandbox.
  `/dev/shm` is 64 MiB in a pod, so it runs with `--disable-dev-shm-usage`. Ready when its port answers.
- **Its network is the pod's**: the egress gate and the pod's NetworkPolicy refuse any direct connection out
  before any container starts (ADR 0184), and the browser has no proxy setting and no run token to present to
  the egress proxy, so it reaches the loopback and what the policy already lets the pod reach, nothing more.
- **Its resources are its own**: `1` CPU and `1536Mi`, requests equal limits. The deployment's
  `sandboxServices.cpu`/`.memory` size a database; a catalogue entry may carry its own, which win.
- **A step declares services for itself**: `services: ["playwright:1.66.1"]` on an agent actor of a workflow
  (`AgentActor.services`, same names and versions as `sandbox.services`, at most four, one version per
  service). The run's pod starts its project's services and its step's; a service both declare runs once, at
  the step's version. A step without `services:` is unchanged, and so is its project's other steps: they keep
  the warm pool. The interpreter hands the step's services to `start_run` only when the workflow declares some,
  so a recorded history's activity input does not change.
- The deployment still decides: `sandboxServices.images.playwright` names its mirror of
  `mcr.microsoft.com/playwright`; without it, nothing is started and the step runs without a browser.

What this proves and does not: the rendered pod passes the platform's admission rules; Playwright's image,
started with the sidecar's command under the pod's constraints in Docker (non-root, read-only, no capability, no
network), is driven from a second container that shares its network namespace: a page served on the loopback
is captured at 390 px, its console errors and its overflow are read, and the outside is unreachable
(`packages/adapters/tests/test_sandbox_browser_container.py`, with the image present). A real cluster, gVisor and
the egress gate around it are not proven by these tests.

## Amendment (2026-12-23, S99-05): the verdict waits for the change request's CI

A step that ends `done` with `tests_not_run`, in a workflow that holds `ci_green` on one of its transitions, is
asked `ci_green` for itself before its verdict counts. It is the same gate, read through the same provider and
activity, with the same verdict journal: no new gate, no workflow to change.

- **Green** lets the step's verdict count. **Red** refuses it like any guarantee of the step (`on_fail`, then
  its escalation), and the next attempt is handed the refusal. The map says "waiting for CI", "CI green" or "CI
  red" beside the tests not run; the count stays, since green does not prove those tests ran in the CI.
- **Only the project's own checks answer**: the verdicts the platform posts on the pull request
  (`tranibor/…`) are left out, so a project with no CI is not read as green.
- **What cannot be read leaves the verdict partial, and never blocks**: no pull request yet (the shipped
  templates test before they open one), a merged one, no check of the project's CI within one hour, or no answer
  within the `timeout_hours` of the workflow's `ci_green` transition (24 hours without one). The step then reads
  "◐ N run, M not runnable here", as before, and the merge's own gates still hold.
- Nothing changes for a step whose every test ran, a step that fails anyway, a step that declares `ci_green`
  itself, or a workflow with no `ci_green`.

Limits: the CI is read on the pull request's head when it is the branch's, as for the merge; a CI that has
registered only some of its checks, all green, reads green. The merge's own `ci_green` leaves the platform's
checks out too since the amendment of 2026-12-24 to
[ADR 0171](0171-what-is-merged-is-what-was-judged.md).

## Not decided here

- Opening the change request earlier so that a test step run before it has a CI to read.
- A sign-in through a browser flow or an OpenID Connect grant; more than one account per project; other catalogue
  services (Redis, a message broker).

## Amendment (2027-01-02, S99-03, S99-06): a run on its person's subscription is told where its services are

The first step that declared a browser on a real cluster ran on the subscription its person had lent. Its pod
started the browser, the runner held `BROWSER_CDP_URL`, and the agent read it empty: the vendor's CLI of a
subscription run starts from a short list of the runner's variables (ADR 0264 §4-5), and the services' were not on
it. The same held for a declared database. That list gains the catalogue's variables
(`tranibor_core.sandbox_services.service_variables`), each only at the exact value the catalogue gives it: fixed
addresses on the pod's loopback, with no secret, that steer the CLI nowhere. The same name with another value is
left out. That run also showed the sidecar start under gVisor and answer its probe; a page captured there by an
agent is not proven yet.
