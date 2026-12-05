"""The native `tranibor-outpost` binary, the daemon plus the runner (S89-26), without building one.

A person's runner (ADR 0262) is installed on a machine that may have no Python: `tranibor local up` fetches
it at the stack's version (ADR 0243 §3). This second build target makes it, for Linux and macOS only, and
what it carries is the daemon and the runner it starts in native mode (ADR 0262 §10) and nothing of the
server: the build walks the import closure before Nuitka runs, lazy imports included, and stops when it
would pull in the API, the orchestrator, SQLAlchemy or Temporal; Nuitka's report is read again after.

What is tested here without a compiler: the four file names and Windows pointed to WSL2; the walk, on a
package written for the purpose and on the daemon and the runner themselves; the build stopping before
Nuitka on a leak; the entry point handing a command to the daemon or to the runner; the smoke test's
`doctor --json` against the real daemon; and the binary staying unsigned until BLOCKERS S62-07.
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import textwrap
from collections.abc import Callable

import pytest

from tools.cli_binary import build, outpost_entry, smoke

ROOT = pathlib.Path(__file__).resolve().parents[2]
SERVER_AND_STORES = {"tranibor_api", "tranibor_orchestrator", "sqlalchemy", "temporalio"}
FILES = {
    ("linux", "x86_64"): "tranibor-outpost-linux-x86_64",
    ("linux", "arm64"): "tranibor-outpost-linux-arm64",
    ("macos", "arm64"): "tranibor-outpost-macos-arm64",
    ("macos", "x86_64"): "tranibor-outpost-macos-x86_64",
}


# ───────────────────────────── the target ─────────────────────────────


def test_the_outpost_target_names_four_files_for_linux_and_macos() -> None:
    target = build.BUILD_TARGETS["outpost"]
    assert target is build.OUTPOST and target.program == "tranibor-outpost"
    assert target.files == FILES
    for (os_name, arch), name in FILES.items():
        assert build.file_name(os_name, arch, build.OUTPOST) == name
    # The CLI's five names, a contract of S62-08, are untouched.
    assert build.BUILD_TARGETS["cli"] is build.CLI and build.CLI.files == build.TARGETS
    assert not set(FILES.values()) & set(build.TARGETS.values())


def test_windows_is_pointed_to_wsl2() -> None:
    with pytest.raises(SystemExit) as refused:
        build.file_name("windows", "x86_64", build.OUTPOST)
    said = str(refused.value.code)
    assert "WSL2" in said and "tranibor-outpost-linux-x86_64" in said
    assert "starts no runner" in said, "`tranibor local up` does not start a container runner on Windows"


def _never(what: str) -> Callable[..., object]:
    def called(*args: object, **kwargs: object) -> object:
        raise AssertionError(f"{what} was made")

    return called


def test_the_outpost_build_on_windows_exits_with_the_wsl2_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build, "host_target", lambda: ("windows", "x86_64"))
    monkeypatch.setattr(build, "prepare_environment", _never("an environment"))
    monkeypatch.setattr(sys, "argv", ["build.py", "--target", "outpost"])
    with pytest.raises(SystemExit) as refused:
        build.main()
    assert "WSL2" in str(refused.value.code)


def test_the_daemon_and_the_runner_are_what_goes_in() -> None:
    target = build.OUTPOST
    assert target.packages == (
        "packages/contracts",
        "packages/core",
        "packages/adapters",
        "packages/tools-mcp",
        "packages/outpost",
        "packages/runner",
    )
    assert set(target.exported) == {"tranibor-outpost", "tranibor-runner"}
    assert target.roots == ("tranibor_outpost.cli", "tranibor_runner.cli")
    assert target.entry == build.HERE / "outpost_entry.py"
    assert target.version_file == ROOT / "packages" / "outpost" / "pyproject.toml"
    for package in target.packages:
        assert (ROOT / package / "pyproject.toml").is_file(), package


def test_the_server_and_its_stores_are_refused_and_never_hidden() -> None:
    """A forbidden module left out with `--nofollow-import-to` would be a hole the walk does not see: the
    binary would fail on it at run time instead of the build failing on it."""
    target = build.OUTPOST
    assert set(target.forbidden) >= SERVER_AND_STORES
    hidden = [m for m in target.forbidden if build.is_left_out(m, target.left_out)]
    assert not hidden, f"forbidden modules the build would hide instead of refusing: {hidden}"
    command = build.nuitka_command(
        pathlib.Path("python"), pathlib.Path("/w"), FILES[("linux", "x86_64")], "1.2.3", target
    )
    assert not [arg for arg in command if any(arg.endswith(f"={m}") for m in SERVER_AND_STORES)]
    assert command[-1] == str(target.entry)
    assert "--mode=onefile" in command
    for data in ("tranibor_contracts", "tranibor_core", "tranibor_runner", "jsonschema_specifications"):
        assert f"--include-package-data={data}" in command
    assert "--include-distribution-metadata=tranibor-outpost" in command
    spec = next(arg for arg in command if arg.startswith("--onefile-tempdir-spec="))
    assert spec.startswith("--onefile-tempdir-spec={CACHE_DIR}/tranibor/outpost-1.2.3-")


# ───────────────────────────── the import closure ─────────────────────────────


def _tree(root: pathlib.Path, files: dict[str, str]) -> pathlib.Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


LEAKY = {
    "daemon/__init__.py": "from . import loop\n",
    "daemon/loop.py": """\
        from typing import TYPE_CHECKING

        if TYPE_CHECKING:
            import temporalio  # a type only: never imported, never followed

        def later():
            from daemon.stores import open_store  # lazy, and followed all the same
            return open_store
        """,
    "daemon/stores.py": "def open_store():\n    import sqlalchemy\n    return sqlalchemy\n",
    "sqlalchemy/__init__.py": "",
    "temporalio/__init__.py": "",
}


def test_the_walk_follows_a_lazy_import_to_a_forbidden_module(tmp_path: pathlib.Path) -> None:
    path = [str(_tree(tmp_path, LEAKY))]
    closure = build.import_closure(["daemon"], path)
    assert {"daemon", "daemon.loop", "daemon.stores", "sqlalchemy"} <= set(closure.modules)
    assert "temporalio" not in closure.modules, "an import under TYPE_CHECKING is not followed"
    assert closure.forbidden(SERVER_AND_STORES) == ["sqlalchemy <- daemon.stores <- daemon.loop <- daemon"]


def test_the_check_stops_the_build_and_names_the_chain(tmp_path: pathlib.Path) -> None:
    path = [str(_tree(tmp_path, LEAKY))]
    target = build.OUTPOST.with_roots(("daemon",))
    with pytest.raises(SystemExit) as stopped:
        build.check_closure(target, path)
    said = str(stopped.value.code)
    assert "tranibor-outpost" in said and "sqlalchemy <- daemon.stores <- daemon.loop <- daemon" in said
    # Nothing forbidden reachable: the closure is returned.
    (tmp_path / "daemon" / "stores.py").write_text("def open_store():\n    return None\n", encoding="utf-8")
    assert "daemon.stores" in build.check_closure(target, path).modules
    # An environment without the entry point's modules proves nothing: refused too.
    with pytest.raises(SystemExit, match="does not hold elsewhere"):
        build.check_closure(build.OUTPOST.with_roots(("daemon", "elsewhere")), path)


def test_a_forbidden_module_is_reported_where_it_enters_and_not_walked(tmp_path: pathlib.Path) -> None:
    files = {
        "daemon/__init__.py": "from temporalio.client import Client\n",
        "temporalio/__init__.py": "import temporalio.worker\n",
        "temporalio/client.py": "import outside\n",
        "temporalio/worker.py": "",
        "outside.py": "",
    }
    path = [str(_tree(tmp_path, files))]
    closure = build.import_closure(["daemon"], path, stop_at=SERVER_AND_STORES)
    assert "outside" not in closure.modules and "temporalio.worker" not in closure.modules
    assert closure.forbidden(SERVER_AND_STORES) == [
        "temporalio <- daemon",
        "temporalio.client <- daemon",
    ]


def test_a_forbidden_module_that_is_not_installed_is_not_pulled_in(tmp_path: pathlib.Path) -> None:
    """A lazy import of a module the build's environment does not hold cannot go in the binary: the walk
    says so, and the check lets it be (it would raise only if that function were ever called)."""
    files = {k: v for k, v in LEAKY.items() if not k.startswith("sqlalchemy")}
    path = [str(_tree(tmp_path, files))]
    closure = build.import_closure(["daemon"], path)
    assert closure.forbidden(SERVER_AND_STORES) == []
    assert closure.missing["sqlalchemy"] == "daemon.stores"
    build.check_closure(build.OUTPOST.with_roots(("daemon",)), path)


def test_the_build_checks_the_closure_before_nuitka_runs(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = [str(_tree(tmp_path / "site", LEAKY))]
    ran: list[list[str]] = []
    monkeypatch.setattr(build, "host_target", lambda: ("linux", "x86_64"))
    monkeypatch.setattr(build, "prepare_environment", lambda work, python, target: tmp_path / "python")
    monkeypatch.setattr(build, "environment_path", lambda python: path)
    monkeypatch.setattr(build, "_run", lambda command, **kwargs: ran.append(command))
    monkeypatch.setattr(build, "ROOT", tmp_path)
    with pytest.raises(SystemExit, match=r"sqlalchemy <- daemon\.stores"):
        build.build(tmp_path / "out", "3.12", build.OUTPOST.with_roots(("daemon",)))
    assert ran == [], "Nuitka ran on a closure that pulls in a forbidden module"


def _build_with_report(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, report: str) -> pathlib.Path:
    """`build.build` for the outpost with the Nuitka run replaced by one that writes `report` as its
    compilation report and a file as its binary: what the build then says of that report is the test."""
    name = FILES[("linux", "x86_64")]

    def nuitka(command: list[str], **kwargs: object) -> None:
        work = pathlib.Path(str(kwargs["cwd"]))
        (work / "report.xml").write_text(report, encoding="utf-8")
        (work / "nuitka").mkdir(exist_ok=True)
        (work / "nuitka" / name).write_bytes(b"binary")

    monkeypatch.setattr(build, "host_target", lambda: ("linux", "x86_64"))
    monkeypatch.setattr(build, "prepare_environment", lambda work, python, target: tmp_path / "python")
    monkeypatch.setattr(build, "environment_path", lambda python: [])
    monkeypatch.setattr(build, "check_closure", lambda target, path: build.Closure(modules={}, missing={}))
    monkeypatch.setattr(build, "nuitka_command", lambda *args, **kwargs: ["nuitka"])
    monkeypatch.setattr(build, "_run", nuitka)
    monkeypatch.setattr(build, "ROOT", tmp_path)
    return build.build(tmp_path / "out", "3.12", build.OUTPOST)


def _report(modules: tuple[str, ...], metadata: tuple[str, ...]) -> str:
    body = "".join(f'<module name="{name}"/>' for name in modules)
    body += "".join(f'<included_metadata name="{name}"/>' for name in metadata)
    return f"<nuitka-compilation-report>{body}</nuitka-compilation-report>"


def test_the_build_refuses_a_report_that_shows_the_server_in_the_binary(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _report(("tranibor_outpost.cli", "sqlalchemy.orm"), build.OUTPOST.metadata)
    with pytest.raises(SystemExit, match=r"must not carry.*sqlalchemy\.orm"):
        _build_with_report(tmp_path, monkeypatch, report)
    assert not (tmp_path / "out").exists(), "a binary that carries the server was still delivered"


def test_the_build_refuses_a_report_without_the_metadata_the_binary_reads(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _report(
        ("tranibor_outpost.cli",), tuple(m for m in build.OUTPOST.metadata if m != "tranibor-outpost")
    )
    with pytest.raises(SystemExit, match=r"lacks the distribution metadata.*tranibor-outpost"):
        _build_with_report(tmp_path, monkeypatch, report)
    assert not (tmp_path / "out").exists()


def test_the_build_delivers_a_report_that_is_clean_and_complete(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    report = _report(("tranibor_outpost.cli", "tranibor_runner.cli"), build.OUTPOST.metadata)
    built = _build_with_report(tmp_path, monkeypatch, report)
    assert built == tmp_path / "out" / FILES[("linux", "x86_64")] and built.read_bytes() == b"binary"


def test_the_outpost_s_requirements_refuse_the_server_s_distributions(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The export is what the binary is built from: a pinned `sqlalchemy` there stops the build before
    anything is installed."""
    ran: list[list[str]] = []
    monkeypatch.setattr(build, "_uv", lambda: "uv")
    monkeypatch.setattr(build, "_run", lambda command, **kwargs: ran.append(command))
    monkeypatch.setattr(build, "export_requirements", lambda target: "httpx==0.28.1\nSQLAlchemy==2.0.40\n")
    with pytest.raises(SystemExit, match=r"must not.*SQLAlchemy"):
        build.prepare_environment(tmp_path, "3.12", build.OUTPOST)
    assert not [c for c in ran if "install" in c], "dependencies were installed after the refusal"
    # The same export is clean for a target that does not forbid it.
    monkeypatch.setattr(build, "export_requirements", lambda target: "httpx==0.28.1\n")
    build.prepare_environment(tmp_path, "3.12", build.OUTPOST)


