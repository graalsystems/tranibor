# 0340 — The console shows the runs' capacity and who holds it

- **Status**: proposed, 2026-12-20 (a platform administrator's question on a production instance: "can we go
  past 20 runs?"; follows [ADR 0332](0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md)
  and [ADR 0333](0333-one-project-holds-at-most-its-share-of-a-shared-namespace-s-agent-slots.md))
- **Concerns**: the executors (`describe_capacity` on `agent_sandbox` and `k8s_job`), the orchestrator's
  `executor` worker (`capacity_report.py`), the table `runner_capacity_reports`, `GET /platform/capacity`, the
  console's Platform page

## Context

The caps that bound the runs (`runner.maxActive`, `maxActiveJobs`, `maxActivePerProject`) and the pod a run
gets (what each container reserves and may use, its RuntimeClass, its workspace volume and its scratch space)
are written in a values file and read by the workers. Nothing showed them. How many runs hold a slot, how
many wait and for how long, were in the cluster and in the metrics database. On 2026-12-20 a platform
administrator asked whether the instance could go past 20 runs: the answer took `kubectl`, the chart, the
quota and three days of metrics. An organisation's administrator, whose projects wait behind the others,
had no way to see it at all.

The API has no right on the cluster, and should not get one for this: the executor's worker holds the
settings and the right to read the warm pool and its template, and the database knows every run of every
executor.

## Decision

1. **The executor describes itself.** An executor may offer `describe_capacity(namespace)`, which returns a
   `RunnerCapacity` (`tranibor_core.runner_capacity`): its three caps, its agent isolation, the pod its runs
   get (containers with their requests and limits and their role, `main`, `sidecar` or `init`; the pod's
   totals over the containers that run together; the volumes claimed per run with their size and storage
   class; the scratch spaces with their bound; the RuntimeClass) and its warm pool (desired and ready).
   `agent_sandbox` reads its warm pool and the template the pool makes pods from; `k8s_job` reports the
   containers it builds. What cannot be read (a missing right, a template not found) is said in `gaps`, never
   guessed. An executor that does not describe itself is reported as such.
2. **The executor's worker reports it.** The worker that serves the `executor` queue writes the report in
   `runner_capacity_reports`, one row per executor kind, at its start and every five minutes. A report that
   fails is logged and tried at the next turn; it never stops a worker. The table belongs to no organisation:
   on PostgreSQL only the platform's scope sees or writes it.
