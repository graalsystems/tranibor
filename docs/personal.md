# A personal installation

One person runs Tranibor for themself, on their own computer, and uses it from the console there and,
through a relay, from their phone
([ADR 0228](adr/0228-a-personal-installation-is-one-person-s-production.md)). It is that person's
production: `TRANIBOR_ENV=personal`, with every refusal staging and prod carry, one member held by the
database, and no password. It is not the development install (`compose.yaml` at the root, `dev`, see
[Getting started](getting-started.md)), and not an organisation's single-node installation
([Deployment](deployment.md)).

> Where this page and the files disagree, the files win: the bundle is `deploy/personal/compose.yaml`
> and its edge `deploy/personal/Caddyfile`, both read by `tests/deploy/test_personal_compose.py`.

## What runs

Everything comes from published images: the release's `tranibor-api`, `tranibor-orchestrator` and
`tranibor-web` at one version, and third-party images pinned by digest. Nothing is built on the
computer.

| Service | What it is | Reaches |
|:--|:--|:--|
| `edge` | Caddy: the only service that publishes a port, on `127.0.0.1`; it names the door of every request | the API and the console |
| `api`, `worker`, `migrate` | the platform; the workers place every run at the person's runner (executor `outpost`) and start no container | PostgreSQL, Temporal, the object store |
| `web` | the console | the API, through the edge |
| `postgres` | PostgreSQL with pgvector, `fsync` on, on a named volume | — |
| `temporal` | Temporal on the same PostgreSQL, as its own role, payloads encrypted | — |
| `objectstore` | RustFS, the files of work items | — |
| `egress` | the per-run egress proxy, the `runs` network's one way out | the outside world, the API through the edge |
| `litellm` (profile `gateway`) | an optional model gateway; runs on the person's subscription need none | a provider |
| `runner` (profile `runner`) | the person's own runner, `choregos-outpost`: the only container that mounts the Docker socket | the edge, on `runs` |

