# Tranibor

**Put Claude Code, Codex or Gemini CLI to work in your company, and keep control of what they do.**
Each run gets a disposable sandbox, a model and a hard budget; every write to a third-party system waits
for a human approval made after a fresh sign-in; the evidence lands on the ticket. Open source
(Apache 2.0), self-hosted on Kubernetes, and tried locally with Docker only.

[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache%202.0-blue.svg)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/graalsystems/tranibor?sort=semver)](https://github.com/graalsystems/tranibor/releases)
[![CI](https://github.com/graalsystems/tranibor/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/graalsystems/tranibor/actions/workflows/ci.yml)
[![Images on ghcr.io](https://img.shields.io/badge/images-ghcr.io-2496ED?logo=docker&logoColor=white)](https://github.com/orgs/graalsystems/packages?repo_name=tranibor)

**[Quick start](#quick-start)** ·
**[Documentation](https://graal.systems/en/docs/agentic-platform)** ·
**[How it compares](docs/positioning.md)** ·
**[Agents and plugins](https://github.com/graalsystems/tranibor-agents)** ·
**[Discuss](https://github.com/graalsystems/tranibor/issues)**

## Why Tranibor

Your teams want coding agents. Your security officer wants to know what an agent did, with which
rights, at what cost, and who signed off. Tranibor answers both, inside your perimeter:

- **Any agent, one protocol.** Claude Code, Codex, Gemini CLI, Goose, OpenCode and the other agents
  that speak [ACP](https://agentclientprotocol.com) run behind the same runner; tools come over MCP,
  models through an OpenAI-compatible gateway.
- **Guarantees are mechanisms, not prompts.** A sandbox per run, one capped model key per run, tool
  credentials the agent never sees, gates that refuse, a diff check that reverts what leaves the scope.
- **People decide.** A question, an approval or a rejection is a state with a deadline and an escalation;
  it is answered in the console after a fresh sign-in, never from a tracker comment.
- **Proof, not trust.** Tests run by the platform, gate verdicts and cost per stage are written back to
  the ticket (GitHub, GitLab, Jira or ServiceNow). For software, Tranibor deploys what a person approved,
  at the commit they read.
- **Not only code.** The same engine carries operations, joiners and leavers or a data change: any
  workflow that agents and people move forward together.

[Where Tranibor sits](docs/positioning.md) compares it, honestly, with OpenHands, Copilot, Codex,
Devin, Cursor, the agent builders of the large platforms and the sandbox runtimes, including what they
do better.

Tranibor is published by [GRAAL.SYSTEMS SAS](https://github.com/graalsystems) under the Apache 2.0
licence. It is the open core of the [graal Agentic Platform](https://graal.systems/en/agentic-platform).
The reference documentation is in [`docs/`](docs/README.md) and published on
[graal.systems](https://graal.systems/en/docs/agentic-platform).

## Principles

1. **The tracker stays a first-class surface; decisions are taken in the console.** GitHub
   Issues/Projects, Jira or GitLab is where work is filed and followed, and Tranibor writes the
   state, the cost and the evidence there. An approval, a rejection or an answer is made in the
   console (the inbox, `POST /work-items/{id}/decisions`) after a fresh sign-in, never from a
   tracker comment (ADR 0102).
2. **The orchestrator plans, it never calls a model.** Temporal workflows decide which stage to
   launch; only the runners talk to the agents.
3. **The runner is disposable; memory and results are durable.**
4. **Every guarantee is a mechanism** (gate, sandbox, diff check), never a sentence in a prompt.
5. **Production is a lock:** merge queue, approved deployments, declarative guardrails.

## Architecture

```
tracker ──webhooks──▶ apps/api ──signals──▶ apps/orchestrator (Temporal)
                         │                        │
                         │                        ├─ WorkflowInterpreter  (one ticket)
                         │                        ├─ ReleaseTrain         (one env)
                         │                        ├─ FindingsTriage       (one project)
                         │                        ├─ ProjectProvisioning  (one project)
                         │                        ├─ MemoryIngestion / EvalMatrix
                         │                        ▼
                         │                  Executor (Tekton | K8s Job | local Docker)
                         │                        ▼
                         └──internal API◀── packages/runner ──ACP──▶ agent ──MCP──▶ tools-mcp
                                                   │                    │
                                                   ▼                    ▼
                                             object store          LiteLLM ──▶ models
```

## Quick start

With Docker only (the first run builds the platform images, which takes a few minutes):

```bash
cp .env.example .env    # optional: ANTHROPIC_API_KEY or OPENAI_API_KEY for real agents
docker compose up       # console on http://localhost:3000, with a demo project and work item
```

[Getting started](docs/getting-started.md) goes from there to a real project: GitHub App, board,
GitOps, scaffolding and the first `agent-ready` ticket. [demo/](demo/README.md) runs real agents
on a single-node kind cluster, with a code project and an HR project on the same engine.

## Development

```bash
make setup      # uv sync + pnpm install
make ci         # lint, typing, unit tests: everything that blocks a PR
make demo       # end-to-end scenario in memory (fakes, no cluster)
make dev-up     # kind + Tilt: the complete dev cluster
make dev-seed   # demo organisation, project, tickets and a train
```

Front-end work on fakes (the API records the workflows it would start and runs none):

```bash
make api                   # API on :8000
pnpm -C apps/web dev       # console on :3000
```

[Development](docs/development.md) covers the dependencies-only stack (`make compose-up`), port
overrides and the tests that touch the real world.

## Repository map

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
| `apps/web` | Next.js console: board, runs, trains, findings, memory, admin |
| `charts/` | Helm charts: the platform and the outpost |
| `templates/` | Stack templates used to provision a project |
| `dev/` | kind, Tilt, docker compose, seed |
| `demo/` | Single-node bench with real agents |
| `tests/` | e2e (kind) and conformance (ACP backends, templates) |

## Contributing

Questions, ideas and bug reports are welcome in the [issues](https://github.com/graalsystems/tranibor/issues).
The simplest first contribution is often a plugin: an agent, its skills and its evals, in
[tranibor-agents](https://github.com/graalsystems/tranibor-agents). Everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md).

Before a pull request, read [`AGENTS.md`](AGENTS.md) (it applies to humans too) and
[`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md). One story, one PR; contracts in
`packages/contracts` change only through a PR labelled `contract-change`.

## Licence

Apache 2.0 — see [LICENSE](LICENSE). Names and marks: [docs/TRADEMARK.md](docs/TRADEMARK.md).