3. **The occupation comes from the runs.** `GET /platform/capacity` counts the runs not ended per project:
   `running` (an agent's slot, or a `job` step's own slot, ADR 0332, by `runs.backend`) and `queued` (with
   the oldest `started_at`, the run's `queued_at` in ADR 0326). No cluster right, and every executor's runs.
4. **Who sees what.** The platform's administrator reads the whole instance and the executors' reports. An
   organisation's administrator reads the occupation and the wait of the projects of the organisations they
   administer, and nothing of the instance (`scope: organisations`, no report). Anyone else is refused.
5. **The console.** The Platform page opens with a "Run capacity" card: slots taken against the caps, runs
   waiting and the longest wait, a line per project (its share marked when reached), and for the platform's
   administrator the executor's settings with the report's age, marked stale past twice its period.

## Consequences

- "Can we go past 20?" is read on one page: the slots taken against the cap, how long runs wait, and what one
  more run reserves.
- The settings shown are those the workers run with, not those a values file says: a value not deployed yet
  does not appear, and a report older than ten minutes says its worker stopped reporting.
- Not done in the first round: the cluster's own figures, and metrics for a dashboard and an alert. Both
  follow below.

## Proof

`packages/adapters/tests/test_runner_capacity.py` (the pod's totals, the sandbox executor against its fake
pool and template, what it says when it cannot read, the Job executor), `apps/orchestrator/tests/test_capacity_report.py`
(written and replaced, an executor that does not describe itself, a failure that writes nothing, only the
`executor` worker reports), `apps/api/tests/test_platform_capacity.py` (the counts, the two scopes, the
order by wait), `apps/web/tests/capacity-card.test.tsx` (both scopes, a stale report, the gaps), and
`apps/api/tests/test_rls_postgres.py` (the table under forced RLS). Not proved here: a real cluster's report.

## Amendment, 2026-12-20: the namespace's room, series, a dashboard and two alerts (rounds 2 and 3)

6. **The namespace's room.** The executor's report also carries the ResourceQuotas of the runs' namespace
   (`hard` and `used`) and what the runs' pods (`app.kubernetes.io/component=runner`) use now, read from the
   cluster's metrics API (`metrics.k8s.io`). The quota is the ceiling below every cap: on the instance that
   prompted this ADR, 32 requested cores allowed 22 runner pods whatever `maxActive` said. Both are read in
   the namespace only: the worker's Role gains `get`/`list` on `resourcequotas` and on `pods` of
   `metrics.k8s.io` (a platform that lays the Role itself, as a tenant baseline, adds the same two rules).
   A cluster without a metrics API answers 404: the report has no usage and says so. With one namespace per
   project (`{slug}`) nothing is read, and that is said. The nodes' room is not read: it needs a cluster-wide
   right, which a tenant does not hold.
7. **Series.** `/metrics` serves the card's figures at each refresh: `tranibor_runs_holding_slot{project,slot}`,
   `tranibor_runs_waiting_for_slot{project}`, `tranibor_run_oldest_wait_seconds{project}`, the histogram
   `tranibor_run_admission_wait_seconds` (admitted runs of the last seven days), and from the reports
   `tranibor_runner_slots{executor,slot}`, `tranibor_runner_namespace_quota{executor,quota,resource,kind}`,
   `tranibor_runner_usage{executor,what}`, `tranibor_runner_report_timestamp_seconds{executor}`. A personal
   space is `personal`, as in the other series.
8. **A dashboard and two alerts in the chart.** `dashboards/capacity.json` (`Tranibor — Capacity`, uid
   `tranibor-capacity`) plots them. `TraniborRunWaitingForSlot` fires when a project's oldest queued run has
   waited 15 minutes (for 5); `TraniborCapacityReportStale`, at `info`, when no report came for 30.
9. **The link.** `global.observability.capacityDashboardUrl` (`TRANIBOR_CAPACITY_DASHBOARD_URL` on the API)
   names the operator's address of that dashboard; the card links to it for the platform's administrator
   only.

Proof of the amendment: `packages/adapters/tests/test_runner_capacity.py` (quotas and usage against the
sandbox fake, no metrics API, a refused quota read, a namespace per project), `apps/api/tests/test_platform_capacity.py`
(the room and the link served to the platform's administrator only, every series from `/metrics`),
`apps/api/tests/test_emitted_metrics.py` (the dashboard and the alerts cite only emitted series),
`tests/charts/test_capacity_chart.py` (the link, the dashboard, the alerts), `tests/charts/test_agent_sandbox.py`
(the Role's two rules), `apps/web/tests/capacity-card.test.tsx` (quotas, usage, the link). Not proved here: a
real cluster's quota and metrics, a Grafana.

## Amendment, 2026-12-30: the card is read by resource

10. **One block per resource.** The executor's section grouped the figures by where they came from (the caps, the
    pod, the use, the quota), so CPU was in three places and the quota's ten bars followed each other in one
    grid. It now shows the slots on one line, then CPU, memory and storage, each with the namespace's quota, what
    one run takes and what all the runs use now; any other limit has its own block. Storage has a column per
    class.
11. **Colour means a limit is near.** A bar is neutral under 80 %, amber from there, red when full. A class no run
    of the namespace claims a volume on stays neutral even when full, and the card says that no run writes there:
    an operator may freeze such a class at what its own databases hold. When a run's volume takes the cluster's
    default class, or a pod could not be read, the class is not known: nothing is said and the colours stay.

Proof: `apps/web/tests/capacity-card.test.tsx`. Not proved here: the card on a real instance.