No platform container mounts the Docker socket: whoever holds it can `docker inspect` the container
that carries the person's subscription token
([ADR 0227](adr/0227-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§6). The subscription itself lives in the runner's own store, given on standard input; no file of the
bundle names it, and no service can be handed one (no `env_file`, no pass-through variable).

## Two doors

The edge listens once per door and sets `X-Choregos-Door` from the listener, over whatever a client
sent. The API reads the door from that header alone, never from `Host`, and answers 421 to a request
without one (`/healthz` and `/readyz` excepted).

| Path | Loopback door (`http://127.0.0.1:8700`, and `http://edge:8080` on `runs`) | Relay door (TLS, behind the relay agent) |
|:--|:--|:--|
| `/api/v1/internal/*` (the run's API), `/outposts/*` (the outposts' door) | the API | 404, at the edge and at the API |
| `/api/*`, `/mcp`, `/a2a/*`, the CLI's downloads | the API | the API |
| `/healthz`, `/readyz` | the API | the console (a 404 page) |
| everything else (`/auth/owner`, `/pair` and every page) | the console | the console |

The relay listener (8443 inside the edge) is published nowhere. It accepts a connection only with a
PROXY v2 header, which carries the phone's address, and announces no HTTP/3. The relay agent that
reaches it, its certificate by ACME through the passthrough and `choregos local relay` are not built
yet (S87-43): until then the listener holds a certificate of the edge's own and no phone can reach it.
See [Running a relay](relay.md).

## The data directory

`choregos local init` (S87-28, not built yet) writes one directory, outside the bundle:

| File | What | Mounted |
|:--|:--|:--|
| `secrets.env` | every secret, mode 0600 (the list is `x-secrets-env` in the compose file) | nowhere: compose reads it with `--env-file`, and each service is given only the variables it names |
| `owner.key` | the private half of the owner key, mode 0600; `choregos local open` signs tickets with it | nowhere |
| `owner.pub` | its public half | read-only, into the API alone |
| `runner/policy.yaml` | the runner's policy: the door it dials (`http://edge:8080`), the door keys it pins, and its `runs` block, whose `network` is `choregos_runs` by default, the bundle's `runs` network | read-only, into the runner (profile `runner`) |
| `litellm.yaml` | the gateway's models (profile `gateway`) | read-only, into `litellm` |

`secrets.env` holds the session secret, the database passwords (the superuser's reaches PostgreSQL
alone), `TRANIBOR_SECRETS_KEKS`, the Temporal codec keys, the run-token key, the outposts' door signing
key, the egress proxy's report key, the gateway's master key, the object store's keys and the VAPID
key. Compose refuses to start without each one and names the file.

The database, the object store and the edge's certificates live on named volumes
(`choregos-personal-*`), kept by `down` and deleted by `down -v`.

## Starting it by hand

Until `choregos local up` exists, with a data directory written as above:

```bash
export TRANIBOR_VERSION=<the release> TRANIBOR_DATA_DIR=<the data directory> TRANIBOR_OWNER_EMAIL=<you>
docker compose -f deploy/personal/compose.yaml --env-file "$TRANIBOR_DATA_DIR/secrets.env" up -d
# Your own runner, if the CLI does not run it beside the stack:
docker compose -f deploy/personal/compose.yaml --env-file "$TRANIBOR_DATA_DIR/secrets.env" --profile runner up -d
```

| Variable | Default | What |
|:--|:--|:--|
| `TRANIBOR_VERSION` | none (required) | the release of the images, the CLI's own |
| `TRANIBOR_DATA_DIR` | none (required) | the data directory |
| `TRANIBOR_OWNER_EMAIL` | none (required) | the one person's address |
| `TRANIBOR_LOOPBACK_PORT` | `8700` | the loopback port of the console |
| `TRANIBOR_PUBLIC_URL` | the loopback URL | the relay's URL, once the relay is set up |
| `TRANIBOR_RELAY_HOST` | `relay.invalid` | the relay door's name, `<id>.<relay-domain>` |
| `TRANIBOR_OUTPOSTS_DOOR_URL` | `http://edge:8080` | the outposts' door, as the runner reaches it |
| `TRANIBOR_BOOTSTRAP_ORG`, `TRANIBOR_BOOTSTRAP_ORG_NAME` | `personal`, `Personal` | the installation's one organisation |
| `TRANIBOR_DOCKER_SOCKET`, `TRANIBOR_DOCKER_GID` | `/var/run/docker.sock`, `0` | the engine's socket the runner mounts, and its group on the host |

Compose reads a variable from the shell before it reads `secrets.env`: a `TRANIBOR_*` variable exported
in the shell for another installation, the development one for instance, wins over the file. Start the
bundle from a shell that exports none.

## Recorded, and not prevented

- **The computer's account is the owner.** Whoever runs as the owner's user on the computer, a person or
  malware, can read the owner key, `secrets.env` and the database's volume, and sign an owner ticket.
  The person's runner holds the Docker socket, which is root on the host. Nothing here mitigates it.
- **Separation of duties is gone, on purpose.** The one person proposes, through their agents, and
  approves. ADR 0228 §3 asks a fresh sign-in for each such decision and records it `sole_member: true`
  (`tranibor_api/personal_installation.py`): it proves the person was there, not that a second person
  looked.
- **Recovery is the person's.** A lost computer is a restore from a backup plus the data directory, kept
  elsewhere: without `secrets.env`, the sealed secrets and the Temporal histories cannot be read.

## Not built, not proved

- No personal installation has run end to end: the CI job that starts the bundle to a finished work
  item is S87-32. What `tests/deploy/test_personal_compose.py` proves is what the two files say.
- The workers offer each run to the person's runner (executor `outpost`), and the runner's daemon runs
  what it takes in docker mode. Two things stand between them in this bundle. The `tranibor-outpost`
  image carries no Docker CLI, which docker mode calls, so the `runner` profile's daemon cannot start a
  run yet (S87-29). And a run on the `runs` network has no way out: an offer names no proxy but one on
  the runner's own loopback (`tranibor_core.offer_environment`), and the daemon gives its runs none, so
  the egress proxy serves nobody and a run on a subscription cannot reach its provider.
- `choregos local` (init, up, open, status, doctor) is S87-28; the runner beside the stack is S87-29;
  backups and their restore are S87-30.
- A runner run natively on the computer, outside the `runner` profile, reaches the door at
  `http://127.0.0.1:8700` while the door's origin is `http://edge:8080`: one of the two must change
  before S87-29 can enrol it.
