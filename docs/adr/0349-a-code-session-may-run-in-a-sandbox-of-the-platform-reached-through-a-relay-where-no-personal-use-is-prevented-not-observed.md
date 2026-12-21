# 0349 — A code session may run in a sandbox of the platform, reached through a relay, where "no personal use" is prevented and not only observed

- **Status**: proposed, 2026-12-21 (the product owner's reasons of the same day: "no personal use can only be
  guaranteed when the session runs on the platform", and "a developer without a machine set up can still be
  unblocked on an item"; stream S104, story S104-11; accepted when the owner merges it)
- **Concerns**: the place `platform` of a code session (reserved by [ADR 0344](0344-a-code-session-opens-a-person-s-coding-cli-on-a-project-under-a-key-of-its-own-and-hands-a-work-item-back.md)
  point 11, refused today with 422 `place_not_offered`); a session pod on the `agent_sandbox` executor
  (`packages/adapters`, `packages/runner`); a terminal relay in the API (`/me/code-sessions/{id}/terminal`); the
  organisation setting `code_session_places` and its caps; the capacity report (ADR 0340); the egress proxy and its
  per-session identity (ADR 0070); the model door's inside-the-cluster route; a `tranibor code --place platform`
  attach and a console terminal. **Completes** ADR 0344 point 11. **Amends** [ADR 0297](0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md)
  §1 and §7 (a hosted code session is a place a lent subscription may serve, from the second step only); builds on
  [ADR 0016](0016-agent-sandbox-executor.md), [ADR 0053](0053-agent-sandbox-as-built.md),
  [ADR 0066](0066-the-organisation-egress-allowlist.md), [ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md),
  [ADR 0080](0080-hosted-prompt-and-voice-agents.md) §10 (a session's pod and its relay),
  [ADR 0146](0146-the-runner-and-the-agent-do-not-share-a-container.md), [ADR 0161](0161-a-member-links-their-forge-accounts.md),
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) and
  [ADR 0340](0340-the-console-shows-the-runs-capacity-and-who-holds-it.md)

## Context

ADR 0344 gave a person a coding CLI under a key of its own, on their machine, and said in its point 10 what that
place does not guarantee: the machine is the person's, any program there may use the key while the CLI beats, the
repository the CLI declares is its word. A local session is *observed and capped*, not *governed*. Point 11
reserved the one place where "no personal use" becomes a property of the system and not a hope: a session that
runs where the platform holds the network, the key and the repository.

The owner's two reasons:

1. **Prevention.** On a person's machine the platform controls the key and the budget, never what the CLI is used
   for. In a sandbox of the platform it controls what the process can reach.
2. **Unblocking.** A developer with no machine set up for the project (no toolchain, no services, no clone) can
   still take over an item the agents could not finish.

What the code holds on 2026-12-21 (`origin/main`, after S104-08):

| Piece | What it gives | What it lacks for this |
|:--|:--|:--|
| The `agent_sandbox` executor (ADR 0016, 0053) | a sandbox from a template, a sealed assignment pushed to one pod, no credential in a warm pod, gVisor where the RuntimeClass is set | made for a run: a pod that ends with its stage, no person attached |
| The runner and the agent's container (ADR 0146) | the runner holds every credential and runs git; the agent's container holds none and reaches the model, the tools and the network only through the runner's loopback listeners | a launcher and a stage, no terminal |
| A hosted session's pod (ADR 0080 §10, `serve-session`) | a pod that answers many turns for a person, outbound only: the pod's runner reads the caller's frames from the API (`socket/next`) and posts its own (`socket/out`) | the frames are journalled, which a terminal's must never be |
| The per-run egress proxy (ADR 0070) | `CONNECT host:port` judged against the run's effective allow-list, by the run's identity (`Proxy-Authorization`) | an identity for a run, not for a session |
| The run's key (ADR 0344 point 4) | a gateway virtual key, capped, expiring, revoked, read back into the ledger | reached from a machine through the model door; inside the cluster the gateway is already reachable |
| The capacity (ADR 0332, 0333, 0340) | `maxActive`, `maxActiveJobs`, `maxActivePerProject`, reported and shown | a session would take a slot a run waits for |
| The lent subscription (ADR 0297) | a sealed token opened by the activity that starts a run, written into the run's own Secret for the runner's container, for the vendor's CLI only | "for their own runs" |
| The forge (ADR 0161, the platform's GitHub App) | the platform pushes a run's branch with an installation token; a member's linked forge account proves who they are | the platform holds no member's forge token, and must not |

One thing is deliberately **not** there: `pods/exec`. ADR 0013 (Decision 3) refused `ax ssh` into a sandbox: "a
human entering an agent's pod sees its secrets and can act in its name, outside any trace", and the tenant Role
excludes it. A hosted session has to give a person a terminal without giving them the pod.

## Decision

1. **A hosted session is a sandbox of the platform, built as a run's is.** `place: platform` becomes offered. Opening
   a session in that place starts a pod on the `agent_sandbox` executor of the deployment (the same executor, the
   same sealed assignment, the same RuntimeClass and isolation as a run's, ADR 0053, 0146; an executor that cannot
   isolate refuses, ADR 0227), with two containers: the runner's, which holds every credential and takes every
   decision, and the agent's, which holds none and runs the person's tool (`claude-code` or `opencode`, from the
   image the operator allows for the project, ADR 0063). The tool reaches the model, the platform's tools and the
   network only through the runner's loopback listeners, as a run's agent does (ADR 0146 §7). No port of the pod
   is open to the cluster except the assignment port, which only the orchestrator's executor may push to (ADR 0053).

2. **Who may open one.** The locks of ADR 0344 point 2 (the deployment's switch, the organisation's `code_sessions`
   setting, a person's session and not an API token, `item:control` on the project), **and** two more:
   the deployment's switch `global.codeSessions.hosted.enabled` (`TRANIBOR_CODE_SESSIONS_HOSTED`, off by default;
   off: 422 `place_not_offered`, as today) and the organisation's setting `code_session_places`, a list drawn from
   `local` and `platform`, default `["local"]`, changed by an organisation administrator only and audited. An
   organisation that wants only hosted sessions (the purpose of "no personal use") sets `["platform"]`: a `local`
   open is then refused with 422 `place_not_offered`. A person opens one with `place: platform` on
   `POST /me/code-sessions`; a work item is optional, held as in ADR 0344 point 8.

3. **Lifetime, resources and caps.**
   - **Lifetime**: the organisation's `code_session_max_hours` (default 8, at most 12), as for a local session.
   - **Idle**: a session with no terminal attached for 15 minutes, or with an attached terminal that sent no input
     for 60 minutes, is stopped (reason `idle`). The relay sees that frames pass, never what they carry. A person may
     detach and attach again within the 15 minutes; the tool keeps running in the pod meanwhile.
   - **Resources**: one resource class, from the chart (`global.codeSessions.hosted.resources`: requests and limits
     for both containers and an ephemeral volume for the tree, defaults 2 CPU, 4 GiB, 10 GiB scratch). No warm pool in
     the first step: a session cold-starts from the sandbox template, and its opening says "starting" until the
     runner reports ready.
   - **Caps, apart from the runs'**: `global.codeSessions.hosted.maxActive` (deployment, default 10) and
     `maxActivePerPerson` (default 1), a new cap of the executor's report beside `maxActive` and `maxActiveJobs`
     (ADR 0332's way: a session takes no run slot, and a run takes no session slot). A session that cannot start
     within its cap is refused, 409 `code_capacity_full`, never queued: a person at a terminal does not wait behind
     a queue they cannot see. The capacity card (ADR 0340) gains a line "Code sessions", open against the cap.
   - **The platform's compute has a price, the model's cap does not include it.** The session's duration and resource
     class are on its record. The organisation may declare a rate (`code_session_hour_usd`, default none); the ledger
     then gets a line of kind `compute` named by the session. The reservation of ADR 0047 stays the model's: the
     compute is reported, never a reason to stop a session.

4. **How the person reaches it: a relay through the API, outbound from the pod, attached first by the CLI.**
   - The pod accepts no connection from anywhere. Its runner opens an outbound connection to the API and carries
     the terminal's frames (a pseudo-terminal in the agent's container, its size, its input and output) the way a
     hosted session's pod carries a caller's socket (ADR 0080 §10: `socket/next`, `socket/out`), over a new route
     pair of its own under the session's internal token. The person's side is
     `GET /me/code-sessions/{id}/terminal` (a WebSocket, the person's session only: the owner, never an API token,
     never an administrator). The API relays frames between the two and **holds none**: a bounded in-memory queue
     per direction, dropped when the session ends; no frame is written to the database, to a journal, to a log, to a
     trace or to a metric label. The runner keeps a ring buffer of 64 KiB of the screen in its own memory so that a
     reconnecting terminal redraws; it dies with the pod.
   - **`tranibor code --place platform [--item KEY | --project SLUG]` is the first attach.** It opens the session,
     waits for "ready", puts the person's terminal in raw mode and carries the frames; nothing runs on the machine
     but the CLI's own process. It needs no clone, no coding CLI and no toolchain, which already unblocks a developer
     whose machine is not set up (reason 2). It reuses the sign-in and the profile of `tranibor login` and nothing
     else.
   - **The console's terminal is the second attach, on the same relay** (a later story): a page of the work item and
     of Activity that opens the same WebSocket in a terminal widget. It is not first because it carries a
     terminal widget in the console's bundle (ADR 0099's budget), a clipboard and a reconnect UX, none of which
     the relay's proof needs, and because the person it serves best (no CLI at all) is the smaller part of the
     owners' request.
   - The same relay serves both: the API does not know which one is attached. At most one terminal is attached to a
     session at a time; a second attach refuses with 409 `terminal_attached` unless it asks to take over, which
     detaches the first and is audited.

5. **The workspace: the project's repository, cloned by the platform on the work branch.**
   - The runner clones the project's repository (the one the work item works on, ADR 0124; the project's declared
     one with no item) with the platform's forge credentials, the installation token of the platform's App, exactly
     as it does for a run (ADR 0146 §5), on the item's work branch at its head (`work_ref`, `head` of the handoff),
     or, with no item, on a branch the platform creates from the base (`code/<session id>`). The handoff of ADR
     0344 point 8 is written to `.tranibor/code-session.md`, excluded as for a local session, and the tool starts with
     the same first instruction.
   - **No pod is entered and no filesystem is inherited.** A run's pod never survives its stage, and ADR 0016 keeps
     that: a hosted session starts from what the forge holds, which is what the run delivered. What an agent left
     uncommitted in a destroyed pod is not there; the handoff says so when the item has no work branch pushed.
   - **The agent's container holds no forge credential.** It can commit in its tree, and it cannot push. A push is a
     verb of the runner, asked by the person (`tranibor code push`, a key of the terminal, or at the session's
     close). The runner fetches the session's branch from the tree into a git directory of its own and pushes from
     there, reading none of the tree's hooks, configuration or helpers (the rule ADR 0146 states for a run's
     delivery). It pushes **the session's branch only**: never another ref, never a protected one, never forced.
     Anything else is refused by the runner before git runs, and audited.
   - **Authorship.** The author of a commit made in a hosted session is **the person**: their name and the email of
     their platform account, or the noreply address of the forge account they linked (ADR 0161) when they linked one,
     so that the forge attributes the commit to them. The committer is the platform's App, which is also the pusher
     the forge sees. Every commit carries the trailer `Tranibor-Code-Session: <id>`. The forge therefore shows
     "the person, through the platform", and the platform's audit says who asked for the push and when.
   - **Stop without losing work.** Before a stop the person did not ask for (idle, expiry, revocation), the runner
     pushes what is committed on the session's branch and commits a dirty tree as one commit "wip" by the person, and
     pushes it too. The session records `pushed: true` and the head; the work item, if there is one, is released
     paused as in ADR 0344 point 8 and its timeline says so. A pod that dies without this (a lost node) loses the tree;
     the session ends `failed` and says so.

