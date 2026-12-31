# Contributing to Tranibor

## In five minutes

```bash
git clone https://github.com/graalsystems/tranibor && cd tranibor
make setup          # uv sync + pnpm install
make demo           # the whole chain, no cluster: start here
make ci             # what blocks a PR
```

`make demo` takes a ticket from an issue to production, with simulated connectors. If you
read one thing to understand the platform, read its output.

## Repository layout

The full execution plan is in [`plan/00-index.md`](plan/00-index.md) (French). It describes
the architecture, the contracts, the backlog and the conventions. Structural decisions are in
[`adr/`](adr/). What happens when things break is in [`runbooks/`](runbooks/). The critical
state of the project and the work plan that follows from it are in
[`plan/STATE-OF-THE-PROJECT-2026-09-24.md`](plan/STATE-OF-THE-PROJECT-2026-09-24.md).

## Languages

Everything is in **English** ([ADR 0046](adr/0046-english-everywhere.md)): the reference
documentation (`docs/`, ADRs, runbooks), `docs/plan/`, the code, its identifiers, comments and
tests, commit messages and pull request descriptions; the French archives were deleted in 0.21 (ADR 0098).
`make lint` and CI refuse French in the lines a change adds (`tools/check_english.py`), and the
full-repo ratchet (`make english-ratchet`, `tools/check_english.py --all`) refuses any French left in
the whole tree: every baseline in `tools/english_baseline/` is at zero, so a file's French count cannot
rise ([The English ratchet](development.md#the-english-ratchet)). A line that must stay French — a
Temporal patch id, a test fixture whose accents are the point — carries `lang: fr-ok` in a comment.

## The contract before the code

`packages/contracts` is the source of truth for interfaces. It is not modified casually: a PR
tagged `contract-change`, reviewed by the integrator stream, and `make contracts` to
regenerate the types (to be committed).

If a contract is missing: open the issue, continue with a local workaround marked
`TODO(contract)`, and do not block.

## Signing off: the DCO

Every commit must carry a `Signed-off-by` line matching its author:

```bash
git commit -s -m "fix(runner): …"        # adds it for you
git config format.signOff true          # or once, for this repository
```

That line certifies the [Developer Certificate of Origin](../DCO) 1.1: you wrote the change, or
you have the right to submit it under Apache-2.0. **CI refuses a PR whose commits are unsigned**,
and it names them — a certificate nobody verifies is decoration, and this repository does not ship
decoration.

Tranibor's own agents sign nothing: a program cannot certify where a change comes from. **The person who
approves their pull request does**, and reads it as such. The check (`tools/check_sign_off.py`) lets an
unsigned commit through only when the platform's GitHub App opened the pull request and the commit is the
platform's; a commit a person adds there is signed like any other.

Why the DCO and not a CLA: it asks contributors to certify something they can actually know, in one
line, without a lawyer and without assigning anything to anyone. Two entities publish from this
codebase ([ADR 0024](adr/0024-two-editions.md)); the DCO is what makes the provenance of each line
checkable by anyone, including them.

## Using the name

See [TRADEMARK.md](TRADEMARK.md). Short version: use the software freely, say truthfully that your
work builds on it, and ask before naming a **product** as if it were ours.

## One story, one PR

- One branch, one PR, one squash.
- The description follows the template: story, change, acceptance criteria ticked, proof
  (commands and results), contracts, findings filed — and **what the change does not prove**.
- Green CI is mandatory. No force-push on `main`.

## What CI checks

| Command | What it guarantees |
| :-- | :-- |
| `make lint` | ruff, formatting included |
| `make typecheck` | `mypy --strict` on all Python |
| `make test` | unit and integration tests (fakes); PostgreSQL tests when `TRANIBOR_TEST_DATABASE_URL` is set |
| `make contracts-check` | generated types are current |
| `make procedures-check` | `docs/procedures/` is what the setup procedures render to |
| `make docs-cli` then a clean tree | `docs/cli.md` is current |
| `make charts-lint` | charts render and validate, four environments including the embedded one |
| `make web-ci` | lint, types, tests and build of the front |
| gitleaks | no secret in the history (a made-up one carries `gitleaks:allow` on its line; older ones are allowlisted by value in `.gitleaks.toml`) |

A pull request and a push to `main` run the jobs their paths call for (`ci.yml`, the `changes` job). The
full run starts every job those paths would skip: every three hours on `main`, by hand (`workflow_dispatch`)
and in the merge queue. A push to `main` is never cancelled: each commit gets its own verdict, less the two
long suites (`python`, `python-postgres`), which a push to `main` never runs: the pull request ran them, and the
full run plays them on `main`. It is scheduled every three hours, but its verdict comes when it ends, which a full
queue can delay by many hours. A break that two merges make together shows only there, and a pull request merged
without waiting for its CI gets no Python run before it: wait for the CI, or start a full run by hand.

The nightly adds: e2e on kind, conformance of every ACP backend, playbook evals, replay of
archived Temporal histories, a blocking dependency scan.

## Writing code here

- **Python 3.12**, strict typing, `pydantic` v2, async on the I/O side, `structlog` in JSON.
- **The core does no I/O**: `packages/core` is pure and testable without a service.
- **Everything that talks to the world** is an adapter, with its `Protocol` and its fake.
- **Idempotence**: every Temporal activity and every provisioning step replays without a
  double effect (ADR 0008). A test proves it.
- **A guarantee is a mechanism** (ADR 0010): if you catch yourself writing an instruction in
  a prompt to guarantee a property, look for the mechanism.
- **Nothing is ✅ without a test that fails in its absence** — and for anything an agent
  traverses, without the bench.
- **Secrets**: never hard-coded, never in an agent workspace, never in Git.

## A new type ships with its procedure

A new connector type, knowledge source kind or MCP-door client comes with its setup procedure, a
Markdown file in `packages/core/src/tranibor_core/procedures/` (see
[the procedures](procedures/README.md) and [ADR 0067](adr/0067-a-procedure-per-connector-and-agent-type.md)):
`tests/procedures/test_coverage.py` is red without it. Write what a person does at the vendor, then in
Tranibor, and where you could not check a vendor fact, say so in the text. Then `make procedures` and
commit `docs/procedures/`.

## Out of scope

You found a problem that is not in your story? Do not touch it: open a `finding` issue with
the origin, the proof and a proposal. It is exactly what we ask of agents.

## The repository is its own client

Since M1, `tranibor` is a Tranibor project: stories go through the platform. When you work
here, you also work on the tool that reviews you.
