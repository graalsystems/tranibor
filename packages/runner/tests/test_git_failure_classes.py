"""Which git failures the runner tries again (TRANIBOR-23): the network's, never a forge's refusal."""

from __future__ import annotations

import pytest
from tranibor_runner.git_retry import (
    GIT_RETRY_DELAYS,
    FailureKind,
    classify,
    run_with_retries,
)
from tranibor_runner.workspace import CommandResult

TRANSIENT = [
    "fatal: unable to access 'https://github.com/acme/api.git/': Could not resolve host: github.com",
    "fatal: unable to access 'https://github.com/acme/api.git/': Failed to connect to proxy port 3128",
    "fatal: unable to access 'https://github.com/acme/api.git/': Connection refused",
    "fatal: unable to access 'https://github.com/acme/api.git/': Recv failure: Connection reset by peer",
    "fatal: unable to access 'https://github.com/acme/api.git/': Connection timed out after 300000 ms",
    "error: RPC failed; curl 18 transfer closed with outstanding read data remaining",
    "fatal: early EOF",
    "fatal: the remote end hung up unexpectedly",
    "error: RPC failed; HTTP/2 stream 5 was not closed cleanly: CANCEL (err 8)",
    "fatal: unable to access 'https://x/': Received HTTP code 503 from proxy after CONNECT",
    "fatal: unable to access 'https://x/': Proxy CONNECT aborted",
    "fatal: unable to access 'https://x/': The requested URL returned error: 500",
    "error: The requested URL returned error: 502",
    "error: The requested URL returned error: 503",
    "error: The requested URL returned error: 504",
    "fatal: unable to access 'https://x/': OpenSSL SSL_read: SSL_ERROR_SYSCALL, errno 104",
    "fatal: unable to access 'https://x/': gnutls_handshake() failed: The TLS connection was non-proper",
]

REFUSED = [
    "remote: Invalid username or token.\nfatal: Authentication failed for 'https://x/'",
    "fatal: could not read Username for 'https://github.com': No such device or address",
    "fatal: unable to access 'https://x/': The requested URL returned error: 401",
    "fatal: unable to access 'https://x/': The requested URL returned error: 403",
    "fatal: unable to access 'https://x/': The requested URL returned error: 404",
    "remote: Repository not found.\nfatal: repository 'https://x/' not found",
    "git@github.com: Permission denied (publickey).",
    " ! [rejected]        work -> work (non-fast-forward)",
    " ! [rejected]        work -> work (fetch first)",
    " ! [remote rejected] work -> work (protected branch hook declined)",
    "remote: error: GH006: Protected branch update failed for refs/heads/work.",
    "remote: error: GH013: Repository rule violations found for refs/heads/work.",
    " ! [remote rejected] work -> work (pre-receive hook declined)",
    "fatal: '/depot/missing' does not appear to be a git repository",
]


@pytest.mark.parametrize("text", TRANSIENT)
def test_the_network_s_failures_are_transient(text: str) -> None:
    assert classify(CommandResult(128, "", text)) is FailureKind.TRANSIENT


@pytest.mark.parametrize("text", REFUSED)
def test_a_refusal_is_never_transient(text: str) -> None:
    assert classify(CommandResult(1, "", text)) is FailureKind.REFUSED


def test_the_runner_s_own_timeout_is_transient() -> None:
    assert classify(CommandResult(124, "", "")) is FailureKind.TRANSIENT


def test_a_refusal_wins_when_both_kinds_appear() -> None:
    text = "fatal: Authentication failed for 'https://x/'\nfatal: Failed to connect to proxy"
    assert classify(CommandResult(128, "", text)) is FailureKind.REFUSED
    reverse = "fatal: Failed to connect to proxy\nremote: Repository not found."
    assert classify(CommandResult(128, "", reverse)) is FailureKind.REFUSED


def test_a_timeout_that_also_holds_a_refusal_is_a_refusal() -> None:
    assert classify(CommandResult(124, "", "Permission denied")) is FailureKind.REFUSED