def _target_modules() -> set[str]:
    """The top-level modules the build's environment holds for the outpost target: those of the
    distributions `uv export` pins for it, and the workspace packages it installs. The workspace's own
    environment holds the API, the orchestrator, SQLAlchemy and Temporal too; the build's does not."""
    distributions = {_normal(name) for name in build.exported_distributions(build.OUTPOST)}
    tops = {
        top
        for top, owners in importlib.metadata.packages_distributions().items()
        if any(_normal(owner) in distributions for owner in owners)
    }
    return tops | build.workspace_modules(build.OUTPOST)


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def test_the_daemon_and_the_runner_pull_in_nothing_of_the_server() -> None:
    """The real closure, from the binary's entry point, in what the build installs."""
    if build.shutil.which("uv") is None:
        pytest.skip("uv missing")
    closure = build.import_closure(
        build.OUTPOST.roots, sys.path, left_out=build.OUTPOST.left_out, only=_target_modules()
    )
    for module in ("tranibor_outpost.doctor", "tranibor_outpost.runhost_docker", "tranibor_runner.runner"):
        assert module in closure.modules, f"the walk did not reach {module}"
    assert len(closure.modules) > 500
    assert closure.forbidden(build.OUTPOST.forbidden) == []
    exported = {_normal(name) for name in build.exported_distributions(build.OUTPOST)}
    assert not exported & {"sqlalchemy", "temporalio", "tranibor-api", "tranibor-orchestrator"}


