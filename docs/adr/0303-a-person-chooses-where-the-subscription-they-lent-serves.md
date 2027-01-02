# 0303 — A person chooses where the subscription they lent serves, and an organisation whether it serves projects

> **Amended by [ADR 0404](0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md)** (2026-12-31): §2. The subscription also serves a work item a maintainer opened and its person
> accepted in advance: the product owner's decision, not a lawyer's opinion.

- **Status**: accepted, 2026-12-15 (the product owner's decision of 2026-12-15, stream S89; amends
  [ADR 0297](0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md) §1
  and §3, [ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md) §6 and §7, whose legal reading it
  records, and [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)
  §2 and §8; each clause is quoted under "Amended, and how")
- **Concerns**: `tranibor_core.lent_choice`, `tranibor_core.project_subscriptions_switch`,
  `tranibor_core.placement` (`decide`), `tranibor_core.policy_ceiling` (`guards_model_calls`, `requires_guarded_calls`),
  `tranibor_core.dsl.engine.after_subscription_handed_over`; the orchestrator's `place_run`, its outcome and the
  interpreter's `_subscription_stopped`; the table `lent_accounts`; `PATCH /me/lent-subscriptions/{provider}` and
  `PATCH /orgs/{org}` (`project_subscriptions`); the account page's *My AI accounts* and the administration page's
  *Personal AI accounts*

## Context

ADR 0297 let a person paste the token of their own subscription in their account, and nothing then used it. Three
doors stood between the paste and a run, none of them the person's and none visible from their account:

- the project's policy had to list `subscription` before `gateway` in `sandbox.personal_runner.credential`;
- in a project that is not a personal space the organisation's switch `project_subscriptions` had to be on, and
  ADR 0248 §7 kept it from being offered until a legal reading was recorded;
- the project's `sandbox.llm_security_analyzer` had to be off, and it is on by default.

On 2026-12-15 the product owner asked for an account page where a person connects their AI accounts and says what
each is for, and, asked whether a person's Claude subscription may serve that person's own runs in an
organisation's team projects, answered yes.

## Decision

1. **The account page is *My AI accounts*.** One entry per account: what it is, since when it is connected, where it
   serves, what follows when it stops answering, and whether it did. Today it holds one kind, a Claude
   subscription token (ADR 0297 §3). A person's own API keys, and other vendors' subscriptions, are left to
   records of their own.
2. **The person's choice places their runs; no project's policy has to list it.** For each account:
   `personal` (their own space), `projects` (their own space and the projects they name) or `all` (every run they
   are the work owner of). A run that stays on the platform, whose work owner lent an account for the step's
   provider and chose it for that project, is placed `platform`/`subscription`, whatever the order of
   `sandbox.personal_runner.credential` says. What that order still decides for such a run: whether a run that went
   to the gateway says why when its person lent nothing. An account lent before this record, and a client that
   says nothing, gets `personal`, the narrowest; the console proposes `all` where the organisation accepts
   projects, before anything is saved. A run is a person's own in their personal space, and in a project once they
   accepted the work item ([ADR 0247](0247-a-work-item-has-a-responsible-person.md) §2, ADR 0248 §4). Never the
   initiator's account, never a teammate's: ADR 0297 §2 is unchanged.
   Two things the gateway gives and one vendor's CLI cannot keep a run on the gateway whatever the person chose, so that
   a choice never fails a step that ran, nor lifts a policy: a model their provider does not serve
   (`lent_model_not_served`), and the review that `review.cross_backend` wants from another backend than the one that
   wrote the code (`lent_reviews_its_own`).
