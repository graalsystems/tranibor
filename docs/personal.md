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
| `edge-relay` | Caddy, the relay door (profile `relay`, started by `tranibor local relay enable`): published nowhere, it listens on its own address on the `relay` network alone, and obtains its certificate by ACME TLS-ALPN-01 | the API and the console |
| `relay-agent` | the installation's side of the relay (profile `relay`): dials the relay's own host, holds one signed control session, and splices each phone connection to `edge-relay` behind a PROXY v2 header; it listens on nothing and keeps its key in a volume no backup holds | the relay's own host, `edge-relay` |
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
([ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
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
PROXY v2 header, which carries the phone's address, and announces no HTTP/3. The relay agent reaches it
(on `relay`, by the name `edge`), and the listener's certificate is obtained by ACME TLS-ALPN-01 through the
relay's passthrough: the certificate authority's validation connection crosses the relay and the agent like a
phone's. See [Running a relay](relay.md).

### Reaching it from a phone: `tranibor local relay`

```
tranibor local relay enable --relay https://<the relay's own host>
tranibor local relay status
tranibor local relay disable
```

`enable` runs the agent's pairing in a container of the bundle: it shows a code, you enter it in your relay
account, the relay draws the installation's name (`<id>.<relay-domain>`, 60 random bits; nobody chooses one)
and the stack is recreated with `TRANIBOR_PUBLIC_URL` set to it, the relay door's edge and the agent started.
There is no default relay: the hosted one's address is not decided, and a self-hosted relay is its peer, so
`--relay` (or `TRANIBOR_RELAY_URL`) names it. `disable` stops both, forgets the agent's key and goes back to
the loopback URL; remove the installation from your relay account too, which `disable` cannot do.
**Passkeys are bound to the hostname**: registering, enabling, disabling or changing relay each mean
registering them again on the name you use. The relay sees your phone's address, the time and the size of
each connection and never a byte of what is said (ADR 0244).

## The data directory

`tranibor local init` (S89-28) writes one directory, outside the bundle (`~/.local/share/tranibor` on Linux,
`~/Library/Application Support/Tranibor` on macOS, `%LOCALAPPDATA%\Tranibor` on Windows, or `--data-dir` /
`$TRANIBOR_DATA_DIR`). It is mode 0711: others may pass through it, which the containers' bind mounts need, and
never list it; each secret is a file of its own at 0600. `init` never overwrites one that exists. `up` writes the
bundle under `bundle/` of it (the CLI's copy of `deploy/personal/`, byte for byte, four files) and runs that.
`local.json` holds the owner's address and the loopback port. The runner's `runner/policy.yaml` and `litellm.yaml`
are not written yet (S89-29 for the first):

| File | What | Mounted |
|:--|:--|:--|
| `secrets.env` | every secret, mode 0600 (the list is `x-secrets-env` in the compose file) | nowhere: compose reads it with `--env-file`, and each service is given only the variables it names |
| `release.env` | the release to run, `TRANIBOR_VERSION`, and the digest of each of its images the bundle runs (the list is `x-release-env`); `tranibor local up` writes it from the signed release (S89-28) | nowhere: compose reads it with a second `--env-file` |
| `owner.key` | the private half of the owner key, mode 0600; `tranibor local open` signs tickets with it | nowhere |
| `owner.pub` | its public half | read-only, into the API alone |
| `runner/policy.yaml` | the runner's policy: the door it dials (the loopback listener, `http://127.0.0.1:8700`), the door keys it pins, and its `runs` block, whose `network` is `tranibor_runs` by default, the bundle's `runs` network, and whose `egress_proxy` is `http://egress:3128`, the bundle's egress proxy on it | read-only, into the runner (profile `runner`) |
| `litellm.yaml` | the gateway's models (profile `gateway`) | read-only, into `litellm` |

`secrets.env` holds the session secret, the database passwords (the superuser's reaches PostgreSQL
alone), `TRANIBOR_SECRETS_KEKS`, the Temporal codec keys, the run-token key, the outposts' door signing
key, the egress proxy's report key, the gateway's master key, the object store's keys and the VAPID
key. Compose refuses to start without each one and names the file. The API refuses a session secret
shorter than 32 bytes, or the default published in the repository, here as on any production instance:
`tranibor local init` generates 64 characters. `ANTHROPIC_API_KEY` and
`OPENAI_API_KEY`, the optional gateway's provider keys, are API keys, never a subscription token: the
gateway's third-party image refuses no shape at start, as the API and the workers do, and `docker
inspect` shows its environment.

The database, the object store, the runner's state and the relay edge's certificates live on named
volumes (`tranibor-personal-*`), kept by `down` and deleted by `down -v`. A backup holds the
database and the object store, the person's data (`x-backups` in the compose file), and never the
others: the runner's state holds the subscription token and the runner's identity key, the relay edge's
volumes the certificate's key and Caddy's internal CA key.

## Starting it

`tranibor local init --email you@example.org`, then `tranibor local up` (it waits until the stack is healthy),
`tranibor local open` (the console, signed in with a 60-second single-use owner ticket), `status`, `doctor`,
`logs [service]` and `down` (which never removes a volume). `up` writes `release.env` for the CLI's own version
from the release manifest the CLI ships, or, where it ships none, from `cosign verify` of each image against the
release workflow's identity; with neither it refuses, and never falls back to a tag. Before it starts anything it
refuses a model subscription credential's shape in `secrets.env` (a comment, a quote or `CLAUDE_CODE_OAUTH_TOKEN`
included), in `release.env` and in the variables it sets itself, and it strips from compose's environment every
variable the bundle names, so a shell's value never wins over the file.

## Backups and restore

`tranibor local backup` writes `<data>/backups/<stamp>/` (or `backup_dir` of `local.json`, or `--to`): a
`MANIFEST.json` first (the databases, the bucket, the release, the finished work items seen), one `pg_dump -Fc
--create` per database (the platform's, Temporal's two, the gateway's), a copy of the object store's bucket, and
a `COMPLETE` marker last, which records the SHA-256 of every file. A directory without the marker is a backup
that did not finish: it is never restored and the next prune removes it. A backup holds **no secret**: not
`secrets.env`, not the owner key, not the roles' passwords, not the runner's state nor the relay edge's keys.
Keep the data directory's two secret files elsewhere (a password manager, another disk): without them a
restore opens no sealed secret and no Temporal history.

- Before an upgrade: `up` saves a stack whose release changes (a `pre-upgrade` backup, made with the release that
  ran) before it writes the new `release.env`; if the backup fails, `up` stops and nothing changes.
- Nightly: `tranibor local backup --nightly` does nothing when a complete backup is under 20 hours old;
  `tranibor local backup --schedule` prints a systemd user timer (Linux) or a cron line. It prints and
  installs nothing: nothing runs it until you do. Seven nightly, three pre-upgrade and three pre-restore
  backups are kept.
- `tranibor local restore [<stamp>] --yes` verifies the backup, saves the present state, stops every service
  but PostgreSQL and the object store, drops and recreates each database from its dump, makes the bucket the
  backup's exactly, and leaves the stack stopped: `tranibor local up` starts it (its migrations run on what was
  restored). `restore --list` shows the backups. On a new computer: put `secrets.env`, `local.json` and the owner key pair
  (kept elsewhere) in the data directory, run `up` once, then `restore`.
- The proof: `tranibor local backup --prove` restores the new backup's platform database into a scratch
  database beside the live one, finds there every work item the manifest saw finished, and drops it.
  It exits 1 when one is missing or when nothing finished was seen.
- `doctor` shows `backup.recent` (none, or older than 36 hours) and `backup.location` (the backups are on the
  data directory's own device, so a lost disk loses both). They are warnings: they do not change its exit code.
- Without the CLI: `python backup.py --data-dir <dir> backup|verify|prove|restore [stamp]` (the file is in
  the bundle, `<data>/bundle/backup.py`).

## Starting it by hand

Without the CLI, with a data directory written as above and a `release.env` holding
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
| `TRANIBOR_OUTPOSTS_DOOR_URL` | `http://127.0.0.1:8700` (the loopback port) | the outposts' door's origin, the one the runner signs |
| `TRANIBOR_BOOTSTRAP_ORG`, `TRANIBOR_BOOTSTRAP_ORG_NAME` | `personal`, `Personal` | the installation's one organisation |
| `TRANIBOR_DOCKER_SOCKET`, `TRANIBOR_DOCKER_GID` | `/var/run/docker.sock`, `0` | the engine's socket the runner mounts, and its group on the host |

Compose reads a variable from the shell before it reads `secrets.env`: a `TRANIBOR_*` variable exported
in the shell for another installation, the development one for instance, wins over the file. Start the
bundle from a shell that exports none.

## What a run on the subscription spends

A run placed on the person's runner, on their own subscription
([ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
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
  (`anthropic`), the model marked `(subscription)`, the tokens the vendor's CLI counted
  ([ADR 0304](adr/0304-a-subscription-run-s-tokens-and-its-plan-s-windows-come-from-the-vendor-s-cli.md)) and no model-call
  count. The run's tokens say `priced_by: none`, and `unmeasured` when the CLI counted none. No spend is read at a gateway. `kind=subscription` keeps those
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
  ([ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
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

A conversation records where its turns run, once, when it opens (`agent_sessions.placement`, ADR 0262 §11): in
the posture, `personal_runner`, which reads the same `sandbox.personal_runner` a run does. Opening one asks no
model gateway: its model is the provider's own id (ADR 0264 §3), and a title, a key and a reservation are not
made. A hosted, a voice or a JSON agent has no conversation there, and neither has a space whose policy (or the
organisation's ceiling) has the gateway mask secrets (`sandbox.llm_security_analyzer`) or mask or block
personal data (`content.pii`), since a turn on a runner never crosses the gateway, as a run's placement rules
(#3175): `required` refuses it and the refusal names the field (`runtime.kind`, `runtime.response_format`,
`sandbox.personal_runner.credential`, `sandbox.llm_security_analyzer`, `content.pii`); it is never given to the
platform, and `preferred` opens it on the platform. A conversation opened before the column was there reads
as `platform`.

A turn of such a conversation is never run on a gateway (S89-37, ADR 0262 §11). The platform takes the turn as
any turn (one at a time, one number), keeps the person's message on the conversation until the turn is
answered, and places one `conversation_turn` offer on its owner's runner, which one of their machines claims
and runs with Claude Code on their subscription. The runner reads the turn (`turns/next`), streams what the
CLI says in numbered batches (`turns/{turn_id}/deltas`), and posts the answer (`turns/{turn_id}`), all with
the token minted at its claim, which speaks for that turn only and until its lease ends. The person is handed
each delta as it lands, whichever replica holds their request (the deltas are journaled until the answer, then
pruned: the history keeps the answer). The history is booked once, with the answer, and the ledger gets one
line of kind `subscription` at 0: no key, no reservation, no model title. A turn that cannot be served says
why, in its response: `runner_offline` (no runner, a revoked one, or no machine claimed the offer within a
minute), `runner_lost` (the machine stopped answering: its lease lapsed or it was revoked), `runner_exited`
(its process ended without an answer), `cancelled`, or the reason the runner gives (`subscription_unauthorized`,
`subscription_limited`, `max_turns`, `timeout`). The person's message of a failed turn is not kept, and an
answer the runner posts after the platform gave up is refused (409 `lease_lost`).

The console says it (S89-41): a conversation placed on the runner carries a line, "Runs on your runner, on
your Claude subscription", shows no dollar figure for its answers (the details of an answer leave out the
cost row), and gives each reason its own message in English and French: `runner_offline`, `runner_lost`,
`runner_unsupported`, `subscription_limited` and `subscription_unauthorized`, with `runner_exited` and
`runner_not_offered`; and for the other ways a runner turn ends, `timeout`, `not_ready`, `agent_error` and
`lease_lost`. The platform does not say `runner_unsupported` yet: the message is there for when it does.

The personal space is listed nowhere (ADR 0134): the console has no page for it yet, so the seeded starter is
not shown to its owner.

## Notifications on your phone

What waits for your decision (a human step, a governed action, a write or a launch an assistant proposes) reaches
your browsers by Web Push (ADR 0194). `tranibor local init` writes the installation's VAPID key, a P-256 key
of its own, in `secrets.env` (`TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY`); a new pair orphans every device, which
subscribes again at its next load. Turn it on from My account, Notifications, in each browser: the permission is
asked there, on your press, and the console's service worker (`/sw.js`) is registered only then. On an iPhone, add
the page to the Home Screen first.

The API sends each message itself, to the push service of your browser (Google, Mozilla, Apple), encrypted per
RFC 8291: it never goes through the relay, which carries connections in only. A message holds a kind, one line
that names a project and a work item's key, a reference and a console path, never the step's question or the
action's title, and it carries no button: you decide in the console, signed in. The push service learns that your
installation pushed to your device, when, and how often. A device is told nothing once its session is ended or
after 30 days without a visit to the console.

## Recorded, and not prevented

- **The computer's account is the owner.** Whoever runs as the owner's user on the computer, a person or
  malware, can read the owner key, `secrets.env` and the database's volume, and sign an owner ticket.
  The person's runner holds the Docker socket, which is root on the host. Nothing here mitigates it.
- **Separation of duties is gone, on purpose.** The one person proposes, through their agents, and
  approves. ADR 0242 §3 asks a fresh sign-in for each such decision and records it `sole_member: true`
  (`tranibor_api/personal_installation.py`): it proves the person was there, not that a second person
  looked.
- **The machine is kept awake only while a run is held.** The runner's daemon holds one `caffeinate` (macOS)
  or `systemd-inhibit` (Linux, when installed) for all its runs and lets go with the last. Elsewhere, or when
  the tool will not start, it holds none and says so in its log (`awake.none`): a laptop that sleeps (lid
  closed, battery) stops the run, and its lease lapses. Only a real macOS or Linux machine shows it works.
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
- The core's `plugins/offline/plugins.lock` carries the starter, `personal-assistant` 0.1.0 (PP-01, signed by the
  agents repository's publishing workflow), with the `requests` 1.1.4 it requires: the owner's personal space
  gets the starter at the first start after the owner exists.
- `tranibor local init|up|down|status|doctor|open|logs` are built (S89-28); the runner beside the stack is S89-29
  (`status` reports it `not_installed`, `up` does not start it); backups and their restore are built (S89-30);
  `tranibor local relay enable|disable|status` are built (S89-43). The release workflow does not yet write the release manifest (`release-images.json`) into the
  CLI's binary: until it does, `up` needs `cosign` and the registry to name the digests.
- Backups: nothing has run against the bundle's real stack (the real object store, rclone and the images); the
  dump and restore were run against a real PostgreSQL 16 with a table shaped like `work_items`, not the
  migrated schema, and the bucket is a directory in the tests. Nothing schedules the nightly backup by itself
  (S62's desktop app may); the proof is not yet a CI job (S89-32). A restore is not tried across versions, and
  `up` does not yet refuse a downgrade past a migrated schema.
- The `personal-install` job of `ci.yml` (S89-32, `tools/personal_install_check.py`) builds the four images,
  writes them into the CLI's release manifest by digest, builds the runner image the runs start in with a
  scripted agent as its `claude-agent-acp`, and runs `init`, `up`, that agent on a fake subscription, an owner ticket and a request approved twice by the one person, to `done`; `nightly.yml` runs
  the same driver on the published release's binary. It is red while the lock carries no starter (no personal space
  workflow to file the request in) (the API now serves `/downloads/outpost/`, S89-26b). Until that is fixed it
  does not run (neither in `ci-ok` nor in the nightly alert): set the repository variable
  `PERSONAL_INSTALL_READY` to `true` when it has landed. It searches `docker inspect` only for the fake token;
  the full proof is S89-33.
  It runs on a pull request or a push to main that touches the installation's own paths (the bundle, the CLI,
  the outpost and runner packages, the API's personal-installation, outpost and download modules, its migrations),
  and in `ci.yml`'s full run, every three hours on main, whatever changed.
- Scenario 1 as a whole is one test, `tests/relay/test_scenario_one.py` (S89-47, CI job `scenario-one`): the bundle
  and its runner on a canary subscription, a relay and Pebble beside it, the installation's edge obtaining its
  certificate through the relay, the owner's pairing link opened by a phone (Chromium, 390x844, touch, a virtual
  authenticator, `apps/web/e2e-relay/`), a passkey made on the relay's name, a request filed and its brief and
  deliverable approved from the phone, and the canary hunted in every store of the platform side. Its phone's
  half also runs alone, behind stubs, as `test_a_phone_uses_a_passkey_on_the_relays_name_over_the_edges_certificate`.
  The whole scenario runs where `personal-install` does (`PERSONAL_INSTALL_READY`), for the same reasons, and
  has never run: no Docker here keeps the images' manifest digests, and the lock carries no starter. It drives
  the bundle with the CLI's `init`, `up` and `runner login`, and brings the relay profile up itself with a
  compose override that joins the relay edge and agent to the test network, because `relay enable` cannot be
  told a test authority or the relay's own certificate.
- The `desktop-e2e-linux` job (S89-49) drives the desktop app through its windows on a real engine, from a bare
  machine to a signed-in console and a work item on the owner's subscription. It waits for the same variable,
  `PERSONAL_INSTALL_READY`, and is skipped (which `ci-ok` accepts, ADR 0099) until it is `true`: until then that
  work-item proof, with its `executed_at` and credential assertions, has never run. `desktop-e2e-windows` runs
  against a fake CLI and proves the windows, not the stack; its one hosted run failed to attach `msedgedriver`
  to the app's WebView2 in every spec, so it waits for the same variable until a run reads the cause.
- The relay listener's isolation rests on the container engine keeping its networks apart: proved with
  Docker and the bundle's Caddy by `tests/deploy/test_personal_edge_networks.py` (skipped where no
  Docker engine answers), which starts the two edges as the bundle places them; not tried under Podman
  or Docker Desktop, and not with the whole bundle started (S89-32).
- The door's origin is the loopback listener (`http://127.0.0.1:8700`), the one the runner run natively on
  the computer signs. A runner in the `runner` profile dials `http://edge:8080` and is refused
  `request_mismatch` until its policy names the loopback origin too (not tried).
