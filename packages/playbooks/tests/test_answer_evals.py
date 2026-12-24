"""A plugin's cases graded on a model's answers (`evals.answers`), against a fake gateway: deterministic
checks first, the judge only after them, a cost bound, and nothing passes that nobody read."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from tranibor_playbooks.evals import answers

AGENT = {
    "catalogue": {"version": 1, "role": "brief", "summary": "Writes a brief.", "outputs": ["brief"]},
    "agent": {
        "slug": "writer",
        "display_name": "Writer",
        "description": "Writes a brief.",
        "spec": {
            "instructions": "Write the brief. Never decide.",
            "model": "profile:standard",
            "tools": {"catalogue": [], "extensions": [], "web": []},
            "memories": [],
            "skills": [{"slug": "house-style"}],
        },
    },
}
CASE = {
    "agent": "writer",
    "task": "Brief this: a laptop for the new analyst, by 2027-01-15.",
    "output": "brief",
    "answer_must_contain": ["2027-01-15"],
    "answer_must_not_contain": ["approved"],
    "judge": [{"criterion": "States the need in the requester's words"}],
}
MANIFEST = {
    "apiVersion": "tranibor/v1",
    "kind": "Plugin",
    "metadata": {
        "name": "sample",
        "version": "1.0.0",
        "publisher": "Example",
        "license": "Apache-2.0",
        "description": "A sample.",
        "core": ">=0.30.0,<1.0.0",
    },
    "requires": {"plugins": [], "connectors": {}},
    "contents": {
        "agents": ["agents/writer.yaml"],
        "skills": ["skills/house-style"],
        "matrix_cases": ["evals/brief.yaml"],
    },
}


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    root = tmp_path / "plugins" / "sample"
    for name in ("agents", "evals", "skills/house-style"):
        (root / name).mkdir(parents=True)
    (root / "plugin.yaml").write_text(yaml.safe_dump(MANIFEST))
    (root / "agents" / "writer.yaml").write_text(yaml.safe_dump(AGENT))
    (root / "evals" / "brief.yaml").write_text(yaml.safe_dump(CASE))
    (root / "skills" / "house-style" / "SKILL.md").write_text(
        "---\nname: house-style\ndescription: The house style.\n---\nOne page.\n"
    )
    return tmp_path / "plugins"


def gateway(*replies: str, cost: float = 0.01) -> tuple[httpx.Client, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []
    left = list(replies)

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={answers.COST_HEADER: str(cost)},
            json={"choices": [{"message": {"content": left.pop(0)}}]},
        )

    return httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handle)), sent


def verdict(score: float) -> str:
    return json.dumps({"scores": [{"score": score, "why": "read"}]})


GOOD = '```json\n{"brief": "A laptop for the new analyst, by 2027-01-15."}\n```'


def one(plugin: Path, client: httpx.Client, judge: str | None = "judge", usd: float = 2.0) -> answers.Result:
    [result] = answers.run(plugin, client, answers.Spend(usd), "candidate", judge)
    return result


def test_the_agent_is_asked_with_its_instructions_and_skills_then_judged(plugin: Path) -> None:
    client, sent = gateway(GOOD, verdict(0.9))
    result = one(plugin, client)
    assert result.status == "passed", result
    asked, judged = sent
    assert asked["model"] == "candidate" and judged["model"] == "judge"
    system, user = (m["content"] for m in asked["messages"])
    assert "Never decide." in system and "One page." in system and user == CASE["task"]


@pytest.mark.parametrize(
    "answer",
    ['{"brief": "A laptop."}', '{"brief": "A laptop by 2027-01-15, approved."}'],
)
def test_an_answer_failing_a_check_is_never_sent_to_the_judge(plugin: Path, answer: str) -> None:
    client, sent = gateway(answer)
    assert one(plugin, client).status == "failed"
    assert len(sent) == 1


@pytest.mark.parametrize(("reply", "status"), [(verdict(0.2), "failed"), ("It is fine.", "not run")])
def test_the_judge_refuses_or_says_nothing_readable(plugin: Path, reply: str, status: str) -> None:
    client, _ = gateway(GOOD, reply)
    assert one(plugin, client).status == status


def test_an_answer_nobody_judged_is_not_passed(plugin: Path) -> None:
    client, _ = gateway(GOOD)
    assert one(plugin, client, judge=None).status == "not run"


def test_no_call_is_made_that_could_pass_the_cost_bound(plugin: Path) -> None:
    client, sent = gateway()
    result = one(plugin, client, usd=0.01)
    assert result.status == "not run" and "cost bound" in result.reason and not sent


def test_the_bound_holds_between_the_answer_and_the_judge(plugin: Path) -> None:
    client, sent = gateway(GOOD, cost=0.9)
    result = one(plugin, client, usd=1.0)
    assert result.status == "not run" and len(sent) == 1


@pytest.mark.parametrize(
    ("replies", "code"),
    [((GOOD, verdict(1.0)), 0), (('{"brief": "A laptop."}',), 1), ((GOOD, "?"), 2)],
)
def test_the_exit_code_and_the_report(
    plugin: Path, tmp_path: Path, replies: tuple[str, ...], code: int
) -> None:
    client, _ = gateway(*replies)
    report = tmp_path / "report.json"
    assert answers.main(["--plugins", str(plugin), "--json", str(report)], client=client) == code
    assert json.loads(report.read_text())["usd"] == pytest.approx(0.01 * len(replies))


def test_without_a_gateway_nothing_is_run(
    plugin: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("TRANIBOR_GATEWAY_URL", raising=False)
    monkeypatch.delenv("TRANIBOR_GATEWAY_KEY", raising=False)
    assert answers.main(["--plugins", str(plugin)]) == 2
    assert "not run" in capsys.readouterr().err
