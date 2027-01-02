"""The agent catalogue is a view over plugins (S43-09, ADR 0093 §6).

The 22 agents, 6 clients, 25 eval cases and the skill `madr-4` left the core for the plugins
of the agents' repository (`choregos-agents`); the core reads them from its offline directory
(`plugins/offline/`, pinned by `plugins.lock`), byte for byte what it shipped before.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from tranibor_core import agent_catalogue as catalogue
from tranibor_core.agent_catalogue import Catalogue, entries, entry, load, offline_directory

ROOT = Path(__file__).resolve().parents[3]
OFFLINE = ROOT / "plugins" / "offline"

#: The plugin of each agent, and the catalogue version its provenance carries (MIGRATION-FROM-CORE.md).
#: Every internal agent moved one version when its plugin declared its five components (S60-04, ADR 0127);
#: a client did not. netops had moved once before, for its tool-scripts default (S57-15); the researcher
#: moved once more in software-delivery 1.1.1, which restored the web its eval E5 reads. The delivery agents
#: moved at their own pace since: the skills and knowledge their instructions use (1.2.0), the named facts
#: (1.4.0), `.tranibor/` only (1.4.2), a specification corrected from its review (1.5.0).
DELIVERY = {
    "architect": 6,
    "ci-fixer": 5,
    "compliance": 4,
    "developer": 6,
    "devops": 5,
    "docs-writer": 5,
    "planner": 5,
    "prod-verifier": 4,
    "qa": 6,
    "release-notes-writer": 3,
    "researcher": 4,
    "review-responder": 5,
    "reviewer": 5,
    "secops": 4,
    "security-reviewer": 5,
    "spec-reviewer": 1,
    "spec-writer": 7,
    "tester": 6,
    "triager": 3,
    "ux-designer": 4,
}
#: requests 1.1.4 moved its two agents twice (catalogue versions 3 and 4: `.tranibor/knowledge/` only).
VERSION_FOUR = {"netops", "brief-writer", "assistant"}
PLUGINS = {
    "ask": 5,
    "software-delivery": 20,
    "netops": 1,
    "authoring": 2,
    "mcp-clients": 6,
    "requests": 2,
    "procurement": 2,
    "procurement-operations": 4,
}
#: The plugin version the offline directory holds, when it is not 1.0.0.
#: authoring 1.1.2, netops 1.2.2 and mcp-clients 1.0.1 are their 1.1.0, 1.2.0 and 1.0.0 republished by the
#: graalsystems source (#2140): the same agents' documents, a new publisher and README (mcp-clients 1.0.2
#: renames the product in its clients' descriptions without moving their version). requests 1.1.4 is the
#: one PP-01 requires (S89-31).
PLUGIN_VERSIONS = {
    "ask": "0.3.21",
    "software-delivery": "1.5.0",
    "netops": "1.2.2",
    "authoring": "1.1.2",
    "requests": "1.1.4",
    "mcp-clients": "1.0.1",
    "procurement": "0.3.0",
    "procurement-operations": "0.3.4",
}
#: Plugins whose agents were born in a plugin, never in the core: each is at its first version (S85).
BORN_IN_A_PLUGIN = {"procurement", "procurement-operations", "ask"}

#: The fingerprints the core's own YAML had at 3156d12e (choregos-agents' MIGRATION-FROM-CORE.md): the
#: plugins carry the same documents, so an installed agent's checksum does not move. They include the
#: core's `_context.md`: S51-04 added its `fields.tracker` section, so every agent that prepends it
#: moved once (an installed one is offered the update); `claude-ai`, a client, prepends none. Every
#: internal agent's document moved once more, on purpose, when it declared its five components (S60-04), and
#: once more with `_context.md` (#909: its `inputs` loop leaves out the spec and the plan it shows above).
#: Those of `software-delivery` are 1.5.0's.
FINGERPRINTS = {
    "architect": "sha256:71f8f1accd1fdb370131e63dd02ba4e9ce03b41a8579c8ae3ccebefe85a6f6d9",
    "developer": "sha256:82e5bfb97c1bcba8fba2ad0cdbc2f0dba1462b383e0e1f969835c576ebd2e18b",
    "netops": "sha256:dcef5b8cfcfc7afd17e886f9f21e8510d1a6ad5448d6212b59cd6cc1c3adaccf",
    "agent-drafter": "sha256:304793e375d083570c741c06ef078ea99c1fd47f66a3193b2638e89f47ca5c1f",
    "claude-ai": "sha256:56cbd162bc57f803e6e162baf922669d6a50a3d205a521a88b69efc2b3113496",
}


def test_the_core_ships_no_agent_yaml_anymore() -> None:
    folder = Path(catalogue.__file__).parent
    assert not list(folder.rglob("*.yaml")), "an agent, client, eval case or skill came back"
    assert (folder / "_context.md").is_file(), "the work item's context stays the core's"


def test_the_offline_directory_of_a_source_tree_is_the_repositorys() -> None:
    assert offline_directory() == OFFLINE


def test_every_agent_comes_from_its_plugin() -> None:
    counted: dict[str, int] = {}
    for found in entries():
        counted[found.plugin] = counted.get(found.plugin, 0) + 1
        assert found.plugin_version == PLUGIN_VERSIONS.get(found.plugin, "1.0.0")
        expected = DELIVERY.get(found.slug, 4 if found.slug in VERSION_FOUR else 2)
        if found.kind != "internal" or found.plugin in BORN_IN_A_PLUGIN:
            expected = 1
        assert found.provenance == f"plugin:{found.plugin}/{found.slug}@{expected}"
    assert counted == PLUGINS


@pytest.mark.parametrize("slug", sorted(FINGERPRINTS))
def test_the_documents_are_the_cores_byte_for_byte(slug: str) -> None:
    found = entry(slug)
    assert found is not None and found.digest == FINGERPRINTS[slug]


def test_the_context_is_prepended_once() -> None:
    context = (Path(catalogue.__file__).parent / "_context.md").read_text(encoding="utf-8")
    instructions = entry("developer").document["spec"]["instructions"]  # type: ignore[union-attr]
    assert instructions.startswith(context) and instructions.count(context) == 1


def test_a_client_keeps_its_client_and_reach() -> None:
    claude = entry("claude-ai")
    assert claude is not None and (claude.client, claude.reach) == ("claude-ai", "cloud")


def test_madr_4_is_the_plugins_with_its_licence() -> None:
    skill = catalogue.catalogue().skills["madr-4"]
    assert skill.provenance == "plugin:software-delivery/madr-4@1.5.0"
    assert {"SKILL.md", "LICENSE", "PROVENANCE.json"} <= set(skill.files)


def test_without_an_offline_directory_the_catalogue_is_empty(tmp_path: Path) -> None:
    assert load(None) == Catalogue()
    assert load(tmp_path / "missing").entries == ()
    assert load(tmp_path).entries == ()


def test_the_environment_names_the_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copy(OFFLINE / "netops-1.2.2.tar.gz", tmp_path)
    monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(tmp_path))
    assert [e.slug for e in entries()] == ["netops"]


def test_an_installed_plugin_replaces_the_offline_one_whole() -> None:
    base = catalogue.catalogue()
    newer = Catalogue(
        (base.entry("netops"),),  # type: ignore[arg-type]
        {},
        (),
        {"software-delivery": "9.9.9"},
    )
    merged = newer.over(base)
    assert merged.entry("developer") is None, "the installed version of the plugin no longer has it"
    assert "madr-4" not in merged.skills
    assert merged.entry("agent-drafter") is not None, "another plugin is untouched"
    assert merged.plugins["software-delivery"] == "9.9.9"
