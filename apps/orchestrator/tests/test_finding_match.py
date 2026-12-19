# SPDX-License-Identifier: Apache-2.0
"""The deterministic match of a finding to an open work item (#3251): what is a key, and what is not."""

from __future__ import annotations

import pytest
from tranibor_orchestrator.activities.finding_match import (
    dependency_keys,
    file_rule_keys,
    finding_keys,
    normalise_title,
    shared_key,
    title_keys,
)


@pytest.mark.parametrize(
    "text",
    [
        "react-router 7.18.4 has two high advisories",
        "react-router@7.18.4",
        "pinned react-router==7.18.4",
        "the router react-router at 7.18.4",
        "react-router version 7.18.4",
        "react-router v7.18.4",
    ],
)
def test_a_dependency_at_a_version_is_one_key_however_it_is_written(text: str) -> None:
    assert dependency_keys(text) == {"dependency:react-router@7.18.4"}


@pytest.mark.parametrize(
    "text", ["version 1.2.3 released", "fixed in 7.18.8 from 7.18.4", "python 3.12 is old", "release 2.0"]
)
def test_a_bare_number_or_a_short_version_is_no_dependency(text: str) -> None:
    assert dependency_keys(text) == frozenset()


def test_a_scoped_package_keeps_its_scope() -> None:
    assert dependency_keys("@remix-run/router@7.18.4") == {"dependency:@remix-run/router@7.18.4"}


def test_a_title_is_compared_without_its_tag_case_or_punctuation() -> None:
    assert normalise_title("[security]  Outdated Router!!") == "outdated router"
    assert title_keys("[docs] Outdated router") == title_keys("outdated ROUTER.")
    assert title_keys("[docs] fix") == frozenset(), "a generic title says nothing"


def test_a_file_and_a_rule_make_a_key_whatever_the_line() -> None:
    one = file_rule_keys("src/a/b.py:42 breaks rule: S101")
    two = file_rule_keys("see src/a/b.py:7 (rule=S101)")
    assert one == two == {"file-rule:src/a/b.py#s101"}
    assert file_rule_keys("src/a/b.py:42 is wrong") == frozenset(), "a file without a rule is no key"


def test_findings_share_a_key_or_they_share_none() -> None:
    ours = finding_keys("react-router 7.18.4 has advisories", "scan one")
    assert shared_key(ours, finding_keys("Update react-router@7.18.4", "scan two")) == (
        "dependency:react-router@7.18.4"
    )
    assert shared_key(ours, finding_keys("react-router 7.18.9 has advisories", "scan one")) is None
