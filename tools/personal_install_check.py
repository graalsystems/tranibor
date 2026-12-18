#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""A personal installation, end to end on Linux, to a finished work item (S89-32).

What the person does, with the CLI they would use and nothing else of the platform:

    tools/personal_install_check.py images      # build the five images the bundle runs (a PR has no release),
                                                # and a runner image with the scripted agent in it
    tools/personal_install_check.py manifest    # name them by digest in the CLI's release manifest
    tools/personal_install_check.py run         # init, up, a request, two approvals, done
    # nightly: `scripted-runner` over the released runner image, then `run --tranibor <the released binary>`;
    # no `images`, no `manifest`: the release's own digests

`run` drives `tranibor local` as a subprocess (`init`, `up`, `runner login claude`, `open`) and then the
console's REST API as the owner, signed in by an owner ticket on the loopback door:

1. `init` and `up` write the data directory and start the bundle, then enrol and start the runner. A scripted
   ACP agent stands in for the vendor's adapter: `claude-agent-acp` in the runner image the runner starts its
   runs in (the vendor's CLI of a run is that adapter and nothing else, ADR 0264 §4). `tranibor local up`
   writes `runs.mode: docker`, so a run's stage and its agent are containers of that image
   (`ghcr.io/…/tranibor-runner:<version>`): `images` and `scripted-runner` build it under that very tag,
   and `docker run` takes a local tag without pulling it. An adapter on the host's `PATH` is never started
   (#3011).
2. A fake subscription token (the shape of a Claude one, no account behind it) is handed to the runner on
   standard input, as `runner login claude` takes it.
3. The owner's ticket opens the console; the work item is filed in the owner's personal space, the workflow
   the starter seeds (`personal-request`): the brief is written by the agent, the one person approves it
   alone, the deliverable is written, the person accepts it, the item is `done`.
4. Held at the end: every run of the item was placed on the owner's runner (`outpost:`) on the subscription;
   each approval was recorded for the owner (their email) with the sole member's mark; the item is done; the
   fake token is in no `docker inspect` of the platform's containers. That is the only place the token is
   searched for here (not logs, rows or the object store): the proof of invariant 1 is S89-33's.

Not here: a real vendor CLI, a real subscription, a model. The check proves the plumbing from the owner's
ticket to a finished item, on images built from this tree (or on the published release).

Standard library only, apart from the two names it reads from this repository (`tranibor_core.publishing`
for the images' names, `tranibor_api.services.personal_spaces` for the space's slug). Exit code 0 when
everything held, 1 otherwise, with the step that failed.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FAKE_AGENT = ROOT / "packages" / "runner" / "tests" / "fixtures" / "fake_agent.py"
MANIFEST = ROOT / "packages" / "cli" / "src" / "tranibor_cli" / "local" / "release-images.json"
COMPOSE_PROJECT = "tranibor-personal"
SESSION_COOKIE = "tranibor_session"

#: The images the bundle runs from this repository, by component: the Dockerfile and its target. They are
#: the ones `ci.yml`'s `images` job builds (a test holds the two together) and `x-release-env` names.
IMAGES: dict[str, tuple[str, str | None]] = {
    "api": ("docker/api.Dockerfile", "api"),
    "orchestrator": ("docker/api.Dockerfile", "worker"),
    "web": ("docker/web.Dockerfile", None),
    "outpost": ("docker/outpost.Dockerfile", None),
    "relay": ("docker/relay.Dockerfile", None),
}

#: The runner image the check's runs start in, built from this tree: the cluster tests' runner (the runner's
#: venv, its entrypoint and its user, without the agent toolchain that takes half an hour to build), which
#: `scripted_runner_argv` then overlays with the scripted agent. Not in the manifest: the outpost names the
#: runner image by its tag (`runhost_docker.default_image`), never by digest.
RUNNER_DOCKERFILE = "tests/cluster/assets/runner.Dockerfile"
#: Where the scripted agent sits in that image; the runner's `python3` runs it (standard library only).
SCRIPTED_AGENT_DIR = "/opt/scripted-agent"

#: A Claude subscription token as the vendor writes one, and nothing behind it. The runner refuses anything
#: that is not a whole token of this shape (`tranibor-outpost personal login`), so the check cannot use a
#: word that merely looks fake.
FAKE_SUBSCRIPTION = "sk-ant-oat01-" + hashlib.sha256(b"personal-install-check").hexdigest() * 2

#: What the scripted agent writes, for both agent steps of `personal-request` (an output no step declares is
#: tolerated by the contract): the brief carries its acceptance criteria and the deliverable its check
#: against them, the two phrases the workflow's gates look for.
BRIEF = "## Brief\n\nTwo lines for the offsite.\n\n### Acceptance criteria\n\n- the dates are named\n"
DELIVERABLE = "## Deliverable\n\nA two-day plan.\n\n### Acceptance check\n\n- the dates are named: yes\n"
SCENARIO: dict[str, Any] = {
    "turns": [
        {
            "messages": ["I wrote what was asked."],
            "result": {
                "schema": "tranibor/StageResult/v1",
                "status": "done",
                "summary": "written by the scripted agent",
                "outputs": {
                    "size": "S",
                    "risk": "low",
                    "spec_markdown": BRIEF,
                    "deliverable_markdown": DELIVERABLE,
                },
            },
        }
    ]
}


class CheckError(Exception):
    """The step that did not hold, said in one message."""


def step(name: str) -> None:
    print(f"· {name}", flush=True)


# ───────────────────────────── the images, and the manifest that names them ─────────────────────────────


def image_ref(component: str, version: str) -> str:
    from tranibor_core.publishing import PUBLISHING

    return f"{PUBLISHING.image_name(component)}:{version}"


def build_argv(component: str, version: str, *, outpost_dir: Path | None = None) -> list[str]:
    """`docker build` of one image, under the name and tag the bundle's compose file reads.

    `outpost_dir`: the runner's binaries and their manifest (`tools/cli_binary/release.py --kind outpost`),
    which the API image serves at `/downloads/outpost/` (its `outpost` build context, S89-26b). The desktop
    app's end-to-end test (S89-49) hands the stack its own sidecar this way."""
    dockerfile, target = IMAGES[component]
    argv = ["docker", "build", "-f", dockerfile, "-t", image_ref(component, version)]
    if target:
        argv += ["--target", target]
    if outpost_dir is not None and dockerfile == "docker/api.Dockerfile":
        argv += ["--build-context", f"outpost={outpost_dir}"]
    return [*argv, "."]


DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def runner_build_argv(version: str) -> list[str]:
    """`docker build` of the runner image from this tree, under the tag the outpost starts its runs in."""
    return ["docker", "build", "-f", RUNNER_DOCKERFILE, "-t", image_ref("runner", version), "."]


def scripted_runner_dockerfile(base: str) -> str:
    """A layer over `base` whose `claude-agent-acp` (and the `claude-code-acp` a stage may still name) is the
    scripted agent. World-readable and executable: the agent's own container runs it as another uid, on a
    read-only root (ADR 0146). Back to the runner's user, the way `base` ends."""
    return (
        f"FROM {base}\n"
        "USER 0\n"
        f"COPY fake_agent.py claude-agent-acp {SCRIPTED_AGENT_DIR}/\n"
        f"RUN chmod 0755 {SCRIPTED_AGENT_DIR} {SCRIPTED_AGENT_DIR}/claude-agent-acp"
        f" && chmod 0644 {SCRIPTED_AGENT_DIR}/fake_agent.py"
        f" && ln -sf {SCRIPTED_AGENT_DIR}/claude-agent-acp /usr/local/bin/claude-agent-acp"
        f" && ln -sf {SCRIPTED_AGENT_DIR}/claude-agent-acp /usr/local/bin/claude-code-acp\n"
        "USER 1000\n"
    )


def scripted_runner_context(directory: Path, base: str, scenario: Mapping[str, Any] = SCENARIO) -> Path:
    """The build context of the scripted layer: its Dockerfile, the fake agent, and the `claude-agent-acp`
    that runs it scripted by `scenario`."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "Dockerfile").write_text(scripted_runner_dockerfile(base), encoding="utf-8")
    (directory / "fake_agent.py").write_bytes(FAKE_AGENT.read_bytes())
    agent_script(directory, "python3", f"{SCRIPTED_AGENT_DIR}/fake_agent.py", scenario)
    return directory


def scripted_runner_argv(version: str, context: Path) -> list[str]:
    """The scripted layer, tagged as the runner image it overlays: the runs start in it."""
    return ["docker", "build", "-t", image_ref("runner", version), str(context)]


def build_scripted_runner(version: str, context: Path) -> None:
    step("the scripted agent, in the runner image the runs start in")
    scripted_runner_context(context, image_ref("runner", version))
    if subprocess.run(scripted_runner_argv(version, context), check=False).returncode:  # noqa: S603
        raise CheckError("the scripted runner image did not build")


def manifest_for(version: str, digest_of: Callable[[str], str]) -> dict[str, Any]:
    """The CLI's `release-images.json`: the digest of each image, as the engine reports it for the image
    just built. The engine must keep the image's manifest digest (Docker's containerd image store does): an
    image id is not one and compose would try to pull it."""
    images: dict[str, str] = {}
    for component in IMAGES:
        digest = digest_of(image_ref(component, version)).strip()
        if not DIGEST.fullmatch(digest):
            raise CheckError(f"the engine names no manifest digest for the {component} image: {digest!r}")
        images[component] = digest
    return {"version": version, "images": images}


def engine_digest(reference: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed argv, `docker` from PATH
        ["docker", "image", "inspect", "-f", "{{.Descriptor.digest}}", reference],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise CheckError(f"docker cannot inspect {reference}: {done.stderr.strip()}")
    return done.stdout


# ───────────────────────────── the scripted agent ─────────────────────────────


def agent_script(directory: Path, python: str, agent: str, scenario: Mapping[str, Any] = SCENARIO) -> Path:
    """`claude-agent-acp` in `directory`: `python` running the fake ACP agent at `agent`, scripted by
    `scenario`. It is what the backend's launch plan runs for a run on the subscription."""
    directory.mkdir(parents=True, exist_ok=True)
    command = ["env", f"FAKE_AGENT_SCRIPT={json.dumps(scenario)}", python, agent]
    shim = directory / "claude-agent-acp"
    shim.write_text(f"#!/bin/sh\nexec {shlex.join(command)}\n", encoding="utf-8")
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return shim


def agent_shim(directory: Path, scenario: Mapping[str, Any] = SCENARIO) -> Path:
    """The scripted `claude-agent-acp` on this machine, with this interpreter: for a runner whose runs start
    on the host (`native` mode), and for this module's own tests of the protocol."""
    return agent_script(directory, sys.executable, str(FAKE_AGENT), scenario)


# ───────────────────────────── the console, as the owner ─────────────────────────────


class Console:
    """The loopback door, the owner's session cookie kept by hand (it is `Secure`, the door http)."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.cookie: str | None = None
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.cookie:
            headers["Cookie"] = f"{SESSION_COOKIE}={self.cookie}"
        request = urllib.request.Request(  # noqa: S310 - the http URL of the loopback door
            self.base_url + path,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
            headers=headers,
        )
        try:
            with self.opener.open(request, timeout=30) as response:
                raw, status, answered = response.read(), response.status, response.headers
        except urllib.error.HTTPError as error:
            raw, status, answered = error.read(), error.code, error.headers
        except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
            raise CheckError(f"{method} {path}: the door did not answer ({type(error).__name__})") from None
        for header in answered.get_all("Set-Cookie") or []:
            name, _, rest = header.partition("=")
            if name == SESSION_COOKIE:
                self.cookie = rest.split(";", 1)[0] or None
        try:
            return status, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, raw.decode(errors="replace")

    def get(self, path: str) -> tuple[int, Any]:
        return self.request("GET", path)

    def post(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
        return self.request("POST", path, body or {})


def sign_in(console: Console, ticket: str) -> dict[str, Any]:
    """Exchange the owner's ticket for a session: the person, as `/me` says them."""
    console.cookie = None
    status, _ = console.post("/api/v1/auth/owner", {"ticket": ticket})
    if status != 204 or not console.cookie:
        raise CheckError(f"the loopback door refused the owner's ticket ({status})")
    status, me = console.get("/api/v1/me")
    if status != 200 or not isinstance(me, dict) or not me.get("id"):
        raise CheckError(f"/api/v1/me answered {status} after the owner's ticket: {me}")
    return me


def personal_space(me: Mapping[str, Any]) -> str:
    """`org:slug` of the owner's personal space: the reserved slug of their id, in their one organisation."""
    from tranibor_api.services.personal_spaces import personal_slug

    orgs = {m["org"] for m in me.get("memberships") or [] if isinstance(m, dict) and m.get("org")}
    if len(orgs) != 1:
        raise CheckError(
            f"the owner is a member of {len(orgs)} organisations, a personal installation has one"
        )
    return f"{next(iter(orgs))}:{personal_slug(str(me['id']))}"


Clock = Callable[[], float]
Sleep = Callable[[float], None]


def wait_for_state(
    console: Console, item_id: str, states: set[str], timeout_s: float, *, clock: Clock, sleep: Sleep
) -> dict[str, Any]:
    """The work item once its state is one of `states`; the failure names the state it stopped in."""
    deadline = clock() + timeout_s
    item: dict[str, Any] = {}
    while True:
        status, body = console.get(f"/api/v1/work-items/{item_id}")
        if status == 200 and isinstance(body, dict):
            item = body
            if item.get("state") in states:
                return item
            if item.get("state") in {"needs_human", "abandoned"}:
                raise CheckError(f"the work item went to `{item.get('state')}`, expected {sorted(states)}")
        if clock() >= deadline:
            raise CheckError(
                f"the work item is `{item.get('state')}` after {timeout_s:.0f} s, expected {sorted(states)}"
            )
        sleep(2)


def check_runs(console: Console, item_id: str) -> int:
    """Every run of the item was placed on the owner's own runner, on their subscription. Their number."""
    status, page = console.get(f"/api/v1/work-items/{item_id}/runs")
    runs = [r for r in (page or {}).get("items", []) if isinstance(r, dict)] if isinstance(page, dict) else []
    if status != 200 or not runs:
        raise CheckError(f"the item's runs answered {status} with {len(runs)} runs")
    for run in runs:
        where, credential = str(run.get("executed_at") or ""), run.get("credential")
        if not where.startswith("outpost:") or credential != "subscription":
            raise CheckError(
                f"run {run.get('id')} was placed at {where or 'nowhere'} on {credential}, not on the owner's "
                "runner and subscription"
            )
    return len(runs)


def decide(console: Console, ticket: Callable[[], str], item_id: str, me: Mapping[str, Any]) -> None:
    """The one person approves, freshly signed in (a sole member's decision needs a recent sign-in), and the
    decision is recorded for them, marked as a sole member's."""
    sign_in(console, ticket())
    status, body = console.post(f"/api/v1/work-items/{item_id}/decisions", {"kind": "approve"})
    if status != 202:
        raise CheckError(f"the owner's approval answered {status}: {body}")
    body = body if isinstance(body, dict) else {}
    # The API records the decider by email (`HumanRequest.decided_by`), and a missing field is a failure.
    owner = me.get("email")
    if not owner or body.get("decided_by") != owner:
        raise CheckError(
            f"the approval was recorded for {body.get('decided_by')!r}, not recorded for the owner"
        )
    # The mark of a sole member's decision (`personal_installation.decided_alone`): the one person met alone
    # what the workflow asked of a group.
    decision = body.get("decision")
    if not isinstance(decision, dict) or decision.get("sole_member") is not True:
        raise CheckError(
            "the approval carries no sole member mark: the one person did not decide alone as this "
            f"installation's only member ({decision!r})"
        )


def drive(
    console: Console,
    ticket: Callable[[], str],
    *,
    stage_timeout: float = 300.0,
    clock: Clock = time.monotonic,
    sleep: Sleep = time.sleep,
) -> list[str]:
    """The owner's request, to its end. The lines of what held; `CheckError` for what did not."""
    held: list[str] = []
    step("the owner's ticket opens the console")
    me = sign_in(console, ticket())
    project = personal_space(me)
    held.append(f"signed in as the owner, space {project}")

    step("filing a request in the personal space")
    status, item = console.post(
        f"/api/v1/projects/{project}/work-items",
        {"title": "Plan the team offsite", "body": "Two days, twelve people, near Lyon, in May."},
    )
    if status != 201 or not isinstance(item, dict):
        raise CheckError(f"filing the request answered {status}: {item}")
    held.append(f"{item.get('tracker_key')} filed in `{item.get('state')}`")

    step("the brief, written by the agent on the owner's runner")
    wait_for_state(console, item["id"], {"awaiting_brief_approval"}, stage_timeout, clock=clock, sleep=sleep)
    held.append(f"the brief awaits approval after {check_runs(console, item['id'])} run(s) on the runner")

    step("the owner approves the brief, alone")
    decide(console, ticket, item["id"], me)
    wait_for_state(console, item["id"], {"awaiting_acceptance"}, stage_timeout, clock=clock, sleep=sleep)
    held.append(f"the deliverable awaits acceptance after {check_runs(console, item['id'])} run(s)")

    step("the owner accepts the deliverable, alone")
    decide(console, ticket, item["id"], me)
    wait_for_state(console, item["id"], {"done"}, stage_timeout, clock=clock, sleep=sleep)
    held.append("the item is `done`")
    return held


# ───────────────────────────── the stack, by the CLI ─────────────────────────────


def holders_of(secret: str, inspected: str) -> bool:
    """Whether `docker inspect`'s JSON holds the token, clear or in the forms a JSON or a URL writes it."""
    forms = {secret, json.dumps(secret)[1:-1], urllib.parse.quote(secret, safe="")}
    return any(form in inspected for form in forms)


def platform_inspect(project: str = COMPOSE_PROJECT) -> str:
    ids = subprocess.run(  # noqa: S603 - fixed argv
        ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    if not ids:
        raise CheckError(f"no container of the compose project {project}: nothing to inspect")
    done = subprocess.run(["docker", "inspect", *ids], capture_output=True, text=True, check=False)  # noqa: S603, S607
    if done.returncode != 0:
        raise CheckError(f"docker inspect failed: {done.stderr.strip()}")
    return done.stdout


def cli(
    tranibor: Sequence[str],
    data_dir: Path,
    *args: str,
    env: Mapping[str, str] | None = None,
    stdin: str | None = None,
    timeout: float = 900.0,
) -> subprocess.CompletedProcess[str]:
    """`tranibor local <args> --data-dir <dir>`, as a person types it."""
    return subprocess.run(  # noqa: S603 - the CLI under test, an argument list
        [*tranibor, "local", *args, "--data-dir", str(data_dir)],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        env=dict(env) if env else None,
        timeout=timeout,
    )


def must(done: subprocess.CompletedProcess[str], what: str) -> subprocess.CompletedProcess[str]:
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip()[-800:]
        raise CheckError(f"{what} exited {done.returncode}: {tail}")
    return done


def ticket_from(tranibor: Sequence[str], data_dir: Path) -> str:
    """A fresh owner ticket, as `tranibor local open --print-url` prints it: the URL's fragment."""
    url = must(cli(tranibor, data_dir, "open", "--print-url"), "`local open --print-url`").stdout.strip()
    ticket = urllib.parse.urlsplit(url).fragment
    if not ticket:
        raise CheckError("`local open --print-url` printed no ticket")
    return ticket


def port_of(data_dir: Path) -> int:
    return int(json.loads((data_dir / "local.json").read_text(encoding="utf-8"))["loopback_port"])


def run_check(args: argparse.Namespace) -> int:
    tranibor = shlex.split(args.tranibor)
    data_dir = Path(args.data_dir).resolve()
    env = dict(os.environ)
    env.pop("TRANIBOR_VERSION", None)

    step("tranibor local init")
    must(cli(tranibor, data_dir, "init", "--email", args.email, "--port", str(args.port)), "`local init`")
    step("tranibor local up (the stack, then the runner)")
    done = cli(tranibor, data_dir, "up", env=env, timeout=1500)
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip()[-800:]
        if "serves no runner manifest" in tail:
            raise CheckError(
                "the stack is healthy but serves no runner manifest: the API serves nothing at "
                f"/downloads/outpost/ yet (S89-26b). {tail}"
            )
        raise CheckError(f"`local up` exited {done.returncode}: {tail}")
    step("a fake subscription, on standard input")
    must(
        cli(tranibor, data_dir, "runner", "login", "claude", stdin=FAKE_SUBSCRIPTION + "\n", env=env),
        "`runner login`",
    )

    console = Console(f"http://127.0.0.1:{port_of(data_dir)}")
    held = drive(console, lambda: ticket_from(tranibor, data_dir), stage_timeout=args.stage_timeout)

    step("the fake token in the platform's containers")
    if holders_of(FAKE_SUBSCRIPTION, platform_inspect()):
        raise CheckError("the fake subscription token is in the `docker inspect` of a platform container")
    held.append("the fake subscription token is in no `docker inspect` of the stack")
    for line in held:
        print(f"  {line}")
    print("✓ the personal installation works, to a finished work item")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    version = commands.add_parser("images", help="build the bundle's five images from this tree")
    version.add_argument("--version", required=True)
    version.add_argument(
        "--outpost-dir",
        type=Path,
        help="a directory of runner binaries and their manifest, for the API image to serve (S89-49)",
    )
    scripted = commands.add_parser(
        "scripted-runner", help="overlay the runner image of a release with the scripted agent"
    )
    scripted.add_argument("--version", required=True)
    manifest = commands.add_parser("manifest", help="write the CLI's release manifest from the built images")
    manifest.add_argument("--version", required=True)
    manifest.add_argument("--output", default=str(MANIFEST))
    run = commands.add_parser("run", help="init, up, a request to done, with the CLI")
    run.add_argument("--data-dir", required=True)
    run.add_argument(
        "--tranibor", default="tranibor", help="the CLI, as a command line (default: %(default)s)"
    )
    run.add_argument("--email", default="owner@personal.invalid")
    run.add_argument("--port", type=int, default=8700)
    run.add_argument("--stage-timeout", type=float, default=300.0, help="seconds for each wait")
    args = parser.parse_args(argv)
    try:
        if args.command == "images":
            for component in IMAGES:
                step(f"building the {component} image")
                argv_build = build_argv(component, args.version, outpost_dir=args.outpost_dir)
                if subprocess.run(argv_build, cwd=ROOT, check=False).returncode:  # noqa: S603
                    raise CheckError(f"the {component} image did not build")
            step("building the runner image the runs start in")
            if subprocess.run(runner_build_argv(args.version), cwd=ROOT, check=False).returncode:  # noqa: S603
                raise CheckError("the runner image did not build")
            with tempfile.TemporaryDirectory() as context:
                build_scripted_runner(args.version, Path(context))
            return 0
        if args.command == "scripted-runner":
            with tempfile.TemporaryDirectory() as context:
                build_scripted_runner(args.version, Path(context))
            return 0
        if args.command == "manifest":
            Path(args.output).write_text(
                json.dumps(manifest_for(args.version, engine_digest), indent=2) + "\n", encoding="utf-8"
            )
            return 0
        return run_check(args)
    except CheckError as error:
        print(f"✗ {error}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
