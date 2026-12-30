# SPDX-License-Identifier: Apache-2.0
"""A person certifies every commit of a pull request (tools/check_sign_off.py, the DCO).

A person's commit is signed off. The platform's agents sign nothing: their commits pass only in a pull
request the platform's own GitHub App opened, which a person approves. The address of the platform's
commits is no proof by itself, since anyone can write it.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest
import yaml

from tools import check_sign_off as cso

ROOT = pathlib.Path(__file__).resolve().parents[2]
ADA = "ada@lovelace.dev"
BOT = cso.PLATFORM_EMAIL
APP = cso.PLATFORM_APP
SIGNED = f"docs: typo\n\nSigned-off-by: Ada Lovelace <{ADA}>\n"
UNSIGNED = "feat: x\n\nThe text says Signed-off-by: Ada, and signs nothing.\n"


def test_a_signed_commit_passes_whoever_opened_the_pull_request() -> None:
    assert cso.certified(ADA, ADA, SIGNED, "ada")
    assert cso.certified(ADA, "noreply@github.com", SIGNED, APP)


def test_the_platform_s_commit_passes_in_its_own_pull_request() -> None:
    assert cso.certified(BOT, BOT, UNSIGNED, APP)


@pytest.mark.parametrize(
    ("author", "committer", "opened_by"),
    [
        (ADA, ADA, "ada"),
        (BOT, BOT, "ada"),  # the platform's address, written by somebody else
        (BOT, BOT, "tranibor-app"),  # a person's account that looks like the App's
        (BOT, BOT, ""),
        (ADA, ADA, APP),  # a person's commit on the agents' branch
        (ADA, BOT, APP),
        (BOT, ADA, APP),
    ],
)
def test_any_other_unsigned_commit_is_refused(author: str, committer: str, opened_by: str) -> None:
    assert not cso.certified(author, committer, UNSIGNED, opened_by)


def test_the_address_is_the_one_the_platform_commits_under() -> None:
    publishing = ROOT / "packages" / "core" / "src" / "tranibor_core" / "publishing.json"
    assert json.loads(publishing.read_text(encoding="utf-8"))["commit_email"] == cso.PLATFORM_EMAIL


def test_the_command_reads_a_range_of_commits(tmp_path: pathlib.Path) -> None:
    def git(*args: str, email: str = BOT) -> str:
        who = {f"GIT_{role}_NAME": "someone" for role in ("AUTHOR", "COMMITTER")}
        who |= {f"GIT_{role}_EMAIL": email for role in ("AUTHOR", "COMMITTER")}
        env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), **who}
        return subprocess.run(
            ["git", *args], cwd=tmp_path, check=True, capture_output=True, text=True, env=env
        ).stdout.strip()

    def run(tip: str, *opened_by: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "check_sign_off.py"), base, tip, *opened_by],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", UNSIGNED)
    agents = git("rev-parse", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "fix: by hand", email=ADA)
    by_hand = git("rev-parse", "HEAD")

    assert run(agents, APP).returncode == 0
    assert run(agents).returncode == 1
    refused = run(by_hand, APP)
    assert refused.returncode == 1
    assert "fix: by hand" in refused.stdout and "1 unsigned commit(s)" in refused.stdout


def test_the_hygiene_job_gives_the_check_the_login_github_vouches_for() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    steps = [s for s in workflow["jobs"]["hygiene"]["steps"] if "check_sign_off.py" in str(s.get("run", ""))]
    assert len(steps) == 1, "the sign-off check is gone"
    assert steps[0]["env"]["OPENED_BY"] == "${{ github.event.pull_request.user.login }}"
    assert steps[0]["run"].rstrip().endswith('"$OPENED_BY"')
