# A personal installation

One person runs Tranibor for themself, on their own computer, and uses it from the console there and,
through a relay, from their phone
([ADR 0242](adr/0242-a-personal-installation-is-one-person-s-production.md)). It is that person's
production: `TRANIBOR_ENV=personal`, with every refusal staging and prod carry, one member held by the
database, and no password. It is not the development install (`compose.yaml` at the root, `dev`, see
[Getting started](getting-started.md)), and not an organisation's single-node installation
([Deployment](deployment.md)).

> Where this page and the files disagree, the files win: the bundle is `deploy/personal/compose.yaml`
> and its two edges `deploy/personal/Caddyfile` and `deploy/personal/Caddyfile.relay`, all read by
> `tests/deploy/test_personal_compose.py`.

## What runs

Everything comes from published images: the release's `tranibor-api`, `tranibor-orchestrator` and
`tranibor-web` at one version and by the release's digest, and third-party images pinned by digest.
Nothing is built on the computer.

| Service | What it is | Reaches |
|:--|:--|:--|
| `edge` | Caddy, the loopback door: the only service that publishes a port, on `127.0.0.1`, and the run door on `runs` | the API and the console |
| `edge-relay` | Caddy, the relay door: published nowhere, it listens on its own address on the `relay` network alone | the API and the console |
| `api`, `worker`, `migrate` | the platform; the workers place every run at the person's runner (executor `outpost`) and start no container | PostgreSQL, Temporal, the object store |
| `web` | the console | the API, through the edge |
| `postgres` | PostgreSQL with pgvector, `fsync` on, on a named volume | — |
| `temporal` | Temporal on the same PostgreSQL, as its own role, payloads encrypted | — |
| `objectstore` | RustFS, the files of work items | — |
| `egress` | the per-run egress proxy, the `runs` network's one way out | the outside world, the API through the edge |
| `litellm` (profile `gateway`) | an optional model gateway; runs on the person's subscription need none | a provider |
| `runner` (profile `runner`) | the person's own runner, `tranibor-outpost`: the only container that mounts the Docker socket | the edge, on `runs` |

