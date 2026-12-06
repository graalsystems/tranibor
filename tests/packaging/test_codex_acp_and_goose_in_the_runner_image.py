"""Does the runner image carry the binaries the codex and goose backends launch? (S67-12)

On the dev instance (2026-12-02) a run with backend codex failed with
`codex-acp: No such file or directory` (exit 127) and goose likewise, on image 0.30.1: the lock
pinned both, the Dockerfile installed neither. Building the image is the CI's job; these tests keep
every backend the runner launches either installed and CALLED at build time, or named as not shipped.
"""

from __future__ import annotations

import pathlib
import re

from tranibor_runner.backends import BACKEND_BINARIES, pinned_versions
from tranibor_runner.backends.others import CodexBackend, GooseBackend

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "docker/runner.Dockerfile"
LOCK = ROOT / "packages/runner/src/tranibor_runner/backends/versions.lock"

#: Backends of the runner whose agent the image does not carry (their pin describes a supported backend).
NOT_SHIPPED = {"copilot-cli"}


def _runtime() -> str:
    text = DOCKERFILE.read_text(encoding="utf-8")
    return text[text.index("AS runtime") :]


def _lock() -> dict[str, str]:
    lines = LOCK.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_the_image_installs_codex_acp_at_its_pin_and_calls_it() -> None:
    runtime = _runtime()
    assert '"@zed-industries/codex-acp@$(version codex-acp)"' in runtime
    assert re.fullmatch(r"\d+\.\d+\.\d+", _lock()["codex-acp"])
    assert "# renovate: datasource=npm depName=@zed-industries/codex-acp\ncodex-acp=" in LOCK.read_text()
    assert re.search(r"^\s*timeout 30 codex-acp --help\b", runtime, re.M)
    assert CodexBackend.name == "codex"
    assert BACKEND_BINARIES["codex"] == "codex-acp"


def test_the_image_installs_goose_checked_against_its_digests_and_calls_it() -> None:
    runtime = _runtime()
    lock = _lock()
    assert re.fullmatch(r"\d+\.\d+\.\d+", lock["goose"])
    for arch in ("x86_64", "aarch64"):
        assert re.fullmatch(r"[0-9a-f]{64}", lock[f"goose-sha256-{arch}"]), arch
    assert 'echo "$(version goose-sha256-${arch})  goose.tar.bz2" | sha256sum -c -' in runtime
    assert runtime.index("sha256sum -c -") < runtime.index("tar xjf goose.tar.bz2")
    assert "goose-${arch}-unknown-linux-gnu.tar.bz2" in runtime
    assert re.search(r"^\s*timeout 30 goose acp --help\b", runtime, re.M)
    # goose prints its version after a blank (` 1.9.0`): the check compares the output's last word.
    assert re.search(
        r"goose --version </dev/null \| awk '\{print \$NF\}'\)\" = \"\$\(version goose\)\"", runtime
    )
    # The tarball is bzip2 and the binary links libxcb: both come from the image's packages.
    apt = runtime[runtime.index("apt-get install") :]
    assert re.search(r"\bbzip2\b", apt) and re.search(r"\blibxcb1\b", apt)
    # What the launch plan runs is what the image carries.
    assert GooseBackend.name == "goose" and BACKEND_BINARIES["goose"] == "goose"


def test_every_backend_of_the_runner_is_installed_in_the_image_or_named_as_not_shipped() -> None:
    runtime = _runtime()
    installed = {
        "claude-code": "claude-agent-acp@",
        "codex": "codex-acp@",
        "gemini-cli": "gemini-cli@",
        "goose": "/releases/download/v$(version goose)/",
        "opencode": "opencode-ai@",
    }
    for backend in BACKEND_BINARIES:
        if backend in NOT_SHIPPED:
            assert backend not in installed
            continue
        assert installed.get(backend, "") in runtime and backend in installed, backend
    assert set(pinned_versions()) >= {BACKEND_BINARIES[b] for b in installed}


def test_the_build_leaves_nothing_in_tmp_for_the_runners_user_to_trip_on() -> None:
    """The build's checks ran as root with `HOME=/tmp` and left root-owned, 0755 directories there:
    goose, run by the runner's user with `HOME=/tmp`, panicked on `.local/state` (#2653). `/tmp` is
    emptied after the last step that writes to it, before the image becomes the runner's user, and no
    check uses `/tmp` itself as a home."""
    runtime = _runtime()
    clean = 'RUN find /tmp -mindepth 1 -delete && test -z "$(ls -A /tmp)"'
    assert clean in runtime
    after = runtime[runtime.index(clean) + len(clean) :]
    assert "/tmp" not in after.split("USER 1000")[0], "a step after the clean-up writes to /tmp"
    assert runtime.index(clean) < runtime.index("USER 1000")
    assert not re.search(r"\bHOME=/tmp(\s|$)", runtime), "a build check uses /tmp itself as its home"
