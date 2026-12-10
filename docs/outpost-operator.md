# Running an outpost

For the person who runs an outpost in **their own** network. You may never have seen the platform,
and you are reading this to decide whether to install its daemon. This page says what the daemon
does and what it cannot do, what it asks of you, and what stays yours. Whoever operates the
platform, or administers your organisation on it, reads [Outposts](outposts.md) instead.

An **outpost** is a place of your organisation that the platform (Tranibor) cannot connect to, and
that connects out to it. The daemon `tranibor-outpost` runs there. It polls one hostname of the
platform, the **door**, for tool calls the platform has already decided; it makes the ones your own
policy file allows, against MCP servers of your network; and it sends the answers back. The
decisions behind it are [ADR 0147](adr/0147-an-outpost-only-dials-out.md),
[ADR 0148](adr/0148-the-outpost-door-is-a-third-door-with-its-own-contract.md) and
[ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md), all three still proposed. The daemon's source
is `packages/outpost`, under the Apache 2.0 licence: a program that takes work inside your network is
one you are meant to be able to read.

**Where this stands.** The daemon, the door and the chart are built, and each is tested against the
door's contract. The daemon and the door have run together end to end, in one process and on a test
cluster (S65-19); nothing has run against a real outpost on a real network yet. The
[last section](#what-is-not-there-and-what-is-not-proven) says what that leaves open.

## An outpost does not give data residency

Read this before anything else. An outpost keeps your network's **addresses and credentials** away
from the platform. It does not keep your **data** there.

- A call's arguments come from the platform: an agent wrote them, and the platform decided the call.
- The result your server answers is sealed to the platform and sent to it. There it is bounded and
  screened, handed to a model through the platform's model gateway, and kept where the platform
  keeps what a tool returned (a conversation's history, the recorded result of a governed write).
  Where that model runs, and how long those records live, are the platform's to say, not yours.
- A discovery sends the platform the names, the descriptions and the argument schemas of the tools
  your policy lets through.

So: **a result that must not leave your network must not be a tool's answer.** What you control is
what this page describes: which servers you put behind an alias, which tools each alias lets
through, the account each server is opened with, and a ceiling on what a result may weigh. The
daemon does not read, classify or redact a result: it weighs it, seals it and sends it.

What crosses the door, each way:

| | Leaves your network | Stays in your network |
| :-- | :-- | :-- |
| About your servers | the alias names; the tools each alias serves, when the platform asks for a listing | their addresses, their credentials, whatever your policy does not let through |
| About a call | its result, sealed; or the code of a refusal, which names a class of refusal and never the rule | the audit line you keep of it |
| About the instance | its two public keys, its version, when it last polled; at enrolment its host name and its platform, unless you say `--no-facts` | its two private keys |

What comes in with a call: the alias, the tool's name, the arguments, a deadline (to the millisecond,
judged by this machine's clock: keep it on time), and the names the platform asserts about who the call
is made for (below). No prompt, no model key, no source code and
no run token ever reaches an outpost.

## What the daemon does, and what it cannot do

What it does:

- It holds two key pairs it made on your machine: an Ed25519 key that signs every request it sends,
  and an X25519 key that opens the calls sealed to it. The private halves never leave the machine,
  are never sent and never logged.
- It polls the door, one request at a time. A poll waits 25 seconds at most and the daemon polls
  again at once.
- For each call the door hands over, in this order: it looks in its journal (a call id it has seen
  gets what it got the first time, and its server is not called again); it checks the door's
  signature against the keys your policy file pins, before it opens anything; it opens the call and
  applies your policy file; it asks the alias's **own server** whether the tool writes; it makes the
  call, with the credential read from the file your policy names; it seals the answer to the
  platform and sends it.
- It writes one record of all that in a local audit log that is yours, and a journal of call ids.
- It touches a file, `heartbeat`, each time the door answers, for `tranibor-outpost health`.

What it cannot do. These are properties of the program, read from its source and from what a
running daemon was seen to dial (`packages/outpost/tests/test_only_dials_out.py`):

- **It only dials out.** Every connection is one it opens. **It opens no port**: it has no listening
  socket, which is also why it has no health endpoint and no metrics endpoint.
- **It calls two kinds of places and no third**: the door (`control_plane` in your policy file) and
  the endpoints that file names. No telemetry, no update check. A redirect elsewhere is refused
  before it is sent.
- **No message of the door makes it download or run anything.** It never updates itself. It starts
  no other program and evaluates nothing that arrived as data.
- **It makes only the calls your policy allows and the door signed.** A call no pinned key signed is
  not opened. An alias your file does not hold, a tool outside the alias's patterns, a write where
  `writes` is not `allow`, arguments above the ceiling: each is refused, and your server receives
  nothing.
- **Nothing the door sends changes your policy file**, nor the list of keys it pins.

What it does not decide on: the project, the agent, the run or the person a call is "for". Those are
names the platform asserts. A local rule on them would stop nobody who holds the platform, so the
policy file has no such rule; the daemon writes the names to your audit log, as assertions.

What this does not protect you from: whoever holds the platform, or the door's signing key, can ask
your outpost for **what your policy allows**. They hold no address and no credential of your side,
and cannot add an alias, widen a pattern or turn writes on. Your policy bounds what can be asked of
you. It does not remove it: write the policy as if the platform could be compromised.

## The one firewall rule

**Outbound HTTPS to one hostname**: the door's, which is the host of `control_plane` in your policy
file, on port 443 (or the port that origin names). The organisation's administrator gives you that
origin with the enrolment token. Nothing else is needed towards the platform, and nothing inbound at
all: no rule, no port forward, no VPN. The machine also needs to resolve that name, and to reach the
servers of your own network that the policy names.

What travels on that rule:

- `POST` requests to four paths under `/outposts/v1`: `enrol`, `poll`, `calls/{id}/answer` and
  `calls/{id}/refuse`. The contract is `packages/contracts/outpost-door.yaml`.
- A poll stays open for up to 25 seconds with nothing on it. A firewall or a proxy whose idle timeout
  is shorter cuts every poll: the daemon logs `door.unreachable` and comes back after a wait that
  doubles, up to a minute.
- An answer the daemon sends weighs 2 MiB at most. A poll's answer weighs at most 64 KiB plus 2 MiB
  for each call the daemon said it could take.
- **The clock matters.** A request is refused when the machine's clock is more than 60 seconds from
  the door's (`stale_iat`; the daemon logs `outpost.clock_drift` with the door's time). The daemon
  never corrects its clock from the door's: keep it set (NTP).

### Behind a proxy that inspects TLS

Give the proxy with `--proxy` (or `HTTPS_PROXY`, unless `NO_PROXY` covers the door), and its
certificate authority with `--ca-file`. Certificate verification is never switched off. The proxy
carries the connection to the door only: your endpoints are called directly. The rule to write on
the proxy is a tunnel to the door's hostname, port 443, and no other.

An organisation's outbound proxy often terminates TLS to inspect it. The protocol is built for that:

| The proxy | |
| :-- | :-- |
| **sees** | who talks, when and how much; and what is not sealed: the instance's id, the ids of the calls, the alias names your policy serves, the daemon's version, the code of a refusal, the door's time and protocol window; at enrolment, the token, the instance's public keys and the facts about the machine |
| **cannot read** | a call (its alias, its tool, its arguments, the names it asserts) or its answer: both are sealed end to end, to a key of your instance one way and to a key found inside the call the other way (X25519, HKDF-SHA256, ChaCha20-Poly1305) |
| **cannot forge** | a call: every call is signed by the door, and the daemon makes none that a key of your `door_keys` did not sign. A request of your instance: each is signed, and the signature binds the method, the URL, a digest of the body, the time, a nonce and a sequence number. The keys at enrolment: the enrolment is signed with the key it enrols, and the fingerprint the daemon prints is computed from its own key, never read from an answer |
| **can** | stop, delay or starve the daemon, as it can by dropping packets. Only calls are signed: the rest of what the door answers is not, so whoever sits on the path can also answer that the daemon's protocol is too old, or that the instance was revoked, and the daemon will stop ([exit codes](#exit-codes) 3 and 4). It cannot make the daemon call anything, nor read an answer |

A token read on the path enrols an instance that nobody approves: an instance is handed nothing
until a person has compared its fingerprint ([Enrolment](#enrolment)).

### The first poll's extra round trip

A request carries a nonce the door issued. The daemon's first signed request has none yet: the door
refuses it once (401 `stale_nonce`) with a fresh nonce, and the daemon signs again. One refused
request at every start is therefore expected in a proxy's log, and one more after the platform
rotates the door's key, because the nonces rotate with it.

## The policy file

One YAML file, yours. The daemon reads it when it starts and never again: a change takes a restart.
It does not start on a file that is not valid, and says which field is at fault. The platform cannot
write it. Its schema is `packages/contracts/schemas/outpost-policy.schema.json`, and this complete
example is `packages/contracts/schemas/examples/outpost-policy.example.yaml`:

```yaml
control_plane: https://outposts.example.com
door_keys: ["3k9fZti-P3Z9Du9RmNmJm-pNxgUQSHfGN_bx7DmXwNw"]   # the only keys whose calls it makes
endpoints:
  tracker:
    url: http://tracker-mcp.tools.svc:8080/mcp     # known to the outpost only
    auth: { header: Authorization, from_file: /secrets/tracker-token }
    tools: ["search_*", "get_*", "create_issue"]
    writes: allow                                  # deny by default
    timeout_s: 60
    max_payload_kb: 512
concurrency: 8
audit: { file: /var/log/choregos-outpost/audit.jsonl }
```

Every key:

| Key | Default | What it says |
| :-- | :-- | :-- |
| `control_plane` | required | The door's origin: a scheme and a host, with a port if any, and no path. Every connection the daemon opens towards the platform goes there, and each request's signature binds it. `http` is for a local bench |
| `door_keys` | required | The door's signing keys this outpost obeys: one to four distinct keys ([below](#the-doors-keys-pinning-and-rotation)) |
| `endpoints` | required, may be empty | The MCP servers this outpost may call, 64 at most, each under an **alias**: a lowercase letter, then lowercase letters, digits or `-`, 63 characters at most. The alias is the only thing the platform knows of a server |
| `endpoints.<alias>.url` | required | The server's MCP endpoint (Streamable HTTP), `http` or `https`, without credentials, query or fragment. It exists in this file only |
| `endpoints.<alias>.tools` | required | The tools a call may name, as patterns: `*` stands for any run of characters, nothing else is special, and the whole name must match. An empty list serves none |
| `endpoints.<alias>.writes` | `deny` | `deny` or `allow` ([what a write is](#what-a-write-is)) |
| `endpoints.<alias>.auth` | none | The credential that opens the server. Absent, the server is called without one |
| `endpoints.<alias>.auth.from_file` | required under `auth` | An absolute path the daemon reads the credential from, at each call: a rotated credential is picked up without a restart. Its content never leaves the outpost and is masked in the daemon's log |
| `endpoints.<alias>.auth.header` | `Authorization` | `Authorization` sends `Bearer` and the file's content; another name sends the content as it is |
| `endpoints.<alias>.timeout_s` | `30` | Seconds the daemon waits for the server, 1 to 300; a call also ends at its own deadline, which the platform sets and nothing the daemon sends moves |
| `endpoints.<alias>.max_payload_kb` | `256` | The most a call's arguments, or its result, may weigh, in KiB of JSON, 1 to 1024. Arguments above it are refused; a result above it is not sent, and the platform is told the call was made and its result was too large |
| `concurrency` | `4` | Calls in progress at once, all endpoints together, 1 to 64. One more is refused `busy`, never queued |
| `audit.file` | required | An absolute path: [the local audit log](#the-local-audit-log) |
| `runs` | none | A person's own runner only: the runs it takes ([below](#a-persons-own-runner-its-runs)). Absent, or without `enabled: true`, the outpost serves tools and speaks protocol 1 as before |

There is no key that names a project, an agent or a person, on purpose (above).

### The door's keys: pinning and rotation

**What pinning is.** Sealing hides a call; it does not say who sealed it. So every call the door
hands over is signed by the door, and the daemon makes only the calls signed by a key that
`door_keys` lists. A call signed by no key of the list is not opened, your server is not called, and
the call is refused with one code, `signature_refused`, with one line in your audit log that says
nothing of what the call held. A policy file without `door_keys` is not valid, so the daemon does not
start: an outpost that cannot check who orders it does not serve.

**Where the keys come from.** From the platform's management side, never from the door: the
organisation's administrator reads them on the outpost's page of the console, or with the
platform's CLI, where they are printed as the `door_keys` line to paste, beside the `control_plane`
line. Each is the unpadded base64url of an Ed25519 public key's 32 bytes, 43 characters. Nothing the
door sends, at enrolment or later, adds a key to your file or changes one: there is no trust on
first use, because an enrolment's answer crosses the same path as a call.

**How a rotation goes.** It is an overlap, and you take part in it:

1. The platform announces the next key: the administrator now reads two keys where there was one,
   and passes them to you.
2. You add the next key to `door_keys` and restart the daemon. Both keys are pinned.
3. Only then does the door sign with the next key.
4. When the platform says the rotation is over, you remove the former key and restart.

If the door signs with a key you did not add, every call is refused `signature_refused`: nothing is
executed, the platform sees the refusals, and your audit log holds one line per call. No message of
the protocol rotates a pinned key for you. `doctor` checks that each entry is a key; it cannot check
that it is the door's.

### What a write is

`writes` is `deny` unless the file says `allow`. Under `deny`, the daemon refuses (`write_denied`)
any tool that the endpoint's own server does not declare read-only.

"A write" here means exactly that: **what your own server declares**. Before each call the daemon
asks the alias's server for its tool listing and reads the tool's `readOnlyHint`. A tool the server
declares read-only is a read. A tool it does not declare read-only is a write, and so is a tool it
does not list. Whether a tool writes is never read from the call: a platform that said "this is only
a read" would be believed by nobody here. A tool listing shows the platform only the read-only tools
of an alias whose `writes` is `deny`.

It follows that `writes: deny` is as good as your server's declarations: a server that marks a tool
read-only while it writes is believed. Behind `deny`, prefer an account that cannot write.

**Once a write, always a write, until you say otherwise** (ADR 0254 §6). The daemon keeps, in
`<state-dir>/journal/classifications.json`, every tool its servers ever listed as a write. A later
listing that calls such a tool read-only is not believed: the tool stays a write, a call to it is
refused `write_denied` under `deny`, it is not shown in a listing, and the daemon logs
`tool.write_held` with the alias and the tool. A tool listed as a read that its server now lists as
a write is a write at once. When you have checked that the tool really no longer writes, accept the
change on the machine that runs the daemon:

```bash
tranibor-outpost accept-read --endpoint <alias> --tool <tool>
```

From then on the server's listing decides again for that tool; `tranibor-outpost accept-read` logs
`tool.read_accepted`.
A file the daemon cannot read refuses every call that depends on it (`cannot_record`) and shows no
tool as a read: it never reads an unreadable file as "nothing writes".

The platform's side has its own lock: it hands a write over only when the organisation's
administrator opened that operation saying either that the tool takes the platform's idempotency
key (an argument `action_key` your server uses to make a second delivery harmless) or that an
in-doubt outcome is accepted. It sends a write **once**: if your daemon took it and its answer never
reached the platform, the platform's action ends in doubt and is not sent again; with `action_key`,
a retry may deliver it again under the same key. The daemon's journal answers a call id it has
already seen from what it recorded, and a daemon restarted in the middle of a write reports it
`unanswered` and does not make it again ([When the disk refuses a record](#when-the-disk-refuses-a-record)
says what happens when it cannot record a write before making it). `writes` still decides at your
end: under `deny`, a write the platform hands over is refused `write_denied` and your server
receives nothing. `allow` also makes a listing show the tools that write.

### What the daemon refuses

Deny by default. Each refusal is one code of a closed list, one line of your audit log, and your
server receives no call:

| Code | When |
| :-- | :-- |
| `signature_refused` | no pinned key signed the call; it was not opened |
| `call_unreadable` | the call does not open with this instance's key, or is not a call |
| `unsupported_kind` | a kind of call this daemon does not know (a later protocol's) |
| `deadline_passed` | the call's deadline is behind, by this machine's clock |
| `unknown_endpoint` | the file holds no such alias. The daemon announces its aliases at every poll and the platform hands it calls for those only, so this one is seldom met: a call for an alias your file does not hold is refused on the platform's side (`outpost_offline`) and never reaches you |
| `tool_not_allowed` | the tool is outside the alias's patterns |
| `payload_too_large` | the arguments weigh more than `max_payload_kb` |
| `busy` | `concurrency` is reached, or the daemon is stopping, or it was restarted before it began the call |
| `write_denied` | the server does not declare the tool read-only, and `writes` is not `allow` |
| `endpoint_unavailable` | the daemon could not reach or open its own server, and sent it nothing |
| `cannot_record` | the disk refused the journal or the audit log ([below](#when-the-disk-refuses-a-record)) |
| `cancelled` | the platform gave the call up before the daemon started it |

The platform reads the code, which names a class of refusal and never the rule that produced it.

## Enrolment

An instance is one copy of the daemon, with its own keys. Each instance enrols once, with a token
of its own, and a person approves it.

1. The organisation's administrator creates the outpost on the platform and asks it for an
   **enrolment token**. They pass you three things: the door's origin (`control_plane`), the door's
   keys (`door_keys`) and the token. **The token enrols one instance, once, and lives fifteen
   minutes at most.**
2. Write the policy file first: `enrol` reads the door's origin from it, and does not run on an
   invalid file.
3. Enrol:

   ```bash
   tranibor-outpost enrol --token-file /run/secrets/enrolment-token
   ```

   The token is read from `--token-file`, from `--token`, from `TRANIBOR_OUTPOST_ENROLMENT_TOKEN`,
   or asked for at a terminal without being echoed. The daemon makes its two key pairs if it has
   none, presents the token with the public halves, and prints the **fingerprint** of its signing
   key:

   ```text
   Enrolled as instance b3c1f6a2-6d0e-4b7a-9a55-2f1c8e7d4a90 of outpost acme/factory-floor: pending.
   The keys were made on this machine.

   Fingerprint of this instance's signing key:

       SHA256:09wT63TkuDIeTj6MxD5TFt7dxaJNpfKNrUkVyJymRJE

   Approve the instance in the console only if the fingerprint shown there is this one.
   Then start the daemon: tranibor-outpost run
   ```

4. **A person approves the instance in the platform's console, by comparing the fingerprint shown
   there with the one printed here.** Read it to them yourself. Until then the instance is
   *pending*: it may poll, and is handed nothing. If the daemon warns that the answer echoed another
   fingerprint, something on the path rewrote the enrolment: do not have it approved.

What else to know:

- With the enrolment the daemon sends two facts for the person who approves, the machine's host name
  and its platform (`linux/x86_64`). `--no-facts` sends none.
- `enrol` ends with code 0 when the instance is enrolled, 1 when the door refused or did not answer,
  2 when it could not start (the policy file, the keys, no token). A refused enrolment does not use
  the token up.
- If the answer was lost on the way, ask for a new token and enrol again: while the instance is
  still pending at the same outpost, it keeps its keys and is the same instance. A key that was
  approved or revoked, or that is an instance of another outpost, is refused
  (`key_already_enrolled`); the latter only once the rest of the request was found good, since the
  door sees one outpost's instances at a time.
- You may start `run` before the approval. The daemon logs `outpost.pending` once, with the
  fingerprint, asks again every 30 seconds at most, and is served as soon as it is approved, without
  a restart.
- A second instance of the same outpost (availability, a rolling upgrade) has its own state
  directory, takes its own token and is approved on its own. **Never copy an identity to a second
  machine**: two daemons under one key is what a stolen key looks like, and the door treats it so
  (it refuses the second poll and raises an alert at the platform).
- A revoked instance does not come back: its key is refused for as long as its outpost exists. A
  replacement is a new instance: an empty state directory, a new token, a new approval.

## Running the daemon

Three commands, and three more on a person's own runner. The program's own options come before the
command, a command's options after it, and most can come from the environment instead:

```bash
tranibor-outpost enrol     # make the keys, present an enrolment token, print the fingerprint to compare
tranibor-outpost run       # poll the door and make the calls the policy file allows, until told to stop
tranibor-outpost health    # exit 0 if the door answered the running daemon within two minutes; dials nothing
tranibor-outpost doctor    # check the policy, the path to the door, the clock and each endpoint
tranibor-outpost personal login claude    # keep the token `claude setup-token` printed (standard input only)
tranibor-outpost personal logout claude   # forget it
tranibor-outpost personal enrol --url https://tranibor.example.com --org acme   # enrol as your own runner
```

`personal enrol` is a hosted deployment's way to enrol a person's own machine
([ADR 0248](adr/0248-a-responsible-person-s-step-runs-at-their-runner.md) §10): it makes the keys if there
are none, prints a code, the console's `/device` link and the machine's fingerprint, and waits while you
approve it there after comparing the fingerprint. It then asks for its one enrolment token, enrols at the door
with its signed `enrol` verb, approves that instance and stops; the sign-in it used ends with the approval and
was never written to disk. It prints the door's origin and the keys to pin in the policy file `run` reads. The
platform's address must be https (plain http only on the loopback); it exits 2 on any other, and 1 when the
enrolment stopped (refused, expired, or a door answer that echoed another fingerprint, in which case nothing
was approved).

With `--json` it prints no prose: one JSON document per line, each a document of
[`outpost-personal-enrol.schema.json`](../packages/contracts/schemas/outpost-personal-enrol.schema.json). A
`pending` line comes first, as soon as the platform has issued the codes (`user_code`, `verification_uri`,
`verification_uri_complete`, `expires_in` and this machine's `fingerprint`), then an `enrolled` line when the
instance is active (`control_plane` and `door_keys`, which a policy pins, `instance_id`, `organisation`,
`outpost`, `new_keys`). A failed enrolment prints no `enrolled` line. The desktop app reads this
([S89-88](plan/status/S89.md), [ADR 0243](adr/0243-surfaces-may-install-and-supervise-a-personal-installation-and-its-runner.md) §6):
its "Join a hosted deployment" window shows the code and the fingerprint, opens the verification page in the
system browser, writes the policy from the `enrolled` line only (docker mode, no endpoint), runs
`tranibor-outpost run` supervised and reads `doctor --json` for the Claude sign-in. That mode starts no stack
and no `tranibor` program, and is not offered on Windows.

| Option | Environment | Default | What |
| :-- | :-- | :-- | :-- |
| `--policy` | `TRANIBOR_OUTPOST_POLICY` | `/etc/choregos-outpost/policy.yaml` | the policy file |
| `--state-dir` | `TRANIBOR_OUTPOST_STATE_DIR` | `/var/lib/choregos-outpost` | the identity and the journal; it must outlive a restart |
| `--identity-dir` | `TRANIBOR_OUTPOST_IDENTITY_DIR` | `identity` under the state directory | the keys, when they live elsewhere |
| `--ca-file` | `TRANIBOR_OUTPOST_CA_FILE` | none | an authority to trust besides the system's: an inspecting proxy's, a private one |
| `--proxy` | `TRANIBOR_OUTPOST_PROXY` | `HTTPS_PROXY`, unless `NO_PROXY` covers the door | the outbound proxy towards the door only |
| `--log-level` | `TRANIBOR_OUTPOST_LOG_LEVEL` | `INFO` | the daemon's own log |
| `--version` | | | print the daemon's version and the protocol it speaks |
| `enrol --token` | `TRANIBOR_OUTPOST_ENROLMENT_TOKEN` | | the enrolment token |
| `enrol --token-file` | | | a file that holds the token |
| `enrol --no-facts` | | | send no fact about this machine |
| `run --grace` | `TRANIBOR_OUTPOST_GRACE_S` | `20` | seconds the calls in progress have to finish when the daemon is told to stop |
| `doctor --json` | | | print the checks as JSON |
| `health --max-age` | `TRANIBOR_OUTPOST_HEALTH_MAX_AGE_S` | `120` | seconds without an answer of the door after which `health` exits 1 |
| `accept-read --endpoint` | | | the alias of a tool kept as a write ([What a write is](#what-a-write-is)) |
| `accept-read --tool` | | | the tool whose server now lists it as read-only: its listing decides again |

**What it keeps on disk**, and what you must keep for it:

| Where | What | If it is lost |
| :-- | :-- | :-- |
| the identity directory | the two private keys (mode 0600) and what the door answered at enrolment | the instance is gone: enrol a new one and have it approved |
| `journal` under the state directory | one line per step of a call (ids, names, digests, never arguments or results), a call's sealed answer until its deadline, the last sequence number signed, a lock | **the protection against a second execution of a write is gone.** Do not delete the journal while you keep the keys |
| the OS keychain, else `secrets/anthropic.token` under the state directory (mode 0600, in a directory 0700) | a person's own runner only: the Claude sign-in its subscription runs use | the runner stops announcing `anthropic`; sign in again |
| `audit.file` | the audit log (mode 0640) | your own record of what was asked |

A key file that others can read, or that its group can write, is refused at start. One daemon holds
a journal at a time: a second one on the same directory does not start. The package's own page,
`packages/outpost/README.md`, says how the journal is bounded.

**Its own log** is JSON lines on standard output, apart from the audit log, and no line carries a
credential or a key. The daemon exposes no metrics and no health endpoint, since it listens on
nothing; and after `outpost.started` a healthy daemon with nothing to do logs nothing. What a
supervisor can ask instead is `tranibor-outpost health`: `run` touches `heartbeat` in the state directory
each time the door answers it (a pending instance's refusal included), removes it when it starts, and
`health` exits 1 when that file is missing or older than `--max-age`. Whether the
platform sees your instance is shown at the platform, on the outpost's page (*Online*, or when it
was last seen). Lines worth an alert on your side: `door.unreachable` that lasts, `door.refused`,
`outpost.clock_drift`, `door.poll_conflict`, `endpoint.unavailable`, `call.left_unanswered`,
`outpost.cannot_record`, `outpost.protocol_unsupported`, `outpost.revoked`.

**Paused.** When the organisation pauses the outpost, the daemon is told at its next poll
(`outpost.paused`), keeps polling and is handed nothing until it is resumed. It does not exit.

**Cancelled.** When the platform gives a call up, a call the daemon has not started is refused
(`cancelled`) and a read in flight is abandoned. **A write that has begun is left to finish**:
stopping the request would not undo it, and your audit log should say what it did.

**Stopping.** `SIGTERM` and `SIGINT` end the polling; what the daemon holds has the grace period
(`--grace`, 20 seconds) to finish and answer. A call still running after it is cut
(`outpost.left_running`) and stays as the journal has it: the next start reports it to the platform,
as unanswered if it had begun, and does not execute it again. The grace period is shorter than an
endpoint's default `timeout_s`: give it more than the longest of your timeouts if no call is to be
cut.

### `doctor`

```bash
tranibor-outpost doctor
tranibor-outpost doctor --json
```

One line per check, `ok`, `skipped` or `FAILED` with what to do; it ends with code 1 when one fails.
It signs nothing and polls nothing: it asks the door a request the door must refuse, so it can run
beside a running daemon without taking its place. It does call each of your endpoints, for a tool
listing.

| Check | What it means when it is `ok` | When it fails |
| :-- | :-- | :-- |
| `policy` | the file is valid, and each entry of `door_keys` parses as a key | the daemon does not start on this file; the faults are named by their field. Every check below it except `identity` is skipped |
| `identity` | the keys are there and are the daemon's alone; it shows the fingerprint and the instance | a key is missing, or open to others. Skipped before the first `enrol` |
| `subscription anthropic` | a person's own runner holds a usable vendor sign-in; it says where it is kept (the OS keychain, or the file), never what it is. Skipped when there is none, as on an organisation's outpost | the file is open to others, or what is kept is not a token of the vendor's shape: sign in again |
| `records` | the audit log and the journal can be written | the daemon executes nothing it cannot record: free the disk, fix the rights |
| `dns` | the name the daemon dials resolves: the proxy's when there is one, the door's otherwise | check the resolver this machine uses, and the name |
| `proxy` | the outbound proxy opens a tunnel to the door. Skipped without a proxy, and for a proxy whose URL is not `http://` | the proxy must let this machine open a tunnel to the door's hostname, port 443; a 407 means it wants credentials, in its URL |
| `tls` | the certificate chain presented for the door verifies | it names who issued what was presented: an inspecting proxy's or a private authority goes in `--ca-file` |
| `door` | what answers at `control_plane` is the door | the origin cannot be reached; or outposts are switched off at the platform, or `control_plane` is not the door's hostname |
| `clock` | the machine's clock is within 60 seconds of the door's | every request would be refused: set the clock |
| `endpoint <alias>` | the alias's server answers a tool listing with its credential; it shows how many tools are listed, how many fall within the patterns and how many of those are declared read-only | check the alias's `url` and its `auth` |

What `doctor` does not tell you: whether the instance is approved, whether the keys you pinned are
the ones the door signs with, and whether anything enforces the limits of your network.

### A person's own runner: the vendor sign-in

On a person's own runner ([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md)), the runs
placed on the person's subscription use the vendor's own CLI, signed in by that person
([ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)):

```bash
claude setup-token                          # on this machine, signed in to your own Claude account
tranibor-outpost personal login claude      # paste what it printed, then Enter (it is not shown)
```

The console's **My runner** page (`/me/runners`, S89-54) lists a person's machines with the modes and the
provider names each announced, when it was last seen and the runs that wait for it. It shows each instance as
*Claude connected* or *not connected* and, for one that is not, the next step: the link `tranibor://connect-claude`
on a hosted deployment (it opens the desktop app's Connect Claude window), the terminal's
`tranibor local runner login claude` on a personal installation, or `docker run --rm -i -v ... <image> personal login claude`
for a machine that runs the daemon's image (Windows). No page of the platform has a field for the token. A run's
page says where it executed (`executed_at`) and on which credential, and a run stopped on
`subscription_login_required` links there. The administrators' Outposts page lists a person's runner apart,
with no approve action.

`personal login claude` reads the token from standard input only: given as an argument or an option it is
refused, since the shell's history and the process list keep both, and an environment variable is not
read. The refusal never prints back what was typed, even when the token took the vendor's place
(`personal login <token>`): it names what is expected, `claude`, and nothing else. It checks the token's shape (an API key is refused: it belongs to a deployment's model gateway) and
keeps it in the OS keychain when the machine has one (macOS Keychain, a Secret Service; install the package
with its `keychain` extra, which brings `keyring`), otherwise in `secrets/anthropic.token` under the state
directory, mode 0600. A file that its group or others may read is not used. `doctor` says whether it is
there and where, the daemon's log masks it, its journal never receives it, and the platform never sees it.
The runner announces `anthropic` to the door only while a usable token is there, and puts it only in the
environment of a run whose credential is `subscription` with that provider: while that run lives, its
runner's container holds a copy, which Docker keeps in the container's configuration (`docker inspect`
reads it, for whoever holds the Docker socket), and the daemon removes that container as soon as the run
ends. That
environment starts from a fixed `PATH` (`/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin`) and the daemon's
`LANG`, never from the daemon's own environment (its `HOME`, its proxies, what a shell profile set), and
takes from the offer only `TRANIBOR_ENV` and a proxy on the runner's own loopback: any other variable of an
offer (`NODE_EXTRA_CA_CERTS`, `NODE_OPTIONS`, `SSL_CERT_FILE`...) is dropped, and the log's
`run.environment_dropped` line names it, never its value. A run
whose CLI turns out to be signed out ends `subscription_login_required`: sign in again here. A run that meets
your plan's usage limit ends `subscription_limit`. Neither is retried, nor moved to the organisation's gateway:
the work item waits for you, with a request that says what to do (sign in again here, or replay the stage once
your plan resets, at the time Claude Code gave when it gave one).
`personal logout claude` forgets the token, wherever it was kept, and on a runner whose policy runs runs in
Docker removes the containers of the runs that ended while no daemon watched them and still hold it. A run
still running keeps its copy until it ends, when the daemon removes its container; the command says how
many there are. A run that ended while the daemon runs is that daemon's: it reads the run's exit code, then
removes its container, at its next look (every two seconds), so the command leaves it and says so. Removed
before, the run would be lost and its end never reported. The command knows which runs the daemon holds
from its journal, whose lock tells it whether a daemon runs; when none does, it keeps that lock while it
removes the containers, and a daemon started in that moment refuses to start until it is done.

### A person's own runner: its runs

A runner's policy file enables runs, and serves no endpoint:

```yaml
control_plane: http://127.0.0.1:8080
door_keys: ["<the key the console shows>"]
endpoints: {}
runs:
  enabled: true
  mode: docker                 # the only mode this version runs
  max_concurrent: 1            # 1 to 16
  image: null                  # null: the published runner image of this daemon's release
  network: tranibor_runs       # the personal installation's runs network, which Docker keeps internal
  egress_proxy: http://egress:3128   # the runs' one way out, on that network; null: none
audit: { file: /var/lib/tranibor-outpost/audit.jsonl }   # the state directory of the bundle's runner
```

`network` is the network a run's containers join, and it keeps the agent in: it must exist and be internal,
so that a run reaches outside only through the egress proxy
([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md) §10). Docker's own networks are
refused in the policy file (`host` would give the agent the machine's loopback, where the door and the
internal API listen; `none`, `bridge` and `default` either reach nothing or reach outside directly), and
`run` does not start when Docker says the network is missing or not internal. When Docker does not answer
yet, the daemon starts all the same, and each run's start checks the network again.

With `runs.enabled`, the daemon enrols and polls with door protocol 2 and announces `runs` and nothing else
([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md) §1, §3). Each poll says what it takes:
its mode, the providers whose sign-in it holds at that moment ([above](#a-persons-own-runner-the-vendor-sign-in)),
the runs of a stage it knows, and the room it has left (`max_concurrent` less what it runs). A policy that
enables runs and lists endpoints, or that names `mode: native` on Windows, is refused at start. `mode: native`
(S89-51) runs each run's runner as a process of the daemon's user, with the agent its child, confined by
Landlock on Linux (writes only, `TRANIBOR_RUNNER_CONFINEMENT=best_effort`) and not at all on macOS; nothing
observes its egress. It needs `tranibor-runner` beside the daemon or on its `PATH` (the daemon does not start
without it), and the platform offers it runs only under the organisation's
`sandbox.personal_runner.native: accepted` ([the outposts page](outposts.md)): without that the runner waits for
runs that placement refuses.

`runs.write_roots` (S89-52, native mode only) names the folders, beyond its own workspace and temporary
directory, that a run's agent may write: absolute paths of this machine, each a Landlock write rule on Linux.
On macOS there is no Landlock, so the roots hold nothing there, and the run's journal says so
(`agent.confinement`: `local_write_roots`, `local_write_roots_enforced: false`). The user's home itself, a link
to it or a folder that holds it is refused at start (name a folder inside it), and so is a list in docker
mode, which reaches a folder of the machine only through mounts the policy declares, none of which exists yet.
Only this file names a root: no offer, stage or platform answer adds one.

For each offer the door hands over, in this order: the journal decides first, and an id it holds is never
started again, whoever sends it, after a restart too; the door's signature is checked against `door_keys`
before anything is opened; the envelope is opened with the instance's key and must be a run of a stage, for
this runner's mode, on the person's subscription (a runner takes no gateway run yet) with a provider signed
in at that moment, and the runner must have room left; the offer is written to the
journal (`journal/runs.jsonl`); only then is it started. An offer that fails a check is not started and not
listed, its lease lapses and the platform closes the run as lost. The audit log has one line per step, with
the codes it uses for calls: `signature_refused` (the envelope was not opened), `call_unreadable`,
`unsupported_kind`, `busy`, `cannot_record`; `replayed` for an id the journal already held; `executed` when
the run ends (`result`), when its host could not start it (`error`) or when how it ended is unknown
(`unanswered`).

In docker mode each run is two containers, started as the platform's local executor starts them: the
runner's, on `network`, every capability dropped, and the agent's own, in the runner's network namespace,
under another uid, read-only, holding no secret. The run token and the subscription token are named on
`docker run`'s command line and their values travel in the `docker` process's environment, never in an
argument. Docker keeps them in the runner's container's configuration, as it keeps every variable it gives a
container, for as long as that container exists; the runner hands the subscription token to the vendor's
CLI in the agent's container over the launcher's connection, and the agent's container holds neither in its
configuration. The runner calls the run's API at the address the offer names, a run door, never the
outposts' door. The daemon needs a Docker it can reach, and so holds what a Docker socket gives.

A run reaches the internet through `egress_proxy` and nowhere else. The daemon starts no run on a `network`
Docker does not keep internal (`docker network create --internal`; the personal installation's
`tranibor_runs` is one): the run is reported 125, not started. It hands the runner the proxy under
`HTTPS_PROXY` and `HTTP_PROXY` (both spellings), with the run's API and the loopback in `NO_PROXY`, and
`TRANIBOR_EGRESS_AUTH=run`, so that the runner presents its run's own credentials there; a proxy the offer
named is never kept, whether the policy names one or not. The proxy's port is 1 to 65535. The agent, in the
runner's network namespace, gets the runner's loopback CONNECT listener as its proxy, which lets through
only the hosts of the run's `Permissions`; the proxy then asks the API what the run may reach. A run on its
person's subscription may reach its provider's host (`api.anthropic.com` for Claude), and no other run may
([ADR 0264](adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
§9). With `egress_proxy: null` the runs get no proxy at all, the offer's included, and reach nothing outside
the runs network.

While a run lives the daemon lists it in each poll, which renews its lease. When it ends, its exit code is
read, and both containers and their two volumes are removed at once: nothing of the run, its tokens
included, is left for `docker inspect`, and nothing is kept for `docker logs` (the run's log is the
platform's). The next poll reports its exit code and no longer lists it. When the door waits for it no more
(`cancel_runs`), the daemon removes both containers and reports 137; a run Docker could not start is reported
125, once whatever its start made is removed. A removal Docker did not carry out (Docker stopped, a container
it would not remove) is not reported done: the daemon asks again every two seconds, and reports the run only
once it is. A `docker run` that outlives its time (fifteen minutes, for a first pull) is killed, not left to
start the container later. Stopping the daemon leaves its runs to Docker: the next start asks Docker about
each run its journal holds, takes back the ones that still live, reports and removes the ones that ended,
and starts none. The run token and the subscription token are in no file of the state directory and in no
line of the audit log or of the daemon's own log.

### Exit codes

`run` ends with a code that says why:

| Code | Meaning | What to do |
| :-- | :-- | :-- |
| 0 | it was told to stop | nothing |
| 2 | it could not start: the policy file, the identity (no key, a key open to others, keys that never enrolled) or the authority file | read the message, run `doctor` |
| 3 | the door no longer serves this daemon's protocol | upgrade the daemon ([below](#upgrades-are-pulled-and-verified)) |
| 4 | the instance, or its outpost, was revoked | stop it; ask the organisation's administrator why |
| 5 | the disk refused the journal or the audit log, at start or while it ran | see [below](#when-the-disk-refuses-a-record) |

**Codes 3 and 4 end the process on purpose, and a supervisor will restart it in a loop**: a
container restart policy, a Kubernetes pod, a service unit. Each restart polls once, is told the same
thing and exits again. That loop is the signal, not a fault of the supervisor, and restarting will
never mend it:

- **3**: nobody upgrades the daemon for you, and the door hands a daemon below its minimum protocol
  nothing. Upgrade the image, then the loop ends by itself.
- **4**: a revoked key does not come back. Stop the supervisor (with the chart, uninstall the
  release or set `replicas` to 0), and find out from the administrator whether the instance was
  retired or its key is thought stolen. If the outpost is to serve again, enrol a new instance.

Both can also be the work of whoever sits on the path, since those two answers of the door are not
signed ([above](#behind-a-proxy-that-inspects-tls)): if the administrator says nothing was revoked
and the platform was not upgraded, look at the path.

### When the disk refuses a record

The daemon executes nothing it cannot record. A write's id reaches the disk before the write is
executed, and an audit line is on disk before the daemon acts on it. When the disk refuses either
(full, read-only, wrong rights):

1. the call the record was for is **refused** (`cannot_record`), and your server receives nothing;
2. an audit line that could not be written is put on the daemon's own log instead
   (`audit.line_lost`, digests only);
3. the daemon **stops**: it polls no more, lets the calls in progress finish and answer, and exits
   with code 5.

It does not start either while the journal or the audit log cannot be opened. Free the disk or mend
the rights, and start it again. Do not get it going by deleting the journal: that file is what keeps
a write from being made twice.

## The local audit log

The file `audit.file` names is **your own record**, written by the daemon on your disk, independent
of the platform's. Nothing sends it anywhere.

- **One line when an assignment is received, and one when it is settled**: `executed`, `refused`, or
  `replayed` when a call id the journal already held got what the journal held. A call refused for
  its signature has a single line.
- **A line holds**: when (`at`), the `event`, the `call_id`, the pinned key that signed the call
  (`signed_by`), the `kind` of call, the alias (`endpoint`), the `tool`, a digest of the arguments
  (`arguments_sha256`), whether your server declares the tool a write (`write`), the `outcome`
  (`result`, `error`, `unanswered`, `oversized`) or the `refusal` code, how long the server took
  (`duration_ms`), and the names the platform `asserted`: the organisation, the project, the run,
  the work item, the agent, who started it, the action, its approvers, the connector.
- **It holds digests, never arguments or results.** The line of a call refused for its signature
  holds nothing of what the call carried: it was not opened.
- **The asserted names are assertions.** The daemon logs them as the platform wrote them and decides
  nothing on them.

```json
{"at":"2026-11-12T10:03:44.009Z","event":"refused","call_id":"c41d8a70-2f5e-4b19-a3c6-0e9b7d5f1a62","signed_by":"3k9fZti-P3Z9Du9RmNmJm-pNxgUQSHfGN_bx7DmXwNw","kind":"call_tool","endpoint":"tracker","tool":"delete_project","arguments_sha256":"09e7ba39a93ec48fdfcf3bb16b29d483e898075eff8471fcc5b015c70b28c209","refusal":"tool_not_allowed","asserted":{"sub":"run:r-20261112-0043","org":"acme"}}
```

The schema of a line is `packages/contracts/schemas/outpost-audit-line.schema.json`, and a short log
is `packages/contracts/schemas/examples/outpost-audit-log.example.jsonl`.

**It can be compared with the platform's record.** The platform keeps, for each call it routed to
your outpost, the same call id and the same digest of the arguments (the SHA-256 of their canonical
JSON), with the state of the call and the code of a refusal; the organisation's administrator reads
them on the outpost's page or with the platform's CLI. A call in your log that the platform does not
know, or the reverse, is a question to ask. The line holds no digest of the result: what your log
proves is what was asked and what became of it, not what was returned.

**Keeping it is yours.** The daemon does not rotate the file and does not ship it. It opens it for
appending at each line and flushes each line to the disk, so a rotation by renaming loses nothing.
How long you keep it is your decision. Mind where it lives: when its disk is full the daemon stops
([above](#when-the-disk-refuses-a-record)).

## The native binary, on Linux and macOS

A person's runner ([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md)) runs on that person's
own computer, which may have no Python. For it the daemon is also built as **one native file**, with Nuitka, as
the `tranibor` command line is ([ADR 0151](adr/0151-the-cli-ships-as-native-binaries.md)): nothing to install
beside it. Four files, one per platform, under names that carry no version:

| File | Platform |
| :-- | :-- |
| `tranibor-outpost-linux-x86_64` | Linux on Intel or AMD (glibc 2.28 and later when built in the manylinux image) |
| `tranibor-outpost-linux-arm64` | Linux on ARM |
| `tranibor-outpost-macos-arm64` | macOS on Apple silicon |
| `tranibor-outpost-macos-x86_64` | macOS on Intel |

The file holds the daemon and the runner it starts for each run in native mode, the agent its child
(ADR 0262 §10): called with the word `runner` first, the same file is the runner. Native mode is served by this version (S89-51), starting the runner from that file is not proved;
docker mode does not use that word. Copy the file somewhere on your PATH under
the daemon's own name, and every command of this page works as written:

```bash
install -m 0755 tranibor-outpost-linux-x86_64 /usr/local/bin/tranibor-outpost
tranibor-outpost --version
tranibor-outpost doctor --json
```

**What it never carries.** The API, the orchestrator, SQLAlchemy and Temporal are not in the file: the build
walks every import the daemon and the runner can reach, those made inside a function included, and stops,
naming the chain of imports, when it would pull one of them in; Nuitka's own report of what it compiled is
read again afterwards. Each built file is then started where no Python is, and must print its version, answer
`doctor --json` with the checks of its policy, its records, a door and the clock passing, and run the runner's
commands from the same file.

**Windows has no native binary.** The daemon's journal and the runner's launcher are POSIX-only (ADR 0262
§10). On Windows, run `tranibor-outpost-linux-x86_64` inside WSL2, or the runner's container in docker mode,
which `tranibor local up` starts there ([ADR 0243](adr/0243-surfaces-may-install-and-supervise-a-personal-installation-and-its-runner.md)
§3). The build refuses a Windows target and says the same.

**Unsigned, for now.** No code-signing certificate exists until BLOCKERS S62-07 is resolved, so these files
are unsigned and the build passes no signing option for them, whatever the machine holds. A macOS binary
carries Nuitka's ad hoc signature only, which Apple silicon needs to run it at all; Gatekeeper refuses one a
browser downloaded until you remove its quarantine (`xattr -d com.apple.quarantine <file>`), and `curl` sets
none. Check its sha256 against the one published beside it before you run it.

**Building one.** A build makes the file of the machine it runs on; Nuitka does not cross-compile:

```bash
python3 tools/cli_binary/build.py --target outpost              # this machine's, into dist/outpost/
python3 tools/cli_binary/build.py --target outpost --manylinux  # Linux: in the manylinux_2_28 image
python3 tools/cli_binary/smoke.py dist/outpost/tranibor-outpost-linux-x86_64 --expect-version 0.29.5
```

`make outpost-binary` and `make outpost-binary-smoke` do the same. The release does not publish these files
yet, and the stack does not serve them: `tranibor local` fetching the runner at the stack's version is S89-29.

## Installing with the chart `tranibor-outpost`

The daemon ships as a container image, `ghcr.io/graalsystems/tranibor-outpost`, and as a Helm
chart for your own cluster, `charts/tranibor-outpost`, which each release publishes beside the
platform's, at the same version. The chart is not a subchart of the platform's and shares no value
with it. Its page, `charts/tranibor-outpost/README.md`, holds every value, and
`charts/tranibor-outpost/values/example.yaml` is a complete example.

```bash
kubectl create namespace outposts
kubectl -n outposts create secret generic factory-floor-enrolment --from-literal=token=<token>
helm install factory-floor oci://ghcr.io/graalsystems/charts/tranibor-outpost --namespace outposts --values my-outpost.yaml
kubectl -n outposts logs factory-floor-choregos-outpost-0 -c enrol
```

The last command prints the fingerprint to have approved. What to know before you install:

- **A volume per instance.** The chart renders a StatefulSet with a claim per replica: an instance's
  keys, its journal and its audit log live on its own claim, which follows it across restarts, and
  no second pod ever starts on it. Losing the claim is losing the identity. Each replica enrols with
  a token of its own and is approved on its own.
- **The policy is the chart's `policy` value**, field for field, rendered into a ConfigMap; a change
  restarts the pods. A credential is never a value: `auth` names a Secret you create, which the
  chart mounts as the file `auth.from_file` points to.
- **Enrolment is an init container**, which enrols an instance only when it has no identity yet, with
  the token of a Secret you create. The token is mounted in that container only.
- **Locked down**: no service account token, not root, a read-only root filesystem, every capability
  dropped. Two directories are writable, both on the claim.
- **It draws no key and reads nothing back from the cluster**: the instance's keys are made by the
  daemon on its volume, not by the chart. It renders the same under `helm install`, under
  `helm template` piped to an apply, and under a GitOps tool. (The platform's chart is another
  matter for the door's signing key, which is the platform operator's concern:
  [Deployment](deployment.md#outposts-adrs-0147-0149).)
- **MCP servers beside the daemon** are yours to list (`servers`): the platform deploys nothing at an
  outpost and sends it no secret.
- **Check it** once it runs:

  ```bash
  kubectl -n outposts exec factory-floor-choregos-outpost-0 -c outpost -- tranibor-outpost doctor
  ```

Outside Kubernetes, the supported way is the compose file and the service unit of the next section. The
image itself can run under any supervisor: its entrypoint is the daemon and its default command is `run`;
it runs as user 1000, reads its policy at `/etc/choregos-outpost/policy.yaml` and keeps its state under
`/var/lib/choregos-outpost` (`docker/outpost.Dockerfile`), unless `TRANIBOR_OUTPOST_POLICY` and
`TRANIBOR_OUTPOST_STATE_DIR` say otherwise, as the compose file does.

### The NetworkPolicy, and its limit

The chart renders a NetworkPolicy for the daemon's pods: **no ingress rule at all**, and egress to
DNS, to the door, to the servers the endpoints name and to the servers of `servers`. Three limits:

- **A NetworkPolicy names pods and addresses, never a host.** Without the door's addresses
  (`networkPolicy.controlPlane.cidrs`), the door's port is opened to **every public address**,
  private ranges excluded: the pod could then reach any public host on that port. Give the door's
  addresses to narrow it, or the proxy's when the way to the door is your proxy. Where your network
  plugin has policies by host name, they are the way to name the door exactly; the chart renders
  none.
- **It holds only where the cluster's network plugin enforces policies.** Where none does, it is
  ignored without a word, and the pods reach whatever the cluster lets them reach.
- **It is not your firewall.** The rule of the [first section](#the-one-firewall-rule) is still to
  write where your network's edge is.

## Running on Docker, with systemd

**A supported mode** ([ADR 0280](adr/0280-an-outpost-runs-on-docker-without-kubernetes.md)): a Linux
machine with Docker and systemd, and no Kubernetes. The release ships two files, `deploy/outpost/compose.yaml`
and `deploy/outpost/tranibor-outpost.service`; the console's page of the outpost shows both whole, with
the policy file, the release the platform runs and every command below filled in for that outpost.

**Requirements.** Linux with systemd; Docker Engine 25 or later with the Compose plugin (`docker compose`,
v2), its service enabled (`docker.service`); `cosign` and `jq` to verify the image; the
[one firewall rule](#the-one-firewall-rule) and a clock kept by NTP. The container runs as uid 1000, the
image's user: on a machine where uid 1000 is a person's account, that person can read the credentials you
give the container, so prefer a machine, or a virtual machine, of its own.

### Installing

Everything lives in `/etc/tranibor-outpost`, owned by root:

| File | What | Mode |
| :-- | :-- | :-- |
| `compose.yaml` | the release's compose file, unchanged | 0644 |
| `policy.yaml` | the policy file; its `audit.file` is `/var/lib/tranibor-outpost/audit/audit.jsonl`, on the state volume | 0644 (it holds no secret) |
| `outpost.env` | the release's version and the digest of its image (`deploy/outpost/outpost.env.example`), no secret | 0644 |
| `credentials/` | the files the policy's `auth.from_file` names, as `/etc/tranibor-outpost/credentials/<file>` | directory 0700 and files 0400, owned by uid 1000 |
| `enrolment.env` | `TRANIBOR_OUTPOST_ENROLMENT_TOKEN=<token>`, once, deleted after the enrolment | 0600, root's |

```bash
sudo install -d -m 0755 /etc/tranibor-outpost
sudo install -d -o 1000 -g 1000 -m 0700 /etc/tranibor-outpost/credentials
# compose.yaml, policy.yaml and outpost.env in /etc/tranibor-outpost, the unit in /etc/systemd/system; then:
sudo systemctl daemon-reload
sudo systemctl enable tranibor-outpost
```

The digest in `outpost.env` is the one `cosign verify` prints for the release
([below](#upgrades-are-pulled-and-verified)); compose refuses to start without it, and pulls those bytes
whatever the registry's tag says later:

```bash
cosign verify ghcr.io/graalsystems/tranibor-outpost:<version> \
  --certificate-identity https://github.com/graalsystems/tranibor/.github/workflows/release.yml@refs/tags/v<version> \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  | jq -r '.[0].critical.image."docker-manifest-digest"'
```

### Enrolling, then running

With the token the administrator gives you ([Enrolment](#enrolment)):

```bash
printf 'TRANIBOR_OUTPOST_ENROLMENT_TOKEN=%s\n' '<token>' | sudo install -m 0600 /dev/stdin /etc/tranibor-outpost/enrolment.env
sudo systemctl restart tranibor-outpost
sudo journalctl -n 30 --no-pager -u tranibor-outpost    # the fingerprint to read to whoever approves
sudo rm /etc/tranibor-outpost/enrolment.env              # once approved: the token is spent
```

What the unit does at each start: `docker compose run --rm enrol`, which enrols only an instance that has no
identity yet (the file `identity/instance.json` on the state volume) and otherwise says so and does
nothing; then `docker compose up` in the foreground, so that the daemon's lines reach the journal
(`journalctl -u tranibor-outpost`). The token reaches the `enrol` container alone, from the environment of the
command systemd starts with the root-only `enrolment.env`: it is in no unit, no compose file and no command line,
and Docker keeps it in that container's configuration only while it runs: the container is removed
when it ends. Without a token, or with
one the door refuses, `run` then exits 2 (no identity) and the unit stops, failed, with the reason in the
journal.

What holds in the container, as in the chart's pod: uid 1000, a read-only root filesystem, every capability
dropped, no new privileges, no port published, no Docker socket. Its one writable place, besides a 16 MiB
`/tmp`, is the volume `state` (`tranibor-outpost_state`): the keys, the journal, the heartbeat and the audit
log. The policy file and `credentials/` are mounted read-only. The host name the person who approves reads is
the machine's (`%H`), not the container's.

**Restarts.** systemd restarts the daemon after a failure, fifteen seconds later, but not after exit code 2
(it could not start), 3 (the door no longer serves its protocol) or 4 (revoked): a restart mends none of
them, so the unit stays failed and `systemctl status tranibor-outpost` shows the code
([exit codes](#exit-codes)). Docker's own restart policy is off under the unit (the unit sets it to `no`): two
supervisors would fight over one container. Run the compose file without the unit and Docker restarts it
(`unless-stopped`), codes 3 and 4 in a loop.

**Health.** `docker compose ps` shows the container `healthy` once the door has answered the daemon, a
pending instance included, and `unhealthy` when it has not for two minutes. The check is
`tranibor-outpost health`: it reads when the door last answered (`heartbeat`, in the state directory) and
dials nothing. It does not tell you that the instance is approved, nor that an endpoint answers: that is
`doctor`:

```bash
sudo docker compose --file /etc/tranibor-outpost/compose.yaml --env-file /etc/tranibor-outpost/outpost.env \
  exec outpost tranibor-outpost doctor
```

**Stopping.** `systemctl stop tranibor-outpost` runs `docker compose stop`: the daemon is sent `SIGTERM`,
gives the calls in progress its grace (20 seconds) and exits 0; Docker waits 30 seconds before it kills, and
systemd 90.

**The audit log** is on the state volume, at `audit/audit.jsonl`:
`sudo docker compose … exec outpost cat /var/lib/tranibor-outpost/audit/audit.jsonl`, or the volume's
directory on the host (`docker volume inspect tranibor-outpost_state`). Its rotation and its shipping are
yours, as anywhere ([The local audit log](#the-local-audit-log)).

**Without systemd**, from the directory that holds the files:

```bash
docker compose --env-file outpost.env --env-file enrolment.env run --rm enrol   # once
docker compose --env-file outpost.env up -d                                      # then
```

**Something of your own** (an outbound proxy, its authority, an MCP server beside the daemon) goes in a
`compose.override.yaml` beside the compose file, which Compose reads with it: `HTTPS_PROXY` or
`TRANIBOR_OUTPOST_PROXY` in `environment`, an authority mounted read-only and named by
`TRANIBOR_OUTPOST_CA_FILE`. The shipped file then stays the release's, and an upgrade replaces it whole.

### Upgrading

1. Verify the new release's image and take its digest ([above](#installing));
2. write the new version and digest in `outpost.env`, and replace `compose.yaml` and the unit with the
   release's (`sudo systemctl daemon-reload` if the unit changed);
3. `sudo systemctl restart tranibor-outpost`: the daemon stops within its grace, the new image starts on the
   same volume, with the same identity. Nothing is enrolled again.

### Uninstalling

```bash
sudo systemctl disable --now tranibor-outpost
sudo docker compose --file /etc/tranibor-outpost/compose.yaml --env-file /etc/tranibor-outpost/outpost.env down
```

`down` keeps the volume, and with it the instance's identity and journal. To retire the instance for good,
have the administrator revoke it in the console first, then remove the volume
(`docker volume rm tranibor-outpost_state`), the unit and `/etc/tranibor-outpost`. A removed volume is an
instance gone: a new one is a new token and a new approval.

### What differs from Kubernetes

- **No NetworkPolicy.** Docker has none: the container reaches whatever the machine reaches. The limits are
  the host's to give, and you must give them: outbound HTTPS to the door's hostname, DNS, and the servers
  the policy names, nothing else; nothing inbound at all (the daemon listens on nothing, and the compose file
  publishes no port). Write it on the machine's firewall (nftables, the `DOCKER-USER` chain, which Docker
  leaves to you) or at your network's edge. Without such a rule, a compromised daemon could reach any host
  the machine can.
- **One instance per machine.** The compose file runs one instance on one volume. A second instance (for
  availability) is a second machine, with its own token and its own approval; never copy the volume.
- **No admission control.** Nothing checks the image's signature at start: the digest you pinned after
  `cosign verify` is the check. The chart's cluster may have a policy engine that does it again.
- **The journal and Docker's log.** Docker keeps the container's own log with its `local` driver, rotated
  (`docker compose logs`); under the unit the same lines are in the journal.

## Upgrades are pulled and verified

The daemon never upgrades itself, and no message of the platform makes it download or run anything.
**You choose when.**

1. **Verify the image's signature.** Release images are signed with cosign, keyless, by the
   repository's release workflow; an SBOM and a provenance attestation are attached
   ([Security](security.md#supply-chain)):

   ```bash
   cosign verify ghcr.io/graalsystems/tranibor-outpost:<version> --certificate-identity https://github.com/graalsystems/tranibor/.github/workflows/release.yml@refs/tags/v<version> --certificate-oidc-issuer https://token.actions.githubusercontent.com
   ```

   Its output names the digest that was signed (`docker-manifest-digest`).
2. **Pin the image by that digest**, not by a tag: with the chart, `image.digest`. The tag is then
   not read.
3. **Upgrade**: the chart replaces the pods one at a time, each on its own volume. A daemon told to
   stop gives the calls in progress its grace period to finish.

**The protocol window.** The door announces the protocol versions it serves, a current one and a
minimum, in the answer to every poll. A daemon below the minimum is handed nothing: it stops
polling, says so (`outpost.protocol_unsupported`, with the protocol it speaks and the door's
window) and exits with code 3 ([above](#exit-codes)). An enrolment by such a daemon is refused the
same way, and `enrol` prints the door's refusal. The window is part of a platform release, so the
minimum moves only when the platform is upgraded.

What the protocol does not do: warn a daemon ahead of time. A daemon learns that the minimum rose
when it is refused. Being told before the platform raises it is something to arrange with whoever
operates the platform.

## Who is responsible for what

Three parties. The platform's operator runs the platform. The organisation's administrator
administers your organisation on it. You run the outpost.

| | The platform's operator | The organisation's administrator | The outpost's operator |
| :-- | :-- | :-- | :-- |
| **The door** | its hostname, its DNS record and certificate, its rate limit and source restrictions; the switch that turns every outpost off | | the one outbound rule to that hostname; the proxy and its authority |
| **The door's signing key** | keeps it secret and backed up; announces the next key before the door signs with it | reads the keys to pin and passes them on; says when a rotation starts and when it is over | pins them in `door_keys`; adds the next key in time, removes the former one after |
| **The outpost and its instances** | | creates the outpost; issues each token; approves each instance against its fingerprint; pauses, revokes | runs the daemon; reads the fingerprint to whoever approves; keeps each instance's state; never copies an identity |
| **What may be asked** | the door's quotas | declares the connectors (an outpost and an alias), opens each operation, decides which agents call them | the policy file: the aliases, the tool patterns, `writes`, the ceilings |
| **The servers and their credentials** | holds no address and no credential of them | agrees the aliases with the operator | deploys the servers, holds their credentials, chooses the accounts behind them |
| **What a tool returns** | where results go and how long they are kept: the model gateway, the platform's records | which projects and agents read them | which servers and tools are exposed at all |
| **Upgrades** | the platform's, and with them the protocol window the door serves | | the daemon's: verifies the image, pins its digest, chooses when |
| **Records** | the platform's audit log, cost ledger and network journal | reads them, and the outpost's calls | the local audit log (rotation, retention, shipping) and the daemon's own log |
| **The clock** | the door's | | the machine's, within 60 seconds of the door's |
| **A key that may be stolen** | wires the alert on a second poll under one key | reads the event, revokes the instance | says so at once; treats the machine accordingly |

This table is what the mechanisms imply. It is not an agreement between the parties: a
shared-responsibility statement is theirs to write, outside this repository.

## What is not there, and what is not proven

Not there in this version:

- **A way for the platform to know what became of a write in doubt.** The platform sends a write
  once; when your daemon took it and its answer never came back, the platform's action ends **in
  doubt** and is never sent again (ADR 0149 §5). Your audit log and the system behind the alias are
  where the answer is: a person on the platform's side checks it with you. Nothing closes such an
  action automatically.
- **Runs at an organisation's outpost.** A whole run executing at an organisation's outpost is not
  decided ([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §12): such an outpost announces one
  capability, `tools`. A person's own runner runs that person's runs in docker mode
  or, by name, natively ([above](#a-persons-own-runner-its-runs)); a conversation's turns are not there yet.
- **A person's token.** A call reaches your server under the credential the policy names for the
  alias, and under no other identity.
- **A generic relay.** The platform names an alias and a tool, never a host: an internal API is
  reached as a tool of an MCP server you run.
- **Metrics, a health endpoint, a rotation of the audit log, a notice before the protocol minimum
  rises.** Each is said where it matters above.

What has run: the daemon and the door together, in one process
(`tests/e2e/test_outpost_tools.py`), from enrolment to a read, a write left in doubt by a daemon
stopped in the middle of it, the refusals of a policy and of an unpinned key, and exit codes 3 and 4;
and on a test cluster with Calico (`tests/cluster/test_outpost_tools_on_cluster.py`), where this
chart installs a daemon that enrols from its init container and serves a read, while a connection
opened from the platform's namespace towards the outpost's is dropped by the chart's NetworkPolicy;
and on Docker (`tests/deploy/test_outpost_docker_smoke.py`, the CI job `outpost-docker`), where the shipped
compose file, with the image built from the commit, enrols once against the contract's fake door, runs
locked down, is healthy while pending, is served once approved and stops with code 0 within its grace.

Not proven:

- **Anything on a real network.** No firewall, no outbound proxy that inspects TLS and no idle
  timeout of a real appliance has been in the path; on the test cluster the door is plain HTTP.
  `doctor` and the daemon are tested against stand-ins for them.
- **The unit under systemd.** CI verifies it (`systemd-analyze verify`) and reads it, and starts the compose
  file the unit starts, with the same commands; no CI job boots systemd to start the unit itself, and
  journald is not in the path. The host firewall that replaces the NetworkPolicy is not tested.
- **The chart beyond one install.** An upgrade, a second replica, a restart on the same claim, a
  storage class other than kind's and a network plugin other than Calico are not shown.
- **A rotation of the door's key** with real outposts.
- **The native binary itself.** No file has yet been built to the end and started: what holds today is the
  build's walk of the imports and the smoke test's checks run against the daemon's own code. No CI job builds
  the files, the release does not publish them ([above](#the-native-binary-on-linux-and-macos)), and none of
  them is signed.

Read this page as what the code is written and tested to do, on a bench and on a test cluster, not as
what has been operated.
