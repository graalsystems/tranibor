# SPDX-License-Identifier: Apache-2.0
"""When a finding is the same as one the project already has open (#3251).

Four work items were opened within an hour for one dependency advisory, because each security review filed
it again and nothing compared a finding to the project's open work items by what it is about: the
bag-of-words distance of `embed` is the fuzzy test, and two agents word a finding differently. This is the
deterministic one, conservative on purpose: **two findings of the same type are the same when they share
one of three keys**, each a statement an agent cannot word two ways.

1. `title`: the same title once lowercased, stripped of its `[type]` tag and of punctuation.
2. `dependency`: the same dependency at the same exact version (`name 7.18.4`, `name@7.18.4`,
   `name==7.18.4`, `name at 7.18.4`, three numeric parts), in the title or the evidence.
3. `file-rule`: the same file and the same rule, the file written `path/to/file.ext:LINE` (any line) and
   the rule `rule: ID` (or `rule=ID`, `check: ID`) in the evidence.

A key shared is a match; no key shared is none, whatever the words. The candidates are the project's OPEN
work items (not closed): the items filed from a finding are read by all three keys, any other open item by
its title alone. Pure functions, no I/O."""

from __future__ import annotations

import re

#: A title shorter than this (once normalised) is too generic to say two findings are the same.
MIN_TITLE_CHARS = 12
_TAG = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")
_NOT_ALNUM = re.compile(r"[^0-9a-z]+")
_STOP_NAMES = frozenset(
    {
        "version",
        "v",
        "at",
        "in",
        "to",
        "from",
        "than",
        "since",
        "is",
        "was",
        "and",
        "or",
        "of",
        "on",
        "fixed",
        "a",
        "has",
        "have",
        "with",
        "for",
        "the",
        "then",
        "using",
        "uses",
        "use",
        "upgrade",
        "update",
        "bump",
        "release",
        "released",
        "requires",
        "pinned",
        "patched",
        "node",
        "python",
    }
)
#: `name` then a separator then a three-part version: `lodash@4.17.21`, `lodash==4.17.21`, `lodash 4.17.21`,
#: `lodash at 4.17.21`, `lodash version 4.17.21`, `@scope/pkg v1.2.3`.
_DEPENDENCY = re.compile(
    r"(?<![\w@/.-])(?P<name>@?[a-z][a-z0-9_.-]*(?:/[a-z0-9_.-]+)?)"
    r"(?:\s*@\s*|\s*==\s*|\s*=\s*|\s*:\s*|\s+(?:at|version)\s+v?|\s+v?)"
    r"(?P<version>\d+\.\d+\.\d+)(?![\d.]*\d)",
    re.IGNORECASE,
)
_FILE = re.compile(r"(?<![\w/.-])(?P<path>[\w./-]*[\w-]\.[A-Za-z0-9]{1,8}):\d+")
_RULE = re.compile(r"\b(?:rule|check)\s*[:=]\s*[`'\"]?(?P<rule>[\w.-]+[\w])", re.IGNORECASE)


def normalise_title(title: str) -> str:
    """A title as the `title` key compares it: lowercase, no `[type]` tag, words joined by one space."""
    return _NOT_ALNUM.sub(" ", _TAG.sub("", title).lower()).strip()


def title_keys(title: str) -> frozenset[str]:
    """The `title` key of a title; none when it is too short to say anything."""
    normal = normalise_title(title)
    return frozenset({f"title:{normal}"}) if len(normal) >= MIN_TITLE_CHARS else frozenset()


def dependency_keys(text: str) -> frozenset[str]:
    """Every `dependency:<name>@<version>` the text states."""
    found = set()
    for match in _DEPENDENCY.finditer(text):
        name = match["name"].lower().rstrip(".-")
        if name in _STOP_NAMES or len(name) < 2:
            continue
        found.add(f"dependency:{name}@{match['version']}")
    return frozenset(found)


def file_rule_keys(text: str) -> frozenset[str]:
    """Every `file-rule:<file>#<rule>` the text states: each file it names with each rule it names."""
    files = {match["path"] for match in _FILE.finditer(text)}
    rules = {match["rule"].lower() for match in _RULE.finditer(text)}
    return frozenset(f"file-rule:{path}#{rule}" for path in files for rule in rules)


def finding_keys(title: str, evidence: str) -> frozenset[str]:
    """All the keys of a finding: its title, and what its title and evidence state."""
    text = f"{title}\n{evidence}"
    return title_keys(title) | dependency_keys(text) | file_rule_keys(text)


def shared_key(ours: frozenset[str], theirs: frozenset[str]) -> str | None:
    """The first key two findings share, in a stable order; `None` when they share none."""
    common = sorted(ours & theirs)
    return common[0] if common else None


def describe(key: str) -> str:
    """The key in words, for the comment on the existing work item."""
    kind, _, value = key.partition(":")
    if kind == "dependency":
        return f"the same dependency at the same version ({value.replace('@', ' ')})"
    if kind == "file-rule":
        path, _, rule = value.partition("#")
        return f"the same file and rule (`{path}`, `{rule}`)"
    return "the same title"


__all__ = [
    "MIN_TITLE_CHARS",
    "dependency_keys",
    "describe",
    "file_rule_keys",
    "finding_keys",
    "normalise_title",
    "shared_key",
    "title_keys",
]