6. **What "no personal use" means, and what is controlled.** It means: *the organisation's model access, and the
   organisation's repository, serve the organisation's project through this session and through nothing else*. Four
   mechanisms, none of which reads a person's words:
   - **The model door only.** The key is minted as in ADR 0344 point 4 (the smallest of the session budget, the
     project's day and the organisation's month), held in the runner's memory, offered to the tool on a loopback
     listener (ADR 0146 §7), and never in the agent's container, a file or a variable. The pod's egress reaches no
     model provider's host: the gateway is the only door to a model.
   - **The project's egress allow-list.** The pod's network is the project's effective allow-list (ADR 0066's
     organisation list bounded by ADR 0070's policy, narrowed by the project), through the egress proxy, by an
     identity of the session (`Proxy-Authorization` carries the session's id and its token, as a run's does). A
     host not on the list is refused, by the wall of the CNI where it enforces and by the proxy everywhere. The
     chart's NetworkPolicy for the session pod is the run pod's, selected by its own label, adding nothing.
   - **The project's repository only.** One repository is cloned; the forge's other repositories are not on the
     allow-list unless the project declared them; the forge credential is the runner's, and it pushes one branch.
   - **No secret in the pod's reach.** No environment of the project's secrets, no connector's credential, no other
     person's token: the MCP token of ADR 0344 point 7 (the person's rights, narrowed to the project, expiring with
     the session) is the only way to the platform's tools.
   - **What this does not mean.** The platform does not judge the intent of a request made inside the allowed scope.
     A person may ask the model, through the door, for anything the project's repository and allow-list let it reach.
     The promise is the **reach**, not the purpose. Documentation says it in those words.

