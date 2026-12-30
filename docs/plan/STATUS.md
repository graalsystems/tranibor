# STATUS

State of the stories of the backlog (`08-backlog.yaml`), kept by the integrator stream. This page
is an index: one line per stream. Each story's row, with its status, its PR and what it proves and
does not prove, is in its stream's file under [`status/`](status/). The narrative this page carried
until 2026-11-17 (the first CI, the 2026-09-24 bench, what was missing to say "in production") is
in [status/history.md](status/history.md).

Legend: ✅ delivered and tested · 🟡 partially delivered (the rest is stated) · ❌ announced and wrong · ⬜ not started.

**2026-09-24 — stocktaking.** Three audits cross-checked against the real bench showed that several ✅
of this table were wrong; they are corrected below, and the detail is in
[STATE-OF-THE-PROJECT-2026-09-24.md](STATE-OF-THE-PROJECT-2026-09-24.md), with the P0 → P3 plan
that follows from it. Rule since that day: nothing is ✅ without a test that fails in its absence.

## Where a new row goes

1. A story's row goes in its stream's file, `docs/plan/status/<stream>.md` (`S80-03` goes in
   `status/S80.md`), as one table row `| S80-03 | S80 | 🟡 | #1234 | … |`: the story id, the
   stream, one status of the legend, the PR, then what the PR proves and what it does not prove.
   Never in this index: it holds no story row.
2. A new stream: create `status/<stream>.md` with the header and the table of the other files, and
   add one line for it to the table below, under 300 characters.
3. A pull request that is not a backlog story goes in `status/outside-backlog.md` (stream `—`).
4. Every story of `08-backlog.yaml` has exactly one row across the status files, and a row sits in
   the file of its stream. `tests/docs/test_status_layout.py` refuses anything else, and this page
   over 300 lines or with a line over 300 characters.

**Total**: counted from the status files, not written by hand: `uv run python tools/status_total.py`.

## Streams