3. **The organisation decides whether personal accounts serve its projects.** `project_subscriptions`, a key of
   `Organization.settings`, is written by its administrator with `PATCH /orgs/{org}` (403 for anyone else, audited),
   and has three states:
   - absent, the default: personal spaces only;
   - `unmasked_projects`: the projects whose policy masks neither secrets nor personal data. `true`, the value ADR 0248 named, reads
     as this one, the narrower; any other stored value reads as off;
   - `every_project`: every project, the ones that mask included.

   The last two differ because such a run's model calls do not cross the gateway, where secrets are masked
   (`sandbox.llm_security_analyzer`, ADR 0084), personal data masked or blocked (`content.pii`, ADR 0257 §7) and money
   counted. Both protections, "masking" here, therefore yield to a person in their
   own space, where what is sent is theirs, and to an administrator who wrote `every_project`. **They never yield
   where the organisation's policy ceiling requires one of them**: not to the person, not to the switch. At a person's
   runner nothing changes: any of the two states turns the switch of ADR 0248 §6 on, and a project that masks keeps
   its steps off the runner, as before.
4. **What follows a stop is the person's choice.** When the vendor refuses the token
   (`subscription_login_required`) or the plan is at its limit (`subscription_limit`):
   - `ask`, the default: the run stops and its person is asked, as ADR 0264 §8 decided;
   - `organisation`: the stage runs again on the organisation's gateway, under its budget, and the stopped run does
     not count as an attempt, nor change which step is taken. The account is then left alone for an hour after a limit, because the vendor gives
     the reset time in words only, and until it is lent again after a refusal. Runs placed meanwhile go to the gateway
     and say so (`lent_at_rest`).

   The hand-over is bounded: it is done once for a stop of a run on a lent account, the next run being placed on
   the gateway. Where the project's policy does not list `gateway`, the next placement is refused (`gateway_not_listed`) and the
   stage goes to a person.
5. **Nothing else moves.** Off unless the operator turns on `TRANIBOR_LENT_SUBSCRIPTIONS`; pasting needs a fresh
   authentication, choosing needs the person's session and no more, since a choice only moves the person's own
   account; the token is sealed, returned by no route and opened by the activity that starts a run of its owner
   (ADR 0297 §3 to §8); a denied provider host, a step no vendor's CLI carries and `required` decide as before.

## The legal reading ADR 0248 §7 asked for

Made on 2026-12-15 from two pages of the vendor read that day, *Legal and compliance*
(`code.claude.com/docs/en/legal-and-compliance`) and *Authentication* (`code.claude.com/docs/en/authentication`), and
decided by the product owner. It is the reading of the product owner and of the people who wrote this record, not a
lawyer's opinion, and it covers Claude Code only.

- **May a plan's token serve a request of an organisation's project that its holder accepted?** Read as yes, for a
  holder who accepted the work item and gave the token themself. The page says that OAuth sign-in "is designed to
  support ordinary use of Claude Code and other native Anthropic applications"; that its rules do not "prevent an
  end user from signing in to the unmodified Claude Code binary with their own Claude subscription, including where a
  platform hosts Claude Code"; and that "Each end user must authenticate with their own Anthropic API key, Claude
  subscription plan credentials, or 3P inference provider credential". *Authentication* makes the token for this: "Use
  this for CI pipelines and scripts where browser login isn't available".
- **Is it "ordinary, individual usage", and not a request routed "on behalf of their users"?** The account serves its
  holder's runs and nobody else's (ADR 0297 §2), the binary is the vendor's, unmodified, and no platform component is
  on the path of the calls. How much a person runs is theirs to keep ordinary: "Advertised usage limits for Pro, Max,
  and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK". Colleagues file the request
  and approve what the run proposes, as they would for a change the person made on their own machine.
- **Does it depend on the plan?** The token "requires a Pro, Max, Ultra, Team, or Enterprise plan". Nothing on either
  page treats them apart for this use. A Team or Enterprise seat is the employer's, under the employer's agreement; a
  Pro or Max plan is the person's own contract, and the code of the project is then sent under that contract.
- **A personal installation.** Its projects hold its one person alone: the person's own work, which ADR 0264's
  reading covers. The switch still applies there (ADR 0248 §6), and its only administrator is that person.
- **What an organisation tells its members before it turns the switch on**: that their own account is used for their
  runs only; that the project's content goes to the vendor under their own plan's terms, training settings included,
  rather than the organisation's; that those calls are neither masked nor counted by the platform; that the runs use
  up their plan; and that nobody is asked to connect one.

