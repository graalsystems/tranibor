"""What the `tranibor local` suites share: a fake `docker` and a fake `cosign` on the PATH (ADR 0243 §2).

The fake `docker` appends one JSON line per call to a log (its arguments and its whole environment) and
answers what the commands read: `compose version --short`, `version`, and `compose … ps` from a file the test
writes. Nothing is started anywhere. The fake `cosign` names a digest derived from the image it is asked to
verify, or fails. The PATH holds nothing else, so the machine's own docker and cosign are never reached.
"""

from __future__ import annotations

import json
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from tranibor_cli.local import bundle

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (ROOT / "packages/contracts/schemas/local-status.schema.json").read_text(encoding="utf-8")
)

DOCKER = """#!{python}
import hashlib, json, os, sys
argv = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({{"program": "docker", "argv": argv, "env": dict(os.environ)}}) + "\\n")
values = {{"-f", "--env-file", "--profile"}}
verb, i = None, 1 if argv[:1] == ["compose"] else 0
while i < len(argv):
    if argv[i] in values:
        i += 2
        continue
    if not argv[i].startswith("-"):
        verb = argv[i]
        break
    i += 1
if argv[:2] == ["compose", "version"]:
    code = int(os.environ.get("FAKE_COMPOSE_FAILS", "0"))
    print(os.environ.get("FAKE_COMPOSE_VERSION", "2.40.3") if not code else "", end="")
    sys.exit(code)
if argv[:1] == ["version"]:
    name = "Podman Engine" if os.environ.get("FAKE_ENGINE") == "podman" else "Engine"
    print(json.dumps({{"Server": {{"Components": [{{"Name": name}}]}}}}))
    sys.exit(0)
if verb == "ps":
    if os.environ.get("FAKE_PS_FAILS"):
        print("daemon timeout", file=sys.stderr)
        sys.exit(1)
    print(open(os.environ["FAKE_PS"]).read(), end="")
if verb == "run" and os.environ.get("FAKE_RUN"):
    # `compose run relay-agent agent pair|forget`: what the agent prints, from a file the test writes.
    # `FAKE_RUN.<n>` (and `.<n>.code`) answers the n-th run instead, when it exists.
    counter = os.environ["FAKE_LOG"] + ".runs"
    n = (int(open(counter).read()) if os.path.exists(counter) else 0) + 1
    open(counter, "w").write(str(n))
    path, code = os.environ["FAKE_RUN"], os.environ.get("FAKE_RUN_CODE", "0")
    if os.path.exists(f"{{path}}.{{n}}"):
        path = f"{{path}}.{{n}}"
        code = open(path + ".code").read() if os.path.exists(path + ".code") else "0"
    sys.stdout.write(open(path).read())
    sys.stdout.flush()
    sys.exit(int(code))
if verb == "config" and "--services" in argv:
    print(os.environ.get("FAKE_SERVICES", ""))
    sys.exit(0)
if verb == "volume" and os.environ.get("FAKE_NO_VOLUME"):
    sys.exit(1)
if verb == "exec" and os.environ.get("FAKE_EXEC_FAILS"):
    print("pg_dump: error: connection refused", file=sys.stderr)
    sys.exit(1)
sys.exit(int(os.environ.get("FAKE_UP_CODE", "0")) if verb == "up" else 0)
"""

COSIGN = """#!{python}
import hashlib, json, os, sys
argv = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({{"program": "cosign", "argv": argv}}) + "\\n")
if os.environ.get("FAKE_COSIGN_FAILS"):
    print("no matching signatures", file=sys.stderr)
    sys.exit(1)
digest = "sha256:" + hashlib.sha256(argv[1].encode()).hexdigest()
payloads = [digest] + (["sha256:" + "cd" * 32] if os.environ.get("FAKE_COSIGN_TWO") else [])
print(json.dumps([{{"critical": {{"image": {{"docker-manifest-digest": d}}}}}} for d in payloads]))
"""


def digest_of(image: str) -> str:
    """What the fake cosign names for `image` (name and tag, as `cosign verify` is given them)."""
    import hashlib

    return "sha256:" + hashlib.sha256(image.encode()).hexdigest()


@dataclass
class Fakes:
    bin: Path
    log: Path
    ps: Path

    def calls(self, program: str | None = None) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        rows = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [r for r in rows if program in (None, r["program"])]

    def compose_verbs(self, verb: str) -> list[dict[str, Any]]:
        return [
            c
            for c in self.calls("docker")
            if verb in c["argv"] and c["argv"][:1] == ["compose"] and c["argv"][1:2] != ["version"]
        ]

    def services(self, **states: dict[str, Any]) -> None:
        """What `compose ps` answers: every always-on service healthy, with `name=` overrides."""
        rows = []
        for name, profiles in bundle.service_profiles().items():
            if profiles:
                continue
            one_shot = name in bundle.one_shot_services()
            row = {"Service": name, "State": "exited" if one_shot else "running", "Health": "", "ExitCode": 0}
            if not one_shot and name in {"postgres", "api", "web", "edge"}:
                row["Health"] = "healthy"
            row.update(states.get(name, {}))
            rows.append(row)
        self.ps.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, docker: bool = True, cosign: bool = True
) -> Fakes:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    for name, template, wanted in (("docker", DOCKER, docker), ("cosign", COSIGN, cosign)):
        if wanted:
            path = bin_dir / name
            path.write_text(template.format(python=sys.executable), encoding="utf-8")
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
    fakes = Fakes(bin=bin_dir, log=tmp_path / "calls.jsonl", ps=tmp_path / "ps.json")
    fakes.services()
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("FAKE_LOG", str(fakes.log))
    monkeypatch.setenv("FAKE_PS", str(fakes.ps))
    monkeypatch.setenv("FAKE_SERVICES", " ".join(bundle.service_profiles()))
    return fakes


def valid(document: dict[str, Any]) -> None:
    """The document is what `local-status.schema.json` describes (formats checked)."""
    jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.FormatChecker()).validate(document)
