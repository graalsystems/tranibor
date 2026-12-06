# SPDX-License-Identifier: Apache-2.0
"""The desktop release (S89-50, ADR 0243 section 9): what `release.yml` asks of `tools/desktop_release.py`.

Signing secrets do not exist where these tests run, so none is needed: the tests hold what the release does
about their absence (it refuses to publish, naming each secret and never a value), how the installers and the
updater manifest are assembled, and that a manifest lacking one platform or one signature is not written.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from tools import desktop_release as dr

SYSTEM = {
    "macos": [
        "MACOS_CERTIFICATE_P12_BASE64",
        "MACOS_CERTIFICATE_PASSWORD",
        "MACOS_SIGNING_IDENTITY",
        "MACOS_NOTARY_APPLE_ID",
        "MACOS_NOTARY_TEAM_ID",
        "MACOS_NOTARY_PASSWORD",
    ],
    "windows": ["WINDOWS_CERTIFICATE_PFX_BASE64", "WINDOWS_CERTIFICATE_PASSWORD"],
    "linux": [],
}
UPDATER = ["TAURI_SIGNING_PRIVATE_KEY", "DESKTOP_UPDATER_PUBKEY"]
CANARY = "canary-secret-value-0123456789"
VERSION = "1.4.0"


def _env(*names: str) -> dict[str, str]:
    return dict.fromkeys(names, CANARY)


def test_each_system_names_the_secrets_it_needs() -> None:
    for family, names in SYSTEM.items():
        assert list(dr.SYSTEM_SECRETS[family]) == names
    assert list(dr.UPDATER_SECRETS) == UPDATER


@pytest.mark.parametrize("platform", ["macos-arm64", "macos-x86_64", "windows-x86_64"])
def test_an_unsigned_build_is_refused_and_the_refusal_names_what_is_missing(platform: str) -> None:
    family = platform.split("-", maxsplit=1)[0]
    with pytest.raises(dr.RefusedError) as raised:
        dr.preflight(platform, _env(*UPDATER), allow_unsigned=False)
    text = str(raised.value)
    for name in SYSTEM[family]:
        assert name in text
    assert CANARY not in text


def test_linux_needs_only_the_updaters_key() -> None:
    assert dr.preflight("linux-x86_64", _env(*UPDATER), allow_unsigned=False) == []
    with pytest.raises(dr.RefusedError) as raised:
        dr.preflight("linux-x86_64", {}, allow_unsigned=False)
    assert all(name in str(raised.value) for name in UPDATER)


def test_a_fully_signed_build_passes_and_a_partly_signed_one_does_not() -> None:
    every = _env(*UPDATER, *SYSTEM["macos"])
    assert dr.preflight("macos-arm64", every, allow_unsigned=False) == []
    partial = {k: v for k, v in every.items() if k != "MACOS_NOTARY_PASSWORD"}
    with pytest.raises(dr.RefusedError, match="MACOS_NOTARY_PASSWORD"):
        dr.preflight("macos-arm64", partial, allow_unsigned=False)


def test_an_empty_secret_is_a_missing_one() -> None:
    # GitHub hands an absent secret to a step as an empty string.
    env = {**_env(*UPDATER, *SYSTEM["windows"]), "WINDOWS_CERTIFICATE_PASSWORD": "  "}
    with pytest.raises(dr.RefusedError, match="WINDOWS_CERTIFICATE_PASSWORD"):
        dr.preflight("windows-x86_64", env, allow_unsigned=False)


def test_the_operating_systems_certificates_may_be_waived_on_purpose_the_updaters_key_never() -> None:
    warnings = dr.preflight("macos-arm64", _env(*UPDATER), allow_unsigned=True)
    assert warnings and "MACOS_CERTIFICATE_P12_BASE64" in warnings[0] and "Gatekeeper" in warnings[0]
    windows = dr.preflight("windows-x86_64", _env(*UPDATER), allow_unsigned=True)
    assert "SmartScreen" in windows[0]
    for missing in UPDATER:
        env = _env(*[n for n in UPDATER if n != missing])
        with pytest.raises(dr.RefusedError, match=missing):
            dr.preflight("macos-arm64", env, allow_unsigned=True)


def test_the_cli_refuses_with_exit_1_and_prints_no_value(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in [*UPDATER, *(n for names in SYSTEM.values() for n in names)]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TAURI_SIGNING_PRIVATE_KEY", CANARY)
    monkeypatch.setenv("DESKTOP_UPDATER_PUBKEY", CANARY)
    assert dr.main(["preflight", "--platform", "windows-x86_64"]) == 1
    out = capsys.readouterr()
    assert "WINDOWS_CERTIFICATE_PFX_BASE64" in out.err and CANARY not in out.err + out.out
    assert dr.main(["preflight", "--platform", "windows-x86_64", "--allow-unsigned"]) == 0
    monkeypatch.delenv("DESKTOP_UPDATER_PUBKEY")
    assert dr.main(["preflight", "--platform", "windows-x86_64", "--allow-unsigned"]) == 1


def _binaries(root: pathlib.Path, version: str, *names: str) -> pathlib.Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps({"version": version, "files": []}))
    for name in names:
        (root / name).write_bytes(b"binary " + name.encode())
    return root


def test_the_sidecars_are_placed_under_the_triple_tauri_asks_for(tmp_path: pathlib.Path) -> None:
    cli = _binaries(tmp_path / "cli", VERSION, "tranibor-macos-arm64", "tranibor-windows-x86_64.exe")
    runner = _binaries(tmp_path / "outpost", VERSION, "tranibor-outpost-macos-arm64")
    out = tmp_path / "binaries"
    assert dr.sidecars("macos-arm64", cli, runner, out, VERSION) == [
        "binaries/tranibor",
        "binaries/tranibor-outpost",
    ]
    assert (out / "tranibor-aarch64-apple-darwin").read_bytes() == b"binary tranibor-macos-arm64"
    assert (out / "tranibor-outpost-aarch64-apple-darwin").is_file()
    assert (out / "tranibor-aarch64-apple-darwin").stat().st_mode & 0o111, "executable"
    # Windows has no native runner (ADR 0262 section 10): its bundle ships the CLI only.
    assert dr.sidecars("windows-x86_64", cli, runner, out, VERSION) == ["binaries/tranibor"]
    assert (out / "tranibor-x86_64-pc-windows-msvc.exe").is_file()


def test_sidecars_of_another_version_or_a_missing_one_are_refused(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "binaries"
    cli = _binaries(tmp_path / "cli", "1.3.9", "tranibor-linux-x86_64")
    runner = _binaries(tmp_path / "outpost", VERSION, "tranibor-outpost-linux-x86_64")
    with pytest.raises(dr.RefusedError, match=r"1\.3\.9"):
        dr.sidecars("linux-x86_64", cli, runner, out, VERSION)
    cli = _binaries(tmp_path / "cli2", VERSION)
    with pytest.raises(dr.RefusedError, match="tranibor-linux-x86_64"):
        dr.sidecars("linux-x86_64", cli, runner, out, VERSION)


def test_the_build_config_stamps_the_version_the_sidecars_and_the_updaters_key() -> None:
    config = dr.build_config("windows-x86_64", VERSION, "PUBKEY", ["binaries/tranibor"])
    assert config["version"] == VERSION
    assert config["bundle"]["externalBin"] == ["binaries/tranibor"]
    assert config["plugins"]["updater"]["pubkey"] == "PUBKEY"
    signed = dr.build_config("windows-x86_64", VERSION, "PUBKEY", [], sign_windows=True)
    command = signed["bundle"]["windows"]["signCommand"]
    assert command["cmd"] == "pwsh" and "%1" in command["args"], (
        "Tauri signs the app and the installer with it"
    )
    assert "signCommand" not in config["bundle"].get("windows", {}), "no certificate, no sign command"
    with pytest.raises(dr.RefusedError, match=r"public key"):
        dr.build_config("windows-x86_64", VERSION, "", ["binaries/tranibor"])
    with pytest.raises(dr.RefusedError, match="version"):
        dr.build_config("windows-x86_64", "v1.4", "PUBKEY", [])


def _bundle(root: pathlib.Path, platform: str) -> pathlib.Path:
    """What `tauri build` leaves under target/release/bundle, a signature beside each updater artifact."""
    family = platform.split("-", maxsplit=1)[0]
    layout = {
        "macos": [
            "macos/Tranibor.app.tar.gz",
            "macos/Tranibor.app.tar.gz.sig",
            "dmg/Tranibor_1.4.0_aarch64.dmg",
        ],
        "windows": ["nsis/Tranibor_1.4.0_x64-setup.exe", "nsis/Tranibor_1.4.0_x64-setup.exe.sig"],
        "linux": [
            "appimage/Tranibor_1.4.0_amd64.AppImage",
            "appimage/Tranibor_1.4.0_amd64.AppImage.sig",
            "deb/Tranibor_1.4.0_amd64.deb",
        ],
    }[family]
    for relative in layout:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"SIG-{platform}" if relative.endswith(".sig") else f"bytes of {relative}")
    return root


def test_the_installers_are_staged_under_the_release_names(tmp_path: pathlib.Path) -> None:
    out = tmp_path / "dist"
    dr.stage("macos-arm64", _bundle(tmp_path / "mac", "macos-arm64"), VERSION, out)
    dr.stage("windows-x86_64", _bundle(tmp_path / "win", "windows-x86_64"), VERSION, out)
    dr.stage("linux-x86_64", _bundle(tmp_path / "lin", "linux-x86_64"), VERSION, out)
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [
            "Tranibor-1.4.0-macos-arm64.dmg",
            "Tranibor-1.4.0-macos-arm64.app.tar.gz",
            "Tranibor-1.4.0-macos-arm64.app.tar.gz.sig",
            "Tranibor-1.4.0-windows-x86_64-setup.exe",
            "Tranibor-1.4.0-windows-x86_64-setup.exe.sig",
            "Tranibor-1.4.0-linux-x86_64.AppImage",
            "Tranibor-1.4.0-linux-x86_64.AppImage.sig",
            "Tranibor-1.4.0-linux-x86_64.deb",
        ]
    )


def test_a_build_without_the_updaters_signature_is_not_staged(tmp_path: pathlib.Path) -> None:
    # `createUpdaterArtifacts` without TAURI_SIGNING_PRIVATE_KEY leaves no `.sig`: an installer nobody can
    # update to must not be published as if it were whole.
    bundle = _bundle(tmp_path / "lin", "linux-x86_64")
    (bundle / "appimage" / "Tranibor_1.4.0_amd64.AppImage.sig").unlink()
    with pytest.raises(dr.RefusedError, match="AppImage"):
        dr.stage("linux-x86_64", bundle, VERSION, tmp_path / "dist")


def _staged(tmp_path: pathlib.Path) -> pathlib.Path:
    out = tmp_path / "dist"
    for platform in dr.PLATFORMS:
        dr.stage(platform, _bundle(tmp_path / platform, platform), VERSION, out)
    return out


def test_the_updater_manifest_names_each_platform_with_its_signature_and_https_address(
    tmp_path: pathlib.Path,
) -> None:
    out = _staged(tmp_path)
    document = dr.write_manifest(out, VERSION, "https://github.com/graalsystems/tranibor", "Notes.")
    assert json.loads((out / "latest.json").read_text()) == document
    assert document["version"] == VERSION and document["notes"] == "Notes."
    assert set(document["platforms"]) == {"darwin-aarch64", "darwin-x86_64", "windows-x86_64", "linux-x86_64"}
    linux = document["platforms"]["linux-x86_64"]
    assert linux["signature"] == "SIG-linux-x86_64"
    assert linux["url"] == (
        "https://github.com/graalsystems/tranibor/releases/download/v1.4.0/"
        "Tranibor-1.4.0-linux-x86_64.AppImage"
    )
    assert all(p["url"].startswith("https://") for p in document["platforms"].values())


def test_a_manifest_that_lacks_a_platform_or_a_signature_is_not_written(tmp_path: pathlib.Path) -> None:
    out = _staged(tmp_path)
    (out / "Tranibor-1.4.0-macos-x86_64.app.tar.gz.sig").write_text("")
    with pytest.raises(dr.RefusedError, match="macos-x86_64"):
        dr.write_manifest(out, VERSION, "https://github.com/graalsystems/tranibor", "")
    assert not (out / "latest.json").exists()
    (out / "Tranibor-1.4.0-macos-x86_64.app.tar.gz").unlink()
    with pytest.raises(dr.RefusedError, match="macos-x86_64"):
        dr.write_manifest(out, VERSION, "https://github.com/graalsystems/tranibor", "")
    with pytest.raises(dr.RefusedError, match="https"):
        dr.write_manifest(out, VERSION, "http://github.com/graalsystems/tranibor", "")