| Stream | What it is about |
|:--|:--|
| [S0](status/S0.md) | Contracts and foundation |
| [S1](status/S1.md) | Temporal orchestrator |
| [S2](status/S2.md) | Runner, ACP agents, Tekton |
| [S3](status/S3.md) | GitHub connectors |
| [S4](status/S4.md) | Gateway and costs |
| [S5](status/S5.md) | Front end |
| [S6](status/S6.md) | API |
| [S7](status/S7.md) | Kubernetes platform and GitOps |
| [S8](status/S8.md) | Templates and provisioning |
| [S9](status/S9.md) | Release train and CD |
| [S10](status/S10.md) | Findings and memory (Choregos) |
| [S11](status/S11.md) | Ecphoria (repository VargaFoundation/ecphoria) |
| [S12](status/S12.md) | Evals & conformance |
| [S13](status/S13.md) | Multi-backend & second ecosystem |
| [S14](status/S14.md) | Governed change on a data platform (ADR 0028) |
| [S15](status/S15.md) | MCP door for external clients and the Integrations page (ADR 0029, 0030) |
| [S16](status/S16.md) | Several workflows per project, readable and editable (ADR 0031) |
| [S17](status/S17.md) | Administration by manifests and enterprise edition on the dev (ADR 0032) |
| [S18](status/S18.md) | Agent registry and skill library (ADR 0033) |
| [S19](status/S19.md) | Connectors by capability and MCP servers (ADR 0034) |
| [S20](status/S20.md) | Governed actions in the core and the HR joiners/leavers scenario (ADR 0035) |
| [S21](status/S21.md) | Usability: readable console, English everywhere, agent catalogue, enforced governance, development project (product review of 2026-10-07) |
| [S22](status/S22.md) | A ticket's journey, agents in English, the dev tenant (review of 2026-10-08) |
| [S23](status/S23.md) | The console's UX audit of 2026-10-08: width, inbox, project setup |
| [S24](status/S24.md) | The look of an operations console: softened contrast, Geist, chosen theme, sidebar (ADR 0043) |
| [S25](status/S25.md) | What the agent does, and how we know it: plan, activity, provenance, receipts between steps (ADR 0045) |
| [S26](status/S26.md) | P0 fixes: train status, problem+json, train metrics, members read check, train environments (plan 2026-10-12) |
| [S27](status/S27.md) | Budgets that hold: reservation, ledger-backed spend, org ceiling, enforced guardrails (plan 2026-10-12) |
| [S28](status/S28.md) | One-command local install: docker compose up, real key, tested in CI (plan 2026-10-12) |
| [S29](status/S29.md) | Spend screen by agent, workflow, work item, project (plan 2026-10-12) |
| [S30](status/S30.md) | Console: Temporal-like look without the Varga design system, scope-switching sidebar, agents and members pages (plan 2026-10-12) |
| [S31](status/S31.md) | Typed, stored, traced artifacts between agents (plan 2026-10-12) |
| [S32](status/S32.md) | Agent builder, lifecycle, skills import behind a supply-chain gate (plan 2026-10-12) |
| [S33](status/S33.md) | Knowledge bases and specialist agents, netops included (plan 2026-10-12) |
| [S34](status/S34.md) | English everywhere: code, identifiers, docs, commits (plan 2026-10-12) |
| [S35](status/S35.md) | The agent_sandbox executor: warm pool, suspend across a human gate, proved on the dev cluster (ADR 0016, plan 2026-10-12) |
| [S36](status/S36.md) | Agent logs: transcript stored, pod logs and termination reason archived, a logs tab (plan 2026-10-12) |
| [S37](status/S37.md) | Fewer tokens per run: rtk and headroom, measured, switchable at every level (ADR 0055) |
| [S38](status/S38.md) | Investment research: deterministic steps, market data, gates on measured numbers, a campaign template (plan 2026-10-14) |
| [S39](status/S39.md) | The enterprise edition in production, governed agents, catalogues (PLAN-2026-10-15) |
| [S40](status/S40.md) | Governed network access, an agent's lifecycle, catalogues with rights (PLAN-2026-10-16) |
| [S41](status/S41.md) | Prompt, voice and hosted agents (ADR 0080), Kyverno and CI findings |
| [S42](status/S42.md) | Knowledge bases: rights, distillation, sources; plugin administration sections |
| [S43](status/S43.md) | Agents ship as plugins; ServiceNow is the first (PLAN-2026-10-27-servicenow) |
| [S44](status/S44.md) | Trials and confinement: Graphify, SkillSpector, the kernel confines the agent |
| [S45](status/S45.md) | English everywhere, finished (plan 2026-10-27, ADR 0098) |
| [S46](status/S46.md) | Consuming an external MCP gateway (plan 2026-10-27, ADR 0105) |
| [S47](status/S47.md) | Hardening and gaps from the 2026-10-27 audit (ADRs 0099-0104) |
| [S48](status/S48.md) | A workflow chooses its next step; an identity provider per organisation |
| [S49](status/S49.md) | Workflows for every trade: a default without a repository, a catalogue, a map that edits everything (ADRs 0110-0112) |
| [S50](status/S50.md) | An agent acts under an identity: assigned, own, on behalf of a person; child agents (ADR 0107) |
| [S51](status/S51.md) | Knowledge, tracker context and workspaces reach the agents |
| [S52](status/S52.md) | A decision is a step, answered by a decision model (ADR 0121, 0123) |
| [S55](status/S55.md) | A console that makes a complex product simple: colour that orients, readable pages (ADR 0120) |
| [S56](status/S56.md) | A workflow starts from a trigger: tracker, HTTP, schedule or a person, one audit (ADR 0113) |
| [S57](status/S57.md) | An agent calls its run's tools from a script: the runner relays, the API governs each call (ADR 0122) |
| [S58](status/S58.md) | A project may hold several repositories (ADR 0124) |
| [S59](status/S59.md) | Findings of the first production tickets: checks, plugins, knowledge, live pages |
| [S60](status/S60.md) | An agent is a closed set: instructions, model, tools, knowledge, memory (ADR 0127) |
| [S61](status/S61.md) | An artifact says how it is shown (ADR 0129) |
| [S62](status/S62.md) | The A2A door, the CLI binaries and the public user documentation |
| [S63](status/S63.md) | Assistants: a plugin ships one, an organisation installs it for an audience, a person converses with their own identity (ADRs 0133-0140) |
| [S64](status/S64.md) | What is running, what it spends, and stopping it (ADRs 0141-0142) |
| [S65](status/S65.md) | Outposts: tools that live where the platform cannot reach, behind a place that only dials out (ADRs 0147-0149) |
| [S66](status/S66.md) | Assistants that launch projects, groups and member profiles (ADRs 0158-0162) |
| [S67](status/S67.md) | The terminal is a surface of the platform (ADR 0154) |
| [S68](status/S68.md) | The editor is a surface of the platform: a code editor extension that converses, shows what runs and what waits, and runs nothing locally (ADR 0155) |
| [S69](status/S69.md) | The publishing identity is one file; the core names no operator (ADRs 0156-0157) |
| [S70](status/S70.md) | Sign-in security in the core, OAuth connectors, the GitHub App from a manifest |
| [S71](status/S71.md) | Decisions D14 and D5 of the graal and Choregos offer, in the documentation |
| [S72](status/S72.md) | The Open Knowledge Format at the edge of a knowledge base (ADR 0174) |
| [S73](status/S73.md) | The publication moves to graalsystems |
| [S74](status/S74.md) | An organisation may own a host (ADR 0175) |
| [S75](status/S75.md) | The core is named Tranibor: visible name, packages, images and charts, environment variables (ADR 0176) |
| [S76](status/S76.md) | The corpus's own structure is a retrieval key: outlines, section reading, PDF bookmarks (ADR 0051) |
| [S80](status/S80.md) | From engine to product: the plan of 2026-11-16 |
| [S81](status/S81.md) | The phone is a surface of the platform: an Android app for agents, assistants and voice (ADRs 0192-0194) |
| [S83](status/S83.md) | The contracts speak no trade: neutral names, software delivery and investment research as plugins, ontology removed (ADR 0181) |
| [S84](status/S84.md) | Desk seams: approvers from the work item, filing into another project, a webhook's sender identity (ADRs 0196-0198) |
| [S85](status/S85.md) | Procurement as a first-party plugin, and the files a person hands a work item (ADRs 0201-0202) |
| [S86](status/S86.md) | Plugin profiles and named server instances: generic agents over decoupled implementations (ADR 0224) |
| [S87](status/S87.md) | Every executor isolates the agent, and the managed clouds the platform claims are proved (ADR 0227) |
| [S88](status/S88.md) | A knowledge base is audited: its health by mechanisms, its conflicts by a model and a person (ADR 0346) |
| [S89](status/S89.md) | Tranibor for oneself, on one's own subscription: personal runner, personal installation, relay, phone, events, responsible person (ADRs 0194, 0240-0248) |
| [S90](status/S90.md) | An agent's definition a person can read, and approvals that follow the call (ADRs 0249-0250) |
| [S91](status/S91.md) | Agents at work: asking for what they lack, effort, readable permissions, providers, import (ADRs 0255-0260) |
| [S92](status/S92.md) | A desk where a small team works with agents: batch decisions, approvals that reach the person, delegation (ADRs 0268-0272) |
| [S93](status/S93.md) | Knowledge at scale: an external index and per-document permissions (ADR 0291) |
| [S94](status/S94.md) | Notices through open providers, routed by each project (ADR 0294) |
| [S95](status/S95.md) | Artifacts a person holds, keeps and shares (ADR 0295) |
| [S96](status/S96.md) | A work item may wait for others, and the board says what to do next (ADR 0308) |
| [S97](status/S97.md) | Artifacts made at four levels, dressed by the design system, and checked before delivery (ADR 0309) |
| [S98](status/S98.md) | A step says what it checked (ADR 0316) |
| [S99](status/S99.md) | A step says which tests it could not run, its sandbox starts the services they need, and a deployment check signs in with a sealed account (ADR 0312) |
| [S100](status/S100.md) | The MCP door can set up a project and drive its work items (ADR 0311) |
| [S101](status/S101.md) | A software ticket's lead time: what the platform adds to the agents' work (ADRs 0320-0324) |
| [S102](status/S102.md) | A person's automation: a recipe that reads through their connectors and proposes its writes as one batch (ADR 0334) |
| [S103](status/S103.md) | A task's output keeps one address, and its owner publishes each new version (ADR 0335) |
| [S104](status/S104.md) | Code sessions: a person's coding CLI on a project, under a key of its own, and a work item handed back (ADR 0344) |
| [S105](status/S105.md) | My space: a member's space as a place of its own, shown to its owner and governed by the organisation (ADR 0348) |
| [S106](status/S106.md) | Models and data classes: providers served through the gateway, and what a model may see (ADRs 0350, 0351) |
| [S107](status/S107.md) | A server's own interfaces in Ask (ADR 0353) |
| [S108](status/S108.md) | Scheduled automations: within the policy, seen by their owner and the administrators (ADR 0356) |
| [S109](status/S109.md) | `@` names every object, `/` every skill, and a skill may belong to a project or a person (ADR 0362) |
| [S110](status/S110.md) | Organisations of many people: their usage month by month, and what waits at their limit (ADRs 0379, 0383) |
| [S111](status/S111.md) | What a work item's agents know of the work beside it: neighbours, dependencies across projects, merges (ADR 0390) |
| [S112](status/S112.md) | Apps: the screens a partner ships to its customers, on their phone (ADRs 0391 to 0395) |
| [owner review](status/owner-review.md) | The owner review of 2026-11-03 |
| [—](status/outside-backlog.md) | Rows that are not backlog stories, named by their pull request |
