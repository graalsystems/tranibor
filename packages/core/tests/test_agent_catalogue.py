"""The agent catalogue shipped with the platform (ADR 0040, S21-16), and its former names (S45-05)."""

from __future__ import annotations

import importlib

import pytest
import yaml
from tranibor_core.agent_catalogue import catalogue_skills, entries, entry, skill_files
from tranibor_core.dsl import TEMPLATES_DIR
from tranibor_core.instructions import render_instructions

INTERNAL = [e for e in entries() if e.kind == "internal"]

#: Recorded on main before the rename (S45-05): the digest of an entry is what an organisation's
#: installed copy is compared with, so no rename may move one (ADR 0098 §4).
RECORDED_DIGESTS = {
    # The house assistant, born in plugins/ask (S63-50): its agent document as the plugin carries it.
    # Moved by S63-103 (its prompt names propose_project, propose_workflow_copy and list_workflows) and by
    # S63-94 (its "Words the person reads" section) and by S63-117 (its instructions say how to use the MCP
    # sources an administrator opens to Ask, each read as the person; #2959) and by #2974 (its example source
    # no longer names an operator) and by S63-121 (its instructions say a source's write tool proposes a
    # card the person confirms) and by the fix of live finding 2026-12-09 (its instructions say how to cite a
    # search result and that a page the discussion may not open was never tried) and by the fix of live
    # finding 2026-12-12 (a restricted read closes the web even when the tools are still offered) and by
    # S95-03 (its "Documents you write" section: `write_artifact` and `edit_artifact`, ADR 0295 §5) and by
    # S63-145 (it reads a project's code before it proposes a change to it, ADR 0300) and by S97-08 (its
    # "Files made by a script" section: the `make` task, ADR 0309 §5) and by S97-10 (its "An application, not
    # an artifact" section: `propose_application`, and when not to, ADR 0309 §8) and by #909 (the core's
    # `_context.md` shows the spec and the plan under their own headings) and by S102-07 (its "A repeated
    # piece of work between sources" section: a recipe names the reads the discussion called, ADR 0334 §6)
    # and by S102-17 (a tool is revised by edits with a summary, ADR 0341 §2) and by S102-16 (a script writes
    # `out/figures.json`, and an explanation quotes the run's trace, ADR 0341 §1), and by S63-149 (a recipe's
    # form is one JSON Schema object, and a refused proposal is corrected, never stripped of its tools), and
    # by S63-83 (its cards name `propose_work_item_comment`, a comment on a work item, open or ended), and
    # by S63-182 (it reads the platform's own documentation, searched in English whatever the language), and
    # by S63-179 (its "A question outside work" section: who can help, and what stays work).
    "ask": "sha256:17349d72d23cb7030d018debec3850080d5137ecd329e5db77bf64e9bd1689dd",
    # The research task's four agents, born in plugins/ask 0.2.0 (S63-76, ADR 0239).
    "research-offline-gatherer": "sha256:37a187d7e54a6df93f6ef9cc2293619bb2a219fa3683c67009d4d7671940e748",
    "research-planner": "sha256:831404bfc741928e9bcd701b6cc54106481a1a10b6a22f4ce15214cbd2677a84",
    "research-web-gatherer": "sha256:7d2704788376fed9b14ea583561cc055c7984027cfbeb7edaf72a6515aaf4a6d",
    "research-writer": "sha256:58343e821ac675bfdbe3aa5677ec1a5159c19a1216e0689ed64a2aa8ce56f5de",
    # Every document moved once, on purpose: the plugins' versions that declare the five components
    # (S60-04, ADR 0127) — software-delivery 1.1.1, netops 1.2.0, authoring 1.1.0, requests 1.1.0. Sixteen
    # delivery agents moved once more in software-delivery 1.2.0 (the skills and knowledge their
    # instructions use, offline from 1.3.0, S83-04o): an installed one is offered the update.
    # The agents of procurement 0.3.0 and procurement-operations 0.3.4 (S85, ADR 0202) were born there.
    # requests 1.1.4 (S89-31, the floor PP-01 asks) moved its two agents twice: `.tranibor/knowledge/` beside
    # the former name's knowledge folder (1.1.3), then the new name only (1.1.4).
    # Every internal agent moved once more with the core's `_context.md` (#909): its `inputs` loop leaves out
    # the spec and the plan, shown under their own headings, so a step that declares them reads them once.
    # The delivery agents moved with software-delivery 1.5.0, offline instead of 1.3.0: `spec-reviewer` was
    # born there.
    "agent-drafter": "sha256:304793e375d083570c741c06ef078ea99c1fd47f66a3193b2638e89f47ca5c1f",
    "architect": "sha256:71f8f1accd1fdb370131e63dd02ba4e9ce03b41a8579c8ae3ccebefe85a6f6d9",
    "assistant": "sha256:b096cdff1907ca2f452e4a82f74918d721f21906088d338b066661a6eec76085",
    "brief-writer": "sha256:449733b5043b0f19ba36fff68200e05ec88158cb2fd1fa3df24144c0554644bc",
    "chatgpt": "sha256:c8381ed40acbc2888c3c4bf12ebcd9e6a49bf3edab1f7d7c070c685b7ba90af3",
    "ci-fixer": "sha256:7eb2ec197576708acffe20fb956f715f414d34846a8f0aeeb28be8f8af64fbd5",
    "claude-ai": "sha256:56cbd162bc57f803e6e162baf922669d6a50a3d205a521a88b69efc2b3113496",
    "claude-code": "sha256:9b26f873b0cea50cd208f055512bea877f3743addce82438d7c0d590321f836f",
    "claude-desktop": "sha256:39de108874699603fad6781e387cff032c6502304e3df228f11baaca217bdd89",
    "compliance": "sha256:25c37520c6d56f5492dc82722ab210177b0d1348ce241bc5a3b552863d55dabb",
    "copilot-vscode": "sha256:5d43fcb4c391dba5250bc056ddb8df3ab03ad735ffb6c610ffac1bf64422172a",
    "cursor": "sha256:105c9636b27da7f6df85564bfe58719db587d4f0ac20281939b10e1c914eef94",
    "developer": "sha256:82e5bfb97c1bcba8fba2ad0cdbc2f0dba1462b383e0e1f969835c576ebd2e18b",
    "devops": "sha256:3455ae68c3ac36cba938af05bb82f1f933ff435eeae67853cd084430c4654e31",
    "docs-writer": "sha256:8d8ef865ba485c7b396cdf535054e289fc6d78c06ddbbbcefb31e21cecf410b8",
    "knowledge-distiller": "sha256:9cf079ef1513712940983b71f2c4e08f5cfa5adbd7ee006d65a91101c13c3a96",
    "netops": "sha256:dcef5b8cfcfc7afd17e886f9f21e8510d1a6ad5448d6212b59cd6cc1c3adaccf",
    "offer-reader": "sha256:f27f73b76e1d978aa64a1abaa9e9de9859652625fb11624b3baaf117636ed9a0",
    "planner": "sha256:6379630a3a4e90f8b60453ca16529d40ca9f8c96c1613f44c0971aab61e20ca1",
    "prod-verifier": "sha256:25be415d804607127084237c22b2de77cb7001ae6a357fd728f5b2cd6b68d99e",
    "purchasing-desk": "sha256:57e3c941464f017309afae2f4708dc208aac294d685164a3f707b7d0a34f48ee",
    "qa": "sha256:b6a1b90ac2a655d6a8145ac53f0eb2d993d2eef6219a9c6411a2e6b71505b2f6",
    "release-notes-writer": "sha256:547a17878fd490d25406338f4414a139c07afab925e3800fe0475ae2b5b4dacb",
    "renewal-analyst": "sha256:dbb7c93c29f710a522698a815768378f03a8dfbcf7a5f0c34f2dc970f9f9c1b4",
    "request-qualifier": "sha256:de21496bf60d28bf7687f229da7bf9953d5eb77f2f963303c744d2c11754a492",
    "researcher": "sha256:8353423b97eef8cf76c3ffd46efb89f4c9f418e5cd107725858591f548f0c411",
    "review-responder": "sha256:925f63713992bde8c3f0ac1e16d0bedcd648dd53e1fa3e6521f89d8737728d45",
    "reviewer": "sha256:bc363dfe6a52268dbeffa4fca2363363f83b758e1f03ca6ea78054b1666175ea",
    "secops": "sha256:1158035412ad4a6ea8af0995aed859d3f1a09674c92b9447b44da6f1f3e21168",
    "security-reviewer": "sha256:5c04a4d49011f924668f0d981eacb6adb798982ffe2ffcbd1b59c05c63869aaf",
    "sourcing-analyst": "sha256:321497cd59b4d5eb5324d926bfac7b52d3a6bae1b5ef76fa25fec32b1b3f2a59",
    "spec-reviewer": "sha256:36d43ebdf41a65964cec9447442ace729f47da82b59ea1cf5fbfb90f97bcb38e",
    "spec-writer": "sha256:815df46e50d7905eab6a9e70df91d1dc846548331d1a1468a1018ea8c576e540",
    "supplier-file-checker": "sha256:f1496afc16eb806edef5db9406175ffa84cdc41bedd40ae50d07a4de552d4376",
    "tester": "sha256:1f798a61a2162ac7058537b9219eeb7f422209ae9f25da21dce70790d3248878",
    "triager": "sha256:1e89de91c801a1ab275bc7a399efd73d3a21c4771e90c2eb1250c72efb545903",
    "ux-designer": "sha256:828109e31b1d8c511228a928efe9901d4af54eaf43afaddc8f5506a1b9b6bdf4",
}


