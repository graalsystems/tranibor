# Developing on Tranibor

## Three levels, from the lightest to the closest to production

| Level | Command | What you get | What you need |
| :-- | :-- | :-- | :-- |
| demonstration | `make demo` | the whole chain in memory, one ticket to production | nothing |
| local install | `docker compose up` | the whole platform from the release's images (`up --build`: from your working copy), a demo project, real agents with a key in `.env` — see [getting started](getting-started.md) | Docker |
| local services | `make api` and `pnpm -C apps/web dev` | the API and the front end from your working copy, on fakes: the API records the workflows it would start and runs none of them | uv, Node |
| cluster | `make dev-up` | kind + Tekton + Argo + Tilt, hot reload | kind, kubectl, helm, tilt |
| bench | `make demo-up`, `make demo-images`, `make demo-seed` | real agents on a one-node kind, all dependencies embedded | Docker, kind, helm, an agent credential |

## Demonstration (no dependency)

```bash
make demo
```

A ticket enters, a simulated agent frames it, a human approves, the agent implements, gates
verify, the PR opens and is merged. The output shows the comment written to the ticket,
costs per stage and the finding turned into a linked ticket.

### The API alone, where a decision advances the item (ADR 0212)

`make demo` is a script: it serves no HTTP. To show the console or the API with a work item that moves
when a person decides, with no worker, no Temporal server and no database server, opt in to the inline
worker:

```bash
TRANIBOR_FAKES=1 TRANIBOR_DEMO_INLINE_WORKER=1 uv run uvicorn tranibor_api.main:app --port 8000
```

