# 0344 — A code session opens a person's coding CLI on a project, under a key of its own, and hands a work item back

> **Completed by [ADR 0349](0349-a-code-session-may-run-in-a-sandbox-of-the-platform-reached-through-a-relay-where-no-personal-use-is-prevented-not-observed.md)** (2026-12-21): point 11, the hosted place, is decided there (still `proposed`).

- **Status**: proposed, 2026-12-21 (the product owner's request of 2026-12-20: "open the door Code beside Ask: Tranibor as
  the entry point of a Claude Code or opencode CLI"; his answers of 2026-12-21 on the purpose and the credential; stream
  S104; accepted when the owner merges it)
- **Concerns**: a new table `code_sessions` and its routes under `/me/code-sessions` and `/orgs/{org}/code-sessions`;
  a new route `GET /work-items/{id}/handoff`; a new organisation setting `code_sessions`; the cost ledger (a column
  `code_session_id`, a grouping `person`); the activity feed (a kind `code_session`); the gateway adapter's keys
  (`mint_key`, `revoke`), the budget reservation (`services/budgets.py`), the MCP door's tokens (ADR 0030), the lent
  AI accounts' choice (`tranibor_core.lent_choice`, `placement._lent_obstacles`); the chart (a model door's hostnames
  routed to the gateway's inference paths only); a new `tranibor code` command (`packages/cli`) and a pure launch
  module (`tranibor_core.code_launch`). **Amends** [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) §1 and
  §10 and its rejected alternative "a local coding agent in the CLI", and
  [ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md) §9 (its deferred "gateway key sealed for a
  laptop"); builds on [ADR 0004](0004-cost-counted-at-the-gateway.md),
  [ADR 0030](0030-an-mcp-door-for-external-clients.md), [ADR 0047](0047-a-budget-is-a-reservation.md),
  [ADR 0141](0141-tokens-and-the-context-are-read-per-scope.md), [ADR 0142](0142-a-stop-interrupts-what-is-in-flight.md),
  [ADR 0223](0223-an-agent-that-cannot-reload-its-conversation-reads-a-recap-after-a-human-answer.md),
  [ADR 0247](0247-a-work-item-has-a-responsible-person.md),
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md),
  [ADR 0297](0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md) and
  [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md)

## Context

