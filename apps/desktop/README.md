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
| `src-tauri/src/main.rs` | the windows, the tray and the link (built with `--features app`) |
| `src-tauri/capabilities/` | the two windows the app ships; none names the console window |
| `ui/` | the two pages the app bundles (content security policy `default-src 'self'`) |

```sh
cd apps/desktop/src-tauri
cargo test            # the logic and the fake CLI; no WebView needed
cargo tauri build     # the app (needs the platform's WebView libraries and the sidecars in binaries/)
```

`binaries/tranibor-<triple>` and `binaries/tranibor-outpost-<triple>` are placed by the release job (S89-50), at
the app's own version; they are not in the repository.
