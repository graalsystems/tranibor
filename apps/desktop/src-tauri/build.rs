// The app's own commands get one permission each (`allow-<command>`), so that a capability file can name them
// and nothing else (ADR 0243 section 7). The library alone needs no build step.
#[cfg(feature = "app")]
const COMMANDS: &[&str] =
    &["submit_owner_email", "submit_claude_token", "close_window", "join_hosted", "hosted_state"];

fn main() {
    #[cfg(feature = "app")]
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(tauri_build::AppManifest::new().commands(COMMANDS)),
    )
    .expect("the Tauri build step failed");
}