def _workflow_inputs() -> set[str]:
    """Every input the shipped workflows declare: an agent must render with each of them."""
    names: set[str] = set()
    for path in TEMPLATES_DIR.glob("*.yaml"):
        for transition in yaml.safe_load(path.read_text(encoding="utf-8"))["transitions"]:
            names.update(transition.get("inputs") or [])
    return names | {"human_feedback", "test_report", "review_markdown", "security_review_markdown",
                    "research_markdown", "adr_path", "spec_markdown"}  # fmt: skip


@pytest.mark.parametrize("agent", INTERNAL, ids=lambda e: e.slug)
def test_every_catalogue_agent_renders_without_error(agent) -> None:  # type: ignore[no-untyped-def]
    """With the sample variables, without inputs, then with all of them: `StrictUndefined` refuses a
    name the template would read without `.get` — the agent would die at its first run."""
    instructions = agent.document["spec"]["instructions"]
    empty = render_instructions(instructions)
    full = render_instructions(instructions, inputs=dict.fromkeys(_workflow_inputs(), "x"))
    assert "## Work item" in empty and "DEMO-1" in empty
    assert len(full) >= len(empty)


def test_the_ticket_context_precedes_an_internal_agents_instructions() -> None:
    rendered = render_instructions(
        entry("developer").document["spec"]["instructions"],  # type: ignore[union-attr]
        ticket={"key": "SBX-12", "title": "Fix rounding", "body": "Totals are off by one cent."},
        spec="Given an invoice",
        allowed_paths=["src/orders/**"],
        inputs={"test_report": "2 tests fail", "human_feedback": ""},
    )
    assert rendered.index("**SBX-12** — Fix rounding") < rendered.index("You implement the work item")
    assert "## Approved specification\nGiven an invoice" in rendered
    assert "- `src/orders/**`" in rendered
    assert "## Input: test_report\n2 tests fail" in rendered
    assert "Input: human_feedback" not in rendered, "an empty input is not shown"