# ───────────────────────────── the entry point ─────────────────────────────


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["doctor", "--json"], ("daemon", ["doctor", "--json"])),
        (["--policy", "/p.yaml", "run"], ("daemon", ["--policy", "/p.yaml", "run"])),
        ([], ("daemon", [])),
        (["runner", "run", "--run-id", "r-1"], ("runner", ["run", "--run-id", "r-1"])),
        (["runner"], ("runner", [])),
    ],
)
def test_the_entry_hands_a_command_to_the_daemon_or_to_the_runner(
    argv: list[str], expected: tuple[str, list[str]]
) -> None:
    assert outpost_entry.program(argv) == expected


class _Stream:
    """A text stream that starts as latin-1, as a terminal of a binary's host can."""

    def __init__(self) -> None:
        self.encoding = "latin-1"
        self.reconfigured: list[str] = []

    def reconfigure(self, *, encoding: str) -> None:
        self.reconfigured.append(encoding)
        self.encoding = encoding


def _stub_daemon(monkeypatch: pytest.MonkeyPatch, seen: list[tuple[str, str]]) -> None:
    """Replace the daemon's `main` and record the encodings of the streams when it is called."""
    import tranibor_outpost.cli as daemon

    monkeypatch.setattr(daemon, "main", lambda: seen.append((sys.stdout.encoding, sys.stderr.encoding)))