@pytest.mark.parametrize("text", ["", "fatal: something git never said before", "error: disk full"])
def test_an_unknown_failure_is_a_refusal(text: str) -> None:
    assert classify(CommandResult(128, "", text)) is FailureKind.REFUSED


def test_the_schedule_is_nine_tries_over_about_five_minutes() -> None:
    assert len(GIT_RETRY_DELAYS) + 1 == 9
    assert 240 <= sum(GIT_RETRY_DELAYS) <= 360


class _Calls:
    def __init__(self, *answers: CommandResult) -> None:
        self.answers = list(answers)
        self.calls = 0
        self.pauses: list[float] = []
        self.now = 0.0
        self.retries: list[dict[str, object]] = []

    async def call(self) -> CommandResult:
        self.calls += 1
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]

    async def sleep(self, delay: float) -> None:
        self.pauses.append(delay)
        self.now += delay

    def clock(self) -> float:
        return self.now

    async def on_retry(self, note: dict[str, object]) -> None:
        self.retries.append(note)


CUT = CommandResult(128, "", "fatal: unable to access 'https://x/': Failed to connect to proxy")
OK = CommandResult(0, "", "")


async def test_a_call_is_tried_again_until_it_succeeds() -> None:
    fake = _Calls(CUT, CUT, OK)
    tried = await run_with_retries(
        fake.call, phase="push", delays=(1, 2, 3), on_retry=fake.on_retry, sleep=fake.sleep, clock=fake.clock
    )
    assert tried.result.ok and tried.attempts == 3 and not tried.retryable
    assert fake.pauses == [1, 2]
    assert [r["attempt"] for r in fake.retries] == [1, 2]
    assert fake.retries[0]["phase"] == "push" and fake.retries[0]["delay_s"] == 1


async def test_the_whole_schedule_spent_says_the_failure_was_the_network_s() -> None:
    fake = _Calls(CUT)
    tried = await run_with_retries(fake.call, phase="push", delays=(1, 2), sleep=fake.sleep, clock=fake.clock)
    assert fake.calls == 3 and tried.attempts == 3
    assert not tried.result.ok and tried.retryable


async def test_a_refusal_gets_one_try_and_no_retry_line() -> None:
    fake = _Calls(CommandResult(1, "", "! [rejected] work -> work (non-fast-forward)"))
    tried = await run_with_retries(
        fake.call, phase="push", delays=(1, 2), on_retry=fake.on_retry, sleep=fake.sleep, clock=fake.clock
    )
    assert fake.calls == 1 and fake.retries == [] and fake.pauses == []
    assert not tried.retryable


async def test_the_budget_stops_the_retries_before_a_pause_that_would_overrun_it() -> None:
    fake = _Calls(CUT)
    tried = await run_with_retries(
        fake.call, phase="fetch", delays=(5, 10, 20, 30), budget_s=20, sleep=fake.sleep, clock=fake.clock
    )
    assert fake.pauses == [5, 10], "5 + 10 = 15 spent; another 20 would pass the budget"
    assert tried.attempts == 3 and tried.retryable


async def test_the_time_a_try_took_counts_against_the_budget() -> None:
    fake = _Calls(CUT)

    async def slow() -> CommandResult:
        fake.now += 300.0  # a try that ran to its timeout
        return await fake.call()

    tried = await run_with_retries(
        slow, phase="push", delays=(5, 5, 5), budget_s=600, sleep=fake.sleep, clock=fake.clock
    )
    assert fake.calls == 2, "two tries of 300 s leave no room for a third"
    assert tried.retryable


async def test_the_tail_a_retry_reports_is_redacted() -> None:
    fake = _Calls(CommandResult(128, "", "Failed to connect with s3cr3t-token in the url"), OK)
    await run_with_retries(
        fake.call,
        phase="push",
        delays=(0,),
        on_retry=fake.on_retry,
        redact=lambda text: text.replace("s3cr3t-token", "***"),
        sleep=fake.sleep,
        clock=fake.clock,
    )
    assert "s3cr3t" not in str(fake.retries) and "***" in str(fake.retries)