def test_no_catalogue_agent_fixes_a_runtime() -> None:
    """The runtime comes from the deployment: an agent that required `claude-code` would not run on a
    deployment that only serves opencode (S20-11). The model is the version's to name since ADR 0127
    (a tier or a model; `tests/conformance/test_shipped_agents_are_complete.py` says which agents do)."""
    for agent in entries():
        spec = agent.document["spec"]
        assert "backend" not in spec, agent.slug
        # A prompt agent (ADR 0080) names the platform's own loop, which every deployment serves: it
        # fixes no sandbox, and may set that loop's own terms (Ask's output limit, S63-157). Any other
        # runtime is the deployment's to choose.
        assert "runtime" not in spec or spec["runtime"].get("kind") == "prompt", agent.slug


def test_every_role_of_the_package_has_its_agent_in_the_catalogue() -> None:
    playbooks = pytest.importorskip("tranibor_playbooks")
    roles = {e.role for e in INTERNAL}
    expected = set(playbooks.KNOWN_ROLES)
    assert expected <= roles, expected - roles


def test_the_skills_an_agent_names_are_in_the_catalogue() -> None:
    known = set(catalogue_skills())
    for agent in entries():
        assert set(agent.skills) <= known, (agent.slug, agent.skills)
    assert skill_files("madr-4")["SKILL.md"].startswith("---\nname: madr-4\n")


