# An `agent-ready` ticket did not start

## How to know it is this

The `agent-ready` label has been on the ticket for several minutes, and:

- the ticket does not appear in `/p/{slug}` nor in `GET /projects/{id}/work-items`;
- no Tranibor status comment was written on the ticket;
- on GitHub, *Settings → Webhooks → Recent Deliveries* shows a red delivery (401, 5xx,
  timeout) — or no delivery at all.

If the ticket **exists** in Tranibor but stays in `inbox`, this is not the runbook: see
[stuck-run.md](stuck-run.md).

## What should happen by itself

The webhook is the nominal path; the catch-up is the net. A `TrackerReconciliation` loop
per project re-reads the tracker's candidates every `TRANIBOR_RECONCILE_INTERVAL_SECONDS`
seconds (60 by default) and creates what is missing. The loop starts when the orchestrator's worker
starts (for every active project) and when a project becomes active; archiving the project stops it,
and a pass on an archived or suspended project takes nothing on. **Waiting one minute before acting**
settles most cases.

A member's space (ADR 0348) is the exception (S105-19, #3843): it has no tracker of its own, so the worker
gives it a loop only while it declares schedules or holds an open work item, and sends `stop` to the
loops of the others. Its loop ends by itself (`"idle": true` in its result) after two passes in a row with
nothing to catch up, and a work item born in the space starts it again (or wakes it with `reconcile_now`).
A space with no loop and no open work item is the expected case, not a fault.

The loop's id carries its project's organisation (`reconcile-<org id>-<slug>`, #3222: one slug may name a
project in two organisations, for instance a person's personal space in each). A loop started before that
carries `reconcile-<slug>` alone; the worker retires it at its next start and starts the new one.

```bash
temporal workflow query --workflow-id reconcile-<org id>-<slug> --type status
# {"passes": 412, "last": {"candidates": 3, "created": [], "started": []}, "stopped": false}
```

`passes` must increase. `last.candidates` is what the tracker returns: if it is 0 while the
label is set, the problem is in the tracker or the connector, not here.

## Act

**1. Force an immediate catch-up**

```bash
temporal workflow signal --workflow-id reconcile-<org id>-<slug> --name reconcile_now --input '{}'
```

**2. The loop does not exist or stopped** (`stopped: true`, or workflow not found):

```bash
kubectl -n tranibor rollout restart deploy/tranibor-orchestrator
```

The worker restarts the loops of active projects at start-up. The start is idempotent: it
does not create a second loop for a project that already has one.

**3. The loop runs but `candidates` stays empty** — the connector does not see the ticket:

```bash
tranibor connectors test --project <slug> --kind tracker
```

Check that the label is exactly `agent-ready`, that the issue is open, and that the GitHub
App has access to the repository. An expired private key shows up in
[secret-rotation.md](secret-rotation.md).

**4. Fix the cause on the webhook side**: redeliver the red deliveries from GitHub
(*Redeliver*), and check the shared secret if they come back as 401.

## Check it is fixed

- `GET /projects/{id}/work-items` lists the ticket;
- the ticket carries a Tranibor status comment;
- the delivery replayed from GitHub answers 202.

## Do not

Create the ticket by hand in the database. The workflow id derives from the ticket key: a
ticket inserted by hand without `temporal_wf_id` will be picked up by the catch-up anyway,
and two concurrent insertions leave an orphan row to clean.
