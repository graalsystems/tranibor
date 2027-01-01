# TRANIBOR-24 — A replaced egress proxy or gateway pod lets its calls in progress finish

- **Status**: proposed, 2026-12-31 (TRANIBOR-24)
- **Concerns**: the egress proxy (`tranibor_api.egress`: `EgressProxy.shutdown`, `serve_health`, `__main__.stop`,
  `EgressSettings.drain_seconds`), the chart's `templates/egress.yaml` and the embedded LiteLLM subchart
  (`charts/litellm`, `shutdown`). Builds on [ADR 0008](0008-idempotence-and-run-id.md) (a replayed step has no
  double effect) and the API's shutdown model (`tranibor-api.shutdown`, `tests/charts/test_api_shutdown.py`).

## Context

Replacing the pod of the egress proxy or of the embedded gateway cut the calls in progress. On the signal the
proxy closed every tunnel at once; the gateway had the kubelet's 30 seconds. An agent's download through the
proxy, or a model answer streamed through the gateway, ended in the middle, and the step that held it failed
or began again (a second model call is a second bill).

## Decision

1. **The proxy drains.** On the stop signal it sets `draining`, refuses every new connection with 503 and
   `Retry-After: 1` (decided once the request head is read, before credentials and rights: a refusal while
   draining is not a policy decision and leaves no journal row), waits for the open tunnels up to
   `TRANIBOR_EGRESS_DRAIN_SECONDS`, closes those left so the client sees the end, logs `egress drained` with
   `closed`, `finished`, `refused` and the bound, and flushes the journal before the process ends.
2. **The default bound in code is 0** (close at once, as before). The two personal compose bundles pass no
   variable and have a 10 second grace period; a default of 300 there would be a bound the platform cannot
   keep. The chart always passes the variable.
3. **Readiness is its own path.** `/readyz` answers 503 while draining and `/healthz` stays 200, so the
   Service stops sending before the liveness probe could restart the pod. Skew is safe both ways: an old image
   ignores the path and answers 200; a new image under an old chart is probed on `/healthz`.
4. **The chart owns the grace period.** `global.egress.shutdown` and `tranibor-litellm.shutdown` hold
   `preStopSeconds` (5), `drainSeconds` (300) and `terminationGracePeriodSeconds` (360). The render fails
   below `preStopSeconds + drainSeconds + 45`. The pods keep the rolling update: the new pod starts first.
5. **The gateway's bound is the grace period.** LiteLLM has no drain setting the chart can pass; the pod waits
   `preStopSeconds` and keeps its open streams until the process ends or the kubelet kills it.

## Threat model

- **Assets**: a run's network rights (which hosts it may reach), the decision journal (`network_decisions`),
  the run tokens presented as proxy credentials. **Actors**: an agent whose run ended, or whose agent or
  organisation lost a right, during the drain; a process in a runner pod trying to use the drain to open new
  tunnels or to keep one open for ever. **Boundaries**: runner to proxy (Basic run credentials), proxy to API
  (`GET /internal/runs/{id}/network`), proxy to the internet. The only new entry is `/readyz` on the health
  port, which answers a status code and no data.
- **Draining never admits.** After the signal no connection whose head is read is admitted, whether or not
  its run's network is still in the 60 second cache; the drain does not extend, refresh or read the cache. A
  connection already past that gate (in DNS, in the API call, in the upstream connect) was admitted under
  today's rules and finishes: a window of the DNS, API and connect times, about 10 seconds.
- **A tunnel open at the signal keeps only what it had.** The idle timeout (300 seconds) still applies and the
  bound ends it. A tunnel carrying bytes lives without any bound in a pod that is running normally, so the
  drain is never a longer exposure than that. A tunnel of a run that ended during the drain finishes inside
  the bound: no per-tunnel re-check of rights exists today and none is added.
- **No policy bypass is shipped for testing**: no setting relaxes `is_public` or the allow rules.
- The journal is flushed after the last connection ends, byte totals included, as before.

## Alternatives rejected

- **A code default of 300 for the proxy's bound.** The two personal compose bundles run the same image with no
  variable and Compose's 10 second grace: the process would be killed in the middle of its drain, before its
  last journal post. 0 keeps them as they were; the chart, which owns a real grace period, passes 300.
- **Readiness alone, with no `preStop`.** `/readyz` flips on the signal, and the Service's endpoints follow
  only after that: a client can still be sent to the pod in between. The `preStop` sleep runs before the
  signal and is what gives the endpoints time; `/readyz` stays as the second guard.
- **Re-checking a run's rights on every open tunnel during the drain.** No such check exists in a pod that is
  running normally, and adding one is a change of the proxy's model, not of its shutdown. The drain's bound
  is never longer than the exposure of the running pod, which is the reason it is accepted here.
- **A sidecar or a proxy in front of LiteLLM to drain it.** One more process to run, secure and size for a
  wait that the grace period already gives, with the same 360 second bound. The gateway's grace period is the
  bound; a LiteLLM drain setting, if one comes, would replace it.
- **A `Recreate` strategy or a `PodDisruptionBudget`.** Both make an update wait for the old pod, which the
  need excludes; the new pod starts first.

## Consequences

- An old pod keeps its requests and limits until it is gone, up to the grace period: a namespace quota needs
  room for it. A node drain waits for it.
- A call longer than `drainSeconds` is still cut; an operator raises both numbers.
- The API's pods roll once on the upgrade: their `checksum/config` changes even with the egress off (measured
  by rendering before and after).
- A tunnel's rights are checked when it opens only; the drain does not add a re-check.
- The drain waits for the connections open at the signal only: one opened during the drain is answered 503
  (or cancelled at the end) and never holds the pod past the last of them.

## What was not proved

- The cluster test (`tests/cluster/test_update_keeps_agents_at_work.py`) is written, collected and linted,
  **not executed**; it runs nightly on a cluster.
- That `sleep` exists in the LiteLLM image (the `preStop` command) was not checked: Docker is refused where
  this was written. For the egress proxy, which runs the API image, it was read and not pulled: its runtime
  stage is `python:3.12-slim-bookworm` (`docker/api.Dockerfile`), a Debian base whose `coreutils` ships `sleep`.
  If it is absent anywhere, the kubelet logs a failed hook and goes on to the signal: a degraded drain.
- The chart's `kubeconform` step was not run where this was written (`helm` was).
- The personal-subscription harness was not measured with a drained proxy.
