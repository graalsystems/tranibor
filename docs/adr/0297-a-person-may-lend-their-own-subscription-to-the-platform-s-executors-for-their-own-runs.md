# 0297 — A person may lend their own subscription to the platform's executors, for their own runs

> **Amended by [ADR 0349](0349-a-code-session-may-run-in-a-sandbox-of-the-platform-reached-through-a-relay-where-no-personal-use-is-prevented-not-observed.md)** (2026-12-21): §1 and §7 — a hosted code session of a person is a second work a lent token may serve, for that person only, from its second step. Everything else stands.

- **Status**: proposed, 2026-12-13 (the product owner's decision of 2026-12-13, stream S89; amends
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) §2, §4
  and §6 and its table "What is refused", and
  [ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md) §9; each clause is quoted under "Amended, and
  how". Everything else of both records stands; amended by [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md)
  §2 to §4, 2026-12-15: the person's own choice places their runs, no longer the order of the policy's `credential` (1))
- **Concerns**: `tranibor_core.placement` (`decide`, `refusal_at_start`), the orchestrator's `place_run`,
  `start_facts` and `start_run`, `StageJobSpec`, the platform's executors (`agent_sandbox`, `k8s_job`, `tekton`,
  `aca`, `local_docker`), the runner's refusal off an outpost (`tranibor_runner.subscription`), the secret
  store (`tranibor_api.secret_store`), three routes under `/me/lent-subscriptions`, the account page, the chart
  (`global.lentSubscriptions`)

## Context

ADR 0264 gave a person's subscription one place: the vendor's CLI on that person's own runner. On a hosted
deployment a person without a machine that stays on had no way to run on their subscription, and on
2026-12-13 the product owner asked for their own `claude setup-token` token to work on runners that are
neither local nor personal, "as the GitHub Action does".

What the vendor's pages say, read on 2026-12-13:

- *Authentication*, "Generate a long-lived token": "For CI pipelines, scripts, or other environments where
  interactive browser login isn't available, generate a one-year OAuth token with `claude setup-token`", and
  "copy it and set it as the `CLAUDE_CODE_OAUTH_TOKEN` environment variable wherever you want to authenticate".
- *GitHub Actions*, "Manual setup": the token is a repository secret, "`CLAUDE_CODE_OAUTH_TOKEN`: an OAuth token
  that authenticates with your Claude subscription [...] Generate one by running `claude setup-token` locally";
  and, for an organisation, "For a secret shared across repositories, authenticate with an API key from the
  Claude Console rather than an OAuth token, since an OAuth token is tied to the subscription of the person who
  ran `claude setup-token`".
- *Legal and compliance*, "Authentication and credential use": "Anthropic does not permit third-party
  developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max,
  or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or
  intermediate Claude.ai credentials or session tokens — sign-in to a Claude account must complete through
  Anthropic's own flow." And: "Nor does it prevent an end user from signing in to the unmodified Claude Code
  binary with their own Claude subscription, including where a platform hosts Claude Code". "Advertised usage
  limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK."

So the token is made for a machine that is not the person's: a job of a CI system, which keeps it in its
secret store and gives it to the unmodified CLI as an environment variable. ADR 0264 was stricter than the
vendor. What the vendor does not allow stays refused here: a sign-in of the platform's own, a token used for
someone else, a request routed through a platform component.

## Decision

1. **A third place: the platform's executor, on the work owner's lent subscription.** A run is placed
   `executed_at: platform`, `credential: subscription` when all of these hold: the deployment's switch is on (4);
   the run stays on the platform (`sandbox.personal_runner.placement` is `never`, or `preferred` and the runner
   cannot take it); the effective `sandbox.personal_runner.credential` lists `subscription`, and lists it before
   `gateway` when it lists both; the run has a work owner (ADR 0262 §8) who lent a token for the vendor of the
   step's backend; nothing of ADR 0264 keeps the step off a subscription (`not_for_a_runner` without the
   runtime class, which a platform pod has; a denied provider host; `project_subscriptions` for a project that
   is not a personal space). Otherwise the run is placed as before: on the gateway when the policy lists it,
   refused `gateway_not_listed` when it does not. `required` is unchanged: the runner or nothing. The `runs`
   row already allows the pair, and no contract changes for it. Where the switch is off, placement reads and
   says nothing of a lent subscription: every run is placed, and every refusal worded, as before this record.