The API then starts Temporal's in-memory test server and the orchestrator's workers in its own process.
A work item created through the API runs its workflow with the simulated agent up to its human gate;
`POST /api/v1/work-items/{id}/decisions` (or the console's button) moves it on. Limits, all deliberate:
nothing survives a restart; timers and SLAs run in real time; the agent always answers "done" with
placeholders; the first start downloads Temporal's test server (cached afterwards). The mode is refused
unless `TRANIBOR_FAKES` is on and `TRANIBOR_ENV` is `dev` (the default) or `test`, and it is never on
unless asked. For a scripted story (a finding, a refused gate) use `make demo`.

To show a governed write to a "business system" in the same demonstration, add `TRANIBOR_DEMO_MCP_TOOLS=<file>`: the
fakes' MCP server then offers the tools the file declares and records the writes it receives
([integrations](integrations.md#a-demonstration-mcp-server), ADR 0213).

To use a plugin that brings a server (ServiceNow, say) on the same laptop, add
`TRANIBOR_DEMO_PLUGIN_SERVERS=<file>`: the API then runs that server in its own process, from the plugin's
Python package and on the fake it declares, with an optional seed
([plugins](plugins.md#on-a-laptop-a-server-in-the-apis-process), ADR 0218). It is refused unless the fakes are on
and `TRANIBOR_ENV` is `dev` or `test`.

A SQLite database named by `TRANIBOR_DATABASE_URL` survives an API restart; under the fakes the object
store does not, nor does the secret store unless `TRANIBOR_SECRETS_KEKS` is set: both live in the API's
memory. After a restart the secrets typed into a connector and the files handed to a work item are gone
(type and hand them again, or delete the database file to start clean); a plugin server's own token is
minted again at its next configuration or call (#2396).

A workflow with a job step runs it in the image the step names, which must be declared in
`TRANIBOR_JOB_IMAGES` (ADR 0056); the purchasing consultation's first step names `procurement`, so add
`TRANIBOR_JOB_IMAGES='{"procurement": "<any reference>"}'` (the fakes pull no image; `compose.yaml` declares it).
Without it the work item stops at once, "Stopped by an error", with the message "unknown job image
procurement".

### A past for the demonstration: importing a history (ADR 0216)

A demonstration is more convincing on a project that looks lived in: work items that went through their
states, runs with their tokens and cost, decisions people took. Nothing in the API writes a past, so
a document declares it and the API takes it in, on any instance, deployed or local, without touching
its database. Start the API with `TRANIBOR_DEMO_HISTORY_IMPORT=1` (it is off unless asked and **refused
when `TRANIBOR_ENV` is `staging` or `prod`**: the API does not even start there with it on), sign in as
the organisation administrator, and:

```bash
tranibor demo import acme/billing history.yaml      # or: POST /api/v1/projects/{id}/demo-history
```

```yaml
schema: tranibor/DemoHistory/v1
prices:                              # USD per million tokens; a run without `cost_usd` is costed with it
  anthropic/claude-sonnet-5: { input_usd_per_mtok: 3.0, output_usd_per_mtok: 15.0, cached_input_usd_per_mtok: 0.3 }
work_items:
  - id: inv-142                      # the external id: re-importing the same document changes nothing
    title: Credit notes are not deducted from the invoice total
    size: M
    created_by: admin@northwind.dev  # members of the organisation only
    created_at: 2026-11-02T09:00:00Z
    history:                         # states of the project's workflow, oldest first; the last is the current one
      - { state: inbox, at: 2026-11-02T09:00:00Z }
      - { state: in_progress, at: 2026-11-02T10:30:00Z }
      - { state: deployed_prod, at: 2026-11-03T08:00:00Z }
    runs:
      - id: implement-1
        stage: implement
        status: succeeded
        started_at: 2026-11-02T10:31:00Z
        duration_s: 3600
        model: anthropic/claude-sonnet-5
        tokens: { input: 412000, output: 18500, cached: 300000 }
        summary: Credit notes are subtracted before the VAT is computed.
        outputs: { allowed_paths: ["src/invoices/**"] }   # what the step returned, judged as a stage result
        evidence: { tests_passed: true, tests_run: 214 }
        gates:                                           # in the run's journal, as a live step's verdicts
          - { name: output_schema, passed: true }
          - { name: tests_green, passed: true }
    decisions:
      - { id: spec-ok, kind: approval, summary: "Approve the specification?", at: 2026-11-02T10:25:00Z, by: admin@northwind.dev }
  - id: inv-150
    title: Send the overdue invoice reminders in the customer's language
    created_at: 2026-11-05T09:00:00Z
    history: [{ state: inbox, at: 2026-11-05T09:00:00Z }, { state: in_progress, at: 2026-11-05T09:30:00Z }]
    pending:                         # still waits for a person: the inbox lists it (not on an ended work item)
      { id: spec-review, kind: approval, summary: "Approve the localised reminders?", requested_at: 2026-11-05T09:40:00Z }
    actions:                         # a transition's governed action, proposed by the product; deciding it plays nothing
      - { transition: t-notify-customers, at: 2026-11-05T09:45:00Z }   # `pending`; `succeeded` names decided_by/_at
```

The contract is `packages/contracts/schemas/demo-history.schema.json`. The whole document is checked before
anything is written: a state the workflow does not declare, a person who is not a member, an agent the
registry does not hold, a model with no declared price or an id used twice is a 422 naming it. Each work
item is written through the builders a live ticket uses. A second import of the same document finds every
row and writes nothing; an id that already holds other content is a 409.

What it writes is **marked as imported demonstration data**, never as measured: `imported` on the work
items, runs, findings and cost lines (visible in the API), `imported_usd` in every cost report, and no
budget, no agent metric (runs, success rate, cost, the agent's daily and monthly spend) and no Prometheus
gauge (runs, start delay, cost, today's cost, lead time, first-pass rate) and no project card's month cost
counts an imported line, and the cost CSV export has an `imported_usd` column; the DORA measures read deployments and releases, which an import never writes. The console
shows an **Imported** badge on every imported work item, run, finding and inbox request. Each import is
audited as `demo_history.import`. Imported work items are not run by any workflow (no interpreter): they
are history, their key is `demo:<id>`, and they take no action (`pause`, `mark_agent_ready`... answer 409,
so no interpreter is ever started for one).

A `pending` request waits in the inbox like a live one, and an approver decides it from the inbox or the
ticket's page through the usual decision route. Deciding it **records the decision, audited with
`imported: true`, and closes the request; nothing else happens**: no workflow runs the work item, so the
decision is passed to none, no agent runs, nothing is written outside the platform, and the work item stays
in its state. To start over, remove what the imports wrote and import again:

```bash
tranibor demo remove acme/billing                   # or: DELETE /api/v1/projects/{id}/demo-history
```

The removal deletes the rows marked imported in that project (work items with their runs, requests,
decisions and events; findings; cost lines) and nothing else, behind the same gate as the import, and is
audited as `demo_history.delete` with the counts.

## Local services

For front-end and API work, without Docker:

```bash
make api                                 # API on :8000, TRANIBOR_FAKES=1
make dev-seed                            # organisation, project, 10 tickets, one batch
pnpm -C apps/web dev                     # front on :3000
```

`make api` always sets `TRANIBOR_FAKES=1`: its Temporal is an in-memory recorder
(`FakeTemporal`), its database is SQLite in `./choregos.db` unless `TRANIBOR_DATABASE_URL` says
otherwise, and its connectors are simulated. Starting a work item records the workflow and runs
nothing: no worker can see it, even one connected to a real Temporal (#441).

For the real API, workers and Temporal, use the [local install](getting-started.md):
`docker compose up --build` at the root of the repository builds them from your working copy (plain `docker compose up` pulls the release's images, and builds only those the registry does not have).
`make compose-up` (`dev/compose.yaml`) starts only the dependencies — Postgres, Temporal, LiteLLM,
Keycloak, Ecphoria — for whoever runs the API and the workers against them by hand; `make api` does
not.

A port already taken (a Postgres on 5432, a Keycloak on 8080) is overridden rather than edited in
the compose file: `TRANIBOR_PORT_{POSTGRES,TEMPORAL,TEMPORAL_UI,LITELLM,KEYCLOAK,MINIO,MINIO_CONSOLE,ECPHORIA}`
for the stack, `TRANIBOR_PORT` for the API, `PORT` for the console.

```bash
TRANIBOR_PORT_POSTGRES=15432 TRANIBOR_PORT_KEYCLOAK=18080 docker compose -f dev/compose.yaml up -d
TRANIBOR_FAKES=1 uv run uvicorn tranibor_api.main:app --port 8001
PORT=3001 pnpm -C apps/web dev
```

The Ecphoria image is pulled from `ghcr.io/graalsystems/ecphoria`. The packages on GHCR are
public: no login is needed.

Development accounts (Keycloak, realm `choregos`): `augustin` / `choregos` (owner),
`marie` / `choregos` (release captain). Locally, `/auth/login?as=<email>` opens a session
without the IdP — **only** when `TRANIBOR_DEV_LOGIN_ENABLED=true` (the chart sets it through
`global.devLogin.enabled`, in `values/local.yaml` only), and `TRANIBOR_DEV_ADMIN_EMAILS`
names who becomes `org_admin`; everyone else is `contributor`. The API refuses development
login in `staging` and `prod`. The front shows the development form when
`NEXT_PUBLIC_DEV_LOGIN=true`.

## An MCP gateway in the local install (ADR 0105)

To try the organisation's MCP gateway (ADR 0105) without a real one, add the profile:

```bash
docker compose --profile mcp-gateway up
```

It starts the demo fakes server (`demo-fakes`) and a fake MCP gateway (`mcp-gateway`) in front of it.
Neither publishes a port on the host; the API reaches the gateway by name (the compose lists
`mcp-gateway` in `TRANIBOR_MCP_GATEWAY_INTERNAL_HOSTS`). Without the profile, `docker compose up` is
unchanged.

In the console, signed in as an administrator:

1. Connectors, MCP servers, tab MCP gateway: endpoint `http://mcp-gateway:8091/{server}/mcp`, bearer token
   `local-gateway-only`, allow the host `mcp-gateway`.
2. Connectors: add a connector of type "MCP server through the organisation's MCP gateway", server
   `supplier` (also `mdm`, `shipping`, `access_control`), then Discover.

The upstream token (`local-upstream-only`) lives only in the gateway container: it never enters
Tranibor, which holds the gateway credential alone.

For `jwt_assertion`, set `TRANIBOR_FAKE_GATEWAY_AUTH=jwt_assertion`,
`TRANIBOR_FAKE_GATEWAY_JWKS_URL=http://api:8000/api/v1/orgs/demo/mcp-gateway/jwks.json` and
`TRANIBOR_FAKE_GATEWAY_ISSUER=http://localhost:3000/api/v1/orgs/demo/mcp-gateway` on `mcp-gateway`
(the issuer stays the public URL, which the gateway container cannot fetch: hence the explicit JWKS
URL on the internal network).

## Development cluster

```bash
make dev-up      # kind + dependencies + Tilt
make dev-seed
make dev-down    # destroy everything, volumes included
```

Tilt hot-reloads the API, the front, the workers, the runner and the sidecar, and exposes
three buttons: *seed*, *offline demo*, *tests*.

## Where a test run writes (shared machines)

Every test gets a `tmp_path` under pytest's base directory, `/tmp/pytest-of-<user>/` by default, and
pytest keeps the last runs there. On a workstation whose `/tmp` is a small tmpfs, shared by several
sessions, a few runs of the suite filled it and every process writing to `/tmp` then failed with
`ENOSPC` (#2798). The suite now removes what it creates: `pyproject.toml` sets
`tmp_path_retention_policy = "failed"` and `tmp_path_retention_count = 1` (only the failures of the
last run are kept), and the root `conftest.py` removes the runner's git directory after each test and
writes the neutral git configuration once per session.

On a shared machine, still point the run at a disk, and remove the directory when you are done:

```bash
mkdir -p ~/pytest-tmp
uv run pytest -q --basetemp=$HOME/pytest-tmp/run1      # pytest's own directories
TMPDIR=$HOME/pytest-tmp uv run pytest -q               # also what `tempfile` and `git` write
rm -rf ~/pytest-tmp/run1
```

`--basetemp` must have an existing parent, and pytest **empties** it at the start of a run: never name
a directory that holds something else. `TMPDIR` is read by `tempfile` (and so by the code under test
that calls `tempfile.mkdtemp`), which `--basetemp` does not cover. `du -sh <basetemp>/* | sort -h | tail`
names the tests that write the large trees (run with `-o tmp_path_retention_policy=all` to keep them).

## Tests that touch the real world

Two families, outside the default suite. They are **skipped** when what they need is
missing — a test that does not run proves nothing, and saying so beats a green dot that
checked nothing.

### `tests/cluster` — what is only true on a real Kubernetes

```bash
make cluster-up                            # kind + Calico
make cluster-gvisor                        # runsc in the runners node, RuntimeClass gvisor (S41-17)
make test-cluster                          # egress, Postgres restore, manifests, node loss
make cluster-down
```

If another cluster holds ports 8080, 3000, 8000 or 8088, use
`make cluster-up KIND_CONFIG=dev/kind-no-ports.yaml` (S41-24).

The CNI must **enforce** NetworkPolicies. Neither kindnet nor Docker Desktop do: they accept
the policy and let traffic through. That is why `make cluster-up` installs Calico, and why
the first test of the suite checks this before anything else. `TRANIBOR_CLUSTER_CONTEXT`
selects the kube context (default `kind-choregos`).

### `tests/live` — adapters against the real services

```bash
TRANIBOR_LIVE_GITLAB_TOKEN=… TRANIBOR_LIVE_GITLAB_PROJECT=group/project \
TRANIBOR_LIVE_ECPHORIA_URL=http://127.0.0.1:8432 TRANIBOR_LIVE_ECPHORIA_TOKEN=… \
TRANIBOR_LIVE_LITELLM_URL=http://127.0.0.1:4000 TRANIBOR_LIVE_LITELLM_KEY=sk-… \
make test-live
```

`tests/live/test_injection_classifier_live.py` needs an LLM Guard API running its `PromptInjection`
scanner (`TRANIBOR_LIVE_INJECTION_CLASSIFIER_URL`, `TRANIBOR_LIVE_INJECTION_CLASSIFIER_TOKEN`; the
service's configuration is in `docs/security.md`, "Measured against a real LLM Guard"), and
`tools/measure_injection_detectors.py` measures the detectors against the same service.

No credential lives in the repository. These tests write for real: give them a sandbox
project, not one that matters. For LiteLLM a local proxy is enough:

```bash
docker run -d --name litellm -p 4000:4000 -v $(pwd)/dev/litellm.yaml:/app/config.yaml:ro \
  -e LITELLM_MASTER_KEY=sk-tranibor-dev -e DATABASE_URL=postgresql://… \
  ghcr.io/berriai/litellm:main-stable --config /app/config.yaml --port 4000
```

**The database is mandatory**: without it LiteLLM cannot mint virtual keys, so no run
starts.

#### Every night, against a real model

`.github/workflows/live-model.yml` runs `tests/live/test_litellm_live.py` every night at 03:30 UTC
(and on `gh workflow run live-model.yml`) against the chart's LiteLLM in front of a **real
model**: `tests/live/model/compose.yaml` starts it with PostgreSQL, the chart's guard and span
callback, and both aliases the suite calls (`platform/standard`, `platform/cheap`) routed to
**Claude Haiku 5.5** (`anthropic/claude-haiku-5-5`), the cheapest current Claude model. It proves
what no fake can: a virtual key is minted, scoped to its models, billed at the gateway from the
provider's real usage, refused once its budget is spent and dead once revoked, and the Anthropic
format (`/v1/messages`) answers on the same alias.

The key is the repository secret `ANTHROPIC_API_KEY`, from a dedicated Anthropic workspace with a
monthly spend cap; it is in the environment of the one step that starts LiteLLM, never in the
tests' (they hold the gateway's local master key). The run bounds its own spend: Haiku, a
1,024-token cap on any call that sets none, no retry, at most eleven calls to the model; a night
costs well under one cent. It never runs on a pull request, only on `graalsystems/tranibor` from
`main`, and a failed night opens the `nightly` issue. `tests/ci/test_live_model_job.py` holds
these properties. The same stack by hand:

```bash
ANTHROPIC_API_KEY=… docker compose -p livemodel -f tests/live/model/compose.yaml up -d --wait
TRANIBOR_LIVE_LITELLM_URL=http://127.0.0.1:14420 TRANIBOR_LIVE_LITELLM_KEY=sk-local-live-model-only \
  uv run pytest tests/live/test_litellm_live.py -m live
docker compose -p livemodel -f tests/live/model/compose.yaml down -v
```

The other live tests (GitLab, Jira, Ecphoria, ACA, Rovo, the realtime model) run in the `live` job
of `nightly.yml`, each skipped until its secrets exist.

### Row-level security on a real PostgreSQL

`apps/api/tests/test_rls_postgres.py` and `test_events_postgres.py` only run against
PostgreSQL — SQLite has no RLS, and that is how the policy stayed fail-open for a week
without a test noticing. CI starts a PostgreSQL service; locally:

```bash
docker run -d --name tranibor-test-pg -p 55433:5432 \
  -e POSTGRES_USER=tranibor -e POSTGRES_PASSWORD=tranibor -e POSTGRES_DB=tranibor_test postgres:16-alpine
TRANIBOR_TEST_DATABASE_URL=postgresql+asyncpg://tranibor:tranibor@127.0.0.1:55433/tranibor_test \
  uv run pytest apps/api/tests/test_rls_postgres.py apps/api/tests/test_events_postgres.py -q
```

The test migrates the schema with Alembic, then drops it: do not point it at a database that
matters. It creates a non-superuser role (`choregos_app`) for the application — a superuser
ignores RLS, so testing as one would prove nothing.

#### An embedded PostgreSQL volume created before 2026-09-24

The chart now creates the application role at initdb, and the API connects with it. An older
volume lacks the role: create it by hand, then transfer the schema to it:

```bash
kubectl -n choregos exec choregos-postgresql-0 -- sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "CREATE ROLE choregos_app LOGIN PASSWORD '"'"'$POSTGRES_PASSWORD'"'"' NOSUPERUSER" \
  -c "ALTER DATABASE choregos OWNER TO choregos_app" -c "ALTER SCHEMA public OWNER TO choregos_app" \
  -c "DO \$\$ DECLARE r record; BEGIN
        FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = '"'"'public'"'"' LOOP EXECUTE format('"'"'ALTER TABLE public.%I OWNER TO choregos_app'"'"', r.tablename); END LOOP;
        FOR r IN SELECT sequencename FROM pg_sequences WHERE schemaname = '"'"'public'"'"' LOOP EXECUTE format('"'"'ALTER SEQUENCE public.%I OWNER TO choregos_app'"'"', r.sequencename); END LOOP;
        FOR r IN SELECT p.proname, pg_get_function_identity_arguments(p.oid) AS args FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = '"'"'public'"'"' LOOP EXECUTE format('"'"'ALTER FUNCTION public.%I(%s) OWNER TO choregos_app'"'"', r.proname, r.args); END LOOP;
      END \$\$"'
```

## The front without the API

```bash
NEXT_PUBLIC_API_MODE=mock pnpm -C apps/web dev
```

Consistent fixtures tell the story of a living project: a ticket in progress, a pending
approval, a batch ready to depart, a finding to triage. A second project, **People Ops**
(`people-ops`), is born from the `joiners-leavers` template: an onboarding is filed from the
workflow's `metadata.inputs`, and a joiner waits on the badge task (a form and an attestation).
The fixtures are loaded on demand and never ship in a production bundle.

No request leaves the page in demo mode: every write the mock API receives is recorded on
`window.__mockWrites` (`{ method, path, body }`), which the Playwright journeys read to check what
the API would have been sent (`apps/web/e2e/creation-inputs-and-task-form.spec.ts`).

## Writing a workflow

```bash
tranibor workflow templates                    # the shipped templates
tranibor workflow validate .tranibor/workflow.yaml
tranibor workflow show .tranibor/workflow.yaml --mermaid
```

Validation is **local and offline**: the same code as the orchestrator, so what you see is
what will apply. Errors carry a line and a column.

## Debugging a run

```bash
tranibor items list <project>
tranibor runs list <ticket-id>
tranibor runs tail <run-id>      # ACP journal, live
tranibor runs diff <run-id>      # annotated diff: out-of-scope changes are marked
```

In the front, a run's page shows its **guarantees** (each gate and its verdict), its
**evidence**, its **access card** and its journal.

## Shipping a workflow template from outside this tree

Set `TRANIBOR_WORKFLOW_TEMPLATES_DIR` to one or more directories (separated by `:`) holding
`<name>.yaml` workflows. They appear in `template_names()`, in `tranibor workflow templates`, and
can be loaded by name like the shipped ones.

A deployment template **wins over a shipped one of the same name**, which is how a shop adapts
`default-simple` without rewriting the platform. Same seam as `TRANIBOR_PLAYBOOKS_DIR`, and for
the same reason: a domain's states and transitions do not belong in this package, while budgets,
gates and memory do not change from one domain to the next.

Before this existed, the only way in was `PUT /projects/{id}/workflow` with the full YAML — no
name, no reuse, and no way for two projects to start from the same model.

## Shipping a gate from outside this tree

An extension can register a gate the same way it registers a connector. A gate that judges what the
step produced needs nothing else: `ctx.result` carries the step's outputs and `evidence.facts`.

```python
from tranibor_core.gates import GateContext, GateOutcome, gate

@gate("clean_collector", plugin="collectors")
def _clean_collector(ctx: GateContext, params: dict) -> GateOutcome:
    facts = (ctx.result.evidence.facts or {}) if ctx.result else {}
    clean = bool(facts.get("clean_collector"))
    return GateOutcome("clean_collector", clean, detail="collector clean" if clean else "finding still there")
```

A gate that reads something the step did not produce (a ticket's state, a pipeline's checks, a diff)
declares a **context provider** for it (ADR 0181, round C0): an async function the gate activity calls
before judging, whose mapping is filed in `GateContext.facts` under the provider's name. The gate says
which providers it reads (`reads=`); the activity calls each of them once per evaluation, and only when a
gate of the transition reads it. The provider gets a `ProviderRequest`: the project, work item and run
ids, the stage result, the work item's fields and documents, the declarations that read it, and the
project and database session as the worker holds them. It reads, never writes: the evaluation is called
again whenever its transition is judged again.

```python
from tranibor_core.gates import GateContext, GateOutcome, ProviderRequest, context_provider, gate

@context_provider("itsm.tickets", plugin="itsm")
async def tickets(request: ProviderRequest) -> dict:
    return {"state": await my_itsm.state_of(request.fields["ticket"])}

@gate("ticket_resolved", reads=("itsm.tickets",), plugin="itsm")
def _ticket_resolved(ctx: GateContext, params: dict) -> GateOutcome:
    found = ctx.facts.get("itsm.tickets")
    if found is None:  # the provider failed or is not installed: refuse, never assume
        return GateOutcome("ticket_resolved", False, detail="the ticket's state could not be read")
    return GateOutcome("ticket_resolved", found["state"] == "resolved", detail=f"ticket {found['state']}")
```

A provider that raises, or returns something other than a mapping, leaves no key in `facts`, and is
logged with its plugin: its gates refuse, and the transition's other gates are judged as usual. Two
providers under one name are refused when the second one loads.

The **DSL validator** decides whether a workflow can be published. It refuses, with a blocking error, a
gate this deployment cannot judge, so that a work item never reaches it: `gate.unknown` for a gate no
installed extension registers, naming the plugin when the core knows which one serves it
(`tranibor_core.gates.PLUGIN_GATES`: the software-delivery gates, which the
`software-delivery` plugin serves since round C2), and `gate.provider_missing` for a registered gate whose context
provider no extension declares, naming the gate's plugin. `packages/core/tests/test_gate_outside_the_tree.py`
and `packages/core/tests/test_gate_seam.py` prove it, and `apps/orchestrator/tests/test_gate_seam_extension.py`
installs a test plugin's extension for real and has the gate activity judge its gate on its provider's facts.

## Shipping a step effect from outside this tree

`does:` on a system transition names what the platform does when it crosses it. The core's own are
`open_pr` and `merge_pr` (they move to the `software-delivery` plugin in round C2 of ADR 0181, under the
same names). An extension registers its own when it loads:

```python
from tranibor_core.step_effects import PASSED, StepEffectRequest, step_effect

async def close_incident(request: StepEffectRequest) -> dict:
    await my_itsm.close(request.work_item_id, idempotency_key=request.key)
    return {"detail": "incident closed"}

def register_extension() -> None:
    step_effect("close_incident", gesture="closes the incident", when=PASSED, plugin="itsm",
                execute=close_incident, needs=("tracker",))
```

`step_effect` also declares the name in the contract's open list (`tranibor_contracts.STEP_EFFECTS`), so
a workflow that says `does: close_incident` validates; where the extension is not installed, it is
refused at publication (`unknown step effect`). `when` is `entered` (when the transition is taken, before
its gates are judged) or `passed` (once every gate has passed). The gesture is what the process view
says ("the platform, which closes the incident"), and `needs` is what a workflow naming it requires of
its project.

The interpreter never reads this registry: for any effect other than the core's two, it calls the
`run_step_effect` activity at both moments, and that activity, in the worker that loaded the extensions,
runs the effect at its moment. Its answers are in the history, which therefore replays without the
extension; and the interpreter reads its stored workflow with the `stored` context
(`tranibor_contracts.open_lists.STORED`), so a running work item whose plugin was removed keeps parsing,
and its effect is refused when reached, naming it. A failure of `execute` refuses the crossing like a
blocking gate (`does:<name>`): the transition's `on_fail` applies. `execute` must be idempotent: the
activity is retried, and `request.key` is stable for one crossing.
`apps/orchestrator/tests/test_step_effect_extension.py` installs a test plugin's extension and has the
real interpreter play its effect; its history is `tests/replay/histories/wi-step-effect-S83-02c.json`.

## Serving an extension's own Prometheus series

Its Prometheus series: `tranibor_api.metric_series.declare_series(plugin, names, refresh)`, where the async
`refresh(project_slugs)` returns the metric families of `names`, computed with the snapshot and served on
`/metrics`. A name the core emits or another plugin declared is refused
(`apps/api/tests/test_emitted_metrics.py`).

## Shipping durable code from outside this tree

A trade whose work outlives a request (an incident that waits for its window, a review that runs for a week)
needs Temporal workflows and activities of its own. An extension declares them through the **worker seam**
(ADR 0181, round D), and the orchestrator's workers carry them beside the core's:

```python
from tranibor_core.worker_parts import WorkerParts, declare_worker_parts

def provide() -> WorkerParts:
    from my_itsm.durable import IncidentClock, page_on_call   # only the worker imports it

    return WorkerParts(workflows=[IncidentClock], activities=[page_on_call],
                       queues={"page_on_call": "tracker"})

def register_extension() -> None:
    declare_worker_parts("itsm", provide)
```

Only the worker calls `provide` (and the test and replay tools that stand for it:
`tranibor_orchestrator.extension_parts.all_workflows()` and `all_activities()`), so the API, which loads
the same extensions, never imports the extension's Temporal code. Workflows run on `orchestrator`; an
activity runs there too, and on the specialised queue `queues` names for it (`executor`, `tracker`,
`memory`), where `execute_on_its_queue` schedules it. The names are the history's
(`@workflow.defn(name=...)`, `@activity.defn(name=...)`): a name the core or another extension already
registers stops the worker, naming both owners. `on_start` is called with the Temporal client each time a
worker of `orchestrator` starts, for what an upgrade must do to the extension's running workflows: write it
so that a second call does nothing; a failure is logged and stops nobody. Two rules: the entry point imports no Temporal code
(the worker's modules load the extensions when they are imported, so importing them back is a circular
import), and a workflow module imports the orchestrator's helpers inside
`workflow.unsafe.imports_passed_through()`, as the core's workflows do.
`apps/orchestrator/tests/test_worker_seam.py` installs a test plugin's extension and runs its workflow on
the test server, its activity on its queue.

## Adding a connector kind to every project from an extension

A connector type an extension registers (`tranibor_adapters.register(kind, type, spec, plugin=)`) is built
on demand. A kind the platform builds once per project and hands to every activity, beside the tracker,
the runtime, the memory, the gateway and the notifier, is an **adapter slot** (ADR 0181, round D): the
`software-delivery` plugin declares `ci` and `cd` so.

```python
from tranibor_adapters import declare_adapter_slot

def register_extension() -> None:
    declare_adapter_slot("cmdb", plugin="itsm", default_type="servicenow", fake=FakeCmdb)
```

Every `AdapterSet` then holds a `cmdb` adapter, built from the project's connector of that kind
(`default_type` when it declares none, `fake` under `TRANIBOR_FAKES=1` and in `AdapterSet.fakes()`), read
as `adapters.slot("cmdb")` or `adapters.cmdb`. A slot of the core's set, or another plugin's, is refused;
`deployment_fields` names the configuration fields only the deployment sets (refused on a connector, as
the runtime's `kubernetes` is). Where no installed extension declares the slot, reading it is an
`AttributeError` that names the plugin, when the core knows which one (`CONNECTOR_KINDS.plugin_of`).

A template's provisioning may name steps the extension runs: `WorkerParts(provisioning_steps={name:
ProvisioningStep(run, remediation)})`, dispatched by the core's `run_provision_step` (the
`software-delivery` plugin's `gitops.write_project_manifests` and `argocd.wait_synced`). A step the core
runs cannot be taken over; a step no installed extension runs is skipped, saying so. The fakes' process
(`python -m tranibor_adapters.fakes.server`) serves the demonstration desks extensions declare with
`tranibor_adapters.fakes.hr.declare_demo_desk`. `plugins/software-delivery/tests/test_connectors.py` and
`apps/orchestrator/tests/test_worker_seam.py` prove them.

A slot also says what the console calls it (`title`, `family`) and whether it is the project's
**workspace** (`workspace=True`: where a step reads and writes files, the `software-delivery` plugin's `scm`;
a workflow that needs it needs a repository) or only makes sense for a project with one
(`needs_workspace=True`: its `ci` and `cd`). An activity the interpreter calls by name after every step and
that an extension owns has a core **stand-in** under the same name, registered only where no extension
provides it (`tranibor_orchestrator.activities.stand_ins`: `collect_run_artifacts` files no diff where no
source control is installed).

Two seams of the API complete it. `extensions.declare_readiness_item(name, function, plugin=)` adds an
item to a project's readiness, `function(facts) -> list[ReadinessItem]`, evaluated after the connectors'
items (the `software-delivery` plugin's repository and test command). `extensions.declare_inbound_hook(
event_type, hook, plugin=)` runs `hook(session, project, item, event)` once a webhook delivered an event of
that type to its work item, and records the outcome it returns.
`apps/api/tests/test_readiness_and_inbound_seams.py` proves both.

`extensions.declare_audit_destinations(provider)` ships the audit log to destinations the extension keeps
([ADR 0360](adr/0360-an-extension-may-ship-the-audit-log-to-several-destinations-and-the-retention-waits-for-each.md)):
`await provider(session)` answers the `audit_export.destinations.Destination`s that exist now, each with a stable
`key`, an async `open` that returns a `Sink`, and a `fingerprint` that changes whenever `open` or the filter would
do something else. The core keeps the cursors, the order and the retries, and calls `report` with what came of
each delivery. `AUDIT_EXPORT_FEATURES` says whether the core has it.
`apps/api/tests/test_audit_destinations.py` proves it.

`extensions.declare_notice_kind(NoticeKind(name, title, line))`, once at load, then
`await administrator_notices.tell_administrators(session, name, reference, org_id=, path=, platform=, also=)`
tell the administrators of an organisation or of the platform on their own channels, once per reference
([ADR 0364](adr/0364-an-extension-tells-the-administrators-through-the-personal-notices.md)). The words are the
declared ones: the act passes no text. `NOTICE_FEATURES` says whether the core has it.
`apps/api/tests/test_administrator_notices.py` proves it.

## Testing an extension on the core's scene

A plugin's tests run on the same scene as the core's: an application on a fresh database, a project and a
work item, a Temporal test server and one worker per queue. That scene is the **test kit**,
`tests/testkit` (`tranibor_testkit`, ADR 0181 round D), a development dependency of the workspace that
no image installs, test code like the suites it serves:

- `tranibor_testkit.api`: the API suite's fixtures (`app`, `client`, `org`, `admin`, `project`, `pg_app`,
  `github`) and `login`;
- `tranibor_testkit.orchestrator`: the orchestrator suite's (`setup`, `temporal_env`, `worker_factory`,
  `stage_result`, `refine_result`), and `tranibor_testkit.interpreter` its helpers (`scripted`, `start`,
  `wait_state`, `wait_until`, `runs`);
- `tranibor_testkit.workers`, `.escalation`, `.github_app`, `.delivery.*`: the suites' kits.

A directory of tests takes the fixtures with one line in its `conftest.py`
(`from tranibor_testkit.orchestrator import *`), as `apps/api/tests`, `apps/orchestrator/tests` and the
`software-delivery` plugin's `plugins/software-delivery/tests/api` and `plugins/software-delivery/tests/orchestrator` do. A core test that needs a plugin moves
to the plugin's suite and leaves `tests/core_alone/need_the_plugins.txt`, whose ceiling only falls.

## What a removed release train leaves in the code

`via: release_train` handed a work item to a durable workflow that was not the interpreter
([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)). It was removed, and no
extension can declare another such carrier. Three things stay, and each has its reader:

- `Transition.via` and `.train` of the Python contracts, which the JSON schema no longer has: a stored workflow
  version is read with them (`parse_workflow(stored=True)`), and a publication is refused
  (`validator.RETIRED_CARRIERS`, `workflow.release_train_retired`). The stored document and its digest are
  never rewritten.
- `interpreter_parts/trains.py`: recorded histories hold the boarding and the wait. Past the marker
  `release-train-removed`, a work item that reaches the step goes to a person, and one that waited for its train goes
  there two hours later at most (`LAST_DEPARTURE`).
- The `releases` and `deployments` tables, which `gitops.sync` writes and the DORA figures read.

`plugins/software-delivery/tests/orchestrator/test_train_removed.py` proves the second. The `ReleaseTrain` workflow,
its sixteen activities, `train/retire.py` (which ended the running trains when a 0.33 worker started) and the
`train-*.json` histories were deleted by S58-30d: `plugins/software-delivery/tests/test_train_code_is_gone.py` says
that no worker registers them any more. `WorkerParts.on_start` stays, for the next plugin whose upgrade must touch
its running workflows.

## Extending the open lists

Five lists the contracts used to close are open since round C0 of ADR 0181: the inbound event types,
the finding types, the memory kinds, the connector kinds and the stage roles (and `does:`, above). Each
schema holds a pattern; `tranibor_contracts` holds the core's values and the ones extensions declare,
each with its plugin. A value neither the core's nor declared is refused where it always was, and every
current value is valid under its spelling. An extension declares its own when it loads:

```python
from pathlib import Path

from tranibor_adapters import register
from tranibor_contracts import FINDING_TYPES, INBOUND_EVENT_TYPES, MEMORY_KINDS
from tranibor_core.stage_roles import declare_stage_roles

def register_extension() -> None:
    INBOUND_EVENT_TYPES.declare("itsm.incident.opened", plugin="itsm")
    FINDING_TYPES.declare("sla-breach", plugin="itsm")
    MEMORY_KINDS.declare("runbook", plugin="itsm")
    register("service_desk", "servicenow", plugin="itsm")(ServiceNowDesk)  # a connector kind
    declare_stage_roles(Path(__file__).parent / "roles", plugin="itsm")    # its playbooks
```

A value belongs to one plugin: a second plugin declaring it is refused, naming the first (a connector
kind is the exception: two plugins may each register a type of it). `declare_stage_roles` adds the
directory to the playbooks' search path after `TRANIBOR_PLAYBOOKS_DIR`, so a deployment still adapts a
plugin's role, and declares each role it holds. What the platform stored is read back even once the
plugin is gone: a memory keeps its kind, and a stored document is validated with the `stored` context
(`tranibor_contracts.open_lists.STORED`). `packages/core/tests/test_open_lists_extension.py` installs a
test plugin's extension that declares one of each and checks each reader takes it.

Software delivery's values (the `scm.*`, `ci.*`, `cd.*` event types, the finding types `bug`, `perf`,
`tech-debt`, `flaky-test`, the memory kinds `flaky_test` and `hotspot`, the connector kinds `scm`, `ci`,
`cd` and the `tranibor.release.*` the release train wrote) are not the core's: only the `software-delivery`
extension declares them (`tranibor_software_delivery.lists`, its enumerations in `names.py`). The readers
that load no extension, the runner and its tools in a job's image, read a value that matches a list's
pattern and leave the platform to judge it; the interpreter reads a recorded result as a stored document,
so a history replays with or without the plugin. Where the extension is absent, the core's GitHub,
GitLab and Azure DevOps webhooks deliver their issue events and no pull request or pipeline event
(`tranibor_adapters.forge_events`).

## Shipping a connector from outside this tree

A package installed next to Tranibor can register its own connectors — no fork, no patch to the
core. Declare an entry point in the `tranibor.plugins` group. A package loaded that way is an
**extension**; "plugin" means the package of [ADR 0093](adr/0093-an-agent-ships-as-a-plugin.md), see
[plugins.md](plugins.md). An extension that brings a trade's code is that trade's plugin's code half, with
the plugin's name ([Plugins, extensions and editions](site/build/plugins-and-trades.md)):

```toml
# pyproject.toml of your package
[project.entry-points."tranibor.plugins"]
my-tracker = "my_package:register_extension"
```

```python
# my_package/__init__.py
from tranibor_adapters import register

def register_extension() -> None:
    register("tracker", "in_house")(lambda cfg: MyTracker(cfg))
```

The API and the orchestrator load the group at start-up. A declared extension that fails to load
**stops the process**, naming it: someone installed it so that it would serve, and a silently
missing extension leaves a platform that looks complete and is not. Same rule as the chart's `guard.yaml`.

An extension can also **serve routes**. It builds an ordinary `APIRouter`, with the core's own
dependencies for authentication and rights (`Me`, `Db`…), and declares it:

```python
from fastapi import APIRouter
from tranibor_api.extensions import declare_router

router = APIRouter(tags=["mine"])

@router.get("/mine/ping")
async def ping() -> dict[str, str]:
    return {"pong": "mine"}

def register_extension() -> None:
    declare_router(router)   # served under /api/v1, after the core's routers
```

An extension **adds** routes; it never replaces one. A route that covers a core route (same method,
same path) **stops start-up**, naming it: Starlette serves the first match, so the extension would be
silently ignored — or, if the order ever changed, would silently replace a core route, an
authentication route included. Nested routers are refused for the same reason: FastAPI exposes them
only through a private object, and a route nobody can see is a route nobody can check.
`apps/api/tests/test_extension_routes.py` proves both with an extension installed for real.

An extension that serves administration routes gives them **screens without shipping code to the
console** ([ADR 0032](adr/0032-admin-sections-by-manifest.md)): it declares each
section as data — `form` (a JSON Schema, a read path, a write path), `table` (a list path, columns,
row actions, and optionally its creation and bulk actions), `action` (a confirmation, `danger`, `reauth`), `secret_once` (a secret shown once,
never kept), `preview` (a mock of the console drawn in light and dark from tokens the extension serves, so a theme can be seen before it is switched on; announced as `theme_preview`) — and the console renders it under `/admin/x/{section}`:

```python
from tranibor_api.extensions import declare_admin_section

def register_extension() -> None:
    declare_router(router)
    declare_admin_section({
        "id": "scim", "title": "SCIM provisioning", "scope": "organisation",
        "permission": "member:manage",
        "blocks": [{"kind": "table", "title": "tokens", "list": "/orgs/{org}/scim/tokens",
                    "columns": [{"key": "name", "label": "name"}]}],
    })
```

Paths are relative to `/api/v1`; `{org}` is the current organisation, any other `{…}` a row's
key. At start-up the core validates every manifest against `ui-manifest.schema.json`, checks the
permission exists, and checks that **every path it names is served** by a route with that method —
otherwise start-up stops, naming the section. Declaring the same manifest twice is harmless (the API
loads extensions twice: through the orchestrator it imports, then in `create_app()`); another manifest
under the same `id` stops start-up. `GET /api/v1/ui/admin-sections` returns the sections the caller
holds the permission for; a section asking for `platform:admin` goes to platform administrators
only, whatever its scope — an `org_admin` holds every permission in their own organisation.
`apps/api/tests/test_admin_sections.py` proves it.

One screen can mix levels (S42-02): every block may carry its own `permission`, in the section's
vocabulary (`"permission": "platform:admin"` on an instance-wide form next to organisation blocks). The
section's permission still applies first; `GET /api/v1/ui/admin-sections` then leaves out the blocks the
caller lacks, and lists the section only if at least one block remains. Start-up stops on an unknown
block permission, as on a section's. Nested `row_actions`, `bulk_actions` and `create` have no permission of their own. An extension
detects the feature without parsing versions: `tranibor_api.extensions.SECTION_FEATURES` is a frozenset,
currently `{"block_permission", "asset_upload", "section_icon", "theme_preview", "table_list", "form_facts", "form_excludes", "section_page", "section_texts", "asset_details", "option_permission", "action_when", "action_prefill", "fact_tone", "link_format"}` (S42-13: a form property of `format: "asset"` uploads its file to its `x-upload` path; S95-21: it may also declare `x-details` and `x-download`, below; S42-15: a section names its navigation `icon` from the schema's closed vocabulary, see ADR 0032; OR-1204A, below).

A `table` block is the console's list ([ADR 0265](adr/0265-a-list-page-is-a-table-with-search-pages-bulk-gestures-and-a-create-page.md),
announced as `table_list`): a search box over every column, 25 rows a page, every column sortable, and a
row opens a page of its own (`/admin/x/{section}/{block}/rows/{key}`) that shows every field the list
returned for it, with its `row_actions` (on a phone the list leaves them to that page, rather than scroll
sideways). Two optional fields complete it: `create`, an `action` without a
row key, becomes a Create button above the table that opens a page of its own
(`/admin/x/{section}/{block}/new`) with the action's parameters and returns to the list once done — declare
it there rather than as a sibling `action` block; `bulk_actions`, `action`s shown above the table once rows
are ticked, called once per ticked row with `{…}` filled by its key, their confirmation and parameters asked
once for the whole selection. A bulk action never carries `reauth` (the schema refuses it): one fresh sign-in
would otherwise stand for a gesture on every row. Their paths are checked at start-up like the others. An
extension declares them only when the core announces `table_list`: an older core refuses the unknown fields. Give a block a `description` ("this organisation", "the whole
instance") to say which level it edits; every block kind renders it.

A row action that edits its row says what its form starts from, once the core announces `action_prefill`:
`"prefill": {"name": "name", "url": "settings.url", "token": "secrets.token"}` fills each named parameter with
the row's value at that key (dots walk into objects). A `format: "password"` parameter is never filled: where
the row says `set`, the field says so and may be left empty, and nothing is sent for it. Any other parameter
filled this way and then emptied is sent as `null`. It is read on `row_actions` only.

A row action may say where it applies, once the core announces `action_when`: `"when": {"key": "paused",
"equals": false}` offers it only on the rows that hold that value (dots walk into objects). It is read on
`row_actions` only, and the route stays the judge. Once the core announces `option_permission`, a choice (a
branch of a `oneOf` or `anyOf`, in `params` or in a form's `schema`) may carry `"x-permission":
"platform:admin"`, or any permission of the section's vocabulary: `GET /api/v1/ui/admin-sections` leaves it
out for whoever does not hold it, and start-up stops on an unknown one. Leave at least one choice open to
everyone who sees the block.

A section may complete a page of the core, once the core announces `section_page`
([ADR 0032](adr/0032-admin-sections-by-manifest.md), addendum S95-18): `"page": "artifacts"` draws its blocks on
`/admin/artifacts`, after the core's own cards, with no entry of its own. It may carry its words in the
console's other languages, once the core announces `section_texts`: `"texts": {"fr": {"<text as written>":
"<its translation>"}}`. A text without an entry is shown as written. An older core refuses both fields.

A file field (`format: "asset"`) may say what is in place and give it back, once the core announces
`asset_details` ([ADR 0032](adr/0032-admin-sections-by-manifest.md), addendum S95-21): `x-details` is a `GET`
path answering `{"name": string|null, "bytes": int, "media_type": string, "uploaded_at": ISO-8601 string,
"uploaded_by": string|null}`, and `x-download` a `GET` path answering the file's bytes with
`Content-Disposition: attachment; filename*=UTF-8''...`. Their only placeholders are `{org}` and `{ref}` (the
field's value, URL-encoded), and start-up checks that a route serves each. The console shows "Uploaded on ... by
... · size" and a **Download** button; a details read that fails shows nothing more. An upload carries the
chosen file's name in `X-File-Name` (UTF-8, percent-encoded), which a route may keep as `name`.

A `form` block may also declare, once the core announces `form_facts` and `form_excludes`
([ADR 0032](adr/0032-admin-sections-by-manifest.md), addendum #2955/#2956), `facts`: read-only values its
`read` returns beyond its schema (never written back; one the read omits or leaves empty is not drawn; a key
may not also be a schema property), and `excludes`: the titles of other form blocks of the section it cannot
be set up beside (start-up refuses a title that names no other form block; the write route stays the judge).
An older core refuses both fields, so check the announcement first.

A fact may carry a `tone` (`neutral`, `info`, `ok`, `warn`, `danger`), once the core announces `fact_tone`: its
value is drawn as a badge, so that what needs attention stands out (its label still says why: the tone is never
the only sign). A fact or a table's column may be of `"format": "link"`, once the core announces `link_format`:
an `http(s)` address, or a path of this instance, that opens in a new tab; any other value is shown as text
([ADR 0032](adr/0032-admin-sections-by-manifest.md), last addendum).

```python
{"kind": "form", "title": "OIDC", "read": "/orgs/{org}/oidc", "write": "/orgs/{org}/oidc", "schema": {...},
 "excludes": ["SAML"],
 "facts": [{"key": "redirect_uri", "label": "Redirect URI", "description": "Register it at the provider.", "format": "url"},
           {"key": "client_secret_state", "label": "Client secret", "format": "state"}]}
```

```python
{"id": "appearance", "title": "Appearance", "scope": "organisation", "permission": "member:manage",
 "blocks": [
     {"kind": "form", "title": "This organisation", "description": "Applies to Acme only.", ...},
     {"kind": "form", "title": "The whole instance", "permission": "platform:admin", ...},
 ]}
```

A `form` block reads its `read` path and writes back, to `write`, **only the fields of its schema**:
give it exactly the fields of the model its route writes, or a forgotten one goes back to its default
on every save. The console draws a field from its JSON Schema: `string` (with `format: date`,
`password` or `multiline`, the last for a PEM certificate), `number`, `integer`, `boolean`, `enum`,
an `array` of strings (comma separated) and an `object` of strings (one `key = value` per line).

This is how the enterprise edition attaches ([ADR 0024](adr/0024-two-editions.md)), and it is
the second seam of this kind after playbooks (`TRANIBOR_PLAYBOOKS_DIR`), which was the model.
`packages/adapters/tests/test_extensions.py` proves it by writing a real `.dist-info` on disk
rather than stubbing the discovery.

An extension also brings the **effects** a governed action can run
([ADR 0035](adr/0035-governed-actions-in-the-core.md)):

```python
from tranibor_api.effects import EffectRefused, declare_effect

async def activate_badge(ctx, params):          # ctx: session, action, project
    badge = await reader.activate(params["uid"])    # idempotent: activating twice is one badge
    if badge.refused:
        raise EffectRefused("badge unknown to the reader")  # final: no retry, the action compensates
    return {"uid": badge.uid, "active": True}      # recorded under the effect's key

def register_extension() -> None:
    declare_effect("badge.activate", activate_badge, policy="approval")
```

`policy` is what a **workflow** action needs to run this effect: `approval` (a person decides,
the default), `allowed` (the transition is enough) or `forbidden`. `connector.call` has none of its
own: the operation it calls carries the policy, in the organisation and in the project.

An effect may be **planned** ([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)):
`planned_effects.declare_planned_effect(name, plan)`. The plan is made when the action is **proposed**: it reads
what it needs with `call_unattended` (operations the project's policy allows, no other) and returns
`Plan(effects, summary)`. The action stores those effects, so the approver decides on the calls that will run, and
the summary joins its justification. `gitops.sync` of the software-delivery plugin is one.

An effect can ask the action to **wait for its proof** — the collector's next report, a delivery
confirmed elsewhere: it returns `{"attendre_une_preuve": {"jusqu_a": "<iso datetime>"}}`. The action
shows `awaiting_evidence` and waits for the signal `evidence` (its former name `preuve` is still accepted) until that deadline; whatever observes
the proof hands it over:

```python
from tranibor_api.services.actions import signaler_une_preuve

await signaler_une_preuve(action_id, position, ok=False, detail="the key is still in the report")
```

A favourable proof lets the action go on; a contrary one, or none before the deadline, makes it
fail — and what it had done is compensated, in reverse, as for a refusal.

For what cannot be taken back or sent twice (a text message, a mail), silence is not a failure. The
effect says so, `{"await_evidence": {"until": "<iso datetime>", "silence": "doubt"}}` (absent:
`failed`), or the proof does, `signal_evidence(action_id, position, False, detail, doubt=True)`. The
action then ends `in_doubt`: nothing is compensated, the effect is never attempted again, and what it
had answered is kept. A proof that comes later is handed to
`settle_by_evidence(session, action_id, position, made=..., by=..., detail=...)`: it settles the doubt
of that position unless a person did first, and raises `NotClosedYet` while the action has not closed,
in which case the caller asks again ([ADR 0394](adr/0394-a-phone-reports-and-sends-for-an-app-and-decides-nothing.md)
§6).

An effect runs in an activity of `ActionWorkflow`, never in the request that approved the action.
It **must be idempotent**: a worker may die after the call and before the confirmation, and the
effect is then attempted again. Raise `EffectRefused` for what no retry will change; any other
exception is retried with backoff. Declaring the same function twice is harmless; another under
the same name stops start-up.

A connector of a **business family** — `mdm`, `shipping`, `access_control` — declares that
family's operations (`tranibor_adapters.families`) and enters the shared conformance suite,
`tests/conformance/connectors/`, with the fake of its API: a case of a few lines, and it is judged
like the demo fakes, the Entra directory and the supplier's MCP server. Each operation declares a
**closed** input schema that the implementation follows — same parameters, same types, required
exactly when they have no default; a **write replayed changes nothing**, and a read writes nothing,
not even for an object it does not know; the key **serves** — a wrong one is refused — and
**appears nowhere**: not in the log (stdlib or structlog), not in a result, not in a refusal, not
in the client's `repr`. The fakes of the HR scenario (`tranibor_adapters.fakes.hr`) can be reached
typed, through a `demo` connector, or served as an MCP server (`mcp_server`), on the same state —
and all of them by one process, `tranibor_adapters.fakes.server` (an ASGI app with no framework),
for a deployment where the API and the orchestrator would otherwise each see their own fakes: the
chart deploys it with `demoFakes.enabled` (refused in staging and prod), and `trials/hr/` plays the
HR scenario against it.

### Adding an extension to a published image

An extension that ships as an image is built **FROM** the community image, which already holds the
core. The wheel declares no dependency on the core (its wheels are GitHub release artefacts, not
on PyPI) and goes in with `--no-deps`:

```dockerfile
FROM ghcr.io/graalsystems/tranibor-api:<version>
COPY choregos_ee-*.whl /tmp/
RUN pip install --no-deps --no-index /tmp/choregos_ee-*.whl
```

That obvious gesture is correct **only since the images set `PIP_PYTHON`**. The virtualenv in
`/app/.venv` is created by uv and has no `pip`; the one on the `PATH` belongs to the system. On
`tranibor-api:0.8.3` and earlier the build succeeds, the wheel lands in `~/.local`, outside the
virtualenv, and the platform runs as `community` without a word — only the start-up guard catches
it, and only if `global.edition: enterprise` was set. On those images, write
`pip --python /app/.venv/bin/python install …`. `tests/packaging/test_image_ee.py` builds a real
image FROM a community one and checks the edition the platform reports
(`TRANIBOR_IMAGES_CE=tranibor-api:local,tranibor-orchestrator:local`).
## Shipping a schema from an extension

The migrations live **inside** the `tranibor_api` package and are run by one command, the one the
chart's migration Job runs:

```sh
python -m tranibor_api.migrate           # upgrade heads — the core, then every extension branch
python -m tranibor_api.migrate downgrade <extension_label>@base
```

The former name of the same command was removed in 0.24.0 (`docs/deployment.md`, "Upgrading to 0.24").

An extension that needs tables declares a directory of Alembic revisions in the `tranibor.migrations`
entry-point group; the value it points to is a path:

```toml
[project.entry-points."tranibor.migrations"]
mine = "my_package:MIGRATIONS_PATH"   # pathlib.Path to a versions directory
```

Its revisions form a **branch** in the same `alembic_version` table: the first one has
`down_revision = None`, a `branch_labels` of its own and `depends_on` a core revision. An extension
creates **its** tables and may point foreign keys at the core's; it never alters a core table —
two owners for one table is how the next core migration breaks. A declared directory that does not
exist stops the command: an extension whose schema silently did not run gives a platform that starts
and fails at the first request touching its tables. `apps/api/tests/test_migrate.py` proves all of
it with an extension installed for real.

The Job connects as the API's own role, never the database's administrator, so a migration runs
under the same forced row-level security as a request. A step that writes rows (`UPDATE`,
`DELETE`, `INSERT … SELECT`, a backfill), in `upgrade` or in `downgrade`, first runs
`SELECT set_config('app.current_orgs', '*', true)` on PostgreSQL; without it, it sees zero rows and
says nothing. `apps/api/tests/test_migration_data_steps.py` reads every core migration for that,
and `test_migrations_postgres.py` runs data steps as that role over seeded rows.
## Refusing a run from an extension

The core caps spending per run and concurrency per executor. A rule that depends on something
else — a suspended organisation, a monthly ceiling, a freeze window — is declared by an extension:

```python
from tranibor_core.admission import AdmissionRefused, declare_admission

async def organisation_active(request):          # a RunRequest: org, project, work_item, budget_usd…
    if await is_suspended(request.org):
        raise AdmissionRefused(f"{request.org} is suspended — reactivate it, then relaunch")

def register_extension() -> None:
    declare_admission("suspension", organisation_active)
```

The orchestrator plays every declared check in `prepare_stage`, **before** reserving the gateway
key's cap and creating the run (the key itself is minted by `start_run`), so a refusal costs nothing
and leaves no key behind — and **after** the replay
path, so a run already prepared is never refused afterwards (what is running finishes). A refusal
stops the stage without retry and marks the ticket dead with the reason, prefixed by the check's
name: write it so it says what to do. A check that raises anything else is an outage, not a
decision; it propagates and Temporal retries. `apps/orchestrator/tests/test_admission.py` proves it
with an extension installed for real.

`RunRequest.budget_usd` is what the organisation reserves for the run, and `RunRequest.credential`
says whose model credential it uses: `gateway` (the organisation's) or `subscription` (its work owner's
own, on their runner, [ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§3). A subscription run reserves nothing, so its `budget_usd` is 0: a check on the organisation's money
admits it by its `credential`, never by its 0, which a free run has too.

### Limiting how many agents of an organisation work at once

A rule about *how many at the same time* is not a refusal: the run that comes one too many must wait, not
kill its work item. The extension declares the number
([ADR 0379](adr/0379-a-run-beyond-its-organisation-s-limit-of-agents-waits-for-a-place.md)):

```python
from tranibor_core.admission import declare_concurrency_limit

async def agents_allowed(org: str) -> int | None:   # the organisation's slug; None: no limit
    return await limit_of(org)

def register_extension() -> None:
    declare_concurrency_limit("caps", agents_allowed)
```

The core counts the agents at work (`tranibor_api.services.agent_places.agents_at_work`, the same figure for an
extension that shows it), orders the runs that wait and gives each place to one run. The number is asked at
each look: raise it, lower it, return `None`, and it counts at the next one; `0` starts no agent until it is
raised. A source that raises is an outage, retried like a check's.

## Identity seams: revoking a session, granting platform administration

> **Boundary decided on 2026-11-15 (D5, [ADR 0024](adr/0024-two-editions.md), amendment).** SAML,
> re-authentication and the revocation of sessions are to be community functions; SCIM stays in the enterprise
> edition. The seams below are how the enterprise edition does these today; code that moves a function into
> the core changes what crosses them, and lands before the seams are frozen for 1.0
> ([ADR 0168](adr/0168-the-surfaces-frozen-for-1-0.md)).

Three hooks in `tranibor_api.edition`, next to the group mapper:

- **`declare_session_validation(fn)`** — `fn(session_db, user, payload)`, sync or async,
  runs on every cookie-authenticated request; raise `SessionRefused(reason)` to answer 401 with
  that reason. A signed session is otherwise valid until `exp`: this is how server-side revocation
  and SCIM deprovisioning cut access at the next request. Any other exception propagates — a
  validation that is down is not an acceptance.
- **`declare_platform_administrator(fn, addresses=None)`** — `fn(session_db, principal) -> bool`. The
  core's rule (org admin of *every* organisation) still applies; an extension can only **grant** on top
  of it, never take away. `addresses(session_db)`, sync or async, lists the addresses it grants the right
  to, so that the core can tell them when an organisation's last administrator is in doubt or gone.
- The session now carries **`iat`**, surfaced as `Principal.authenticated_at`, and
  `/api/v1/auth/login?reauth=1` asks the IdP to authenticate again (`prompt=login`, `max_age=0`) —
  the path for a gate that requires a fresh authentication. Sessions issued before 0.10.0 have no
  `iat` and read as too old.

`apps/api/tests/test_identity_seams.py` proves each with an extension installed for real.

## Refusing a human gesture from an extension

Some gestures consult extension checks **after** the core's rights and **before** acting; their names are
`tranibor_api.extensions.GESTURES`: `project.create`, `workitem.decision`, `release.approve`,
`agent.release`, `artifact.share` and the four of apps (`app.install`, `app.rollout`, `project.role.grant`,
`app.person.invite`, [below](#what-an-extension-adds-around-apps)). `artifact.share` is asked each time a person, or a workflow for them,
shares an artifact, and when a workflow that names a group or the organisation in `publish` is saved; its
target says whom (`subject_type`: `user`, `group`, `project` or `org`, and `subject`). It does not stop the
reads of what was shared before.

```python
from tranibor_api.extensions import GestureRefused, declare_gesture_check

def freshness(session, request):           # GestureRequest: gesture, org, principal, target
    when = request.principal.authenticated_at
    if when is None or time.time() - when > 300:
        raise GestureRefused("approving needs a login less than 5 minutes old", "reauth")

def register_extension() -> None:
    declare_gesture_check("release.approve", "freshness", freshness)
```

The nature picks the answer: `forbidden` → 403, `conflict` → 409, `reauth` → 401 pointing at
`/api/v1/auth/login?reauth=1`. A check can only refuse more than the core; an exception other
than `GestureRefused` propagates. `apps/api/tests/test_gesture_checks.py` proves the three routes.

## What may speak before a discussion's turn

[ADR 0406](adr/0406-a-usage-rule-may-stop-a-message-before-the-model-and-the-person-may-go-on.md): an extension may
read a message before the model does, and say what its organisation thinks of that use. The core has the point and
no rule: without an extension nothing is called.

```python
from tranibor_api.turn_checks import TurnMessage, TurnVerdict, declare_turn_check

async def usage_rule(message: TurnMessage) -> TurnVerdict | None:   # None: pass
    if await classify(message.text, message.title) != "personal":
        return None
    return TurnVerdict("confirm", rule="work-only", version=3, says="This assistant is for work questions.")

def register_extension() -> None:
    declare_turn_check("usage", usage_rule, went_on=count)   # count(org_id, rule, version, reason)
```

| Verdict | What the person gets |
|:--|:--|
| `inform` | the answer, with the rule's words beside it (`usage_notice`) |
| `confirm` | 409 `usage_confirm`; they send it anyway (`usage_ack`) or change it |
| `stop` | 403 `usage_stopped`, and their message back |

The strictest verdict wins. All the checks have two seconds together; one that is late or raises lets the message
through, so a rule that must refuse when it cannot judge answers `stop` itself, in time. `says` is shown as written.
The acknowledgement holds ten minutes, for the same person, discussion and message, and only from the person's own
session: another client is told the address of the discussion. The check is given no database session, and the core
writes nothing about who was stopped or went on: an extension that counts keeps no name. To judge with a model, it
calls `services.usage_question.ask_small_model(message, instructions, question)` and no other: the organisation's
`cheap` model, held to its catalogue and to the class of the data the discussion can reach, on a key that lives for
the question, with a `usage_check` line of the cost ledger under the organisation that names no one. It raises
`SmallModelError` when there is no answer to judge with. `small_model_refusal` says, when a rule is written,
that no model could judge it. A discussion held by an
app's own customers is not read. `apps/api/tests/test_turn_checks.py` proves each line of this.

## What an extension adds around apps

[ADR 0396](adr/0396-the-community-edition-has-the-whole-app-and-an-edition-adds-what-many-customers-need.md):
the core has the whole app, and these are the places an extension adds to it. Each is empty without one.
`apps/api/tests/test_app_seams.py` proves them with an extension plugged in and with none.

### Gestures

Declared with `declare_gesture_check(gesture, name, function)`, as above: a check can only refuse.
`request.principal` is who acts (the system when nobody does). An exception other than `GestureRefused`
refuses the whole request (500, nothing written).

| Gesture | `target` | Asked |
|:--|:--|:--|
| `app.install` | `app` (`plugin/app`), `project` (slug) | before anything of a customer is written |
| `app.rollout` | `app`, `version`, `customers` (how many it moves) | at the start of a rollout and when a waiting one is continued; not for a dry run, nor to stop one. A rollout already running is not asked again |
| `project.role.grant` | `project`, `address`, `role`, `customer`, `reason` | every way a person or a machine account gains a role on a project |
| `app.person.invite` | `app` (the customer's slug), `address`, `role`, `first` | before an invitation is written, at `installApp` and `inviteToApp`. `first`: nobody has ever had a grant on this customer (several invitations of one installation are all `first`) |

**Roles.** `services/project_roles.give` is the only code that writes a membership of a project. `reason` is
`created` (a project's creator), `invited` (`addMember`, a machine account), `team` (the team of a customer),
`changed` (a role raised, or an account merged into another, which a refusal stops whole; its dry run asks too)
or `directory`: nothing in the core provisions project roles from a directory, and an extension that does calls
`give(..., reason="directory")` rather than write the row. A role is asked when it brings a permission or a
rank the held one had not; one that goes down or away is never asked. `customer` says the project has an
installation, or is being made for one. Not asked: the roles of the organisation (which reach no confidential
project), the people already on a project when it becomes a customer's (`app.install` names the project), and
opening a confidential project to its organisation.

**The creator.** A refused `project_owner` at a project's creation (403 or 409) keeps the project and
withholds the role; the audit says so (`project.role.refused`, with the check's sentence), and adding oneself
afterwards answers with that sentence, which should say how to get the role. A check that asks to sign in again
(401) refuses the creation itself.

### A question to the customer

`declare_app_questions(name, list, answer)`: `await list(session, installation, grant)` returns
`AppQuestion(id, title, text, yes, no, asked_at, expires_at=None)`; `await answer(session, installation, grant,
id, choice)` judges `yes` or `no` and raises `AppAnswerRefused("sentence")` to answer 409. The account screen of
the app shows the questions as plain text with their two buttons. The core answers only a question it was just
given for this installation and this grant, and audits `app.question.answered`. Which roles see or answer one
is the extension's to say (`grant.role`). The session is walled to the customer's project; neither function
commits. A `list` that raises loses its own questions and nothing else; an `answer` that raises writes nothing.
The person of the app and a console user who holds a grant both answer: an administrator who invites
themselves is such a user, which `app.person.invite` can refuse.

```python
from tranibor_api.extensions import AppAnswerRefused, AppQuestion, declare_app_questions

async def asked(session, installation, grant):
    return [AppQuestion(id=r.id, title="May we look?", text=r.sentence, yes="Yes", no="No", asked_at=r.at)
            for r in await waiting(session, installation.id)]

async def answered(session, installation, grant, id, choice):
    if grant.role != "owner":
        raise AppAnswerRefused("Only the owner of the business answers this.")
    await keep(session, installation.id, id, choice)

def register_extension() -> None:
    declare_app_questions("access", asked, answered)
```

### The address, the look and the count

- **Address**: `declare_org_host_resolver` and `declare_host_resolver` (ADR 0175). The links of invitations,
  and their QR code, use the verified host (`services/apps/addresses.app_url`). The manifest and the push
  notifications carry paths, which are of the host the app was opened on. The session's cookie names no domain.
  On a verified host, the routes an app answers before anyone is signed in are those of its organisation's apps:
  another organisation's app is a 404 there. A host nobody proved is the instance's, as for the console.
- **Look**: the installation's colour and logo, else those of the organisation's theme
  (`declare_theme_provider`: `tokens.light.primary`, `logo`), else the platform's. An edition that keeps the look
  of the apps apart from the console's declares `declare_app_theme_provider`, on the same terms: it is asked in
  place of the other, and its `None` is the platform's look. A theme that fails is the platform's.
- **Mails**: the subject of an invitation and of a sign-in code names the app, without `[Tranibor]`
  (`Message.subject`). The sender is the `from` of the organisation's mail connector.
- **Attribution**: the account screen says `Runs on Tranibor`. An edition that declares the feature
  `app_attribution` puts there its theme's `footer.text`, or nothing.
- **Customers**: the month of ADR 0383 carries `installed_apps`, the installations not suspended on at least
  one day. A count, which limits nothing; a month closed before it was counted has none.

## Exporting a report to Office files

A report (ADR 0309 §2, `report.schema.json`) is exported by
`tranibor_api.documents.report.export_report(report, "pptx" | "docx" | "xlsx", accent=..., template=None,
load_rows=None)`, or in a child process by `await export_report_in_child(report, format, accent=...,
timeout_s=..., template=None, files=None)`, where `files` are the rows of the datasets kept in a file of the run,
read by the caller. Both check and resolve the report first (`tranibor_core.report.resolve_report`), so every
figure is the one the page draws, and refuse a report that does not check with `DocumentError`, the check's
sentences, and no file. `template` is the organisation's `.pptx` or `.docx`, as for a Markdown export.

- **pptx**: a slide per section, a section being a heading of level 1 or 2 and the blocks up to the next one (a
  level-3 heading stays inside), in both layouts; what comes before the first heading is a slide titled by the
  report. A section that does not fit goes on with the next slide, titled `(2)`: a table or a timeline is cut
  between rows (the header said again, the total row on the last part), a text between paragraphs, and a chart
  shrinks to two thirds of its height before it moves; more than 60 slides is refused. Figures are a row of
  boxes. Charts are native PowerPoint charts whose data is the resolved values, editable in PowerPoint: `bar` is
  clustered columns, `line` a line with markers, `area` an area, `stacked` stacked columns, `doughnut` a
  doughnut, `scatter` an XY scatter; `show_table` adds the table of values under the chart. Tables are native,
  the header in the accent and the total row in bold. A callout is a tinted box, a timeline a dated list beside a
  line, columns sit side by side, a divider is a thin rule. In a template, its theme colours the charts.
- **docx**: headings, the Markdown of a text block, figures as a small table (labels above values), a chart as
  the table of its values (python-docx writes no native chart: the deck and the workbook carry the chart), tables
  with their total row, a callout as a shaded box, columns one after another.
- **xlsx**: a first sheet, `Report`, of the stated parameters and every figure as a value with its number format
  (a percent is a fraction formatted `0.0%`), then one sheet per dataset, computed columns included: numbers as
  numbers, dates as dates, booleans as booleans, the unit in each header. No cell holds a formula (ADR 0293 §3);
  a text that starts with `=` stays text.

A value is written `121,450 EUR`, `30.6 %`, `−45 kEUR`, rounded half up, a null as `—`. No route calls these
functions yet: an artifact's export (`services/artifact_exports.py`) exports a `markdown` revision, and `report` is
not an artifact type `write_artifact` accepts (S97-05). `apps/api/tests/test_report_export.py` proves them.

## What an extension decides of people's artifacts

Beside the check `artifact.share` above, two providers (ADR 0295 §15); each is declared once, and a second
declaration stops the start.

- **`declare_export_template_provider(fn)`**: `fn(session_db, org, format) -> bytes | None`, sync or async,
  for each format of `tranibor_api.extensions.EXPORT_TEMPLATE_FORMATS` (`docx`, `pptx` and, since S95-22,
  `xlsx`: an extension reads the set, never a version). The export is written in that file: its text is
  dropped, its layouts, styles, header and footer are kept, and the theme's accent only fills the header of a
  table. A deck's text goes in the
  title and text placeholders of the template's layouts; a designed `.pptx` whose layouts hold none (pictures
  and free text boxes, as most corporate decks are) has its layouts used as backgrounds, and the title and the
  text are text boxes where its own slides put them, in their size, face and colour: the first slide gives the
  cover, the first later slide with a title box (the largest type) and a text box (the largest other box)
  gives the content, and a layout's own text boxes are read when no slide shows any
  (`documents/backgrounds.py`, S97-07). A workbook keeps the template's theme and styles but none of its
  sheets: the style of cell A1 of its first worksheet dresses every table's header row, that of A2 every body
  cell (without one, the header's style without its fill), and that sheet's page setup, margins and header
  and footer, a logo included, go on every sheet; the columns keep the export's widths and no accent is
  applied (`documents/xlsx_template.py`). A provider that fails, or a file that cannot be used, costs the
  design and never the export. Before it stores a template, an extension
  asks `await tranibor_api.documents.template.check_in_child(data, ".pptx", timeout_s=...)`: it raises
  `DocumentError`, with a sentence to show, for a file that is not a plain `.pptx`, `.docx` or `.xlsx` (10 MiB
  at most), that holds a macro or an embedded object, or that links to something outside itself (another
  workbook, a header's picture), and for a deck
  that shows nowhere for a slide's title and text (neither placeholders, nor a slide or a layout with a title
  box and a text box of at least 3 by 1.5 inches).
- **`declare_kept_artifact_retention(fn)`**: `fn(session_db, org) -> int | None`, the days an organisation
  keeps what its people kept, 30 at least. The daily pass erases a kept artifact that nobody wrote,
  published or kept again for that long, shared or not. `None`, a failure or an answer that is not a number
  of days erases nothing. Nobody is told before: an extension that sets one says so where it is set.

`apps/api/tests/test_documents_template.py`, `test_documents_designed_template.py`,
`test_documents_xlsx_template.py`,
`test_person_artifacts_sharing.py` and
`test_person_artifacts_erasure.py` prove them.

## Running the API suite on PostgreSQL

SQLite has no row-level security. The API suite therefore runs twice in CI: on SQLite, then on
PostgreSQL with the schema migrated by `python -m tranibor_api.migrate` and a **non-superuser** role
(a superuser ignores RLS whatever the policies say):

```sh
docker run -d --name pg -e POSTGRES_USER=tranibor -e POSTGRES_PASSWORD=tranibor \
  -e POSTGRES_DB=tranibor_test -p 5432:5432 postgres:16-alpine
TRANIBOR_TEST_DATABASE_URL=postgresql+asyncpg://tranibor:tranibor@localhost:5432/tranibor_test \
TRANIBOR_TEST_SUITE_ON_POSTGRES=1 uv run pytest apps/api/tests
```

CI sets `TRANIBOR_TEST_SUITE_ON_POSTGRES`, the only name the conftest reads (the former
`TRANIBOR_TEST_SUITE_SUR_POSTGRES` was removed by S45-47).

In that mode, a test's bare `session_scope()` — a fixture setting up data — means "as the platform".
Product code never opens an unscoped session, so this hides nothing; `test_rls_postgres.py` keeps the
real fail-closed behaviour. Three defects only showed there (webhooks routing nothing, `POST /orgs`
answering 500, a project role becoming an organisation role).

## What the suites read once per process

Each test of the API has its own application and its own database. Two things are the same for all of them
and are kept, by the test kit only: the API's resolved routes (`tranibor_testkit.kept_routes`) and what a
YAML text parses to (`tranibor_testkit.kept_yaml`). On PostgreSQL, only the tables a test wrote to are emptied.

## Our own runner for the two long jobs

`python` and `python-postgres` run where the repository variable `PYTHON_RUNNER` says: the label of our own
runners, or GitHub when it is empty. **Empty it when our machine is off**: a job waits for its label, it does
not fall back. The repository is public, so a fork's pull request and a dependency bump always run at GitHub.
That choice lives in the workflow, which a fork's pull request may rewrite: the repository must also require an
approval for every outside contributor's run (Settings, Actions, General), and each job has a container of its
own, destroyed after it, with nothing of the host mounted (no home, no key, no Docker socket).

A run on a branch named `release/…` and the scheduled full run stay at GitHub whatever these variables say: a tag
waits for the first, and the second tells the health of `main`.

[`tools/ci_runner/`](../tools/ci_runner/) holds the image and the service. On the machine, with `docker` and a
`gh` signed in as an administrator of the repository:

```sh
mkdir -p ~/tranibor-runner && cp tools/ci_runner/* ~/tranibor-runner/
echo "REPOSITORY=$(gh repo view --json nameWithOwner -q .nameWithOwner)" > ~/tranibor-runner/config
docker build -t tranibor-runner:local ~/tranibor-runner
cp ~/tranibor-runner/tranibor-runner@.service ~/tranibor-runner/tranibor-light-runner@.service ~/.config/systemd/user/
systemctl --user enable --now tranibor-runner@1 tranibor-runner@2
gh variable set PYTHON_RUNNER --body tranibor-heavy
systemctl --user enable --now tranibor-light-runner@{1..4}
gh variable set LIGHT_RUNNER --body tranibor-light
```

The light runners (4 CPU, 8 GB each, label `tranibor-light`) take the short jobs that need neither a Docker
daemon nor root, on the same terms: `changes`, `contracts`, `core-without-plugins`, `charts`, `vscode` and
`ci-ok`. At GitHub's twenty concurrent jobs, a ten-second `changes` waited forty minutes for a place before any
other job of its run could start. Empty `LIGHT_RUNNER` with `PYTHON_RUNNER` when the machine is off.

Our runner has the Docker client and no daemon: the two tests of the suite that need one run in
`conformance-backends`, at GitHub.

## A test that hangs

`TRANIBOR_TEST_TIMEOUT_S=<seconds>` arms a limit per test (`tranibor_testkit.hang_watch`, registered by the
root `conftest.py`): past it, the test's id and the stacks of every thread of its process are printed, then
the unfinished tasks of every open event loop of the process, each with its name and the stack of its
coroutine (an async test's threads show only its loop waiting in `select`, #3184), and the process exits. Under pytest-xdist the run goes on, and the summary says which test the worker crashed
on. Unset, nothing is armed. The nightly's `core-without-plugins` job sets it to 600 (#2801):

```sh
TRANIBOR_TEST_TIMEOUT_S=600 uv run pytest -n 4 -q --durations=30
```

## Setting a project's namespace quota from an extension

Each project gets its namespaces and a `ResourceQuota`. The default is 32 CPU, 96 Gi, 40 pods; an
extension can set it per organisation:

```python
from tranibor_core.quotas import Quota, declare_quota

async def quota(org: str, project: str) -> Quota | None:
    return Quota(cpu="8", memory="16Gi", pods=10) if org == "small" else None   # None: default

def register_extension() -> None:
    declare_quota(quota)
```

It is written to the GitOps repository at provisioning, so it takes effect the next time the project
is provisioned. A malformed quantity is refused at construction, not by Argo CD later. Why there is no
Temporal queue per organisation: [ADR 0027](adr/0027-noisy-neighbours-at-admission-and-quota.md).

### Former names (removed in 0.24.0)

Before 0.21 the extension API had French names. They raised a `DeprecationWarning` until 0.23.0
([ADR 0098](adr/0098-english-everywhere-finished.md) §3 (f)) and were removed in 0.24.0 (S45-49): the
table below is the rename record, and none of the former names resolves any more.
`tranibor_api.greffons` and `tranibor_api.effets` were the former modules of
`tranibor_api.extensions` and `tranibor_api.effects`.

| Former | New |
| :-- | :-- |
| `tranibor_api.greffons` | `tranibor_api.extensions` <!-- lang: fr-ok --> |
| `tranibor_api.effets` | `tranibor_api.effects` <!-- lang: fr-ok --> |
| `declarer_un_routeur`, `routeurs_declares` | `declare_router`, `declared_routers` <!-- lang: fr-ok --> |
| `declarer_une_section_d_administration`, `sections_declarees`, `chemins_d_une_section` | `declare_admin_section`, `declared_sections`, `section_paths` <!-- lang: fr-ok --> |
| `FournisseurDOutils(lister, appeler)`, `declarer_un_fournisseur_d_outils`, `fournisseurs_d_outils` | `ToolProvider(list_tools, call_tool)`, `declare_tool_provider`, `tool_providers` <!-- lang: fr-ok --> |
| `FournisseurHumain(lister, appeler, en_attente)`, `declarer_des_outils_pour_les_humains`, `fournisseurs_humains` | `HumanToolProvider(list_tools, call_tool, pending)`, `declare_human_tools`, `human_tool_providers` <!-- lang: fr-ok --> |
| the keywords `lister=`, `appeler=`, `en_attente=` | `list_tools=`, `call_tool=`, `pending=` |
| `declarer_un_installateur_de_gabarit`, `installateurs_de_gabarit` | `declare_template_installer`, `template_installers` <!-- lang: fr-ok --> |
| `GESTES`, `DemandeDeGeste(geste, org, principal, cible)` | `GESTURES`, `GestureRequest(gesture, org, principal, target)` <!-- lang: fr-ok --> |
| `GesteRefuse(raison, nature)`, natures `interdit`, `conflit` | `GestureRefused(reason, nature)`, natures `forbidden`, `conflict` <!-- lang: fr-ok --> |
| `declarer_un_controle_de_geste`, `controler`, `reinitialiser_les_controles` | `declare_gesture_check`, `check_gesture`, `reset_gesture_checks` <!-- lang: fr-ok --> |
| `reinitialiser` | `reset` <!-- lang: fr-ok --> |
| `EffetRefuse`, `ContexteEffet`, `Executer` | `EffectRefused`, `EffectContext`, `Execute` <!-- lang: fr-ok --> |
| `declarer_un_effet(nom, executer, politique=)`, `politique_de_l_effet`, `effet`, `effets_declares`, `rendre` | `declare_effect(name, execute, policy=)`, `effect_policy`, `effect`, `declared_effects`, `render` <!-- lang: fr-ok --> |
| `tranibor_core.quotas`: `Quota(memoire=)`, `DEFAUT`, `Fournisseur`, `declarer_un_quota`, `quota_pour` | `Quota(memory=)`, `DEFAULT`, `QuotaProvider`, `declare_quota`, `quota_for` <!-- lang: fr-ok --> |
| `tranibor_core.admission`: `DemandeDeRun`, `AdmissionRefusee`, `Controle`, `declarer_une_admission`, `admissions_declarees`, `verifier` | `RunRequest`, `AdmissionRefused`, `AdmissionCheck`, `declare_admission`, `declared_admissions`, `check` <!-- lang: fr-ok --> |
| `tranibor_core.secrets`: `SecretIntrouvable`, `declarer_un_resolveur` | `SecretNotFound`, `declare_resolver` <!-- lang: fr-ok --> |

A `GestureRequest` also reads `geste` and `cible`, a `GestureRefused` reads `raison`, and a `Quota`
reads `memoire`, under the same warning. Not renamed here: the DSL value `verifier` of an action
(a workflow written with it keeps running), the persisted `greffon:` prefixes and the entry-point
group `tranibor.plugins`. `load_extensions` follows in S45-10.

The edition API (`tranibor_api.edition`) and the `Principal` followed in 0.21 (S45-12):

| Former | New |
| :-- | :-- |
| `COMMUNAUTAIRE`, `ENTREPRISE` | `COMMUNITY`, `ENTERPRISE` <!-- lang: fr-ok --> |
| `declarer(nom, fonctions=, ...)` | `declare(name, features=, ...)` (`publisher=`, `version=`, `licence=` unchanged) <!-- lang: fr-ok --> |
| `declarer_le_mappeur_de_groupes`, `mappeur_de_groupes` | `declare_group_mapper`, `group_mapper` <!-- lang: fr-ok --> |
| `courante`, `fonctions`, `est_entreprise` | `current`, `features`, `is_enterprise` <!-- lang: fr-ok --> |
| `SessionRefusee`, `declarer_une_validation_de_session`, `validations_de_session` | `SessionRefused`, `declare_session_validation`, `session_validations` <!-- lang: fr-ok --> |
| `declarer_un_administrateur_de_plateforme`, `administrateurs_de_plateforme` | `declare_platform_administrator`, `platform_administrators` <!-- lang: fr-ok --> |
| `reinitialiser` | `reset` <!-- lang: fr-ok --> |
| `Principal.authentifie_le` (read and write) | `Principal.authenticated_at` <!-- lang: fr-ok --> |

## The publishing identity

Who publishes Tranibor and where (the image and chart namespace, the source repository and its
releases, the documentation site, the security contact, the agent's commit address, the plugins'
repository and signed index) is defined once, in `packages/core/src/tranibor_core/publishing.json`
([ADR 0156](adr/0156-the-publishing-identity-is-one-file.md)).

- In Python, read `tranibor_core.publishing.PUBLISHING` (`PUBLISHING.image("tranibor-runner", tag)`,
  `PUBLISHING.releases`, `PUBLISHING.signing_identity(ref)`, …); in the console, `@/lib/publishing`.
  Never write one of its values in code: `tests/tools/test_publishing_identity.py` refuses it.
- A file that cannot read JSON (a chart's values, a policy, a workflow, a Dockerfile, a page of
  documentation) spells the values out and is listed in `DERIVED` in `tools/publishing_identity.py`.
- A test that needs a registry or a repository as arbitrary data uses `registry.example` or
  `github.com/example`, not the project's.
- To publish elsewhere: edit `publishing.json`, run `make publishing-rewrite FROM=<the commit before the
  edit>`, read the diff. `make publishing-check` runs the check alone.

## The English ratchet

Everything new is English ([ADR 0046](adr/0046-english-everywhere.md)), and what is still French
is counted and can only shrink ([ADR 0098](adr/0098-english-everywhere-finished.md)). The default
mode of `tools/check_english.py` reads the lines a change adds; `--all` reads **every tracked
file** and compares three counts per file with its baseline:

| Pass | Counts | Read in |
| :-- | :-- | :-- |
| prose | one per French prose line | comments, docstrings and strings (`.py`, `.ts`, `.tsx`, `.js`, `.mjs`, `.mts`, `.css`, `.rs`), Markdown outside code blocks, YAML values and comments, `#` comments (`.sh`, `.toml`, `.ini`, Dockerfiles, `justfile`, `CODEOWNERS`, the Makefile), `--` comments (`.sql`), the text outside the markup (`.html`, `.j2`); never `.json` |
| identifiers | one per **distinct** French name the file declares | Python by its syntax tree (functions, classes, parameters, names and attributes stored to, `import … as`); TypeScript and JavaScript by `function`, `const`, `let`, `var`, `class`, `interface`, `type` and `enum`; a name that is only used is not read |
| path | one when a component of the path is French | every tracked file under a scanned directory or at the root, the whole component judged, extension included (`greffons.py`) |

A name is French when one of its words (split on every non-alphanumeric, camelCase split, a
token that holds a digit dropped) is in `CODE_IDENTIFIER_WORDS`, or at least two distinct French
function words are in `CODE_IDENTIFIER_WEAK`: `FakeFournisseur` and `test_l_index_de_la_page` are
French, `McpClient`, `A2aDeclaredCost` and `test_a_tag_must_be_a_lowercase_slug` are not. An
English word the lexicon flags is a bug of the lexicon: take the word out of it, never edit the
English file.

### Running it

```bash
make english-ratchet                                    # = tools/check_english.py --all, part of `make lint`
uv run python tools/check_english.py --all --report     # the totals per area and pass
uv run python tools/check_english.py --all --lenient    # a local run: a stale entry only prints
uv run python tools/check_english.py --all --area core  # one area (repeatable)
```

It exits 1 when a file is **above** its baseline or a new file has French; it prints the file and
its first findings. A stale entry (a count below its baseline, a file that is gone) prints
`stale: <area> — run tools/check_english.py --update-baseline --area <area>` and exits 1 too (the
ratchet is strict, ADR 0098); `--lenient` only prints it, for a local run.

Baselines are `tools/english_baseline/<area>.tsv`: a header line, then sorted `path<TAB>count`
lines, zero counts omitted. `--update-baseline [--area NAME]` lowers counts, drops zeros and
files that are gone, and **refuses a rise**, writing nothing. `--update-baseline --init` creates
the files and only when none exists. `--baseline-dir PATH` points at another directory (the tests).
The baselines belong to the integrator after S45-01: a pull request does not commit them.

### The 23 areas

The longest matching prefix wins; each area is one baseline file.

| Area | Prefixes |
| :-- | :-- |
| `api-mcp`, `api-routers`, `api-services`, `api-schemas`, `api-migrations` | `apps/api/src/tranibor_api/` + `mcp/`, `routers/`, `services/`, `schemas/`, `migrations/` |
| `api-subsystems` | `apps/api/src/tranibor_api/` + `db/`, `a2a/`, `egress/`, `knowledge/` |
| `api-tests`, `api-root` | `apps/api/tests/`, then the rest of `apps/api/` |
| `orchestrator-tests`, `orchestrator-src` | `apps/orchestrator/tests/`, then the rest of `apps/orchestrator/` |
| `web` | `apps/web/` |
| `core`, `adapters`, `runner`, `contracts` | `packages/core/`, `packages/adapters/`, `packages/runner/`, `packages/contracts/` |
| `packages-other` | the other `packages/` |
| `tests-language` | `tests/language/`, `tests/docs/`, `tests/ci/`, `tests/dev/`, `tests/licences/`, `tests/integrations/`, `tests/charts/` |
| `tests` | the rest of `tests/` |
| `docs-plan`, `docs` | `docs/plan/`, then the rest of `docs/` |
| `trials` | `trials/` |
| `ops` | `charts/`, `infra/`, `docker/` |
| `repo` | everything else |

### Escapes

- `lang: fr-ok` in a comment on a line: the line is not read by the prose pass, and a name
  declared on it does not count (a name counts while one of its declarations is on a line without
  the escape). Use it for a name or a sentence that must stay French: a `workflow.patched` id, a
  French alias, a French sample in a test.
- `lang: fr-ok-file` in one of the **first five lines** of a file: every pass skips the file, its
  path included. For a compatibility shim or a redirect stub.
- `lang: fr-ok alias:internal` or `alias:external` on an alias line, and `lang: fr-ok-file
  alias:internal` or `alias:external` in a shim's header: the same escapes, saying which window
  the alias belongs to (ADR 0098 §3).
- `FROZEN_PATHS` in the tool: paths whose French stem is a recorded workflow id (four replay
  histories). The path pass skips them; the reason is stored with each.
- `EXCLUDED` in the tool: the archive, generated files and third-party text, each with its reason.

### What a story that renames does with the baselines (ADR 0098 §9)

1. `--all --report` before: note the totals of the areas the story owns.
2. Rename and translate. A line that must stay French carries `lang: fr-ok`; a shim carries
   `lang: fr-ok-file`.
3. `--all` exits 0. A rename that raises another file's count is fixed, not baselined.
4. `--update-baseline --area <area>` to see what dropped; `git diff tools/english_baseline` shows
   only lowered or removed lines.
5. `git checkout -- tools/english_baseline` before committing; the pull request body gives the
   totals before and after.

### Compatibility aliases

A renamed name that only gets imported keeps a typed alias in the module that defines it,
`Old = New  # lang: fr-ok alias:internal` (ADR 0098 §3 (b)). A plain alias does not forward a patch:
`monkeypatch.setattr(module, "Old", fake)` rebinds `Old` and leaves `New`, which the module's own
code reads. A module whose former names tests patch keeps the typed alias and calls
`tranibor_core.compat.alias_names` once, at its end:

```python
from tranibor_core.compat import alias_names

LIMITER = Limiter(CALLS_PER_MINUTE)

LIMITEUR = LIMITER  # lang: fr-ok alias:internal
alias_names(__name__, {"LIMITEUR": "LIMITER"})  # lang: fr-ok alias:internal
```

The module's class becomes a `ModuleType` subclass with one property per former name, which
reads, writes and deletes the English name: `module.LIMITEUR`, `from module import LIMITEUR`,
`monkeypatch.setattr(module, "LIMITEUR", fake)` and its undo all reach `LIMITER`, and a patch of
`LIMITER` is seen through `LIMITEUR`. A second call on the same module extends the same class, so
several stories can add their pairs. A former name that another repository or an operator uses
(`alias:external`, ADR 0098 §3 (f)) passes `removed_in=` the release that removes it and warns
with a `DeprecationWarning` each time it is read. None is left: the 0.21 window closed with 0.23.0.
A renamed module leaves a shim at its former path that ends with
`replace_module(__name__, sys.modules["package.new_module"])`, so `import package.former` and
`from package import former` give the new module.

Never a module `__getattr__`: strict mypy types what it returns as `Any`, and the former name
loses its type. Never `alias_names` or `replace_module` in a module under
`apps/orchestrator/src/tranibor_orchestrator/workflows/`: the Temporal sandbox re-imports those
modules, and they keep plain typed aliases.

## Layering: what may import what

The API is a dependency that only shrinks ([ADR 0099](adr/0099-the-api-is-a-dependency-that-only-shrinks.md)).

- The orchestrator may import the API's persistence and services, never its HTTP layer (`routers`,
  `deps`, `main`, `mcp`, `a2a`, `fastapi`). No package under `packages/` imports the API: the last
  one, the ontology's service, was removed with the package (ADR 0181, O4-1).
- Services never import routers. One import remains (`services/readiness.py`), ratcheted and
  removed by S47-08.
- Routers share helpers through services, not by importing each other's private names. An import
  inside one router package (`routers/agents/`) is allowed.
- There will be one organisation lookup, `services.organisations.organisation_by_slug`. It does
  not exist yet: S47-09 creates it.

Five guards count the crossings that exist today and refuse a new one. Each asserts
`count <= CEILING`, so a removal never turns it red:

| Guard | Counts |
|---|---|
| `tests/architecture/test_orchestrator_imports_of_the_api.py` | `tranibor_api` imports in `apps/orchestrator/src` |
| `tests/architecture/test_packages_imports_of_the_api.py` | `tranibor_api` imports in `packages/*/src` (none: the ceiling is 0) |
| `apps/api/tests/test_layering_services_do_not_import_routers.py` | modules outside `routers/` that import a router |
| `apps/api/tests/test_layering_router_private_imports.py` | private names imported between router units |
| `apps/api/tests/test_one_organisation_lookup.py` | module-level `_organisation` / `_org` helpers in routers |

Hand-off rule: a PR from any track that removes a counted import lowers that guard's `CEILING` in
the same PR. A PR that adds one is refused, unless it is a mechanical rename that splits a
statement (raise `CEILING` by that number and say so in the PR body) or ADR 0099 is amended.

## Known pitfalls

**`TRANIBOR_FAKES=1` makes `build()` return a fake, whatever type you asked for.** The API test
suite sets it globally, so a test that builds a real adapter passes on its own and fails in the
group. Set `TRANIBOR_FAKES=0` explicitly in such a test. This has cost three debugging sessions;
it is written here so it costs no more.

- **The Temporal test server downloads itself** on the first `pytest` touching workflows.
  Expect a connection, or run `uv run pytest packages` (no Temporal needed).
- **`TRANIBOR_FAKES=1` changes everything**: in fakes mode no real call is made and the
  displayed costs are simulated. Fine for developing, never for judging a model.
- **Migrations are N-1 compatible**: rolling back is safe, but a `downgrade` of a migration
  that drops a column loses data.
- **`make dev-up` publishes ports** (3000, 8000, 8080, 8088). If one is taken, kind fails at
  creation with `Bind for 0.0.0.0:3000 failed`. Free the port or edit the `hostPort`s in
  `dev/kind.yaml`.
- **An accepted NetworkPolicy is not an enforced NetworkPolicy.** On a cluster whose CNI does
  not enforce them, the runner sandbox holds nothing — and nothing says so. `tests/cluster`
  checks this first.
- **Open-source LiteLLM refuses key `tags`** (an Enterprise feature) and requires
  `key_alias`es unique for life. Both are handled by the adapter; do not add them back.
- **A helm upgrade during a run** used to kill the ticket (heartbeat timeout on a
  non-retried activity). `await_run` now retries; a workflow that dies for another reason
  writes why on the ticket, and the front shows it.
- **A Temporal name travels in the history.** Renaming an activity or a signal breaks every
  recorded history and every workflow in flight. Register the new name next to the old one, on
  the same implementation, and ask for the new one behind a `workflow.patched` id
  (`workflows/activity_names.py` did so for eight French activities and the `preuve` signal, S34-02).
  A patch id is **never** renamed: the six French ones carry `lang: fr-ok`, and
  `tests/replay/test_english_names.py` fails if one disappears.
