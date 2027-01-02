# Outposts

For whoever operates the platform, and for an organisation's administrator. An outpost lets the
tools of a connector live in a network the platform cannot connect to: a production network, an
internal tracker or forge, a database behind a firewall whose rule is "no inbound". This page says
when to want one, what it changes, what it does not give, and where each gesture is described. It
holds no table of settings and no walk-through: each section points to the page that does. The
person who runs an outpost in their own network has a guide of their own,
[Running an outpost](outpost-operator.md).

The decisions are [ADR 0147](adr/0147-an-outpost-only-dials-out.md) (the concept),
[ADR 0148](adr/0148-the-outpost-door-is-a-third-door-with-its-own-contract.md) (the door) and
[ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) (the connector), all three still proposed.
Outposts are off unless a deployment turns them on, and **nothing here has run against a real
outpost on a real network yet**: the [last section](#what-is-not-proven-yet) says what has been
tested and what has not.

## Before an outpost: your organisation's own MCP gateway

If the servers you want agents to reach are already behind an MCP gateway your organisation runs,
and the platform can reach that gateway, **you need no outpost**. Tranibor consumes the gateway as it
is ([ADR 0105](adr/0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md)): set it up as
[Integrations](integrations.md#your-organisations-mcp-gateway-adr-0105) describes, and nothing below
applies to you. Look there first:

- **No program of the platform runs in your network.** The gateway is a product you already operate,
  behind an entrance you already have: a DMZ, or an outbound tunnel of your own.
- **It promises more for a write.** A write through the gateway is a governed action like any
  other. Through an outpost, a write is delivered at most once and may end in doubt
  ([Integrations](integrations.md#a-tool-server-at-an-outpost-adr-0149)): weaker, and never implied.
- **The upstream credentials stay on your side either way**: at the gateway in one case, in the
  outpost's policy file in the other.

An outpost is the same service for an organisation that has no gateway where its tools are, or that
will not expose one: shipped by the platform, installed and run by the organisation. ADR 0147 weighs
two more answers and says when each is the right one: a second cluster of your own, which a private
network already joins to the platform's; and a third party's agent, called over A2A, when a black
box is accepted.

## What an outpost is

An outpost is a place of one organisation that a person enrols. One or more **instances** of the
daemon `tranibor-outpost` run there, each with keys it made itself. Every connection between an
outpost and the platform is opened by the outpost, to one hostname, on port 443: the outposts' door.
The platform never connects to an outpost, stores no address of it and needs no route to it.

In this version an outpost is for one thing, a connector's tool calls:

1. An administrator declares a connector of type `mcp-outpost`. It names the outpost and an
   **alias**: no URL, no secret.
2. An agent calls one of the connector's tools. The platform decides the call as it decides any
   other (below), then writes it where the outpost can claim it, instead of opening a connection.
3. An instance of the outpost takes the call at its next poll, sealed to that instance and signed by
   the door. It checks the signature against the keys its own policy file pins, applies that file
   (the alias, the tool's name, writes, ceilings), calls the MCP server the alias names there, with
   the credential it holds for it, and sends the answer back, sealed.
4. The platform bounds and screens the result and hands it to the agent, as for any connector.

The address behind an alias and the credential that opens it exist in the outpost's policy file
only. The platform cannot write that file, and nothing the door sends changes it.

## What stays where it was

The transport of a tool call changes. What governs it does not:
`apps/api/tests/test_broker_via_outpost.py` plays the same call through a direct connector and
through an outpost, and compares what comes back.

- **Decided before anything leaves**, by the broker, at the platform: the tools the agent's version
  selects; each operation's policy and groups, where a discovered tool is born `forbidden`; its
  argument schema; the grants that bind its arguments; and the approval of whoever must approve.
  What the platform refuses writes nothing an outpost could claim.
- **Applied when the answer comes back**: the bound on the result, the injection guard, the ledger
  line `mcp:<connector>` and the digests of the `tool.called` event.
- **Journaled**: each call of a project is a line of the network activity, under
  `outpost:<name>/<alias>`. The platform opened no connection, so the organisation's allowed hosts
  and its per-host rate have no host to judge; what bounds the call instead is the door's quotas
  (calls in flight and calls per minute, per outpost and per organisation) and the outpost's own
  ceilings.

The outpost decides nothing the platform decides. It may refuse what its own policy refuses, and
the caller then reads a typed refusal that names the outpost
([Integrations](integrations.md#a-tool-server-at-an-outpost-adr-0149) lists them).

## What an outpost does not give

- **Data residency.** A tool's arguments leave the platform for the outpost, and its result travels
  back: it is bounded and screened at the platform, handed to a model through the model gateway, and
  kept where the platform keeps what a tool returned. What an outpost keeps away from the platform
  is a network's addresses and credentials, not the data that flows. A result that must not leave
  that network must not be a tool's answer. The operator's guide says so
  [before anything else](outpost-operator.md#an-outpost-does-not-give-data-residency).
- **Protection against whoever holds the control plane, beyond the outpost's own policy.** A
  compromised control plane, or whoever holds the door's signing key, can ask an outpost for what its
  policy file allows, and no more: it holds no address and no credential of the outpost's side, and
  it cannot add an alias, widen a pattern, turn writes on or pin another key. The outpost bounds
  what can be asked of it; it does not remove it
  ([Security](security.md#what-an-outpost-protects-against-and-what-it-does-not)).
- **A tunnel.** There is no generic HTTP relay into the outpost's network: the platform names an
  alias and a tool, never a host. An internal API is reached as a tool of an MCP server the
  outpost's operator runs.
- **Servers placed by the platform.** The platform creates no workload at an outpost and sends it no
  secret. Whoever runs the outpost deploys what runs there.

## Switching outposts on

The platform's operator does this once for the deployment.
[Deployment](deployment.md#outposts-adrs-0147-0149) holds every setting and every value of the
chart; what there is to arrange:

- **The switch**, `TRANIBOR_OUTPOSTS` (the chart's `global.outposts.enabled`), off by default. Off,
  the door is not served and creating an outpost is refused. It is also the one switch that stops
  every outpost at once.
- **A hostname of the door's own**, with its DNS record and its certificate: the one name an
  outpost's firewall opens. Its route needs an idle timeout above the 25 seconds a poll waits. The
  chart writes that for an HTTPRoute and for ingress-nginx; an Ingress controller other than nginx
  needs its own equivalent.
- **The door's signing key**, a secret of the installation whose public half every outpost pins.
  Under a GitOps tool that renders without reading the cluster, create its Secret yourself: the
  chart cannot read back a key it drew.
- **The key the deployment seals secrets under**: a call's arguments wait under it until an instance
  claims them, and without it nothing is handed to an outpost.
- **The alert on a second poll under one key**, which is what a stolen key looks like.

## Creating an outpost, enrolling and approving an instance

An organisation's administrator does this (the right is `outpost:manage`), in **Administration →
Outposts** or with `tranibor outposts`. [Usage](usage.md#4-write-the-policy) describes the page and
the commands, under "Outposts"; the [CLI reference](cli.md) has each command.

Before anyone tries, the page and `tranibor outposts list` say whether the deployment would refuse:
outposts switched off (`TRANIBOR_OUTPOSTS`), so that nothing is created and no token issued, or a door
without a signing key, so that no token is issued. Both come from the list of outposts (`enabled`,
`door_signing_key`), not from a refusal.

1. **Create the outpost**: *New outpost* on the list opens `/admin/outposts/new`, a slug and a name. It
   has no instance yet. Its page then says how to
   install the daemon, open until an instance enrols: the two artefacts each release publishes, the
   image `ghcr.io/graalsystems/tranibor-outpost:<version>` and the chart
   `oci://ghcr.io/graalsystems/charts/tranibor-outpost` at the platform's own version (there is no
   standalone binary or package), the chart's values and the `helm install` command; and, for
   [Docker without Kubernetes](#docker-without-kubernetes-a-supported-mode), the release's compose file and
   service unit shown whole, the policy file (`/etc/tranibor-outpost/policy.yaml`), the `cosign verify`
   command whose digest goes in `outpost.env` beside the release, and the commands that lay the directory out
   and enable the unit; each with this outpost's door and keys filled in, and a link to
   [the operator's guide](outpost-operator.md) at that version. The daemon is installed first because
   a token lives fifteen minutes. These values are held to the daemon, its image, its chart and the
   release by `tests/web/test_outpost_install_matches_the_daemon.py`.
2. **Issue an enrolment token** for one instance. It is shown once, with what the outpost's operator
   needs: the door's origin, the door's keys to pin (`door_keys`) and the command to run, three
   ways with the token filled in: the chart's secret (`kubectl create secret … <slug>-enrolment`) and
   the log line that prints the fingerprint; the token in the unit's root-only `enrolment.env`, the unit
   restarted and its journal read; and `tranibor-outpost enrol`. A token
   enrols one instance, once, and lives fifteen minutes at most. The tokens that can still enrol are
   listed on the outpost's page and by `tranibor outposts tokens <slug>`, never with their value, and
   one pasted in the wrong place is cancelled there or with `tranibor outposts cancel-token <slug>
   <id>`: from then on it enrols nothing. A token that already enrolled an instance is not cancelled
   (`enrolment_used`): revoke that instance instead.
3. **The operator enrols the instance** on their side ([their guide](outpost-operator.md#enrolment)).
   The daemon makes its keys, presents the token and prints the **fingerprint** of its signing key.
   The instance is born *pending* and is handed nothing.
4. **A person approves it** in the console, by comparing the fingerprint shown there with the one the
   daemon printed. Each instance also names the token it enrolled with and who issued it, which
   tells two pending instances apart. The approval is taken from a person's session whose sign-in is
   less than ten minutes old (`approval_step_up_minutes` on the instance; the console says it before
   the click, and an older session is sent to sign in again), never from an API token: the CLI's
   `approve` is refused by design, with the code `approval_requires_session`. A stolen enrolment
   token therefore enrols an instance nobody approves.

Each further instance of an outpost (availability, a rolling upgrade) takes a token of its own and
is approved on its own.

## Docker, without Kubernetes (a supported mode)

An outpost does not need a cluster. On a Linux machine with Docker and systemd, the release's compose file
and service unit run it, and this is supported as the chart is
([ADR 0280](adr/0280-an-outpost-runs-on-docker-without-kubernetes.md), the owner's decision of
2026-12-10). The outpost's operator follows
[Running on Docker, with systemd](outpost-operator.md#running-on-docker-with-systemd); the console's page of
the outpost shows both files and every command, filled in.

- **Requirements**: Linux with systemd, Docker Engine 25 or later with the Compose plugin, `cosign` and `jq`
  to verify the image, outbound HTTPS to the door, a clock kept by NTP. No Kubernetes, no inbound rule.
- **Install**: `deploy/outpost/compose.yaml`, the policy file, `outpost.env` (the release and the digest
  `cosign verify` printed) and a `credentials/` directory in `/etc/tranibor-outpost`;
  `deploy/outpost/tranibor-outpost.service` in `/etc/systemd/system`, enabled. With the token in a file only
  root reads (`enrolment.env`), the unit enrols the instance once (`docker compose run --rm enrol`, which
  does nothing for an instance that has an identity), then runs the daemon in the foreground, its lines in
  the journal. A person approves the instance as anywhere else.
- **Upgrade**: verify the new image, write its version and digest in `outpost.env`, replace the two files,
  restart the unit. The identity stays on its volume: nothing is enrolled again.
- **Uninstall**: revoke the instance in the console, `systemctl disable --now tranibor-outpost`,
  `docker compose down`, then remove the volume `tranibor-outpost_state` (the identity) and the files.

What differs from the chart:

- **Network isolation.** The chart renders a NetworkPolicy (no ingress; egress to DNS, the door and the
  policy's servers), where the cluster's network plugin enforces it. **Docker gives none**: the machine's
  firewall, or the network's edge, must allow only outbound HTTPS to the door, DNS and the servers the policy
  names, and nothing inbound. Without that rule the container reaches whatever the machine reaches. The
  repository ships no such rule: the door's addresses and the servers are the operator's.
- **Locked down the same way**: uid 1000, a read-only root filesystem, no capability, no new privileges, no
  port published, no Docker socket.
- **Identity and journal** on the volume `tranibor-outpost_state` instead of a claim per replica: one instance
  per machine, and a second instance is a second machine with its own token.
- **Enrolment** by `docker compose run --rm enrol` before each start instead of an init container, the token
  in a root-only file read by systemd instead of a Secret.
- **Supervision** by systemd, which does not restart after exit codes 2, 3 or 4 and leaves the unit failed,
  where the kubelet restarts in a loop.
- **Health**: Docker's health check runs `tranibor-outpost health`, when the door last answered, dialling
  nothing; the chart's pod has no probe.
- **Image**: the digest written in `outpost.env`, which compose requires; nothing checks the signature at
  start, where a cluster may have admission policies that do.

What is proven, and what is not: CI starts the shipped compose file with the image built from the commit,
against the contract's fake door (`tests/deploy/test_outpost_docker_smoke.py`, job `outpost-docker`): it
enrols once, runs locked down, is healthy while pending, is served once approved and stops with code 0
within its grace; the compose file and the unit are read and verified (`docker compose config`,
`systemd-analyze verify`, `tests/deploy/test_outpost_docker.py`). No CI job boots systemd to start the unit,
the real platform's door is not in that test (the bench and the cluster test have it), and the host's
firewall is not tested.

## Declaring a connector at an outpost

A connector of type `mcp-outpost` is declared with the outpost's name, the alias of an endpoint in
that outpost's policy file, and a timeout.
[Integrations](integrations.md#a-tool-server-at-an-outpost-adr-0149) says what it changes for agents
and what it can refuse; the walk-through is the procedure
[Connect an MCP server that lives at an outpost](procedures/connector.mcp.mcp-outpost.md).

- The alias is agreed with the outpost's operator: it is a name in their file, and the platform
  never learns what is behind it. In the console's connector form the outpost and the alias are
  chosen from what the organisation's outposts announce; an alias is typed only while no instance
  of the outpost announces one yet.
- An agent's access tab names, for each tool reached through an outpost, the outpost and the alias,
  and says whether it is online now (ADR 0149 §10).
- The connector may be declared before an instance runs; discovery then answers that the outpost is
  offline.
- Discovery returns the tools the outpost's policy lets through, each born `forbidden`. An
  administrator opens the reads the agents need, one by one.
- An outpost that still has connectors is not deleted.

## Reading its calls

- **Administration → Outposts**, the outpost's page, *Recent calls*; or
  `tranibor outposts calls <slug>`, with `--state refused` for the refusals. Each call has its state
  and, for a refusal, the outpost's code. Digests only: the platform keeps no arguments and no result
  of a call there ([Usage](usage.md#4-write-the-policy)). The list is paged in SQL (ADR 0206): **Older
  calls** (or `--cursor`) reads on, down to the oldest call the platform holds.
- **The network activity** of the organisation: a line per call of a project, under
  `outpost:<name>/<alias>`, `allowed`, `denied`, `rate_limited` or `unreachable`.
- **The cost ledger and the run's events**, as for any connector. A call that reached no server is
  not booked.
- **The organisation's audit log**: who created, paused, resumed, revoked or deleted an outpost, who
  issued or cancelled a token (`outpost.enrolment_cancel`) and who approved an instance; and `outpost.poll_conflict`, the event behind the
  alert.
- **The outpost's own audit log**, which its operator keeps: a record of the same calls, independent
  of the platform's. The two can be compared by call id and by the digest of the arguments
  ([the operator's guide](outpost-operator.md#the-local-audit-log)).

## Pausing, revoking, deleting

- **Pause** holds a healthy outpost: nothing more is handed to it, its instances are told at their
  next poll, and what they hold may finish. **Resume** undoes it. This is how an outpost is held or
  retired.
- **Revoke an instance** answers a key that may be stolen. It is final and holds from the
  instance's next request. It moves the outpost's epoch: nothing in flight at the outpost is taken,
  from this instance or another. A revoked key does not come back for as long as its outpost exists.
- **Revoke the outpost** revokes every instance of it, and is final. Connectors that route to it are
  refused until they are routed elsewhere.
- **Delete** removes a revoked outpost with its instances. It is refused while the outpost is not
  revoked, and while connectors still route to it.

The commands and the buttons are in [Usage](usage.md#4-write-the-policy); what a revocation changes
at the door is in [Security](security.md#the-outposts-door).

## A person's own runner

A person's runner is an outpost of the organisation that one person owns
([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md) §1-2): one per person and
organisation, each of their machines an instance, announcing `runs` and nothing else, so no connector
routes to it. It is served while `TRANIBOR_PERSONAL_RUNNERS` is on: by default in a personal installation
only ([Deployment](deployment.md#outposts-adrs-0147-0149)).

- **Its owner, and no one else, enrols and approves.** The first enrolment token a person asks for
  (`POST /api/v1/me/runners/{org}/enrolments`) creates their runner, named `personal-` and twelve
  hexadecimal characters; no organisation's outpost may take such a name. Each machine enrols with the
  door's signed `enrol` verb, as any instance does, and stays pending until its owner approves it against
  the fingerprint its daemon printed (`POST /api/v1/me/runners/instances/{instance}/approval`), in a
  session with a recent sign-in: an API token does not approve. `GET /api/v1/me/runners` lists the
  caller's runners and nobody else's.
- **On a hosted deployment, through the device flow** ([ADR 0248](adr/0248-a-responsible-person-s-step-runs-at-their-runner.md)
  §10). `tranibor-outpost personal enrol --url <platform> --org <org>` makes the machine's keys and starts a
  device sign-in of kind `runner` that carries their fingerprint; the person opens the console's `/device`
  page, compares the fingerprint it shows with the one their machine printed and approves, under a sign-in
  less than 5 minutes old. The daemon's session opens the enrolment token and the approval above and
  nothing else (403 `runner_session`), for 10 minutes and one enrolment: one token in that organisation,
  then the approval of the machine that token enrolled, with the approved fingerprint only (409
  `fingerprint_mismatch`), and the approval ends it. No administrator and no API token takes part, and the
  daemon writes no session token to disk. A personal installation keeps its owner ticket on the loopback door:
  it answers a runner's device sign-in 404, on either door. Nothing else enrols or approves a machine of a
  person's runner: an API token or a `cli` or `editor` session meets a 403 (`enrolment_requires_session`,
  `approval_requires_session`).
- **The administrator sees the outpost and nothing of it.** It is listed among the organisation's
  outposts, and an administrator may pause, revoke and delete it. Every route that reaches its instances,
  its enrolment tokens or its calls refuses it (403 `personal_outpost`); on PostgreSQL its rows are hidden
  from every person but its owner, the administrator included, so its counts read zero to them.
- **A pause is lifted by the side that made it.** The owner pauses and resumes their runner from
  `/me/runners`; an administrator's pause is lifted by an administrator only, and takes over the owner's.
  Either side may revoke it, which is final.

**The runs lane** (door protocol 2, [ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md)
§3-5) is served to a runner's machines, and to no organisation's outpost:

- **An offer goes to its work owner's runner only.** `offer_run` takes the run's work owner and refuses
  (`not_work_owner`) unless it is the runner's owner and the work is theirs, in the runner's organisation: a
  stage's run of their personal space, or of another project of the organisation whose run recorded them as its
  work owner, the work item's accepted responsible person (its project is required, and the run named must be
  of it), a conversation's turn of a conversation they opened. On
  PostgreSQL only the platform places an offer, its owner's session moves one only to `lost`, and what an
  offer names is frozen once it is placed.
- **A hand-over ends what runs for the previous holder.** When the work item is handed over, assigned to
  someone else, released, or its holder leaves the project, every open run whose work owner or subject is the
  previous holder is stopped through the one stop path, claimed ones included (reason `handed_over` or
  `released`, ADR 0248 §8): its offer is withdrawn, the machine finds the run in `cancel_runs` at its next poll,
  a late result is answered `already_recorded` and any other late call 409 `run_closed`.
- **An offer is claimed once.** A run placed on a person's runner is an offer (`outpost_runs`). A poll of
  protocol 2 from one of its machines, which announces `runs` and says what it takes (`runner`: its modes,
  the providers whose sign-in it holds, the offer kinds it knows, its capacity), is handed offers it can
  run, the oldest first, at most its `run_capacity`. Of two machines one wins, and a claimed offer is never
  handed over again, to any machine. A daemon of protocol 1 is handed nothing of the lane.
- **The run token is minted at the claim**, never before: valid the run's maximum minutes plus 15, sealed
  with the assignment (`outpost-run.schema.json`) to the claiming machine's key under the run's id, and
  signed by the door (`x-run-signature`). The offer's row never holds it.
- **The lease.** A poll that lists the run in `runs_running` sets its lease to the offer's `lease_s` from
  that poll, never past the claim plus the run's maximum minutes; `runs_ended` records the exit code. A run
  the poll omits keeps the lease it had, and when that lapses (the lid closed, the machine offline) the offer
  is lost, the machine's next poll carries it in `cancel_runs`, and the platform closes the run through
  [ADR 0143](adr/0143-a-run-that-ended-stays-ended.md): the platform's sweep within its interval, the outpost
  executor when it reads the offer, a revocation at once. The run's API then answers 409 `run_closed`.
- **A withdrawn offer** (the platform stopped waiting) is carried in `cancel_runs` to the machine that runs
  it. An organisation's outpost announcing `runs` is refused (422 `invalid_request`).
- **An offer's environment is four names.** The runner gives its environment to the vendor's CLI, which
  holds the person's subscription token, so an offer carries `TRANIBOR_ENV`, `HTTPS_PROXY` and `HTTP_PROXY`
  on the runner's own loopback, and `NO_PROXY` naming loopback hosts, and nothing else
  (`tranibor_core.offer_environment`): `offer_run` refuses any other (`env_not_allowed`), and the daemon
  drops any other it receives, its log naming the dropped variables and never their values. The runner
  starts from a fixed `PATH` and the daemon's `LANG`, nothing else of the daemon's own environment.

**The outpost executor** (`outpost`, [ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md)
§6) places, reads and withdraws these offers (`services/outpost_run_offers.py`, over
`services/outpost_runs.py`: `offer_run`, `status`, `withdraw`). It declares `queue`, `claim` and
`separate_agent`, and starts nothing:

- **No token and no key at the start.** `start_run` mints no run token for the executor that takes a run
  and declares `claim` (behind a `RoutingExecutor`, the one it would choose); the door mints it at the
  claim, and none crosses a workflow's history. Nor does it mint a gateway key: a runner runs subscription
  runs only. The run's budget reservation is still held while the offer waits, until S89-19.
- **Whose runner.** A run of a personal space is offered to its owner's runner, in its organisation, and to
  no one else's; a shared project's run has no work owner and is refused (`no_work_owner`), and so is a
  person without a runner (`no_runner`), never retried.
- **What a runner does not take** (`not_for_a_runner`), refused by placement first where it places the step,
  and by the executor for any run that reaches it (a job, which is never placed, a run whose policy changed
  after its placement): a remote agent's step, a hosted agent's container, a job (it calls no
  model, and its command would run beside the person's sign-in), an agent in an image of its own (an offer
  carries no image), a policy whose `sandbox.runtime` is `gvisor` or `kata`, and the agent beside the runner
  (`process`) unless the run was placed natively: every other run is offered as `container`, whatever
  `TRANIBOR_RUNNER_AGENT_ISOLATION` says, and `TRANIBOR_AGENT_ISOLATION=none-accepted` is never read for it.
- **Native mode is a named opt-out, twice** (S89-51, [ADR 0222](adr/0222-an-agent-does-not-ship-unisolated-in-production-without-a-named-opt-out.md),
  ADR 0262 §10). The person writes `runs.mode: native` in the daemon's own policy; the runner then announces
  `native` at each poll, and the door stores what it announced (`outpost_instances.run_modes`). A run goes to a
  native runner only under the organisation's `sandbox.personal_runner.native: accepted`: otherwise placement
  refuses it (`native_not_accepted`; `preferred` keeps it on the platform) and nothing is offered. A run so
  placed is offered as `process`, logged (`agent_isolation.none_accepted`) and journaled in its
  `placement.decided` line (`agent_isolation`, with `egress: not observed`); the acceptance is read again at the
  start, and one withdrawn since is never offered as a process. A runner that runs Docker is placed in Docker
  whatever the policy says.
- **Where the runner calls back.** An offer's `api_url` is the run's API at a run door
  (`TRANIBOR_RUN_DOOR_HOSTS`, [ADR 0144](adr/0144-the-run-s-api-answers-only-where-runs-are.md)), over TLS,
  or the runner's own loopback, or, in a personal installation, the edge on its `runs` network; `offer_run`
  refuses anything else (`no_run_door`), the cluster's own address (`http://tranibor-api:8001`) first among
  them, which a laptop's network may resolve to anyone. The workers judge it on their own settings: the
  personal bundle gives them the API's list; the chart gives it to the workers only where
  `global.outposts.personalRunners` is enabled with a run door hostname (S89-86, [deployment](deployment.md#personal-runners-on-a-hosted-deployment)),
  so a hosted deployment that did not enable it refuses every offer. On a hosted deployment the address is
  `TRANIBOR_RUNNER_API_URL` (the chart's first run door, over TLS), written in the offer of a run or a
  conversation turn placed on a runner and in no other run's callback: the platform's own pods keep
  `TRANIBOR_INTERNAL_API_URL`, the cluster's address (S89-89).
- **Beside the platform's executor.** A personal installation's only executor is the outpost's. A hosted
  deployment that serves personal runners (`TRANIBOR_PERSONAL_RUNNERS`) has the outpost executor beside its
  own (`PlacedRunExecutor`, S89-89): a run placed on its work owner's runner is offered there, every other run
  starts on the platform's executor, and neither is ever started at the other's place. What follows the start
  (status, cancel, logs, renewal, suspension) reaches the executor that took the run, by the kind its row
  keeps (`runs.executor_kind`).
- **What the run says.** Unclaimed, the run is `queued`, "waiting for *owner*'s runner"; claimed, it runs;
  ended, it follows the exit code; lost, it fails (`runner_lease_lost`) and the run is closed `lost`. A cancel
  withdraws the offer, and a claimed one reaches its machine in `cancel_runs`. Its log is a pointer to the
  run's journal (`GET /api/v1/runs/{id}/events`): the platform reads nothing of that machine.
- **The queue bound.** The offer expires at the run's queue bound (`QUEUE_MAX_MINUTES`, six hours, a
  `preferred` placement's `prefer_wait_minutes`, or the run's `queue_timeout_minutes`); at that bound the
  orchestrator withdraws it and closes the run `queue_timeout`, as any queued run, and an offer that expired
  first closes it the same way. The interpreter gives the wait of a run queued at its start (a retried
  start says so too) the queue bound on top of its budget (the `await-run-covers-its-queue` marker), and a
  retried wait goes on counting from its last heartbeat, which also says whether the run had left the queue:
  a run that had, found `pending` again by a retry, is not counted back into the queue. A work item whose
  history predates the marker keeps its shorter wait: its budget plus
  90 minutes, after which the interpreter fails and the run is closed `cancelled`. A `preferred` run whose
  offer expired or was withdrawn with no machine having claimed it does not end its stage (#2664): on a
  deployment whose executor starts runs on the platform, and under a policy that lists `gateway`,
  `collect_spend` answers `falls_back: platform` and the interpreter runs the stage again at once, its attempt
  given back, telling the next preparation so (`runner_unclaimed`); placement puts that run on the platform
  (`runner_unclaimed` in its `placement.decided` line). The new run has its own id, and the old offer can no
  longer be claimed: the step never runs in both places. An offer claimed as it was withdrawn, a personal
  installation (whose only executor is the outpost's) and `required` close `queue_timeout` as before; so does
  a work item whose history predates the `preferred-falls-back-to-the-platform` marker.
- **Where it runs.** In phase A the executor is a deployment's own (the personal installation's, ADR 0242)
  or a project's runtime connector. No build path puts it behind a `RoutingExecutor` beside the platform's
  executor yet: on a deployment whose executor is the platform's, a run placed on a runner is refused at its
  start (`subscription_needs_personal_runner`), never run there. Routing a hosted deployment's runs between
  the two waits for personal runners on a hosted deployment (S89-86) and the run door they need.

**Placement** decides which runs go to it (`place_run`,
`apps/orchestrator/src/tranibor_orchestrator/activities/placement.py`, over the rule
`tranibor_core.placement`; [ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md) §7-10,
[ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§2). It is the first decision of `prepare_stage` once the step is known, before the model is resolved and
before anything is reserved, and it reads the policy's `sandbox.personal_runner`:

- **Whose runner.** The work owner's, never the initiator's (a teammate, a token, an automation): the owner
  of the personal space the run belongs to or, in any other project, the work item's accepted responsible
  person (ADR 0248 §4). An item nobody accepted has no work owner and no runner takes its run. One accepted
  through an agreement made in advance has a work owner for their lent subscription only: no runner takes its
  run until they accept it themself (`accepted_in_advance`,
  [ADR 0404](adr/0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md) §4). Such a
  project places at a runner only where the organisation's switch `project_subscriptions` is on (off by
  default; its administrator turns it on in *Administration, Settings*,
  [ADR 0303](adr/0303-a-person-chooses-where-the-subscription-they-lent-serves.md) §3); while it is off `required` refuses
  (`project_subscriptions_off`) and `preferred` takes the platform.
- **`required`** takes the work owner's runner or nothing: no runner, a policy whose `credential` leaves
  out `subscription`, a step a person's machine cannot honour (`sandbox.runtime` `gvisor` or `kata`, an
  A2A step, a hosted agent, `sandbox.llm_security_analyzer` or `content.pii` masking or blocking on the
  gateway's path, which a runner's model calls do not cross, a backend that is no vendor's CLI, the
  `google` provider), a native runner while `sandbox.personal_runner.native` is not `accepted`, or a deny list that covers the provider's host (the instance's, the organisation's
  ceiling or the project's;
  [ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
  §9) is refused before any model or money, with the code (`no_work_owner`, `no_personal_runner`,
  `project_subscriptions_off`, `subscription_not_listed`, `accepted_in_advance`, `not_for_a_runner`, `native_not_accepted`, `provider_host_denied`) and a sentence the work item's
  escalation shows; it is never run on the platform instead. A runner that exists but is offline or paused
  is placed, and the offer waits for one of its machines.
- **`preferred`** takes the runner when one of its machines polled lately and it can honour the step,
  waiting `prefer_wait_minutes` at most for a claim, then the platform (above); otherwise the platform, on
  the gateway only
  (`gateway_not_listed` when the policy lists only the subscription). **`never`** is the platform.
- **On the platform, on a subscription its work owner lent** ([ADR 0297](adr/0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md), where the
  deployment serves it: `TRANIBOR_LENT_SUBSCRIPTIONS`). A run that stays on the platform (`never`, or
  `preferred` when the runner cannot take it) is placed `platform`, `subscription` when its work owner lent a
  token for the step's provider in their account and chose it for this project (ADR 0303 §2): their personal
  space always, the projects they named, or all their runs. The order of `credential` does not decide it. The same
  things keep a step off a lent subscription as off a runner, except the runtime class, which a platform pod has: no
  work owner, `project_subscriptions` off in a project that is not a personal space, a step no vendor's CLI carries, a
  denied provider host. `sandbox.llm_security_analyzer` and `content.pii` keep it off too where the organisation's ceiling requires
  them, and in a project unless `project_subscriptions` is `every_project`; they do not in the person's own space. So
  does an account that rests after it stopped a run, and one whose plan is as full as its person lets the runs make it
  (`reserve_percent`, ADR 0304 §3). Then the run goes to the gateway when the policy lists it, with what was passed over in
  its `placement.decided` line (`no_lent_subscription`, `lent_not_for_this_project`, `lent_model_not_served`, `lent_reviews_its_own`, `lent_at_rest` and `lent_reserved` among them), and is refused `gateway_not_listed`
  when it does not. `required` is unchanged: the runner or nothing. Never the initiator's token, never a
  teammate's. Where the deployment does not serve it, nothing of this is read or said.
- **The personal posture** defaults to `required` and `[subscription]` where the policy holds the schema's
  defaults (`never`, `[gateway]`); every other deployment's default is `never`.
- **A subscription run's model** is the provider's own id (`platform/standard` and the Claude family alias
  `platform/claude-sonnet` are `claude-sonnet-5-5`, `tranibor_core.models.SUBSCRIPTION_MODELS`), resolved without asking the gateway; the organisation's model
  catalogue still applies.
- **The record.** The run's row carries `executed_at` (`platform` or `outpost:<id>`), `credential`
  (`subscription` on the platform too, for a lent one),
  `work_owner_user_id` and `on_behalf_of` (`initiator:<user_id>`) beside its chain, and its journal a
  `placement.decided` line (ADR 0262 §7's `run.placement`), the platform's. `start_run` starts a run
  where it was placed or not at all: one placed on a runner is refused by the platform's executor (`subscription_needs_personal_runner`), one
  placed on the platform is never offered to a runner (`placed_on_the_platform`), and a run on a runner is
  offered in docker mode (the agent in a container of its own) for its recorded work owner. A run on a lent
  subscription starts on the platform's executor with its work owner's token, opened at that moment, in the
  run's own Secret, without a gateway key; if the person withdrew it since, or the deployment stopped
  serving it, the start is refused (`lent_subscription_withdrawn`, `lent_subscriptions_off`), not retried
  and never moved to the gateway.
`/me/runners` counts the offers that wait for a runner and those each machine runs; what a machine announces
(its modes, providers and capacity) is said in each poll and not kept, so it reads empty there.

On the machine, the daemon `tranibor-outpost` speaks protocol 2 when its policy enables runs: it verifies
each offer's signature under its pinned keys, opens it, journals it and only then starts it, in docker mode
(the runner's container and the agent's own, secrets passed by name), never one offer twice, after a
restart too; it lists what it runs in each poll and reports each end in the next one
([the operator's guide](outpost-operator.md#a-persons-own-runner-its-runs)).

## Rotating the door's key

An outpost makes only the calls signed by a key its policy file pins, and no message of the platform
changes that list. A rotation is therefore an overlap that the operators of outposts take part in:
the platform shows the next key beside the one that signs; each operator adds it to their file; only
then does the door sign with it; the operators drop the former key afterwards. An outpost that did
not add the next key refuses every call signed with it (`signature_refused`), visibly.
[Deployment](deployment.md#outposts-adrs-0147-0149) gives the steps on the platform's side, with and
without the chart; [the operator's guide](outpost-operator.md#the-doors-keys-pinning-and-rotation)
gives the operator's.

## What is not there yet

- **Runs at an outpost.** A whole run executing at an organisation's outpost is not decided:
  [ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §12 lists what would have to be true first.
  A person's own machine running that person's runs is decided (ADR 0262): door protocol 2 carries its
  runs lane inside the poll (`runs`, announced by a personal outpost's instance only), served as
  [A person's own runner](#a-persons-own-runner) says; the door serves protocol 2 and still protocol 1. At an
  organisation's outpost the door refuses an enrolment or a poll that announces `runs` (422
  `invalid_request`): `tools` is the only capability its instances announce.
- **A person's identity.** A call reaches the server under the credential the outpost holds for the
  alias. A need that must be called as the person cannot be bound to such a connector.
- **Two details of the deployment**, said in [Deployment](deployment.md#outposts-adrs-0147-0149):
  the door's own process exposes no metrics when it is split out, and the two caps per minute are
  not values of the chart.

## What is not proven yet

Each half is tested against the door's contract (`packages/contracts/outpost-door.yaml`) and against
a scripted stand-in for the other: the door against a scripted daemon, the daemon against a scripted
door, and both against the contract's vectors. The real daemon and the real door have also run
together (S65-19):

- **in one process**, `tests/e2e/test_outpost_tools.py`: an outpost is created, an instance enrolled by
  the daemon and approved against the fingerprint it printed, a connector's tools discovered through
  it; then a read, a write whose lease is lost, a stopped daemon, a policy that refuses, a door key
  the outpost does not pin, a protocol below the door's minimum and a revocation, each compared with
  what the outpost's own audit log says;
- **on a test cluster** whose network plugin enforces policies (kind with Calico),
  `tests/cluster/test_outpost_tools_on_cluster.py`: the platform's API image in one namespace, the
  outpost's chart and daemon image in another; a read goes through while a connection from the
  platform's namespace towards the outpost's times out.

Not proven:

- **anything on a real network**: no outbound proxy, no TLS, no firewall and no idle timeout of a
  real appliance has been in the path; on the test cluster the door is plain HTTP between two
  namespaces;
- **the platform's chart on a cluster**: the test cluster runs the API image with settings of its
  own, not the door's route, hostname or own Deployment as `charts/tranibor` renders them;
- **a rotation of the door's key** with real outposts;
- **the Docker mode under systemd**: CI starts its compose file against the contract's fake door, not the
  unit under a booted systemd, and not against the platform's own door
  ([above](#docker-without-kubernetes-a-supported-mode)).

An outpost has run end to end on a bench and on a test cluster; it has not been operated.
