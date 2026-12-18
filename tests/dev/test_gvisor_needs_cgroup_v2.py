"""`dev/scripts/gvisor.sh kind` refuses a kind node under cgroup v1, before installing anything (#905).

On WSL2 with cgroup v1 every pod under the `gvisor` RuntimeClass failed to start (`cannot set up cgroup for
root`; runsc's `ignore-cgroups` moves the failure to the shim) and `tests/cluster/test_hosted_gvisor.py` only
said so after waiting 300 s. The script now reads each runners node's cgroup filesystem first and names the
host setting that fixes it. Run against scripted `kind`, `kubectl` and `docker`: no cluster, no download.
"""

from __future__ import annotations

import os
import pathlib
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "dev" / "scripts" / "gvisor.sh"

FAKE = """#!/usr/bin/env bash
echo "$(basename "$0") $*" >>"$FAKE_CALLS"
case "$(basename "$0") $*" in
  "kubectl "*"get nodes"*) echo runners-1 ;;
  "docker exec runners-1 stat -fc %T /sys/fs/cgroup") echo "$FAKE_CGROUP" ;;
esac
exit 0
"""


def _run(tmp_path: pathlib.Path, cgroup: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("kind", "kubectl", "docker"):
        (bin_dir / name).write_text(FAKE)
        (bin_dir / name).chmod(0o755)
    cache = tmp_path / "cache"
    cache.mkdir()
    # Not the release: a cgroup v2 node goes on to the pinned checksum, which refuses this file.
    (cache / "gvisor.tar.bz2").write_bytes(b"not the release")
    calls = tmp_path / "calls.log"
    calls.touch()
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GVISOR_CACHE": str(cache),
        "FAKE_CALLS": str(calls),
        "FAKE_CGROUP": cgroup,
    }
    done = subprocess.run(
        ["bash", str(SCRIPT), "kind"], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    return done, calls.read_text().splitlines()


def test_a_cgroup_v1_node_is_refused_with_the_fix_before_anything_is_installed(
    tmp_path: pathlib.Path,
) -> None:
    done, calls = _run(tmp_path, "tmpfs")
    assert done.returncode == 1
    assert "runners-1 runs under cgroup v1" in done.stderr and "cgroup_no_v1=all" in done.stderr
    assert not [c for c in calls if c.startswith("docker cp") or " apply -f " in c]


def test_a_cgroup_v2_node_goes_on_to_the_install(tmp_path: pathlib.Path) -> None:
    done, _ = _run(tmp_path, "cgroup2fs")
    assert "cgroup v1" not in done.stderr
    assert "does not match the pinned sha512" in done.stderr