7. **What is kept: metadata, and still not the transcript.** A hosted session's record holds what a local session's
   holds (ADR 0344 point 1), plus: the place, the duration and resource class, the attach and detach times, the stop
   reason (`idle`, `expired`, `revoked`, `closed`, `failed`), the commits pushed, and **the hosts the proxy refused,
   as a count per host** (at most 50 hosts, the host only, never a path, a query or a body). The refused hosts are
   the one item that is new for the person's data, and the one that makes "prevented" auditable. **No keystroke, no
   screen, no prompt, no answer, no file and no diff is kept**, though the process runs on the platform's compute.
   The platform being the place does not make the person's work its content: recording it is monitoring of an
   employee in the jurisdictions the product sells in, and the reason of ADR 0344 point 12 is unchanged. The model
   door's gateway must keep nothing of the calls of a code session's key either: the key's metadata marks it
   `no_log`, the deployment's gateway stores no prompts for it, and a test of the chart's gateway values proves
   that setting for the key's alias (S104-20). A run keeps its journal because an agent of the platform did the
   work; a person's terminal is not an agent's journal.
   - **The works council and the impact assessment.** The refused-host counts and the attach times are collected
     data about a person's use of a work tool. In France the works council (CSE) is informed and consulted, and the
     employees informed, before such a collection (Code du travail, L2312-38), and a data protection impact
     assessment is made. The operator of an instance that turns the hosted place on has done both; the
     documentation page of the place carries the list of what is kept so that they can. The decision whether an
     organisation may later keep a transcript is **not** taken here: it needs its own record and that process.
     The product does not offer it.

