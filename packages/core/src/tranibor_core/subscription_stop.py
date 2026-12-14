# SPDX-License-Identifier: Apache-2.0
"""A run on its person's own subscription that stopped for its person (ADR 0264 §8): its reasons, and what the
person is asked.

One definition for both sides, as `run_stop` is for a run a person stopped: the runner ends a subscription run
with one of these reasons when its vendor's CLI says it is signed out or that its plan is at its usage limit
(`tranibor_runner.budget`); the interpreter recognises them after `await_run` and sends the stage to its
person, never back to the stage (the same sign-out, the same limit, would stop it again) and never to the
organisation's gateway, which would change who pays. The result is an ordinary failed `StageResult`: no
contract changes, and every reader that does not know these reasons sees a failed stage.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from types import MappingProxyType

from tranibor_contracts import StageResult, StageStatus
from tranibor_contracts.enums import SubscriptionProvider

#: The vendor's CLI of a subscription run is signed out: its person signs in again on their runner, and
#: nothing else can (ADR 0264 §4: no page of the platform takes a token).
SUBSCRIPTION_LOGIN_REQUIRED = "subscription_login_required"
#: The person's plan is at its usage limit: the run waits for its person, and for the plan to reset.
SUBSCRIPTION_LIMIT = "subscription_limit"
#: The reasons that send a stage to its person and are never retried.
SUBSCRIPTION_STOPS = frozenset({SUBSCRIPTION_LOGIN_REQUIRED, SUBSCRIPTION_LIMIT})

#: What its person runs, on their own machine, to sign in again to a provider's subscription.
SIGN_IN: Mapping[SubscriptionProvider, str] = MappingProxyType(
    {SubscriptionProvider.ANTHROPIC: "`claude setup-token`, then `tranibor-outpost personal login claude`"}
)

#: What its person runs to lend again a subscription they lent to the platform's executors (ADR 0297): the
#: vendor's own sign-in on a machine of theirs, then their account in the application.
LEND_AGAIN: Mapping[SubscriptionProvider, str] = MappingProxyType(
    {SubscriptionProvider.ANTHROPIC: '`claude setup-token`, then your account\'s "My subscription"'}
)
#: How the runner begins the summary of a lent subscription its vendor refuses (`signed_out_summary`): the
#: question reads it there, as it reads a reset time in a limit's words, to name the remedy, which is in the
#: person's account and not on a runner.
LENT_SIGNED_OUT = "the vendor's CLI refuses the subscription you lent to the platform"

#: What ends a subscription stop's own words in its result's summary: the runner writes them first, then this,
#: then the summary its agent wrote before the stop, when it wrote one (`tranibor_runner.runner`). A reset
#: time is read in the stop's words only: the agent's are a model's, or text in the repository it read.
THEN_ITS_AGENTS_WORDS = " — "
#: When the plan resets, in the CLI's words ("You've hit your session limit · resets 3pm (Europe/Paris)"):
#: what follows "reset(s)", up to the next separator (the CLI's "·", or a dash), the end of a sentence or the
#: end.
_RESETS = re.compile(r"\bresets?\s+(?:at\s+)?(?P<when>.+?)\s*(?:[·—\n;]|\.(?:\s|$)|$)", re.IGNORECASE)
#: What a reset time may be, and nothing else: it is written into a request in the platform's voice, and the
#: words before it are the CLI's, or a model's, or text in the repository the model read. The pinned CLI's
#: own shapes (`usage_limit.resets` of the S89-07 fixture, read from its source): a clock time within a day
#: ("3pm", "3:30pm"), else a date before it ("Dec 7, 1am", "Jan 7, 2027, 1:30am"), then its IANA time zone
#: in parentheses. A link, or any other words, is no reset time.
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
_WHEN = re.compile(
    rf"(?:{_MONTH} \d{{1,2}}, (?:\d{{4}}, )?)?"
    r"\d{1,2}(?::\d{2})?\s?[ap]m"
    r"(?: \((?:UTC|GMT|[A-Z][A-Za-z]*(?:/[A-Za-z0-9_+-]+){1,2})\))?"
)


def stopped_on_its_subscription(result: StageResult) -> bool:
    """Whether a run's result says its subscription stopped it: signed out, or at its limit."""
    return result.reason in SUBSCRIPTION_STOPS and result.status is not StageStatus.DONE


def disowned(result: StageResult) -> StageResult:
    """`result` without a subscription stop it could not carry: only the runner of a run on its person's
    subscription ends it so (ADR 0264 §8). An agent that writes either reason in its own result, or a result
    posted for a run that is not on a subscription, keeps its status and its words, which say what was
    claimed, and loses the reason, which would park the stage, never retried, and ask its person, in the
    platform's voice, to sign in again or to wait for a plan the run may never have used."""
    if result.reason not in SUBSCRIPTION_STOPS:
        return result
    claimed = f"the reason `{result.reason}` is not this result's to give, only a subscription run's runner's"
    return result.model_copy(update={"reason": None, "summary": f"{claimed}: {result.summary}"[:4000]})


def resets_at(text: str) -> str | None:
    """When the plan resets, when the CLI's words say so as a time (`_WHEN`); `None` otherwise: nothing is
    guessed, and no other words reach the request. Only the stop's own words are read, what precedes
    `THEN_ITS_AGENTS_WORDS`: when the CLI's give no time, a time in the agent's summary after them is not
    the plan's."""
    its_words = text.split(THEN_ITS_AGENTS_WORDS, 1)[0]
    if (found := _RESETS.search(its_words)) is None:
        return None
    when = found.group("when").strip()
    return when if _WHEN.fullmatch(when) else None


def subscription_question(
    result: StageResult, provider: SubscriptionProvider = SubscriptionProvider.ANTHROPIC
) -> str:
    """What its person is asked when their subscription stopped the run: the remedy, on their own runner
    or, for a subscription they lent to the platform (ADR 0297), in their account.

    `provider` is Claude's while it is the only one a run may be placed on (ADR 0264 §12)."""
    unmoved = "The run is not retried, nor moved to the organisation's gateway, which would change who pays."
    if result.reason == SUBSCRIPTION_LOGIN_REQUIRED and result.summary.startswith(LENT_SIGNED_OUT):
        how = LEND_AGAIN.get(provider)
        again = f"lend it again with {how}" if how else "lend it again from your account"
        refused = "The subscription you lent to the platform is refused by its vendor"
        return f"{refused}: {again}; then replay the stage. {unmoved}"
    if result.reason == SUBSCRIPTION_LOGIN_REQUIRED:
        how = SIGN_IN.get(provider)
        sign_in = f"sign in again there with {how}" if how else "sign in again there"
        return f"Your subscription is signed out on your runner: {sign_in}; then replay the stage. {unmoved}"
    when = resets_at(result.summary)
    wait = (
        f"It resets {when}: replay the stage then." if when else "Replay the stage once your plan allows it."
    )
    return f"Your subscription is at its usage limit. {wait} {unmoved}"
