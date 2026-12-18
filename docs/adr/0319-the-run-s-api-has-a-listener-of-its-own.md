# 0319 — The run's API has a listener of its own

- **Status**: proposed, 2026-12-17 (issue #1061, origin S47-02; the product owner chose its first option)
- **Concerns**: `apps/api/src/tranibor_api/listener_split.py`, `serve.py`, `config.py` (`internal_port`,
  `internal_also_on_public_port`), `rate_limit.py`; `docker/api.Dockerfile` (the command); the chart
  (`global.internalApiPort`, `tranibor-api.internalListener`, `networkPolicies.runnerNamespaces`, the API's
  Service, Deployment and run door route, `tranibor-runner-egress`, `tranibor-api-ingress`); builds on
  [ADR 0144](0144-the-run-s-api-answers-only-where-runs-are.md) and S47-02

## Context

The sign-in and webhook rate limit keys on the address the nearest trusted proxy saw. The chart trusts every
private range (`tranibor-api.trustedProxyCidrs`), so that the gateway and the console's Next server are
believed. Runner pods run agent code, have an address inside those ranges on any cluster with a private pod
network, and call the API directly: it is where they report. A peer inside a trusted range may write its own
`X-Forwarded-For`, so agent code could send `POST /api/v1/webhooks/github` 600 times a minute per replica with
GitHub's address in the header. The limiter counts before the route checks a signature; GitHub's real
deliveries, which come through the ingress with that address, got `429`, and GitHub does not redeliver by
itself. Narrowing the ranges does not help on a flat pod network, where the gateway, the console and the
runners draw from one pod CIDR.

## Decision

1. **The API process listens on a second port, for the run's API alone.** `TRANIBOR_INTERNAL_PORT` (chart:
   `global.internalApiPort`, default `8001`) opens a second listener on the same application, in the same
   process and event loop (`serve.py`, the image's command): the lifespan runs once, on the public listener.
2. **Each port serves one door, decided by the connection's local port** (`scope["server"]`, which no client
   writes), in a middleware outside the rate limiter (`listener_split.py`):
   - the internal port serves `/api/v1/internal` and nothing else: any other path is the 404 of an unknown
     route, refused before the limiter counts it, so a runner's forged `X-Forwarded-For` spends nothing;
   - the public port refuses `/api/v1/internal` the same way.
   The `/healthz` and `/readyz` probes and the metrics stay on the public port.
3. **The network matches.** The runners' policy (`tranibor-runner-egress`), the egress proxy's and LiteLLM's
   open the internal port and not the public one. A new ingress policy for the API pods
   (`tranibor-api-ingress`) admits the entrance and the monitoring to the public port, the platform's own
   pods to both, and runner pods (this namespace, and `networkPolicies.runnerNamespaces`) to the internal
   port only; `tranibor-allow-ingress` no longer selects the API's pods. The Service carries both ports, the
   run door's route goes to the internal one, and the console keeps the public one.
4. **Everything told to call back names the internal port.** `global.internalApiUrl` defaults to
   `http://tranibor-api:8001` (a helper, `tranibor.internalApiUrl`, used by the API, the workers, LiteLLM, the
   egress proxy and the outbound relay); an operator's own value is kept as written.
5. **`trustedProxyCidrs` keeps the private ranges** (the gateway and the console are in them), but the runners
   are no longer in a position to use it: the public port is closed to them by the network, and the internal
   port ignores proxies, since it serves nothing that is rate-limited.
6. **One listener remains the default of the code, and of the compose installs.** Without
   `TRANIBOR_INTERNAL_PORT` the API serves everything on `port`, as before. Compose and the personal bundle
   keep their one port: their runners are containers of one Docker network, no policy tells their addresses
   apart, and the personal bundle trusts one hop (`TRANIBOR_TRUSTED_PROXY_HOPS=1`), the edge, whose entry is
   the only one the API reads. `global.internalApiPort: 0` renders the same single listener in the chart.
7. **A transition for runs in flight.** A run that began before the upgrade was told `:8000` and calls there
   until it ends (a suspended sandbox can wait days). `tranibor-api.internalListener.alsoOnPublicPort: true`
   keeps the public port serving the run's API (logging `internal_api.on_public_port`) and the runners'
   policy open to it. It is meant for the upgrade only: while it is on, #1061 is open again.

## Alternatives rejected

- **`untrustedCidrs`, checked before `trustedProxyCidrs`.** It needs a pod-network layout the chart does not
  control (a pool of their own for runners). It stays possible for an operator, and does not replace this.
- **Trusting proxies by identity (a service account, mTLS).** A mesh the chart does not require.
- **A second process on the second port.** Two copies of the lifespan's loops (relay, retention, metrics) in
  one pod, for a port.
- **Refusing on the runners' address alone.** The API cannot tell a runner's address from the console's on a
  flat pod network; that is the reason for the issue.

## Consequences

- An operator who wrote `global.internalApiUrl` with the Service's port 8000 must change it to 8001 (or empty it),
  or set `alsoOnPublicPort` for as long as it takes. The upgrade note says so.
- The API's pods have one more port, and a NetworkPolicy of their own: a cluster whose policies the chart does
  not own admits the runners to the internal port.
- What this does not prove: a real cluster with a CNI that enforces the policies. The tests render the chart and
  prove the API's two doors on real sockets; the walls themselves are the CNI's. Where policies are not
  enforced, the public port is reachable from a runner as before, and its limit is the one of S47-02.