def test_the_entry_makes_its_streams_utf8_before_the_daemon_speaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out, err = _Stream(), _Stream()
    seen: list[tuple[str, str]] = []
    _stub_daemon(monkeypatch, seen)
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    monkeypatch.setattr(sys, "argv", ["tranibor-outpost", "doctor"])
    outpost_entry.main()
    assert seen == [("utf-8", "utf-8")], "the daemon ran on a stream that was not UTF-8"
    assert out.reconfigured == ["utf-8"] and err.reconfigured == ["utf-8"]


def test_the_entry_leaves_a_utf8_stream_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    out = _Stream()
    out.encoding = "UTF-8"
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", _Stream())
    monkeypatch.setattr(sys, "argv", ["tranibor-outpost"])
    _stub_daemon(monkeypatch, [])
    outpost_entry.main()
    assert out.reconfigured == []


def _entry(*args: str, cwd: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # this interpreter, the entry point of the binary
        [sys.executable, str(build.OUTPOST.entry), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "TRANIBOR_FAKES": "0"},
    )


def test_one_entry_runs_the_daemon_and_the_runner(tmp_path: pathlib.Path) -> None:
    doctor = _entry(
        "--policy",
        str(tmp_path / "absent.yaml"),
        "--state-dir",
        str(tmp_path),
        "doctor",
        "--json",
        cwd=tmp_path,
    )
    assert doctor.returncode == 1, doctor.stderr
    checks = {check["name"]: check["status"] for check in json.loads(doctor.stdout)["checks"]}
    assert checks["policy"] == "failed" and checks["identity"] == "skipped"
    runner = _entry("runner", "--help", cwd=tmp_path)
    assert runner.returncode == 0, runner.stderr
    assert "runs an agent step" in runner.stdout and "await-assignment" in runner.stdout


