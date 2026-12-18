# SPDX-License-Identifier: Apache-2.0
"""A pull request's commits name their people one way, and name no session (tools/check_commit_identity.py).

The check refuses a `Claude-Session:` trailer, a known person under another address or another name,
and a placeholder identity; it lets any other contributor and GitHub's web-merge committer through,
because the project is open source. The `hygiene` job of CI runs it: without that step the rule would be
one nobody checks.
"""

from __future__ import annotations

import pathlib
import subprocess

import pytest
import yaml

from tools import check_commit_identity as cci

ROOT = pathlib.Path(__file__).resolve().parents[2]
VINCENT = ("Vincent Devillers", cci.CANONICAL["vincent devillers"])
CLAUDE = ("Claude", "noreply@anthropic.com")
SIGNED = f"Signed-off-by: {VINCENT[0]} <{VINCENT[1]}>"
CO_CLAUDE = "Co-Authored-By: Claude <noreply@anthropic.com>"


def test_the_canonical_identities_and_trailers_pass() -> None:
    message = f"feat(api): something\n\nBody.\n\n{SIGNED}\n{CO_CLAUDE}\n"
    assert cci.problems(VINCENT, VINCENT, message) == []
    assert cci.problems(CLAUDE, CLAUDE, "fix: x\n\nSigned-off-by: Claude <noreply@anthropic.com>\n") == []


def test_github_may_commit_a_web_merge_but_not_author_one() -> None:
    assert cci.problems(VINCENT, ("GitHub", "noreply@github.com"), f"x\n\n{SIGNED}\n") == []
    assert cci.identity_problem("author", "GitHub", "noreply@github.com") is None  # not a known person


def test_an_outside_contributor_is_welcome() -> None:
    someone = ("Ada Lovelace", "ada@lovelace.dev")
    assert (
        cci.problems(someone, someone, "docs: typo\n\nSigned-off-by: Ada Lovelace <ada@lovelace.dev>\n") == []
    )
    bot = ("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")
    assert cci.problems(bot, ("GitHub", "noreply@github.com"), "build(deps): bump\n") == []


def test_a_session_link_is_refused() -> None:
    message = f"fix: x\n\n{SIGNED}\n{CO_CLAUDE}\nClaude-Session: https://claude.ai/code/session_01ABC\n"
    assert cci.problems(VINCENT, VINCENT, message) == [
        "a session link in the message: `Claude-Session: https://claude.ai/code/session_01ABC`"
    ]
    bare = "fix: x\n\nhttps://claude.ai/code/session_01ABC\n"
    assert len(cci.problems(VINCENT, VINCENT, bare)) == 1


@pytest.mark.parametrize(
    ("role", "name", "email"),
    [
        ("author", "Vincent Devillers", "someone-else@mail.example.org"),
        ("committer", "vincent devillers", "vdevillers@other.dev"),
        ("Co-Authored-By", "Claude Opus 5.5", "noreply@anthropic.com"),
        ("Co-authored-by", "Claude Sonnet 5.5 (1M context)", "noreply@anthropic.com"),
        ("Signed-off-by", "Claude", "claude@anthropic.com"),
    ],
)
def test_a_known_person_under_another_identity_is_refused(role: str, name: str, email: str) -> None:
    problem = cci.identity_problem(role, name, email)
    assert problem is not None and "must be" in problem


@pytest.mark.parametrize("email", ["t@t", "t@t.t", "t@example.com", "dev@box.test", "me@localhost"])
def test_a_placeholder_identity_is_refused(email: str) -> None:
    assert cci.problems(("t", email), VINCENT, "x\n") == [f"author `t <{email}>` is a placeholder identity"]


def test_a_trailer_is_read_on_its_own_line_only() -> None:
    prose = "fix: x\n\nThe DCO wants a Signed-off-by: Claude Opus <noreply@anthropic.com> line, we said.\n"
    assert cci.problems(VINCENT, VINCENT, prose) == []


def test_the_command_reads_a_range_of_commits(tmp_path: pathlib.Path) -> None:
    def git(*args: str, **env: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", **env},
        ).stdout.strip()

    who = {"GIT_AUTHOR_NAME": VINCENT[0], "GIT_AUTHOR_EMAIL": VINCENT[1]}
    who |= {"GIT_COMMITTER_NAME": VINCENT[0], "GIT_COMMITTER_EMAIL": VINCENT[1], "HOME": str(tmp_path)}
    git("init", "-q", **who)
    git("commit", "-q", "--allow-empty", "-m", f"base\n\n{SIGNED}", **who)
    base = git("rev-parse", "HEAD", **who)
    git("commit", "-q", "--allow-empty", "-m", f"good\n\n{SIGNED}\n{CO_CLAUDE}", **who)
    good = git("rev-parse", "HEAD", **who)
    git(
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "bad\n\nClaude-Session: https://claude.ai/code/session_x",
        **who,
    )
    bad = git("rev-parse", "HEAD", **who)

    def run(tip: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["python3", str(ROOT / "tools" / "check_commit_identity.py"), base, tip],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    assert run(good).returncode == 0
    refused = run(bad)
    assert refused.returncode == 1 and "a session link" in refused.stdout


def test_the_hygiene_job_runs_the_check() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    runs = [str(step.get("run", "")) for step in workflow["jobs"]["hygiene"]["steps"]]
    assert any("python3 tools/check_commit_identity.py" in run for run in runs), "the identity check is gone"