No platform container reaches the Docker socket, by a mount, a directory above it, the runner's mounts
or namespaces, a device or a capability: whoever holds it can `docker inspect` the container that
carries the person's subscription token
([ADR 0241](adr/0241-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§6). The subscription itself lives in the runner's own store, given on standard input, and at rest on
the runner's volume, which no other container mounts; no file of the bundle names it, and no service can
be handed one (no `env_file`, no pass-through variable).

## Two doors

Each door has its own edge, and each edge sets `X-Tranibor-Door` from its listener, over whatever a
client sent. The API reads the door from that header alone, never from `Host`, and answers 421 to a
request without one (`/healthz` and `/readyz` excepted).

A listener answers on every network its container joins, so the two doors are two containers on
different networks. `edge` serves the loopback door on `platform` and `runs`; `edge-relay` serves the
relay door on `platform` and `relay`, and its listener binds the container's own address on `relay`
(`10.231.89.2` in `10.231.89.0/29` by default; `TRANIBOR_RELAY_SUBNET` and
`TRANIBOR_RELAY_EDGE_ADDRESS` move both when the computer already uses that range). A run on `runs`
cannot reach the relay listener, nor present it a PROXY header naming an address of its choosing, and
whatever joins `relay` cannot reach the loopback listener.

| Path | Loopback door (`http://127.0.0.1:8700`, and `http://edge:8080` on `runs`) | Relay door (TLS, behind the relay agent) |
|:--|:--|:--|
| `/api/v1/internal/*` (the run's API), `/outposts/*` (the outposts' door), `/api/v1/auth/owner` (the owner ticket's exchange) | the API | 404, at the edge and at the API |
| `/auth/owner` (the console's page that posts an owner ticket) | the console | 404, at the edge |
| `/api/*`, `/mcp`, `/a2a/*`, the CLI's downloads | the API | the API |
| `/healthz`, `/readyz` | the API | the console (a 404 page) |
| everything else (`/pair` and every page) | the console | the console |

The relay listener (8443 inside `edge-relay`) is published nowhere. It accepts a connection only with a
PROXY v2 header, which carries the phone's address, and announces no HTTP/3. The relay agent that
reaches it (on `relay`, by the name `edge`), its certificate by ACME through the passthrough and
`tranibor local relay` are not built yet (S89-43): until then the listener holds a certificate of the
edge's own and no phone can reach it. See [Running a relay](relay.md).

## The data directory

`tranibor local init` (S89-28, not built yet) writes one directory, outside the bundle:

| File | What | Mounted |
|:--|:--|:--|
| `secrets.env` | every secret, mode 0600 (the list is `x-secrets-env` in the compose file) | nowhere: compose reads it with `--env-file`, and each service is given only the variables it names |
| `release.env` | the release to run, `TRANIBOR_VERSION`, and the digest of each of its images the bundle runs (the list is `x-release-env`); `tranibor local up` writes it from the signed release (S89-28) | nowhere: compose reads it with a second `--env-file` |
| `owner.key` | the private half of the owner key, mode 0600; `tranibor local open` signs tickets with it | nowhere |
| `owner.pub` | its public half | read-only, into the API alone |
| `runner/policy.yaml` | the runner's policy: the door it dials (`http://edge:8080`), the door keys it pins, and its `runs` block, whose `network` is `tranibor_runs` by default, the bundle's `runs` network, and whose `egress_proxy` is `http://egress:3128`, the bundle's egress proxy on it | read-only, into the runner (profile `runner`) |
| `litellm.yaml` | the gateway's models (profile `gateway`) | read-only, into `litellm` |

`secrets.env` holds the session secret, the database passwords (the superuser's reaches PostgreSQL
alone), `TRANIBOR_SECRETS_KEKS`, the Temporal codec keys, the run-token key, the outposts' door signing
key, the egress proxy's report key, the gateway's master key, the object store's keys and the VAPID
key. Compose refuses to start without each one and names the file. `ANTHROPIC_API_KEY` and
`OPENAI_API_KEY`, the optional gateway's provider keys, are API keys, never a subscription token: the
gateway's third-party image refuses no shape at start, as the API and the workers do, and `docker
inspect` shows its environment.

The database, the object store, the runner's state and the relay edge's certificates live on named
volumes (`tranibor-personal-*`), kept by `down` and deleted by `down -v`. A backup (S89-30) holds the
database and the object store, the person's data (`x-backups` in the compose file), and never the
others: the runner's state holds the subscription token and the runner's identity key, the relay edge's
volumes the certificate's key and Caddy's internal CA key.

## Starting it by hand

Until `tranibor local up` exists, with a data directory written as above and a `release.env` holding
`TRANIBOR_VERSION=<the release>` and, for each of `api`, `orchestrator`, `web` and `outpost`,
`TRANIBOR_<COMPONENT>_DIGEST=sha256:<digest>`: the digest the image's verified signature names (`cosign
verify … --output json`, as [Deployment](deployment.md) verifies a release's images), never one read
from a tag you have not verified.

```bash
export TRANIBOR_DATA_DIR=<the data directory> TRANIBOR_OWNER_EMAIL=<you>
docker compose -f deploy/personal/compose.yaml --env-file "$TRANIBOR_DATA_DIR/secrets.env" \
  --env-file "$TRANIBOR_DATA_DIR/release.env" up -d
# Your own runner, if the CLI does not run it beside the stack: the same command with `--profile runner`.
```

| Variable | Default | What |
|:--|:--|:--|
| `TRANIBOR_VERSION` | none (required, `release.env`) | the release of the images, the CLI's own |
| `TRANIBOR_API_DIGEST`, `TRANIBOR_ORCHESTRATOR_DIGEST`, `TRANIBOR_WEB_DIGEST`, `TRANIBOR_OUTPOST_DIGEST` | none (required, `release.env`) | each image's digest in that release |
| `TRANIBOR_DATA_DIR` | none (required) | the data directory |
| `TRANIBOR_OWNER_EMAIL` | none (required) | the one person's address |
| `TRANIBOR_LOOPBACK_PORT` | `8700` | the loopback port of the console |
| `TRANIBOR_PUBLIC_URL` | the loopback URL | the relay's URL, once the relay is set up |
| `TRANIBOR_RELAY_HOST` | `relay.invalid` | the relay door's name, `<id>.<relay-domain>` |
| `TRANIBOR_RELAY_SUBNET`, `TRANIBOR_RELAY_EDGE_ADDRESS` | `10.231.89.0/29`, `10.231.89.2` | the `relay` network, and the relay edge's address in it, which its listener binds |
| `TRANIBOR_OUTPOSTS_DOOR_URL` | `http://edge:8080` | the outposts' door, as the runner reaches it |
| `TRANIBOR_BOOTSTRAP_ORG`, `TRANIBOR_BOOTSTRAP_ORG_NAME` | `personal`, `Personal` | the installation's one organisation |
| `TRANIBOR_DOCKER_SOCKET`, `TRANIBOR_DOCKER_GID` | `/var/run/docker.sock`, `0` | the engine's socket the runner mounts, and its group on the host |

Compose reads a variable from the shell before it reads `secrets.env`: a `TRANIBOR_*` variable exported
in the shell for another installation, the development one for instance, wins over the file. Start the
bundle from a shell that exports none.

## What a run on the subscription spends

A run placed on the person's runner, on their own subscription
([ADR 0241](adr/0241-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§3 and §7), costs the installation nothing it can measure, and the platform does not pretend to:

- Nothing is reserved and no gateway key is minted: the run offered to the runner carries none, and its
  row names none (`runs.gateway_key_id` stays empty).
- No USD budget counts it: not the work item's, the project's day, the organisation's month, nor the
  agent's day or month, which count what runs spend on the gateway. It starts on a work item whose budget
  earlier gateway runs spent, and its result stands there, where a gateway run goes to a person on
  `budget`. Its line raises no budget alert and suspends no agent, and neither do its free tool calls (a
  tool at no price, or a call the platform refused before it left). A tool call it pays for, a priced
  search or read, is the organisation's money: it counts, raises its alerts and, past the agent's monthly
  cap, suspends the agent.
- A status is not a budget: an agent its gateway runs got suspended for its monthly budget runs nothing, a
  run on the subscription included, until a person resumes it.
- The run keeps the stage's nominal `budget.usd`, which the contract requires and from which nothing is
  reserved; it is not a budget, and the agent is not told it: its task names its turns and minutes, and no
  dollar. An extension's admission check sees the run as `credential: subscription`, with `budget_usd` 0.
- What still bounds it: `max_turns` (in the step the runner reads: past it, the runner stops the vendor's
  CLI), `max_minutes` (which the offer carries to the runner; past it, plus ten minutes, the platform closes
  the run and withdraws its offer) and the tool-call caps.
- At its end it is booked as one line of the cost ledger of kind `subscription`: cost 0, the provider
  (`anthropic`), the model marked `(subscription)`, no token and no model-call count, and the run's tokens
  say `priced_by: none` and `unmeasured`. No spend is read at a gateway. `kind=subscription` keeps those
  lines alone in the cost reports (`GET /projects/{id}/costs`, `/orgs/{org}/costs` and both CSV exports).

What the vendor counted against the person's plan is theirs to read on the vendor's side.

## The starter

A fresh installation is usable at once (ADR 0242 §8). At start-up, once the bootstrap has made the owner
(`TRANIBOR_BOOTSTRAP_ADMINS`, a member of `TRANIBOR_BOOTSTRAP_ORG`), the API seeds the starter into the
owner's personal space (`tranibor_api/personal_seed.py`), in the personal posture only:

- it installs the offline plugin `personal-assistant` at the version the image's `plugins.lock` names, after
  the plugins it requires (`requests`), through the default plugins' own path: every check of the supply chain
  and of the lock, recorded as the platform's (`default`). It approves nothing on anyone's behalf: a starter,
  or a plugin it requires, that the second administrator's gate would hold (one that brings a server, a
  high-risk skill; ADR 0093 §4) is refused, and the owner may still install it themselves through the gate.
  What the organisation already has must be what was checked: a `personal-assistant` installed earlier at
  another version, or a required plugin outside the starter's range, refuses the seed;
- the owner's personal space takes its template `personal-request`, whose workflow becomes the space's
  default. The space is created then if the owner has none; one a conversation or a task opened earlier keeps
  every workflow it has;
- a space the seed creates gets the template's policy (no network host, the agent CLI's web tools off) with
  `sandbox.personal_runner` exactly `{placement: required, credential: [subscription]}`, the posture's
  defaults, written down. A space opened earlier keeps its own policy, whatever the owner set in it: when its
  `sandbox.personal_runner` still holds the schema's defaults (`never`, `[gateway]`, which the posture already
  reads as these values), its next version is the same document with those two values set, recorded
  `policy.put` by the platform (`reason: personal_seed`), the earlier version kept; any other value there is
  the owner's choice and nothing is written. The template's own network restrictions are not imposed on such
  a space. Either way its runs go to the owner's runner, on their subscription, and nowhere else: without a
  runner a run is refused, never run on the platform
  ([ADR 0241](adr/0241-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
  §2);
- every agent stage of the starter runs on `claude-code`, the vendor's own CLI, because each agent actor of
  its workflows names it itself. The starter is read from its verified archive and checked before anything is
  written: one whose agent actor names another backend, or none (its agent's spec or the space's default
  would then choose), or whose policy promises a guard nobody enforces, is refused whole.

The seed is recorded once, in the organisation's settings (`personal_starter`) and the audit trail
(`personal_seed.seeded`): the next start writes nothing, and what the person changed afterwards (the policy,
the default workflow, an uninstalled plugin) stays as they left it. It never stops the API: a lock without a
`personal-assistant` entry logs `personal_seed.starter_unavailable` at each start and does nothing else, and
any refusal on the way (a requirement the lock cannot meet included) rolls the whole seed back and logs
`personal_seed.failed`. Neither is recorded, so a later start, after an upgrade whose lock carries the
starter, seeds it. Two starts at once seed once: the seed holds the organisation's row (`FOR NO KEY UPDATE`),
which leaves every other write for the organisation free meanwhile.

The personal space is listed nowhere (ADR 0134): the console has no page for it yet, so the seeded starter is
not shown to its owner.

## Recorded, and not prevented

- **The computer's account is the owner.** Whoever runs as the owner's user on the computer, a person or
  malware, can read the owner key, `secrets.env` and the database's volume, and sign an owner ticket.
  The person's runner holds the Docker socket, which is root on the host. Nothing here mitigates it.
- **Separation of duties is gone, on purpose.** The one person proposes, through their agents, and
  approves. ADR 0242 §3 asks a fresh sign-in for each such decision and records it `sole_member: true`
  (`tranibor_api/personal_installation.py`): it proves the person was there, not that a second person
  looked.
- **Recovery is the person's.** A lost computer is a restore from a backup plus the data directory, kept
  elsewhere: without `secrets.env`, the sealed secrets and the Temporal histories cannot be read.

## Not built, not proved

- No personal installation has run end to end: the CI job that starts the bundle to a finished work
  item is S89-32. What `tests/deploy/test_personal_compose.py` proves is what the two files say.
- The workers offer each run to the person's runner (executor `outpost`), and the runner's daemon runs
  what it takes in docker mode. The `tranibor-outpost` image carries no Docker CLI, which docker mode
  calls, so the `runner` profile's daemon cannot start a run yet (S89-29).
- A run's way out is built and tested in parts, never end to end. The daemon starts no run on a network
  Docker does not keep internal, and hands each run's runner its policy's `runs.egress_proxy` (by default
  this bundle's `egress` service, `http://egress:3128`) with `TRANIBOR_EGRESS_AUTH=run`; the runner holds
  its agent to the run's `Permissions` on its loopback CONNECT listener and sends what that lets through to
  the proxy, which asks the API what the run may reach: a subscription run's provider's host
  (`api.anthropic.com`) and no other run's. No test has a real run's tunnel cross the edge, the proxy and
  the provider (S89-32), and a runner on another machine than this bundle has no egress proxy on its runs
  network.
- The core's `plugins/offline/plugins.lock` has no `personal-assistant` entry yet: the plugin (PP-01, in
  the agents repository) is not published, so every start logs `personal_seed.starter_unavailable`
  and the owner's personal space gets no starter until a release's lock carries it. Locking it moves
  `requests` too, from 1.1.2 to 1.1.4, the first version PP-01 accepts (`uv run python -m
  tools.plugins.update_lock --plugin personal-assistant@0.1.0 --plugin requests@1.1.4`, with cosign v3);
  with `requests` 1.1.2 the seed is refused, and says so.
- `tranibor local` (init, up, open, status, doctor) is S89-28; the runner beside the stack is S89-29;
  backups and their restore are S89-30. Until S89-28, nothing writes `release.env` from a verified
  signature, and nothing refuses a subscription token's shape in the values compose hands the
  containers: `tranibor local up` is to refuse one (`tranibor_core.subscription_credentials`) in each
  entry of `secrets.env` and in each shell variable the bundle names, the gateway's provider keys
  included, before it starts anything.
- The relay listener's isolation rests on the container engine keeping its networks apart: proved with
  Docker and the bundle's Caddy by `tests/deploy/test_personal_edge_networks.py` (skipped where no
  Docker engine answers), which starts the two edges as the bundle places them; not tried under Podman
  or Docker Desktop, and not with the whole bundle started (S89-32).
- A runner run natively on the computer, outside the `runner` profile, reaches the door at
  `http://127.0.0.1:8700` while the door's origin is `http://edge:8080`: one of the two must change
  before S89-29 can enrol it.
