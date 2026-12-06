# Tranibor desktop

A Tauri 2 application that supervises a personal installation and its runner (ADR 0243 section 6). It runs no
agent: it starts `tranibor` and `tranibor-outpost`, both of its own release, as separate processes, and reads the
installation only through their `--json` (`packages/contracts/schemas/local-status.schema.json`).

| Where | What |
|:--|:--|
| `src-tauri/src/supervisor.rs` | first launch (doctor, init, up, open), the tray's state, the runner started again |
| `src-tauri/src/navigation.rs` | the console window stays on its loopback origin; elsewhere is the system browser |
| `src-tauri/src/deeplink.rs` | exactly `tranibor://connect-claude` opens Connect Claude; anything else is ignored |
| `src-tauri/src/connect_claude.rs` | the token goes to the runner's standard input only |
| `src-tauri/src/updater.rs` | what the updater trusts: a manifest signed by the updater's own key, a signed artifact, nothing older than `migrated-by`, a yes from the person |
| `src-tauri/src/runner_only.rs` | the mode for a hosted deployment: enrol (`personal enrol --json`), policy, `run` supervised, `doctor --json`; no stack, no `tranibor`, refused on Windows |
| `src-tauri/src/main.rs` | the windows, the tray and the link (built with `--features app`) |
| `src-tauri/capabilities/` | the windows the app ships; none names the console window |
| `ui/` | the pages the app bundles (content security policy `default-src 'self'`) |

```sh
cd apps/desktop/src-tauri
cargo test            # the logic and the fake CLI; no WebView needed
cargo tauri build     # the app (needs the platform's WebView libraries and the sidecars in binaries/)
```

## End to end (S89-49)

`e2e/` drives the built app through its real windows with WebdriverIO and `tauri-driver` (`first-launch.spec.ts`:
the welcome window, the signed-in console, a console window that cannot call the app's commands, the
`tranibor://connect-claude` link while the app runs, Connect Claude, a work item; `cold-start-link.spec.ts`: the
link that starts the app). Two modes, `DESKTOP_E2E_MODE`:

| Mode | Where | Behind the app |
|:--|:--|:--|
| `real` | Linux, `desktop-e2e-linux` | a container engine, the stack built from the tree, the runner; the work item is filed and the runner takes it up |
| `fake` | Windows, `desktop-e2e-windows` | `src-tauri/examples/tranibor_fake_cli.rs` as both sidecars and a stub console (`e2e/support/stub-console.ts`); proves the UI, not the stack |

macOS builds the shell and runs the Rust tests; it is not driven (WKWebView has no WebDriver for `tauri-driver`).
Not driven anywhere: the tray (a menu of the operating system, WebDriver cannot click it).

```sh
cd apps/desktop/src-tauri && cargo test      # builds the fake CLI too (it is an example, never bundled)
cd ../e2e && pnpm install --frozen-lockfile && pnpm typecheck && pnpm test:support
# the launch itself needs WebKitGTK (Linux) or WebView2 and msedgedriver (Windows), tauri-driver and a built app
DESKTOP_E2E_MODE=fake DESKTOP_E2E_APP=... pnpm test
```

`binaries/tranibor-<triple>` and `binaries/tranibor-outpost-<triple>` are placed by the release job (S89-50), at
the app's own version; they are not in the repository.

## Release and updates (S89-50, ADR 0243 section 9)

`.github/workflows/release.yml` (`desktop-binaries`, `desktop-release`, `desktop-publish`) builds a notarized disk
image (macOS arm64, x86_64), an Authenticode installer (Windows) and an AppImage and a deb (Linux), writes
`latest.json` (Tauri's static manifest) and signs it with the updater's own Ed25519 key. `tools/desktop_release.py`
holds what the job decides; its first step **refuses an unsigned build**, naming the missing secrets:

| Secret or variable | What it is |
|:--|:--|
| `TAURI_SIGNING_PRIVATE_KEY`, `TAURI_SIGNING_PRIVATE_KEY_PASSWORD` | the updater's key (`cargo tauri signer generate`); never waived |
| variable `DESKTOP_UPDATER_PUBKEY` | its public half, compiled in as `plugins.updater.pubkey` |
| `MACOS_CERTIFICATE_P12_BASE64`, `MACOS_CERTIFICATE_PASSWORD`, `MACOS_SIGNING_IDENTITY`, `MACOS_NOTARY_APPLE_ID`, `MACOS_NOTARY_TEAM_ID`, `MACOS_NOTARY_PASSWORD` | Developer ID and notarization (BLOCKERS S62-07) |
| `WINDOWS_CERTIFICATE_PFX_BASE64`, `WINDOWS_CERTIFICATE_PASSWORD` | Authenticode (BLOCKERS S62-07) |
| variable `DESKTOP_ALLOW_UNSIGNED=true` | publish without the two certificates on purpose; the release notes then say what Gatekeeper and SmartScreen do |

An update changes the CLI, so the stack's version: `tranibor local up` backs up before it starts another release,
records the release that migrated the data (`migrated-by`, once the stack is healthy) and an older CLI refuses
(`local_downgrade_refused`); `updater.rs` offers nothing older than that record.