def test_an_external_client_says_where_it_calls_from_and_has_no_instructions_nor_model() -> None:
    external = [e for e in entries() if e.kind == "external"]
    assert {e.client for e in external} == {
        "claude-code",
        "claude-desktop",
        "cursor",
        "vscode",
        "chatgpt",
        "claude-ai",
    }
    assert {e.slug for e in external if e.reach == "cloud"} == {"chatgpt", "claude-ai"}
    assert all(not e.document["spec"] for e in external)


def test_the_digest_changes_when_the_text_changes() -> None:
    from dataclasses import replace

    agent = entry("triager")
    assert agent is not None
    other = replace(agent, document={**agent.document, "description": "x"})
    assert other.digest != agent.digest


def test_the_architect_checks_its_number_before_accepting() -> None:
    """#287: sent back by `adr_number_free`, the architect restarts from acceptance; that is where it
    rereads the default branch's numbers and renumbers its own if it is taken."""
    architect = entry("architect")
    assert architect is not None
    instructions = architect.document["spec"]["instructions"]
    accept = render_instructions(instructions, inputs={"adr_path": "docs/adr/0007-queue.md"})
    assert "docs/adr/0007-queue.md" in accept
    assert "adr_number_free" in accept and "git ls-tree" in accept
    assert "highest number on the default branch plus one" in accept


def test_every_entry_has_one_to_ten_valid_tags() -> None:
    import re

    for proposal in entries():
        assert 1 <= len(proposal.tags) <= 10, proposal.slug
        assert len(set(proposal.tags)) == len(proposal.tags), proposal.slug
        assert all(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", tag) for tag in proposal.tags), proposal.slug


def test_the_architect_is_tagged_madr_architecture_design() -> None:
    found = entry("architect")
    assert found is not None
    assert found.tags == ("madr", "architecture", "design")


# ───────────────────────── S45-05: the rename moved nothing, the former names work ─────────────────────────


def test_digests_did_not_move() -> None:
    assert {e.slug: e.digest for e in entries()} == RECORDED_DIGESTS


def test_the_context_file_has_its_new_name() -> None:
    from tranibor_core.agent_catalogue import FOLDER

    assert (FOLDER / "_context.md").is_file()
    assert not (FOLDER / "_contexte.md").exists()  # lang: fr-ok


def test_former_package_is_gone() -> None:
    """`tranibor_core.catalogue_d_agents` was removed in 0.24.0 (S45-49)."""
    with pytest.raises(ImportError):
        importlib.import_module("tranibor_core.catalogue_d_agents")  # lang: fr-ok - removed, asserted gone
    with pytest.raises(ImportError):
        importlib.import_module("tranibor_core.catalogue_d_agents.evals")  # lang: fr-ok - asserted gone


@pytest.mark.parametrize(
    "former",
    [
        "EntreeDuCatalogue",  # lang: fr-ok - removed, asserted gone
        "DOSSIER",  # lang: fr-ok - removed, asserted gone
        "entrees",  # lang: fr-ok - removed, asserted gone
        "entree",  # lang: fr-ok - removed, asserted gone
        "skills_du_catalogue",  # lang: fr-ok - removed, asserted gone
        "fichiers_de_la_skill",  # lang: fr-ok - removed, asserted gone
    ],
)
def test_former_names_are_gone(former: str) -> None:
    from tranibor_core import agent_catalogue

    assert not hasattr(agent_catalogue, former)
