# 0257 — Permissions are rules a person can read: `deny`, `ask`, `allow` across three levels, and content guardrails beside them

- **Status**: proposed, 2026-12-02, by the product owner's request of that day (plan
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), decisions D3 and D4, story S91-03;
  implemented by S91-12 (contract), S91-19 (the decision function), S91-26 (content guardrails), S91-25 (the
  console's sentences, tester and card)); amended 2026-12-24 (S91-40): see "Amendment" below
- **Concerns**: a new `permissions` block and a `content` block in the project policy (`Policy`,
  `packages/contracts/src/tranibor_contracts/policy.py`, `policy.schema.json`), in the organisation's ceiling
  (`PolicyCeiling`, `packages/core/src/tranibor_core/policy_ceiling.py`) and in an agent version
  (`AgentSpec.permissions`, `tranibor_api.schemas.agents`); a new `tranibor_core.permissions` (the rule grammar,
  the validator and the one decision function); `PolicyEngine` (`deny_paths`, `deny_commands`, `allow_domains`),
  the broker (`services/broker.py`), `GET /internal/runs/{id}/tools`, the runner's guardrails
  (`packages/runner/src/tranibor_runner/guardrails.py`), the egress proxy, the gateway's guard
  (`tranibor_core.llm_guardrail`), `policy_warnings` and `unenforced_governance`, `GET /orgs/{org}/agents/{slug}/access`,
  a new `POST /orgs/{org}/permissions/try`, `openapi.yaml`; amends
  [ADR 0084](0084-guardrails-outside-the-agent.md) (§7: personal data and the other content checks are decided)
  and builds on [ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md),
  [ADR 0101](0101-governance-the-platform-does-not-enforce-is-refused.md),
  [ADR 0127](0127-an-agent-is-a-closed-set.md), [ADR 0128](0128-a-tool-grant-may-bind-its-arguments.md),
  [ADR 0250](0250-an-operation-s-approval-may-depend-on-its-arguments.md) and
  ADR 0256 (S91-02, in review)

## Context

The product owner asked what guardrails an agent has, in what form, and whether a person can read them
(plan §0, topic 3). Checked on `main` at `dbf2795`:

- **They exist and are scattered.** ADR 0084 places six guard points outside the agent. What is in force sits in
  one list per mechanism of the project's policy YAML: `scope.deny_paths`, `sandbox.deny_commands`,
  `sandbox.network.allow_domains` / `deny_domains`, `builtin_web_tools`, an operation's `allowed` /
  `approval` / `forbidden` (ADR 0034), an agent version's tool lists (ADR 0127) and argument constraints
  (ADR 0128), an operation's `approval_when` (ADR 0250). Each has its own syntax, its own level where it may be
  written and its own function that decides.
- **The defaults are lax.** The injection check is `warn` (`SandboxPolicy.prompt_injection`) and the gateway's
  secret masking is off (`llm_security_analyzer: false`): only the `team` and `regulated` presets set it.
- **An MCP server cannot be denied by rule**: a server is in the version's list or not; nothing says "never this
  server's delete tools" at the organisation or the project.
- **Nothing is readable.** The console shows YAML. The agent's page shows no guardrail at all. A person who
  wants to know whether an agent may call a tool must read three levels of YAML and the version.
- **Content is not checked** beyond secrets and injection: no personal data, no moderation, no denied topic, no
  grounding check (ADR 0084 §7 left them undecided).

Claude Code writes permissions as `allow`, `ask` and `deny` lists of patterns (`Bash(git push:*)`, `Read(./.env)`),
`deny` first, then `ask`, then `allow`, and shows them in `/permissions`. Others decide per call with code (OpenAI's
`needs_approval`, Google ADK's callable) or a second engine (AWS AgentCore's Cedar). ADR 0250 refused code and an
engine: our policies are **data a person reads and an auditor exports** (ADR 0249).

## Decision

1. **A rule is a pattern in one of seven forms**, written as one string:

   | Form | Matches | Example |
   |:--|:--|:--|
   | `mcp:<server>/<tool>` | a tool of an MCP server (a connector or a plugin server), by name | `mcp:github/delete_*` |
   | `connector:<type>.<operation>` | an operation of a connector type (ADR 0034) | `connector:argocd.sync` |
   | `connector:<type>.<operation>(<condition>)` | the same, when the call's arguments satisfy the condition (2) | `connector:argocd.sync(application=*-prod)` |
   | `shell(<pattern>)` | a command line the agent runs, matched as `deny_commands` is today | `shell(terraform apply*)` |
   | `read(<glob>)` / `write(<glob>)` | a path of the run's workspace, read or written | `write(.github/workflows/**)` |
   | `egress(<host>)` | a host a run reaches (ADR 0066 syntax: exact or a leading `*.`) | `egress(*.example.com)` |
   | `model(<provider>/<id>)` | a model a run asks for (ADR 0060, ADR 0258 for the provider) | `model(openai/*)` |

   `*` is the only wildcard (any run of characters inside one segment; `**` crosses `/` in a path), the match is
   on the whole string and case-sensitive except for hosts. A rule is a string, never code: it has no variable, no
   call and no loop.

2. **A condition is short, and fails toward the stricter answer.** `(<arg>=<glob>, <arg>!=<glob>, …)` tests
   named arguments of the call (all conditions must hold). For anything the grammar cannot say, a rule may be an
   object `{match: "<pattern without condition>", when: <JSON Schema>}` with ADR 0250's `approval_when` schema,
   keywords and limits (draft 2020-12, no `$ref`, at most 8 KiB). **For `deny` and `ask`, a call that omits a named
   argument, sends another type, or makes the condition fail to evaluate matches** (ADR 0250 §2: it fails toward
   a person); **for `allow` it does not**. ADR 0250's `approval_when` on an operation stays the way an *operation's
   author* writes the same thing; both compile into this model (4).

3. **Three lists, and one verdict.** `permissions: {deny: [...], ask: [...], allow: [...], default: allow|ask|deny}`.
   Within a level, **`deny` beats `ask`, which beats `allow`**; the first list that has a matching rule decides.
   `default` is what a call that matches no rule gets, and it is **`allow` unless the level says otherwise**:
   `allow` here means "no opinion: what the version's closed set, the operation's policy and the egress lists
   already decide stands" (ADR 0127). So:
   - **An `allow` rule never opens anything.** What a run is offered stays the version's set intersected with the
     project's and the organisation's (ADR 0127 §3); `permissions` only **narrows** it, and the only reason to
     write `allow` is an allow-list: `default: deny` (or `ask`) with the `allow` rules naming what passes.
   - **`ask` becomes an approval** where one can exist: an `mcp:` or `connector:` call is proposed as a governed
     action a person approves, with ADR 0250's `approval.reason` naming the rule and the level (ADR 0035); a
     `write(...)` outside the granted scope becomes an ADR 0256 capability request. Where no person can be asked (an
     agent session and an assistant conversation, ADR 0250 §7) an `ask` is a `deny` with that reason. `shell`,
     `read`, `egress` and `model` take `deny` and `allow` only: a run cannot pause on them, and a rule that says `ask`
     there is refused when written (7).

4. **Three levels, and a level can only tighten.** The rules of the **organisation's ceiling**
   (`PolicyCeiling.permissions`), the **project's policy** (`Policy.permissions`) and the **agent version**
   (`AgentSpec.permissions`) are all evaluated, and the verdict is **the strictest of the three** (`deny` over `ask`
   over `allow`; a level's `default` can only be at least as strict as the one above it, refused otherwise). No
   level can remove a `deny` or an `ask` another level wrote: there is no relaxing form (ADR 0250's argument). The
   rule that decided and the level it came from are part of the answer. An agent version that writes none digests
   as it did, as ADR 0127's lists do.

5. **One decision function.** `tranibor_core.permissions.decide(call, levels) -> Decision` returns
   `{effect: allow|ask|deny, rule, level, source, trail}`, where `trail` is each level's own verdict. The
   existing lists **compile into rules** at load, marked `source: legacy`, so there is one place that decides and
   no list is removed: `scope.deny_paths` → `write(<glob>)` deny; `sandbox.deny_commands` → `shell(<pattern>)` deny;
   `sandbox.network.deny_domains` → `egress(<host>)` deny, `allow_domains` → `default: deny` for `egress` with
   its allow rules; an operation's `forbidden` / `approval` → `connector:` `deny` / `ask`; the project's
   `builtin_web_tools: deny` → `mcp:` and `egress` denies of the built-in web tools. The broker, the runner's
   guardrails, the egress proxy, the model resolution and the tool listing all call it; **the listing a run is
   given and the answer a call gets come from the same function** (ADR 0127 §6): an MCP server or a tool denied
   by a rule disappears from the listing, a `connector:` operation under `ask` is announced as needing a person
   (ADR 0250 §5), and the console cannot show what a run would not get.

6. **The ceiling can forbid a project to loosen the injection check and secret masking** (decision of the product
   owner, 2026-12-02). Their defaults tighten (S91-07: `prompt_injection: block`, secret masking on, for new and
   existing projects, a project that set a value keeping it); a project may still loosen them **unless its organisation
   forbids it**. The ceiling has two keys for it, in the new `guardrails` section of `PolicyCeiling`:
   `guardrails.prompt_injection: warn | block` (the loosest value a project may set: `block` forbids `warn` and
   `ignore`) and `guardrails.secret_masking: required` (a project may not set `llm_security_analyzer: false`). An
   absent key leaves the project free. A project policy or a clamp that would loosen either is refused as every
   widening of the ceiling is (`widenings()`, 422 naming the field); a policy saved before the key was set is
   clamped, and the console says what was clamped (S27-05). The `regulated` ceiling preset sets both. The same
   ordering holds for the `content` block below: **the ceiling's `content` is a floor** a project and an agent may
   only raise.

7. **Content guardrails sit beside the rules.** `content: {injection, secrets, pii, moderation, denied_topics,
   grounding}`, at the same three levels, each a **floor** that a lower level only raises (the strictest mode wins,
   lists are united, a threshold may only go down):

   | Key | Modes | Runs at (ADR 0084's points) | Notes |
   |:--|:--|:--|:--|
   | `injection` | `ignore`, `warn`, `block` | before the agent's input (orchestrator) and after a tool call (API) | the readable name of `sandbox.prompt_injection`: both are one field, and a policy that sets both differently is a 422 |
   | `secrets` | `off`, `mask` | before and after an LLM call (gateway) | the readable name of `sandbox.llm_security_analyzer` |
   | `pii` | `off`, `mask`, `block`, with `types` (`email`, `phone`, `iban`, `card`, `national_id`, `address`, `name`) | before and after an LLM call (gateway), after a tool call (API) | `mask` replaces a value by `[PII:type]`; `block` refuses the call or stops the stage, with a security event |
   | `moderation` | `off`, `warn`, `block`, with `categories` and a `threshold` | before and after an LLM call (gateway) | judged by a small model of the project's `guard` tier |
   | `denied_topics` | `off`, `warn`, `block`, a list of topics written as sentences | before and after an LLM call (gateway) | judged by the same small model; the topics are shown to the model that judges, never to the agent |
   | `grounding` | `off`, `warn`, `block`, a `min_score` | after the agent's output (orchestrator) | the answer is checked against the passages the run's `knowledge_search` returned; without a knowledge base it checks nothing, and `policy_warnings` says so |

   Each check is a **security event with its decision** (`ok`, `masked`, `warned`, `blocked`), the check that ran and
   its level, counted per run; the cost of a judging model is a reservation at the gateway under the run (ADR 0004,
   ADR 0047). **A block fails closed**: an error in a guard is the request's error and the request does not go on
   (ADR 0084 §4); a `warn` fails open and says so. The checks that read text run in the platform, the runner or
   the gateway, never in the agent's process (ADR 0084 §1). `moderation` and `denied_topics` need the LiteLLM
   gateway as `llm_guard` does (ADR 0084 §6): a project that sets one on a gateway without it is refused when
   written, not trusted.

8. **Refused when written (ADR 0101).** `PUT /projects/{id}/policy`, the ceiling's PUT and an agent version are
   `422` when: a rule is malformed (the error names the list, the index, the character); a rule names
   an unknown form, or an `ask` on `shell`, `read`, `egress` or `model` (3); an `allow` rule is written at a level whose
   `default` is `allow` (it would decide nothing); a `default` loosens the level above; a rule is **shadowed**
   (an `allow` or `ask` whose every call a `deny` or `ask` of the same level already matches); a condition names an
   argument the operation's `input_schema` does not declare; a `content` value loosens the level above; `moderation`
   or `denied_topics` is set on a gateway without the guard. What cannot be known when written (a `mcp:` server a
   plugin will declare later, a connector type not yet installed) is a `policy_warnings` entry, and
   `/access` marks the rule *inert: it matches nothing today*.

9. **The UI says every rule as a sentence, and answers a question a person asks.** The console (S91-25) never
   shows a rule as YAML first:
   - **Sentences.** Each rule renders as one: `deny mcp:github/delete_*` →
     "Agents in this project may not call the delete tools of the GitHub server."; `ask connector:argocd.sync(application=*-prod)`
     → "A person must approve Argo CD syncs of applications whose name ends in -prod."; `deny egress(*.example.com)` →
     "Runs may not reach any host under example.com."; a level's `default: deny` →
     "Agents may only do what the rules below allow." Sentences are grouped under **Never** (deny), **A person
     decides** (ask) and **Allowed** (allow), with the level each comes from (organisation, project, agent) and a
     lock marked where the level above forbids changing it. The text is generated from the rule by one function and
     tested for each form; the YAML sits beside it, and an editor builds a rule from pickers (server, tool, operation,
     host, path) and shows the sentence as it is built.
   - **Try a call.** `POST /orgs/{org}/permissions/try` takes a project, an agent and version, and a call (`mcp`,
     `connector`, `shell`, `read`, `write`, `egress` or `model`, with a name and arguments) and answers with
     `decide`'s `Decision`: allow, ask or deny, **the rule that decided, the level it came from, and each level's
     own verdict**. It runs the same function as a run (5); a test compares its answers with the broker's on a table
     of calls, and it executes nothing and writes nothing.
   - **Effective guardrails.** The agent's page shows a card, from `GET /orgs/{org}/agents/{slug}/access`
     (ADR 0127 §6), that lists the effective rules, the content checks with their modes and the limits (budgets, tool
     calls, egress), each with **where it comes from** and whether it is locked by the organisation. That card is the
     answer to "what guardrails does this agent have".

## Amendment, 2026-12-24 (S91-40): what the judge is, and where these checks run

S91-26 implemented §7 and §8 differently from what they say. The code wins, and these points replace the text above:

- **The judge of `moderation` and `denied_topics` is a service of the deployment** (`TRANIBOR_CONTENT_JUDGE`,
  [security.md](../security.md#a-content-judge-for-moderation-and-denied-topics)), called by the orchestrator on
  what an agent is about to read and on what it answered. It is not a model of a `guard` tier at the gateway,
  no such tier exists, and its cost is not reserved under the run: it is the service's.
- **Refused when written without a judge** (§8 said "on a gateway without the guard", and nothing refused it): a
  project's policy, the ceiling, an agent version and a template's policy are `422` with the code
  `content.no_judge`. Under `block`, a missing judge stopped every text, an ordinary one included.
- **`moderation`, `denied_topics` and `grounding` hold a workflow's runs, not a discussion.** An assistant's card
  (`getAssistantMadeOf`) listed them as in force; it now lists what a turn goes through: the injection guard on
  its tools' results, and the gateway's masking of secrets and personal data written by the organisation or the
  project. Judging what a person types to an assistant is a separate decision, not taken here.

## What this does not cover

- **A policy engine** (Cedar, Rego, CEL): rejected by ADR 0250 and not reopened; a rule stays data. A decision that
  depends on more than the call (the time of day, the run's cost so far) is not decided here.
- **Who approves** an `ask`: the operation's approvers (ADR 0034, ADR 0196), unchanged.
- **Trajectory evals** (ADR 0020) and any check of an agent's multi-step behaviour.
- **The kernel's confinement** (ADR 0094) and the runner's own net: a rule narrows what the platform offers and
  proposes; the sandbox still stands whatever a rule says.
- **Content checks of what a person types** into the console: they are the agent's input as soon as a run starts, and
  not before.

## Consequences

- A person reads an agent's guardrails in one place, in sentences, and tries a call to see what happens, instead of
  reading three levels of YAML.
- An MCP server or a tool can be denied at the organisation or the project, once, for every agent.
- An organisation can fix the injection check and secret masking so no project loosens them; without the keys,
  projects stay free within the new, tighter defaults.
- A legacy list keeps working: its rules are compiled and shown as `source: legacy`, so nothing is rewritten and no
  published version's digest moves.
- Content checks cost: the judging model of `moderation` and `denied_topics` adds a call per request and its
  tokens, reserved in the budget; `pii` and `secrets` do not.
- The contract changes (`policy.schema.json`, the ceiling, `AgentSpec`, `openapi.yaml`): S91-12, `contract-change`.

## Alternatives rejected

- **Claude Code's lists unchanged, a call that matches no rule asks.** Our runs are unattended: a default of `ask`
  would stop them; `allow` meaning "no opinion" keeps today's closed sets and makes `permissions` purely narrowing.
- **A level may relax another's rule** (a project `allow` over an organisation `ask`). It would let a project
  remove a person an organisation required; ADR 0250 refused the same form.
- **A policy language of our own, or Cedar.** A second dialect or engine to parse, document, fuzz and render as a
  sentence; seven patterns and a JSON Schema for the rest say what was asked, and a sentence can be generated from
  each pattern.
- **Replace the existing lists by the rules.** It would rewrite every project's policy and every digest; compiling
  them keeps one decision function without moving a stored value.
- **Hard-code the injection block and masking, with no key.** The product owner asked for a ceiling key: an
  organisation that must loosen them for a project (a security team running red-team content) can, and one that
  must not can say so.
