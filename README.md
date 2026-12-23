# Tranibor

<p align="center">
  <strong>AI agents for real work, on your own infrastructure.</strong><br>
  Agents do the steps. People make the calls. The platform checks.
</p>

<p align="center">
  <a href="https://github.com/graalsystems/tranibor/releases/latest"><img src="https://img.shields.io/github/v/release/graalsystems/tranibor?style=flat-square&label=release&color=2563eb" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache%202.0-16a34a?style=flat-square" alt="Apache 2.0"></a>
  <a href="https://graal.systems/en/docs/agentic-platform"><img src="https://img.shields.io/badge/docs-graal.systems-111827?style=flat-square&logo=readthedocs&logoColor=white" alt="Documentation"></a>
  <a href="docs/deployment.md#install"><img src="https://img.shields.io/badge/helm-oci%3A%2F%2Fghcr.io-0f1689?style=flat-square&logo=helm&logoColor=white" alt="Helm chart"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776ab?style=flat-square&logo=python&logoColor=white" alt="Python 3.12">
  <img src="https://img.shields.io/badge/orchestrated%20by-Temporal-000000?style=flat-square&logo=temporal&logoColor=white" alt="Temporal">
  <br>
  <img src="https://img.shields.io/badge/agents-ACP-7c3aed?style=flat-square" alt="Agent Client Protocol">
  <img src="https://img.shields.io/badge/tools-MCP-7c3aed?style=flat-square" alt="Model Context Protocol">
  <img src="https://img.shields.io/badge/agent--to--agent-A2A-7c3aed?style=flat-square" alt="A2A">
  <img src="https://img.shields.io/badge/runs%20on-Kubernetes%20%C2%B7%20Docker-326ce5?style=flat-square&logo=kubernetes&logoColor=white" alt="Kubernetes or Docker">
</p>

<p align="center">
  <a href="#-quick-start"><b>Quick start</b></a> ·
  <a href="https://graal.systems/en/docs/agentic-platform"><b>Documentation</b></a> ·
  <a href="docs/concepts.md"><b>Concepts</b></a> ·
  <a href="docs/deployment.md"><b>Deploy</b></a> ·
  <a href="docs/positioning.md"><b>How it compares</b></a> ·
  <a href="docs/CONTRIBUTING.md"><b>Contributing</b></a>
</p>

---

**Tranibor runs your team's work through agents and people, under rules you can check.** A request
comes in: an issue, a ticket, a form, a call from another system. Tranibor moves it through a
**workflow** you declare. Agents do the steps they are given, each in a disposable sandbox, with a
model and a budget it cannot exceed. People decide where the workflow says a person decides. Every
step leaves evidence you can read, and nothing moves on because an agent *says* it is done: the
platform checks.

It is not tied to software. The same engine carries a feature from issue to production, an HR
onboarding, a purchasing request or a data change: anything that arrives as a request and is done in
steps.

> Open source (Apache 2.0) · self-hosted, inside your perimeter · works with the agents you already use.

## ✨ Why Tranibor

<table>
<tr>
<td width="50%" valign="top">

### 🤖 Any agent, one protocol
Claude Code, Codex, Gemini CLI, Goose, OpenCode, or your own agent written with the Python SDK:
every agent is driven through the **Agent Client Protocol** (ACP). Swap one for another per project
or per step; the workflow does not change.

</td>
<td width="50%" valign="top">

### 🚦 Gates are code, not prompts
A gate checks what actually happened: the tests really ran, the diff stays inside the allowed paths,
no secret was written, the required documents exist. A gate that cannot see what it must check
**refuses**. A failed check sends the work back, a bounded number of times, then to a person.

</td>
</tr>
<tr>
<td valign="top">

### 💸 Budgets that hold
Each run gets one capped virtual key: a hard ceiling on model spend, enforced at the gateway, with
tool calls in the same ledger. Every run shows what it cost, per step and per work item.

</td>
<td valign="top">