2. **Never for someone else.** The token is the run's `work_owner_user_id`'s, read by that id at the start:
   never the initiator's, never a teammate's, never a project's or an organisation's. A token lent by a person
   serves no run that person does not own. This is the vendor's "tied to the subscription of the person" and
   "not on behalf of their users", as a mechanism.
3. **The person gives the token themselves, in their account, and takes it back there.** They run
   `claude setup-token` on a machine of theirs, which signs them in through Anthropic's own flow, and paste what
   it prints in *Account, My subscription*: `PUT /me/lent-subscriptions/{provider}?org=`. The route asks for a
   person's session freshly authenticated (15 minutes), checks the value's shape (a token of that provider and
   nothing else), seals it and answers nothing of it. `GET /me/lent-subscriptions` says whether one is lent and
   since when; `DELETE` withdraws it, and no later run starts on it. The platform offers no sign-in of its
   own, never calls ACP `authenticate` (ADR 0264 §5, unchanged) and never refreshes, exchanges or reads a
   token: a token that expired or was revoked ends the run `subscription_login_required` (ADR 0264 §8), and
   the person lends a new one.
4. **Off unless the operator turns it on.** `TRANIBOR_LENT_SUBSCRIPTIONS` (chart: `global.lentSubscriptions.enabled`,
   default false). Off: nothing can be lent (404), a person whose token was sealed while it was on still
   sees that and may withdraw it, placement reads no lent token, and a run recorded
   `platform`/`subscription` is refused at its start (`lent_subscriptions_off`), not retried. The operator who
   turns it on has read the vendor's terms for their deployment; the deployment guide says so where the value
   is documented.
5. **Sealed at rest, opened only by the activity that starts the run.** The value is sealed by the secret store
   (`org_secrets`, envelope encryption under `TRANIBOR_SECRETS_KEKS`) under
   `user/<user id>/subscription/<provider>`, by a method of its own, `put_lent_subscription`, which refuses
   anything that is not a subscription token of that provider; `put` still refuses every subscription shape,
   so no other write path can hold one. `start_run` opens it inside the activity and puts it in
   `StageJobSpec.subscription_token`, a field left out of every serialisation and representation of the
   specification. It is never in a workflow's input, an activity's input or result, `StageInput`, the `runs`
   row, a log or an event. No route returns it.
6. **In the run's own Secret, for the runner's container, and from there to the vendor's CLI only.** An
   executor writes it where it writes the run token (the run's Kubernetes Secret, an ACA job's secret, docker's
   own environment), names it `CLAUDE_CODE_OAUTH_TOKEN` for the runner's container alone, and sets
   `TRANIBOR_RUN_PLACE=platform`, `TRANIBOR_RUN_CREDENTIAL=subscription` and `TRANIBOR_RUN_PROVIDER` in clear.
   The Secret is deleted with the run, as today. From there the runner does what it does at an outpost, all
   of ADR 0264 §5 and §6: no model listener, none of the gateway's variables, the token by name to the vendor's
   CLI and to nothing else it starts, its one client to the platform scrubbed by the exact value. Under
   `agent_isolation: container` the agent's container holds no credential of its own; the runner hands the
   token to the vendor CLI's process through the launcher, as it hands it everything else. No gateway key is
   minted and nothing is reserved (ADR 0264 §3); the run token is minted at the start, as for any run the
   platform starts.
7. **The runner takes a subscription at an outpost or on the platform, and nowhere else.**
   `TRANIBOR_RUN_PLACE` is `outpost:<id>` or `platform`; any other value, and none, still ends the run
   `subscription_off_runner` before anything of it starts. A conversation turn is unchanged: at an outpost
   only (ADR 0264 §10). A lent token its vendor refuses ends the run `subscription_login_required` as at an
   outpost, and its summary, then the question its person is asked, name the remedy that exists there: lend
   it again from the account, since there is no runner of theirs to sign in on.