The platform covers two ways of working: a discussion with an assistant (Ask, ADRs 0134-0140, 0277-0307) and a
governed workflow whose steps agents and people carry (ADRs 0010, 0029). The third way developers work every day is
neither: a person in a terminal, with a coding CLI (Claude Code, opencode), fixing a bug or finishing a change. Today
the platform sees none of it: not what it costs, not who spends, not on which project, and it gives that person none
of what it holds (the project's connectors, knowledge, the context of a blocked work item).

The product owner's purpose (2026-12-21) is commercial, and names three things a customer buys:

1. **Control of the cost** of coding sessions: who spends, on which project, under which cap.
2. **`tranibor code --item FON-123`**: a developer takes a work item the agents could not finish, with its branch and
   what the agents learned, fixes it on their machine, and hands it back to the workflow, whose gates apply again.
3. **Control of the sessions themselves**: the organisation's model access serves the organisation's projects, not
   personal use.

And one rule for the credential: **the organisation's, by default; within the organisation, the person's own AI
account when they declared one** ("My AI accounts", ADR 0297, 0303).

What the code holds on 2026-12-21 (`origin/main`, 0.33.7):

| Piece | What it gives | What it lacks for this |
|:--|:--|:--|
| The terminal (ADR 0154) | a person's session (`tranibor login`, device flow), Ask, activity, decisions | §1: "never runs a tool, a model or an agent on the person's machine"; the alternative "a local coding agent in the CLI" was rejected |
| The MCP door (ADR 0030) | Claude Code already reaches the platform's tools, as the person, by token or OAuth | nothing about the model; a CLI wired by hand, one token per person, no session |
| A run's key (`run_key.mint_run_key`) | a LiteLLM virtual key per run, capped, expiring, revoked, its spend read back into the ledger | minted for a run in a pod; the gateway is reached inside the cluster only |
| An agent session's key (`agent_sessions.mint_key`) | a key with no work item, `GatewayKeyRow(run_id="session:<id>")`, reserved first | a conversation's object (messages, turns), held by the platform |
| Lent AI accounts (ADRs 0297, 0303-0307) | the person's choice of where their subscription serves, `LentChoice.covers`, the organisation's switch `project_subscriptions` | used by the platform's executors and by Ask only, on the platform |
| The personal runner (ADR 0262) | a person's machine runs that person's runs | §9 defers "a gateway key sealed for a laptop that may sleep for hours" |
| The recap (ADR 0223) | `tranibor_core.recap.build_recap`: the plan, last messages, calls and question of a run, deterministic, redacted | no route: only the orchestrator and the runner read it |
| A work item's controls | `pause`, `resume`, `rerun_stage` (`services/work_item_controls.py`) | nothing says a person holds the item while they work on it |

Two facts shape the decision:

1. **A person's machine cannot be governed, only observed.** Its owner is root (ADR 0262, Context). A key handed to a
   process there may be copied; a repository check made there is the machine's word. What the platform can promise
   for a local session is a short-lived, capped, revocable key, a record of who spent what on which project, and a
   signal when a session spent and changed nothing. Preventing non-project use needs the session to run where the
   platform holds the network and the key: a hosted place, decided apart.
2. **A subscription stays on the machine of its owner.** Anthropic's terms forbid a third party to "collect, store, or
   intermediate" a subscription's credentials and permit the unmodified Claude Code signed in by the person
   (ADR 0264, Context). For a local session the platform therefore never sends the token it holds for runs: the vendor
   CLI uses the sign-in its owner made on that machine. And opencode is not the vendor's CLI: it never runs on a
   subscription.

## Decision

1. **A code session is an object of the platform.** A row of a new table `code_sessions`: the organisation, a project
   (required), a work item (optional), the person who opened it (the only one who uses it), the tool (`claude-code`
   or `opencode`), the place (`local`; `platform` is reserved and refused, 422 `place_not_offered`, until a later
   record), the credential (`gateway` or `subscription`), the model, the budget, the expiry, the status (`open`,
   `closed`, `expired`, `revoked`, `failed`) and its reason, and what the session declared at its close (final head,
   commits, files changed, pushed). **A code session holds no content**: no prompt, no answer, no file, no path, no
   diff. It is metadata about a person's work, readable by them and by the people who govern the project (6).

2. **Two locks, and only a person opens one.** The deployment's switch `global.codeSessions.enabled`
   (`TRANIBOR_CODE_SESSIONS`, off by default: every route answers 404) and the organisation's setting `code_sessions`
   (`off` by default and for any value but `on`; changed by an organisation administrator only, audited; off: 403
   `code_sessions_off`). A session is opened from a person's session (`principal.kind == "surface"`, ADR 0154 §6),
   never from an API token (403 `code_session_requires_session`): a script cannot mint model keys. The person needs
   `item:control` on the project (the developer role), as for any control of its work items.

3. **The credential follows the owner's rule.** The organisation's by default. The person's lent AI account instead
   when all of these hold, read by the same function the runs use (`placement._lent_obstacles`, its run-only obstacles
   left out): the tool is `claude-code`; the person lent an account of the provider `anthropic` whose choice covers
   the project (`LentChoice.covers`), not at rest; the organisation's switch `project_subscriptions` opens the project
   (the masking rule of ADR 0303 unchanged). The share a person keeps for themself (`reserve_percent`) does not apply:
   the session is that person's own use. The person may ask for one or the other (`credential: organisation |
   personal`); a personal one that does not hold is refused with the obstacle's code, an organisation one is refused
   only when the model door (5) is not configured. **On a subscription the platform mints no key and sends no token**:
   the CLI starts the vendor's CLI with the sign-in its owner made on that machine and removes the platform's model
   variables from its environment. Its tokens are unknown to the platform and shown as "—", never 0 (ADR 0141).

4. **The organisation's key is the session's, short-lived and capped.** A gateway virtual key minted when the session
   opens (`GatewayKeyRow(run_id="code:<session id>")`, alias `code-<id>`), for the one model of the session (the
   organisation's default for the tool, or one the organisation allows that the person names), with metadata
   `project`, `work_item`, `code_session`, `user`, `tool`. Its budget is reserved first (ADR 0047): the smallest of the
   organisation's `code_session_budget_usd` (default 20 USD) and what is left of the project's day and the
   organisation's month; nothing left is 409 `budget_spent` and nothing is minted. Its lifetime is the session's,
   `code_session_max_hours` (default 8, at most 12). The key is in the answer that opens the session, once; the
   platform keeps its id only, and the CLI keeps it in memory, never in a file of the repository or of the profile.

5. **The model door.** The embedded gateway is reached from a person's machine only through hostnames of its own
   (`global.codeSessions.modelDoor.hostnames`, TLS), routed by the chart to the gateway's inference paths and to
   nothing else: `/v1/messages`, `/v1/messages/count_tokens`, `/v1/chat/completions`, `/v1/models`. The gateway's
   administration (`/key`, `/team`, `/spend`, `/model`, `/ui`) is never routed there. The API names the door to the
   CLI (`TRANIBOR_MODEL_DOOR_URL`); unset, an organisation-credential session is refused (409
   `model_door_not_configured`) and a subscription one still opens.

6. **A session lives while its CLI beats.** The CLI beats every five minutes (`POST /me/code-sessions/{id}/heartbeat`);
   a session with no beat for twenty minutes, or past its expiry, is `expired` and its key and MCP token are revoked at
   once by a sweep of the API's workers. A copied key therefore dies with the CLI that held it. An organisation
   administrator or a maintainer of the project revokes a session with a reason (audited); its key dies at once and the
   CLI, told at its next beat, stops the tool. The session's owner reads their sessions; the project's maintainers and
   the organisation's administrators read the project's sessions (metadata only).

7. **The session reaches the platform's tools as its person.** Opening a session mints an MCP token bound to the
   project (ADR 0030, scope `mcp:write` narrowed to the project, the person's rights), expiring with the session and
   revoked at its close. The CLI hands it to the tool through the tool's own configuration flag or variable, in a file
   outside the repository, removed when the tool exits.

8. **`--item`: a work item is handed to a person and back.**
   - Opening a session on a work item is refused when the item is closed (409 `work_item_closed`), when one of its runs
     is queued or running (409 `work_item_run_in_flight`: stop it first, with a reason), or when another open session
     holds it (409 `work_item_held`). Otherwise the item is **paused** (the existing control, reason "held by the code
     session of <person>") and records the session that holds it; no agent run starts on its branch meanwhile.
     Responsibility (ADR 0247) is not changed by a session.
   - `GET /work-items/{id}/handoff` gives what a person needs to take over, to whoever holds `item:control`: the
     repository (URL, base branch, work branch, head), the item's fields, its specification when it has one, the recap
     of its last ended run (`build_recap` over that run's journal, at most 8,000 characters, injection-flagged text
     withheld and secrets redacted), the gates that refused last (`gate_failures_of`), the tail of the last CI log (200
     lines, redacted), and the pending question. It is a read; it opens nothing.
   - The CLI checks out the work branch in a worktree of the person's clone, writes the handoff into
     `.tranibor/code-session.md` excluded by `.git/info/exclude`, and starts the tool with a first instruction to read it.
   - At the end the CLI pushes the branch **with the person's own forge credentials** (the forge sees the person, not
     the platform) and closes the session with the person's choice: `rerun` (the stage of the last unsuccessful run is
     run again, `rerun_stage`), `resume` (the workflow continues from where it was) or `keep` (the item stays paused, no
     longer held). The workflow's gates apply to what was pushed as to any change.
   - A session that expires or is revoked while it holds an item releases it, paused, and its timeline says so.

9. **Seen, counted, never read.** The activity feed gains the kind `code_session` (open sessions in flight, closed ones
   in the last hour); a work item's timeline records a session's opening and closing (who, duration, cost, commits);
   the spend a session's key made is read back from the gateway (at its close, and by the sweep for an expired or
   revoked one) into a ledger line of kind `model` that names the session (`code_session_id`) and the person
   (`user_id`); the cost report groups by `person` and by `code_session`. A closed session that spent and declared no
   commit is marked `no_change` in the lists: a signal for the people who govern the project, never a verdict.

   **Amended on 2026-12-24 by the product owner: an administrator sees personal use only as totals; the named
   detail is for the person alone.** Personal use is every ledger line booked in a member's space (ADR 0348): their
   discussions, what runs in their name, their assistants' tasks, and the lines an erased space left (they name a
   person and no project). A discussion about a team project is personal too: its line stays in the space, and
   ADR 0348 §11 already gives that project an amount and a count, never who. What a person spends on a team
   project (a code session) stays named. In the organisation's report, to anyone but the person:

   - by `person`, the named rows hold team spend only and the rest is one row, `Personal use`; the total is
     unchanged, and the reader's own row holds their personal use too;
   - by `project`, `work_item`, `run` and `code_session`, the spaces stay one row, `Spaces`;
   - by `agent`, `workflow` and `assistant`, a name takes others' personal use only when five or more other people
     are behind it (a personal agent or an assistant one person uses would name them), else `Personal use`;
   - filtered by `agent`, `workflow`, `work_item` or `assistant`, others' personal use is left out unless five or
     more of them are behind what the filters keep. That report's total is then less than what was spent: a total
     over one person's assistant would be their named detail.

   The five-person rule is **not** applied to the `Personal use` row, nor to the dates and `kind` filters: the
   report's total is whole and its team rows are named, so withholding that row would hide nothing a subtraction
   does not give back. Where one person alone used their space in a period, the row is theirs; groups of five or
   more that differ by one can be compared. The same rule holds on `GET /orgs/{org}/spaces` and on a member's page.

10. **What a local session does not guarantee is written where it is sold.** The person's machine runs the tool; any
    program there may use the key while the CLI beats; the repository the CLI declares is its word. A local session is
    *observed and capped*, not *governed*: its work reaches the governed path when it is pushed, through the workflow's
    gates. Preventing non-project use is the hosted place's promise (11), and the documentation says so.

11. **The hosted place is reserved.** A session in a platform sandbox (the project's egress policy, its repositories
    only, a key that never leaves, the platform's forge identity on the person's behalf, a terminal in the console) is
    the only place where (10) becomes prevention. It needs its own record: what is kept of a terminal (no transcript
    without the works council, below), the capacity apart from the runs' (ADR 0340), and how a session starts from a
    work item's kept workspace without a person entering an agent's pod (ADR 0013, Decision 3).

12. **No transcript, by design.** The platform records metadata, never the content of a person's session: neither the
    prompts nor the answers nor the code. Recording a person's work as content is monitoring of an employee in the
    jurisdictions the product sells in (France: the works council is informed and consulted, and a data protection
    impact assessment is made, before such a measure). An organisation that wants it will need a later record and that
    process; the product does not offer it by default.

## Amended, and how

- **ADR 0154 §1** read "the terminal never runs a tool, a model or an agent on the person's machine" (already amended to
  "in its own process" by ADR 0243). It now adds: *a developer surface may start, as a separate process, a vendor's
  coding CLI the person chose, on a code session of ADR 0344, and hand that process the session's key and MCP token;
  the surface's own process still runs no model, no tool and no agent, and keeps no model key in a file*.
- **ADR 0154 §10** ("No local tool, model, agent or file edit") is read with the same exception. Its rejected
  alternative "A local coding agent in the CLI" stays rejected as the platform's own agent: what ADR 0344 starts is
  the vendor's CLI, under a session the platform caps and records.
- **ADR 0262 §9** deferred "a gateway key sealed for a laptop that may sleep for hours, with the budget it would hold".
  A run's key is still never offered to a person's runner. A code session's key is a different key: for a person's
  own interactive use, capped, alive only while its CLI beats.

## Consequences

- A contract change (ADR 0001): `/me/code-sessions` (open, list, heartbeat, close), `/orgs/{org}/code-sessions` (list,
  revoke), `/work-items/{id}/handoff`, the organisation's `code_sessions`, `code_session_budget_usd` and
  `code_session_max_hours`, the activity kind `code_session`, the cost groupings `person` and `code_session`.
- A migration: `code_sessions` under row-level security (organisation isolation; the owner, the project's maintainers
  and the organisation's administrators read through the service), `cost_ledger.code_session_id`.
- The chart gains the model door (off by default); the deployment's values name its hostname and its certificate.
- An organisation that leaves the setting off sees nothing change.
- The vendor CLIs are the person's to install; the platform pins no version of them on a person's machine.
- The local session's guarantees are weaker than a run's; (10) is the sentence every page that sells it carries.

## Alternatives rejected

- **The hosted place first.** It is the only place that prevents non-project use, and the costliest: a terminal over a
  WebSocket, a sandbox kept alive for hours outside the runs' slots, a pushing identity, a recording question. The
  local session answers the three purposes for most developers now; the hosted place is decided apart (11).
- **The API proxies the model calls** (the CLI holds a platform token, the API swaps it for the gateway key on each
  request). It would stream hours of tokens through the API, which is not built for it, for a gain the gateway already
  gives: a virtual key is capped, expires, and its revocation is immediate.
- **Handing the lent token to the machine.** The platform would intermediate a subscription's credential, which the
  vendor forbids; the machine already holds its owner's sign-in.
- **opencode on a subscription.** It is not the vendor's CLI (ADR 0264).
- **A long-lived personal key** (`tranibor keys create`). Nothing would tie it to a project or a session, nothing would
  end it when the work ends, and a copy would live for its whole lifetime.
- **Counting a subscription session's tokens from the vendor CLI's local journal.** A private format that changes with
  each release (ADR 0154 rejected the same for sub-agents); it may be added later as the person's declaration, labelled
  so.
- **Reusing `agent_sessions`.** That table is a conversation's: messages, turns, compression, retention. A code session
  holds none of those.
- **The responsible person as the lock.** ADR 0247 §12: responsibility changes no run. A pause is what keeps the agents
  off the branch.

## Status

Proposed. Stream S104 ([plan](../plan/PLAN-2026-12-21-code-sessions.md)).