### 🙋 Humans decide, for real
Every write to a third-party system waits for a **re-authenticated human approval** in the console,
never a tracker comment. Decisions land in an inbox, with a deadline, and the agent retries with the
reason when you send work back.

</td>
</tr>
<tr>
<td valign="top">

### 📦 Disposable sandboxes
The runner is thrown away after each step; memory and results are durable. Egress goes through a
per-project proxy, tool keys never reach the agent, and the agent never holds the run token.

</td>
<td valign="top">

### 🔍 Every run is evidence
The work item's page draws its journey step by step. Each run shows what the agent read, wrote and
was refused, its artifacts (checked by digest on every read), its cost and its full log.

</td>
</tr>
<tr>
<td valign="top">

### 🧭 Workflows that cannot get stuck
Workflows are versioned YAML state machines, validated **when they are written**: unreachable
states, unbounded retry loops and gates with nothing to check are rejected before a ticket ever
enters them.

</td>
<td valign="top">

### 🚀 Production is a lock
For software, Tranibor deploys what a person approved, at the commit they read: merge queue,
approved deployment plans with Argo CD, declarative guardrails, and an agent that checks production
from measured facts.

</td>
</tr>
</table>

## 🚀 Quick start

All you need is Docker with Compose (and about 2 GB of free memory):

```bash
git clone https://github.com/graalsystems/tranibor.git
cd tranibor
cp .env.example .env    # optional: add ANTHROPIC_API_KEY or OPENAI_API_KEY for real agents
docker compose up
```

Open **http://localhost:3000** and click *enter*. You land on a demo project with a work item,
`DEMO-1`, already waiting for your approval. A second project, `sourcing-demo`, carries a purchasing
consultation with three supplier offers.

The first start pulls the release's images when the registry has them (no account), and builds them from
your checkout otherwise; `docker compose up --build` always builds from your checkout. The pulled console
asks for the admin's email (`TRANIBOR_ADMIN_EMAIL` in `.env`, the one `.env.example` sets); a built one
fills it in. No model key? Agents are simulated and cost nothing. Everything else is real: the orchestrator, the
database, the gates and the human decision.

**Next steps:** [Getting started](docs/getting-started.md) takes you from there to a real project
(GitHub App, board, GitOps, the first `agent-ready` ticket), and [`demo/`](demo/README.md) runs real
agents on a single-node kind cluster, with a code project and an HR project on the same engine.

## 🔄 The life of a request

One issue in a development project created from the software-delivery template:

```mermaid
flowchart TB
    subgraph SPEC["1 · Specify"]
        direction LR
        A["📝 Issue labelled<br/>agent-ready"] --> B["🤖 Triage<br/>and sizing"]
        B --> C["🤖 Specification<br/>checkable criteria"]
        C --> D{"🙋 Product owner<br/>approves"}
        D -. send back .-> C
    end
    subgraph BUILD["2 · Build"]
        direction LR
        E["🤖 Plan, implement,<br/>test, document"] --> G{"🚦 Gates<br/>tests · scope · secrets"}
        G -. fail .-> E
        G --> H["🤖 Review and<br/>pull request"]
        H --> I{"🙋 Maintainer<br/>approves"}
    end
    subgraph SHIP["3 · Ship"]
        direction LR
        J["🔀 Merge when<br/>checks are green"] --> K{"🙋 Deployment<br/>plan approved"}
        K --> L["🚀 Deploy and<br/>verify production"]
    end
    SPEC --> BUILD --> SHIP
```

The workflow is yours: change the steps, the gates, who decides and what each step may cost. See
[Workflows](docs/site/use/workflows.md) and [a trade end to end](docs/site/build/a-trade-end-to-end.md)
for a non-software journey.

## 🧩 Works with your stack

