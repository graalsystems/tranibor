# SPDX-License-Identifier: Apache-2.0
"""A scripted `docker` executable for the tests of a person's runner: what it was given, and the containers,
volumes and networks it pretends to hold. A real Docker is the last test of `test_runhost_docker.py`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from tranibor_contracts.env import LEGACY_PREFIX
from tranibor_outpost.runhost_docker import SECRET_VARIABLES

#: The run token under its former name, which the executor also gives a runner of the previous release.
LEGACY_RUN_TOKEN = f"{LEGACY_PREFIX}RUN_TOKEN"
#: The names the scripted `docker` reports from its own environment, beside its arguments.
WATCHED = ("TRANIBOR_RUN_TOKEN", LEGACY_RUN_TOKEN, "CLAUDE_CODE_OAUTH_TOKEN")
#: Every variable whose value is a secret, under either name.
SECRETS = SECRET_VARIABLES | {LEGACY_RUN_TOKEN}
#: The runs network of the scripted Docker: internal, as the personal installation's is.
NETWORK = "tranibor_runs"

FAKE_DOCKER = """#!{python}
import json, os, sys, time
LOG, STATE = {log!r}, {state!r}
args = sys.argv[1:]
seen = {{n: os.environ.get(n) for n in {watched!r}}}
lock_free = None
if args[:1] == ["rm"] and os.environ.get("FAKE_DOCKER_PROBE_LOCK"):
    import fcntl  # whether a daemon starting now could take the journal's lock
    probe = os.open(os.environ["FAKE_DOCKER_PROBE_LOCK"], os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_free = True
    except BlockingIOError:
        lock_free = False
    os.close(probe)
with open(LOG, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": args, "pid": os.getpid(), "env": seen, "lock_free": lock_free}}) + "\\n")
verb = args[0] if args else ""
if verb == "run" and os.environ.get("FAKE_DOCKER_RUN_SLEEP"):
    time.sleep(float(os.environ["FAKE_DOCKER_RUN_SLEEP"]))  # a first pull, longer than it is given
try:
    with open(STATE, encoding="utf-8") as f:
        world = json.load(f)
except FileNotFoundError:
    world = {{}}
containers = world.setdefault("containers", {{}})
volumes = world.setdefault("volumes", [])
networks = world.setdefault("networks", {{}})
code = 0
if os.environ.get("FAKE_DOCKER_DOWN") and verb in ("inspect", "network", "ps", "rm"):
    sys.stderr.write("Cannot connect to the Docker daemon at unix:///var/run/docker.sock\\n")
    sys.exit(1)
if verb == "inspect" and args[1:2] == ["--format"]:  # `index .Config.Labels "<key>"`: one label's value
    c = containers.get(args[-1])
    key = args[2].split('"')[1]
    if c is None:
        sys.stderr.write("error: no such object: " + args[-1] + "\\n")
        code = 1
    else:
        print(c["Labels"].get(key, ""))
elif verb == "inspect":
    found = []
    for name in args[1:]:
        if name in containers:
            c = containers[name]
            found.append({{"Name": "/" + name, "Args": c["Args"], "State": c["State"],
                          "Config": {{"Env": c["Env"], "Labels": c["Labels"]}}}})
        else:
            sys.stderr.write("error: no such object: " + name + "\\n")
            code = 1
    print(json.dumps(found))
elif verb == "network" and args[1] == "inspect":
    name = args[-1]
    if name not in networks:
        sys.stderr.write("Error response from daemon: network " + name + " not found\\n")
        code = 1
    print(json.dumps([{{"Name": name, "Internal": networks[name]}}] if name in networks else []))
elif verb == "run":
    name = args[args.index("--name") + 1]
    env, labels, rest = [], {{}}, args[1:]
    for flag, value in zip(rest, rest[1:]):
        if flag == "--env":
            env.append(value if "=" in value else value + "=" + os.environ.get(value, ""))
        elif flag == "--label":
            key, _, val = value.partition("=")
            labels[key] = val
    containers[name] = {{"State": {{"Status": "running", "Running": True, "ExitCode": 0}}, "Env": env,
                        "Labels": labels, "Args": rest}}
    print("0123456789ab")
elif verb == "rm":
    if os.environ.get("FAKE_DOCKER_RM_FAILS"):
        sys.stderr.write("Error response from daemon: could not kill the container\\n")
        sys.exit(1)
    for name in args[1:]:
        containers.pop(name, None)
elif verb == "stop":  # SIGTERM, then SIGKILL after `--time`: what the container's process makes of it
    if not os.environ.get("FAKE_DOCKER_STOP_KEEPS_RUNNING"):
        for name in args[1:]:
            if name in containers:
                containers[name]["State"] = {{"Status": "exited", "Running": False,
                                              "ExitCode": int(os.environ.get("FAKE_DOCKER_STOP_EXIT", "0"))}}
elif verb == "ps":
    wanted = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "--filter"]
    names = []
    for name, c in reversed(list(containers.items())):
        keep = True
        for filter in wanted:
            kind, _, value = filter.partition("=")
            if kind == "label" and value not in c["Labels"]:
                keep = False
            if kind == "status" and c["State"]["Status"] != value:
                keep = False
        if keep:
            names.append(name)
    print("\\n".join(names))
elif verb == "volume" and args[1] == "create":
    if args[-1] not in volumes:
        volumes.append(args[-1])
elif verb == "volume" and args[1] == "rm":
    for name in args[2:]:
        if name in volumes:
            volumes.remove(name)
with open(STATE, "w", encoding="utf-8") as f:
    json.dump(world, f)
sys.exit(code)
"""


class Docker:
    """A scripted `docker` executable: what it was given, and the containers, volumes and networks it
    pretends to hold."""

    def __init__(self, root: Path) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.log, self.state = root / "calls.jsonl", root / "world.json"
        self.path = root / "docker"
        self.path.write_text(
            FAKE_DOCKER.format(
                python=sys.executable, log=str(self.log), state=str(self.state), watched=WATCHED
            ),
            encoding="utf-8",
        )
        self.path.chmod(0o755)
        self.network(NETWORK, internal=True)

    def calls(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def runs(self) -> list[dict[str, Any]]:
        return [call for call in self.calls() if call["argv"][0] == "run"]

    def argvs(self, *verb: str) -> list[list[str]]:
        return [call["argv"] for call in self.calls() if call["argv"][: len(verb)] == list(verb)]

    def world(self) -> dict[str, Any]:
        if not self.state.exists():
            return {"containers": {}, "volumes": [], "networks": {}}
        world: dict[str, Any] = json.loads(self.state.read_text(encoding="utf-8"))
        return world

    def containers(self) -> dict[str, Any]:
        containers: dict[str, Any] = self.world().get("containers", {})
        return containers

    def _write(self, world: dict[str, Any]) -> None:
        self.state.write_text(json.dumps(world), encoding="utf-8")

    def set(self, name: str, **state: Any) -> None:
        """What the container's `State` says now: `Status="exited", Running=False, ExitCode=3`."""
        world = self.world()
        world["containers"][name]["State"] = state
        self._write(world)

    def network(self, name: str, *, internal: bool) -> None:
        world = self.world()
        world.setdefault("networks", {})[name] = internal
        self._write(world)

    def forget_network(self, name: str) -> None:
        world = self.world()
        world.setdefault("networks", {}).pop(name, None)
        self._write(world)

    def holding_a_secret(self) -> list[str]:
        """The containers whose configuration still holds a secret's value."""
        return [
            name
            for name, container in self.containers().items()
            if any(entry.split("=", 1)[0] in SECRETS and entry.split("=", 1)[1] for entry in container["Env"])
        ]