8. **The subscription question: yes, and not in the first step.** A person's lent subscription may serve a hosted
   session when the conditions of ADR 0344 point 3 hold (the tool is `claude-code`, the provider `anthropic`, the
   account lent, not at rest, its choice covers the project, the organisation's `project_subscriptions` opens it).
   ADR 0297 already places a token in a platform executor's pod, sealed at rest, opened by the activity that starts
   the work, written into the run's own Secret and named for the runner's container only, and the vendor's
   pages permit "the unmodified Claude Code binary with their own Claude subscription, including where a platform
   hosts Claude Code" (ADR 0297, Context). A hosted session on a lent token is that mechanism for a session
   instead of a run: the session's own Secret, deleted with the session, handed by the runner to the vendor's CLI and
   to nothing else it starts; no gateway key; no model listener; the person's tokens unknown, shown as "—".
   Three differences from a run, each a condition:
   - the token is the **owner's** of the session, which is the person at the terminal: never another's (ADR 0297 §2);
   - the egress allow-list must contain the vendor's hosts for the session to start (ADR 0264 §2), so "model door
     only" (6) **does not hold on a subscription**: the session says so in its record (`credential: subscription`)
     and in the page that sells the place;
   - the first step ships the organisation's credential alone. A request for `credential: personal` with
     `place: platform` is refused 422 `subscription_not_in_hosted` until story S104-21 turns it on; it needs
     a canary that the token appears nowhere on the platform's side of the relay, as ADR 0264's canaries do.
   This amends ADR 0297 §1 ("for their own runs") and §7 (`TRANIBOR_RUN_PLACE`): a code session of the person is a
   second thing a lent token serves.

9. **Revocation and the people who govern.** An organisation administrator or a maintainer of the project revokes a
   hosted session as a local one (ADR 0344 point 6): the key dies at once, the relay closes, the runner pushes
   (5), the pod is deleted. The terminal of a session is never readable by them: no "watch" and no "join". An
   organisation that wants to see what a person did sees the commits on the forge.

## Amended, and how

- **ADR 0344 point 11** read "The hosted place is reserved … It needs its own record". This is that record; the
  point's sentence "no transcript without the works council" is kept as (7). `place_not_offered` stays the answer
  while a lock of (2) is off.
- **ADR 0297 §1**, "*A third place: the platform's executor, on the work owner's lent subscription* … a run is
  placed …", and **§7**, "*The runner takes a subscription at an outpost or on the platform*", gain: a hosted code
  session of ADR 0349 is a place and a work that a lent token serves, for its person only, from S104-21.
  Everything else of ADR 0297 and ADR 0303 stands.

## Consequences

- A contract change (ADR 0001), in S104-14: `CodeSessionPlace.platform` offered; `CodeSessionOpen.place`;
  `OrgDto`/`OrgUpdate` `code_session_places`, `code_session_hour_usd`; the problem codes `code_capacity_full`,
  `terminal_attached`, `subscription_not_in_hosted`; the stop reasons `idle` and `capacity`; the terminal's route
  (a WebSocket is outside the OpenAPI document's reach: the conformance test names it as a documented exception, as
  the other sockets are); the capacity report's new line.
- A migration: `code_sessions` gains `duration_s`, `resource_class`, `refused_hosts` (a JSON object, 50 keys at most);
  `cost_ledger.kind` gains `compute`.
- The chart gains `global.codeSessions.hosted` (switch, resources, caps, idle times, image allow-list), the
  session pod's NetworkPolicy and the proxy's identity for sessions. Off by default; an organisation that leaves the
  setting at `["local"]` sees nothing change.
- The executor's role is unchanged: it creates pods and a Secret, it never gains `pods/exec`.
- Hosted sessions take the platform's compute and a node's scratch space; a deployment with a full namespace quota
  (ADR 0340 §6) shows it in the capacity card before a person meets it.
- The first step does not reach a person who has no CLI. The console terminal (S104-19) does, and that is the
  honest order: the relay is proved by the smaller client.
- The documentation says, in one sentence each: what a hosted session prevents (6), what it does not, what is kept
  and what is not (7), and that on a subscription the door is not alone (8).

## Alternatives rejected

- **A web terminal first.** It would serve the person with no CLI sooner, and carry a terminal widget's bundle, a
  reconnect model and a browser's keyboard before the relay is proved. The CLI attach is the same protocol with
  none of that, and a developer who can install a binary is no harder to unblock than one who can open a console.
- **`kubectl exec` through the API, or an SSH server in the pod.** Either needs `pods/exec` or an open port, which
  ADR 0013 refused: the person would hold the pod, and its sealed assignment, outside any trace. The relay gives a
  terminal and nothing else; the pod stays outbound-only.
- **A relay that journals the frames** (the journal of ADR 0080 §10). It makes reconnection simple and the transcript
  permanent, which (7) refuses. A frame is in memory in two places for as long as it takes to pass.
- **Keeping the transcript because the place is the platform's.** The place does not change what a keystroke is:
  employee monitoring needs its own record, the works council and the impact assessment. Metadata prevents and
  audits without it.
- **The person's own forge credentials for the push.** The platform would hold a token of wider reach than the
  project, in a pod, for hours; ADR 0161 proves who a member is and stores no token of theirs, and it stays so. The
  App pushes one branch.
- **The platform as the commit's author.** The forge would show "tranibor[bot]" for work a person did, and blame,
  reviews and the person's own contribution record would lose them. The person authors; the platform is the
  committer and the trailer names the session.
- **A persistent volume for the tree.** It would let a session survive a lost node and the person return the next
  day. It would also keep a tree, possibly with a secret the person pasted, for as long as the volume lives, and
  a storage cost nobody sized. The push of work in progress (5) is the durable part; the pod is not.
- **Queueing a session behind the runs.** A person at a terminal cannot wait without knowing; and a session
  holding a run's slot idle for an hour is the trade ADR 0332 refused for `job` steps. Its own cap, refused when full.
- **Warm sandboxes for sessions.** A warm pod is chosen before a person is known and holds no credential (ADR
  0053); a pool sized for sessions that open a few times a day is idle compute. A cold start is acceptable at a
  terminal, and a pool is a later measure if the opening's delay is measured too long.
- **Allowing a lent subscription from the first step.** The conditions of (8) are met in principle, but a second
  credential path over the relay doubles what the first step must prove. The organisation's credential alone proves
  the place; the subscription follows with its own canary.
- **Forbidding a lent subscription in the hosted place for good.** ADR 0297 already trusts the platform's pod with the
  token, for the vendor's CLI only, on the vendor's statement; refusing it here would send the person back to a
  machine, which is the place this record exists to replace.

## Stories this opens

S104-14 to S104-22, in the order of the plan page and of [the backlog](../plan/08-backlog.yaml): the contract of
the place; the runner's terminal and its push; the session pod and its caps; the API's relay; the CLI's attach; the
console's terminal and settings; the egress identity and the chart; the subscription; the documentation page of
what is kept.

## Not decided here

- **A transcript, for an organisation that asks.** It needs a record of its own, with the works council and the impact
  assessment; none of (7) prepares it.
- **A warm pool of sessions**, a persistent tree, a second person attached to a session (pairing), and an editor
  surface (ADR 0155) attaching to a hosted session.
- **Whether the owner's counsel confirms the reading of L2312-38 for the refused-host counts.** The record states the
  data as small as it can be; it is the operator's to confirm before turning the place on.

## Status

Proposed. Stream S104 ([plan](../plan/PLAN-2026-12-21-code-sessions.md)).