| Layer | Supported |
| :-- | :-- |
| **Agents** | Claude Code, Codex, Gemini CLI, Goose, OpenCode, any ACP agent, [agents written in code](docs/code-agents.md) |
| **Models** | any provider behind LiteLLM, or direct |
| **Trackers** | GitHub Issues, Jira, GitLab Issues, or Tranibor's built-in tracker |
| **Source control** | GitHub, GitLab, Azure Repos |
| **CI / CD** | Tekton, GitLab CI, Azure Pipelines · Argo CD |
| **Execution** | agent-sandbox (default), Kubernetes Jobs, Tekton, Azure Container Apps, local Docker |
| **Knowledge & tools** | uploads, Confluence, SharePoint, git, the web · a catalogue of MCP servers and skills |
| **Notifications** | Slack |

Every integration ships with a scriptable fake twin: `TRANIBOR_FAKES=1` runs the whole platform
without touching the outside world.

## 🚪 Ways in

- **The console** (Next.js): board, inbox, runs, findings, memory, admin.
- **The terminal**: the [`tranibor` CLI](docs/cli.md) — sign in as yourself, follow runs, decide what waits
  (`brew install graalsystems/tap/tranibor`, or one file from the release).
- **Your coding assistant**: Claude Code, Claude Desktop, Cursor, VS Code or any MCP client, through
  the [MCP door](docs/integrations.md); a [VS Code extension](apps/vscode) too.
- **Other systems and agents**: the REST API and the [A2A door](docs/starting-a-workflow-from-outside.md).
- **Your phone**: the [Android app](docs/android.md).

## ☸️ Deploy on Kubernetes

```bash
helm upgrade --install tranibor oci://ghcr.io/graalsystems/charts/tranibor \
  --namespace tranibor --create-namespace -f my-values.yaml
```

Images are multi-arch, signed and public (`ghcr.io/graalsystems/tranibor-*`). The
[deployment guide](docs/deployment.md) covers dependencies, identity, secrets, managed clusters and
the support matrix; [a personal installation](docs/personal.md) runs it on one computer.

## 🏗️ Architecture

```mermaid
flowchart TB
    T["Tracker<br/>GitHub · Jira · GitLab"] -- webhooks --> API
    U["People<br/>console · CLI · MCP · A2A"] --> API
    API["apps/api<br/>FastAPI"] -- signals --> O["apps/orchestrator<br/>Temporal workflows"]
    O --> X["Executor<br/>agent-sandbox · K8s Job · Tekton · Docker"]
    X --> R["packages/runner<br/>disposable sandbox"]
    R -. internal API .-> API
    R --> S[("Object store")]
    R -- ACP --> A["Agent<br/>Claude Code · Codex · …"]
    A -- MCP --> M["tools-mcp"]
    A --> L["LiteLLM"] --> LLM["Models"]
```

Five principles hold it together:

1. **The tracker stays a first-class surface; decisions are taken in the console.** Work is filed
   and followed in GitHub, Jira or GitLab, and Tranibor writes the state, the cost and the evidence
   there. Approvals happen in the console, after a fresh sign-in (ADR 0102).
2. **The orchestrator plans, it never calls a model.** Temporal workflows decide which stage to
   launch; only the runners talk to the agents.
3. **The runner is disposable; memory and results are durable.**
4. **Every guarantee is a mechanism** (gate, sandbox, diff check), never a sentence in a prompt.
5. **Production is a lock:** merge queue, approved deployments, declarative guardrails.

## ⚖️ What it is, and what it is not

Tranibor is **not a chat**, **not a coding agent**, **not a sandbox runtime** and **not an MCP
gateway**: it runs the coding agents you choose, sits on sandbox runtimes such as agent-sandbox, and
consumes the MCP gateway your organisation already runs. What it adds is the layer they leave out:
what a step is, who signed off, what it cost and what it proved.

[Positioning](docs/positioning.md) compares it, claim by claim and with sources, to runtimes (agent
sandboxes), agent platforms (OpenHands, Devin, Copilot, Cursor…) and the agent builders of the large
platforms — including what they do better.

## 📚 Documentation

