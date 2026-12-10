# 0280 — An outpost runs on Docker without Kubernetes, as a supported mode

- **Status**: accepted, 2026-12-10 (owner decision 4 of 2026-12-10: "Docker-only outposts (no Kubernetes)
  become an officially supported mode: a docker-compose file and a systemd unit, documented and tested in
  CI"); story OR-1210-outpost-docker.
- **Concerns**: `deploy/outpost/` (`compose.yaml`, `tranibor-outpost.service`, `outpost.env.example`), the
  daemon (`tranibor_outpost.daemon`, the `heartbeat` file; `tranibor_outpost.cli`, the command `health`), the
  console's install and enrolment cards (`apps/web/src/lib/outpost-install.ts`, `outpost-bundle.json` written
  by `tools/outpost_bundle.py`), the CI job `outpost-docker`; extends
  [ADR 0147](0147-an-outpost-only-dials-out.md) (the outpost) and
  [ADR 0148](0148-the-outpost-door-is-a-third-door-with-its-own-contract.md) (the door), changes neither
  contract.

## Context

An outpost's daemon ships as an image and a Helm chart (S65-15, S65-16). The chart is the only installation
the repository described and tested; outside Kubernetes the guide said "run the image under your own
supervisor" and "the repository ships no service unit and no compose file". The console showed a bare
`docker run` with the token on its command line. Many organisations that want an outpost have a machine in
the network to reach and no cluster there: for them the supported path was "operate a cluster first".

## Decision

1. **Docker Compose under systemd is a supported way to run an outpost**, beside the chart. The release
   ships `deploy/outpost/compose.yaml` and `deploy/outpost/tranibor-outpost.service`; the guide's section
   "Running on Docker, with systemd" (`docs/outpost-operator.md`) describes installing, enrolling, upgrading
   and uninstalling, and `docs/outposts.md` says what differs from the chart. The console's page of an
   outpost shows both files whole, with the policy file, the release and every command filled in.
2. **The compose file pins the release by version and digest.** Its image is
   `<registry>/<prefix>-outpost:${TRANIBOR_VERSION}@${TRANIBOR_OUTPOST_DIGEST}`, both required variables of
   `outpost.env`, the digest being the one `cosign verify` prints for that release. Compose refuses to start
   without it; nothing at start checks the signature again.
3. **Locked down as the chart's pod**: uid 1000, a read-only root filesystem, every capability dropped, no new
   privileges, no port, no host network, no Docker socket. One writable volume (`state`) holds the identity,
   the journal, the heartbeat and the audit log; the policy file and the credentials are mounted read-only.
4. **No NetworkPolicy exists on Docker, and the host must give the isolation.** The documentation says so
   plainly: outbound HTTPS to the door, DNS and the policy's servers, nothing inbound, on the machine's
   firewall or the network's edge. The repository ships no firewall rule: the door's addresses and the
   servers are the operator's.
5. **Enrol once, then run.** Before each start the unit runs `docker compose run --rm enrol`, which enrols
   only an instance without `identity/instance.json` and otherwise does nothing. The token comes from
   `enrolment.env`, a file only root reads, through systemd's `EnvironmentFile` and to the `enrol` container
   alone: never in the unit, the compose file or a command line. A missing or refused token lets `run` exit 2.
6. **systemd supervises; it does not restart what a restart cannot mend.** The unit keeps `docker compose up`
   in the foreground (the daemon's lines in the journal), sets Docker's restart policy to `no`, restarts on
   failure, and never after exit code 2 (cannot start), 3 (protocol too old) or 4 (revoked). Run without the
   unit, Docker restarts the container (`unless-stopped`).
7. **A health check that dials nothing.** The daemon still listens on nothing (ADR 0147 §1). `run` touches
   `heartbeat` in its state directory each time the door answers (a pending instance's refusal included) and
   removes it when it starts; `tranibor-outpost health` exits 1 when the file is missing or older than
   `--max-age` (120 s). The compose file uses it as Docker's health check. No port, no endpoint.
8. **Proven in CI** by the job `outpost-docker`: the image built from the commit and pushed to a registry on
   the runner (the file pins a digest), the shipped compose file started against the contract's fake door,
   and `docker compose config` and `systemd-analyze verify` on the two files; a skip fails the job.

## Limits

- **Not proven**: the unit started by a booted systemd (CI verifies it and runs the commands it runs, not the
  unit), journald in the path, the platform's own door in that test (the bench and the cluster test have it),
  TLS or a proxy on that path, a tool call to an MCP server from the container, and the host's firewall.
- **One instance per machine** with this compose file; a second instance is a second machine.
- **Linux with systemd and Docker Engine 25 or later** (the health check's start interval). Podman, Docker
  Desktop and Windows are not covered by the support.
- **uid 1000** is the image's user; on a host where uid 1000 is a person's account, that person can read the
  credentials given to the container. The guide recommends a machine of its own.

## Consequences

- An organisation without a cluster has a documented, tested way to run an outpost; the console stops
  showing a `docker run` with the token on its command line.
- `tranibor-outpost health` and the heartbeat are part of the daemon for every mode; the chart does not use
  them (its pod has no probe), and could.
- `deploy/outpost/compose.yaml` and the unit spell the publishing identity and are derived files
  (`tools/publishing_identity.py`); the console's copy is written from them (`tools/outpost_bundle.py`) and a
  test refuses any divergence.