8. **What ADR 0264 keeps off the platform still is.** `/api/v1/internal` refuses the shape, as do the secret
   store's `put`, a connector's configuration and secrets, an agent's environment and command, `DirectGateway`,
   and the start of the API, the outposts' door and the workers on a shaped value in their own environment.
   The two canaries are unchanged: they hunt a run at an outpost, where the token must be nowhere on the
   platform side.

## Amended, and how

- **ADR 0264 §2**, "*Refused*: a subscription run on any platform executor": a run placed
  `platform`/`subscription` under this record starts on the platform's executor. A run placed on a runner
  (`executed_at: outpost:<id>`) is still never started on the platform, and `start_run` still refuses it
  there (`subscription_needs_personal_runner`).
- **ADR 0264 §4**, "no page the platform serves has a field for it": one page has one, the person's own
  account, under the switch of (4). The daemon's `personal login` and the desktop app's native window are
  unchanged.
- **ADR 0264 §6**, "The token is kept off the platform by mechanisms": with the switch on, a lent token is on
  the platform in two forms and no other: sealed in `org_secrets`, and in the Secret of a run of its owner
  while that run lives.
- **ADR 0264**, the title's "the platform never holds it": true of a token a person keeps on their runner;
  a token a person lends is held sealed, by their own gesture, until they withdraw it.
- **ADR 0262 §9**, a run placed on a person's runner is never run on the platform instead: unchanged. A
  `preferred` run whose runner cannot take it was already placed on the platform, on the gateway; it may now
  be placed there on its owner's lent subscription, under (1).
- **ADR 0029 §5**, "no secret enters an agent's pod": ADR 0146 §7's exception, already amended by ADR 0264 for
  a subscription run's vendor CLI, now covers such a run in a platform pod.

## Recorded, and not prevented

- **The terms are read, not proven.** The vendor's legal page says developers may not "collect, store, or
  intermediate" subscription credentials; its authentication and GitHub Actions pages tell the person to keep
  the same token in a CI system's secret store. This record reads a deployment whose operator turned the
  switch on as that secret store: the person gives their own token, for their own runs, to the unmodified CLI,
  and no platform component sits on the model's path. It is a reading. An operator who hosts the platform for
  other organisations takes it with their own counsel, and the switch is theirs.
- **"Ordinary, individual usage" is the person's to keep.** `max_turns`, `max_minutes` and the tool caps bound
  each run, not the person's day (ADR 0264 §7). Runs that start with no person watching use the plan faster
  than a person at a terminal would.
- **Whoever reads the runs' namespace reads the token while a run lives.** The run's Secret holds it in the
  namespace's storage, as it holds the gateway key and the run token; an operator's cluster administrator can
  read it, as they can read `TRANIBOR_SECRETS_KEKS` and open every sealed secret.
- **What the vendor's CLI passes to its own children is the vendor's.** The agent's tools run as children of
  the process that holds the token, on the platform as at an outpost (ADR 0264, "What the exact value cannot
  catch").
- **The vendor account is not tied to the person** (ADR 0264): nothing checks that the token a person pasted
  is of an account of theirs.

## Alternatives not taken

- *A personal runner hosted in the cluster* (a pod enrolled as the person's outpost, its token in a
  Kubernetes Secret the operator writes): no change to ADR 0264, and no page for the person; every person
  would need an operator's gesture, and a pod of their own that waits. Kept possible, not built.
- *A project's or an organisation's token, as a repository secret is in the GitHub Action*: one person's plan
  would serve everyone's runs, which the vendor's pages advise against for a shared secret and which is
  "on behalf of their users".
- *The runner fetches the token from the run's API at its start*: one more route that returns a credential,
  behind `/api/v1/internal`, whose ingress refuses the shape today; the run's Secret already carries the run
  token and the gateway key the same way.
- *A field of `sandbox.personal_runner` that names the place*: a contract change, for a choice the order of
  `credential` already states, with the person's own gesture and the operator's switch beside it.

## Tests

Named in the rows of S89-91 (the account's side) and S89-92 (the run's side) in `docs/plan/status/S89.md`.
