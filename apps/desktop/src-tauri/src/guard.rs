//! Which window may call which command (ADR 0243 section 7). Tauri hands every command the label of the window it
//! came from; a command answers only to the windows it is for, whatever the capability files say.

const REFUSED: &str = "this command is not for this window";

/// `Ok` when the calling window is the one the command is for.
pub fn own_window(calling: &str, expected: &str) -> Result<(), String> {
    one_of_own_windows(calling, &[expected])
}

/// `Ok` when the calling window is one of those the command is for.
pub fn one_of_own_windows(calling: &str, allowed: &[&str]) -> Result<(), String> {
    if allowed.contains(&calling) {
        Ok(())
    } else {
        Err(REFUSED.to_owned())
    }
}