# ───────────────────────────── the smoke test ─────────────────────────────


def test_the_smoke_test_knows_which_program_it_tests() -> None:
    assert smoke.program_of(pathlib.Path("dist/outpost/tranibor-outpost-linux-x86_64")) == "outpost"
    assert smoke.program_of(pathlib.Path("dist/cli/tranibor-linux-x86_64")) == "cli"


@pytest.mark.skipif(os.name == "nt", reason="a shebang script stands for the binary")
def test_the_smoke_s_doctor_passes_against_the_real_daemon(tmp_path: pathlib.Path) -> None:
    """What the smoke asks of the binary, asked of the daemon's own code: its policy is valid, its fake
    door is one the daemon recognises, and `doctor --json` answers every check it expects."""
    fake = tmp_path / "tranibor-outpost-linux-x86_64"
    fake.write_text(
        f"#!{sys.executable}\n" + build.OUTPOST.entry.read_text(encoding="utf-8"), encoding="utf-8"
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    version = importlib.metadata.version("tranibor-outpost")
    with smoke.fake_outpost_door() as port:
        # The door is on the loopback: no proxy of this machine's stands in the way.
        env = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
        env.update({"TRANIBOR_FAKES": "0", "NO_PROXY": "*"})
        runner = smoke.Runner(fake, tmp_path, env, name="tranibor-outpost")
        report = smoke.outpost_checks(runner, version, f"http://127.0.0.1:{port}")
    assert report["door"] == "ok" and report["policy"] == "ok" and report["records"] == "ok"
    assert any("doctor --json" in line for line in runner.log)


@pytest.mark.skipif(os.name == "nt", reason="a shebang script stands for the binary")
def test_an_outpost_that_needs_a_python_fails_the_smoke_test(tmp_path: pathlib.Path) -> None:
    fake = tmp_path / "tranibor-outpost-linux-x86_64"
    fake.write_text(f"#!{sys.executable}\nfrom tranibor_outpost.cli import main\nmain()\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    with pytest.raises(smoke.SmokeError, match="--version"):
        smoke.outpost_smoke(fake, "0.29.5")


# ───────────────────────────── unsigned, and said ─────────────────────────────


def test_the_outpost_binary_stays_unsigned_until_the_certificates_exist(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    monkeypatch.setattr(build.sys, "platform", "darwin")
    monkeypatch.setenv("TRANIBOR_MACOS_SIGN_IDENTITY", "Developer ID Application: Someone")
    command = build.nuitka_command(
        pathlib.Path("python"), tmp_path, FILES[("macos", "arm64")], "1.2.3", build.OUTPOST
    )
    assert not [arg for arg in command if arg.startswith("--macos-sign")]
    assert "S62-07" in build.OUTPOST.unsigned
    # The CLI's own signing is unchanged.
    cli = build.nuitka_command(pathlib.Path("python"), tmp_path, "tranibor-macos-arm64", "1.2.3")
    assert "--macos-sign-identity=Developer ID Application: Someone" in cli
    guide = (ROOT / "docs" / "outpost-operator.md").read_text(encoding="utf-8")
    assert "S62-07" in guide and "WSL2" in guide and "unsigned" in guide