**What stays unsettled, and is not read away.** The same page says: "developers may not collect, store, or
intermediate Claude.ai credentials or session tokens — sign-in to a Claude account must complete through Anthropic's own
flow", and that running Claude Code in hosted sandboxes "requires agreeing to our Commercial Terms of Service". The
sign-in does complete in the vendor's flow, on the person's machine; the sealed copy is a stored one all the same.
ADR 0297 read a deployment that keeps the token as the CI system's secret store that the vendor's own pages tell the
person to use, and this record keeps that reading. It is why the operator's switch and the organisation's both ship
off. An operator who hosts the platform for other organisations takes the question to their own counsel.

## Amended, and how

- **ADR 0297 §1**, "the effective `sandbox.personal_runner.credential` lists `subscription`, and lists it before
  `gateway` when it lists both": no longer a condition. The person's choice (2) is, with everything else of that
  clause but the masking, which (3) decides.
- **ADR 0297 §3**, "*Account, My subscription*": the page's section is *My AI accounts*, and a `PATCH` beside its three
  routes changes the choice without the token.
- **ADR 0248 §6**, "`PATCH /orgs/{org}` refuses to turn it on (409 `legal_reading_owed`) and the console shows it
  disabled with that reason": the reading is recorded above, so the switch is offered, off by default, with the states
  of (3). It was read by placement and written by nothing until now; that refusal was never built.
- **ADR 0248 §7**, "The legal reading is owed": made, above.
- **ADR 0264 §2**, "under an organisation switch of its own, off by default": this one.
- **ADR 0264 §8**, signed out or at its limit, a run stops for its person: for an account lent to the platform
  whose person chose `organisation`, the stage continues on the gateway (4). At a runner, unchanged.

## Recorded, and not prevented

- **`every_project` lets secrets reach the vendor.** A secret in a repository that the gateway would have masked is
  sent as it is. The administrator's card says so where it is chosen. An organisation that cannot accept it writes
  the masking in its ceiling, which no one here lifts.
- **A person's plan pays for an organisation's work.** The platform asks nobody to connect an account, and shows
  no one who did: no route lists another person's.
- **Masking at home is given up by connecting an account**, for accounts lent before this record too: ADR 0297 kept them
  off a space that masks. *My AI accounts* says so above the box.
- **An hour is a guess.** A plan whose limit lifts later stops one run an hour until it does, each handed to the
  gateway.
- **A person removed from the organisation** holds no work item there, so nothing reads their account. The sealed
  value stays in `org_secrets` all the same, and they can no longer reach it: removing a member withdraws none.

## Alternatives rejected

- *Keep the policy's order as a condition, and document it*: the person would still paste a token that does nothing
  until someone edits YAML in each project.
- *One boolean for the organisation*: either it would lift the masking silently, or it would leave the switch on and
  almost every project still on the gateway, since masking is the default.
- *Let each project opt out*: a project that must stay on the gateway denies the provider's host in its
  policy, which wins over every choice here. A third way to say it is not worth a policy key yet.
- *Parse the reset time out of the vendor's message*: text for a person, in a form the vendor may change.
- *Fall back to the gateway by default*: a run the person thought their plan paid for would spend the
  organisation's money without anyone choosing it.

## Tests

Named in the row of S89-93 in `docs/plan/status/S89.md`.

## Amendment, 2026-12-15: the rest after a limit ends at the window's reset (S89-94)

[ADR 0304](0304-a-subscription-run-s-tokens-and-its-plan-s-windows-come-from-the-vendor-s-cli.md) §4 replaces, in §4, "The account is then left alone for an hour after a limit, because the vendor
gives the reset time in words only": the reset is also given as a number. The hour stays for a limit whose window is
not known. The same record counts these runs' tokens, and lets a person keep a part of their plan.

## Amendment, 2026-12-16: the account may answer its person's discussions (S89-97)

[ADR 0307](0307-ask-answers-a-person-on-the-ai-account-they-lent.md) adds `ask` to the choice of (2). A discussion's turn on the account is
masked by the platform, so a project that masks is served under either state of (3); `on_stop` of (4) decides whether the
gateway answers the message instead.