| Start here | Go deeper |
| :-- | :-- |
| [Concepts](docs/concepts.md): projects, workflows, gates, runs, evidence | [Usage](docs/usage.md): onboarding, writing a workflow, policy, day-2 |
| [Getting started](docs/getting-started.md): from the demo to a real project | [Security](docs/security.md): what stops an agent, and what is *not* a wall |
| [Deployment](docs/deployment.md): Helm chart, identity, secrets | [Writing a plugin](docs/plugins.md) · [Agents written in code](docs/code-agents.md) |
| [Integrations](docs/integrations.md): MCP and A2A doors | [ADRs](docs/adr/README.md): every structural decision |

The user documentation is published at
**[graal.systems/en/docs/agentic-platform](https://graal.systems/en/docs/agentic-platform)**; its
source is [`docs/site/`](docs/site/index.md), and the full index is [`docs/`](docs/README.md).

## 🛠️ Development

```bash
make setup      # uv sync + pnpm install
make ci         # lint, typing, unit tests: everything that blocks a PR
make demo       # end-to-end scenario in memory (fakes, no cluster)
make dev-up     # kind + Tilt: the complete dev cluster
make dev-seed   # demo organisation, project and tickets
```

Front-end work on fakes (the API records the workflows it would start and runs none):

```bash
make api                   # API on :8000
pnpm -C apps/web dev       # console on :3000
```

[Development](docs/development.md) covers the dependencies-only stack (`make compose-up`), port
overrides and the tests that touch the real world.

<details>
<summary><b>Repository map</b></summary>

| Path | Content |
| :-- | :-- |
| `packages/contracts` | **Source of truth**: JSON Schemas, OpenAPI 3.1, generated Python/TS types |
| `packages/core` | Domain, workflow DSL, policy engine, gates, model resolution |
| `packages/adapters` | Tracker, SCM, CI, CD, executor, memory, gateway, notify — and their fakes |
| `packages/runner` | Headless ACP client, guardrails, DoD loop, stage result publication |
| `packages/tools-mcp` | MCP sidecar exposed to the agent |
| `packages/playbooks` | Prompts per role, and their evals |
| `packages/cli` | `tranibor` CLI |
| `apps/api` | FastAPI: REST, webhooks, SSE, internal API, OIDC, RLS |
| `apps/orchestrator` | Temporal workers and workflows |
| `apps/web` | Next.js console: board, runs, findings, memory, admin |
| `apps/vscode`, `apps/android`, `apps/desktop` | The editor extension, the phone app, the desktop app |
| `plugins/` | One plugin per trade: software delivery, procurement, investment research… |
| `charts/` | Helm charts: the platform and the outpost |
| `templates/` | Stack templates used to provision a project |
| `dev/` | kind, Tilt, docker compose, seed |
| `demo/` | Single-node bench with real agents |
| `tests/` | e2e (kind) and conformance (ACP backends, templates) |

</details>

## 🤝 Contributing

Contributions are welcome. Questions, ideas and bug reports go in the
[issues](https://github.com/graalsystems/tranibor/issues), and the
[good first issues](https://github.com/graalsystems/tranibor/issues?q=is%3Aopen+label%3A%22good+first+issue%22)
are a place to start. The simplest first contribution is often a plugin (an agent, its skills and its
evals) in [tranibor-agents](https://github.com/graalsystems/tranibor-agents). Everyone taking part
follows the [code of conduct](CODE_OF_CONDUCT.md).

Before a pull request, read [`AGENTS.md`](AGENTS.md) (it applies to humans too) and
[`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md): one story, one PR, signed off (DCO); contracts in
`packages/contracts` change only through a PR labelled `contract-change`.

Tranibor is pre-1.0: interfaces may still change between minor versions, and only the latest minor
receives security fixes. To report a vulnerability, see [SECURITY.md](SECURITY.md).

## 📄 Licence

Apache 2.0 — see [LICENSE](LICENSE). Names and marks: [docs/TRADEMARK.md](docs/TRADEMARK.md).

Tranibor is published by [GRAAL.SYSTEMS SAS](https://github.com/graalsystems). It is the open core of
the graal Agentic Platform.
