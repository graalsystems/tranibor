//! Connect Claude (ADR 0243 section 8). The person runs `claude setup-token` themself, pastes what it prints into
//! a window the app bundles, and the token goes to the runner's standard input: never an argument, an environment
//! variable, a file, a log line or a setting. The app never runs the vendor's sign-in.

use crate::sidecar::{Program, Sidecar};

/// The words that name the vendor to the runner; there is no other.
const VENDOR: &str = "claude";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// The field was empty.
    Empty,
    /// The sidecar could not be started.
    NotStarted(String),
    /// The runner kept nothing; what it said (its own words never hold the token, see below).
    NotKept(String),
}

/// The command to run: the runner's own on macOS and Linux, the CLI's on Windows (the runner is a container there,
/// ADR 0262 section 10). Neither has an option for the token.
pub fn command(windows: bool) -> (Program, Vec<String>) {
    let words = |list: &[&str]| list.iter().map(|word| (*word).to_owned()).collect();
    if windows {
        (Program::Tranibor, words(&["local", "runner", "login", VENDOR]))
    } else {
        (Program::Outpost, words(&["personal", "login", VENDOR]))
    }
}

/// Overwrites the bytes in place with volatile writes, so the compiler cannot drop the stores.
pub(crate) fn zeroise(bytes: &mut [u8]) {
    for byte in bytes.iter_mut() {
        // SAFETY: `byte` is a valid, aligned, exclusive reference.
        unsafe { std::ptr::write_volatile(byte, 0) };
    }
    std::sync::atomic::compiler_fence(std::sync::atomic::Ordering::SeqCst);
}

/// Writes `token` to the runner's standard input as it is (a pipe: the runner reads to its end), then zeroises
/// the Rust buffer whatever happened. The child's pipe is closed by `Sidecar::run`.
pub fn connect<S: Sidecar>(sidecar: &S, windows: bool, token: String) -> Result<(), Refusal> {
    connect_with(sidecar, windows, &[], token)
}

/// The same, for a runner whose state lives where the app says (`runner_only`): `global` are the options of
/// `tranibor-outpost` itself (`--policy`, `--state-dir`), put before the command. They never hold the token.
pub fn connect_with<S: Sidecar>(
    sidecar: &S,
    windows: bool,
    global: &[String],
    token: String,
) -> Result<(), Refusal> {
    let mut bytes = token.into_bytes();
    let outcome = send(sidecar, windows, global, &bytes);
    zeroise(&mut bytes);
    outcome
}

fn send<S: Sidecar>(sidecar: &S, windows: bool, global: &[String], bytes: &[u8]) -> Result<(), Refusal> {
    if bytes.iter().all(u8::is_ascii_whitespace) {
        return Err(Refusal::Empty);
    }
    let (program, words) = command(windows);
    let args: Vec<String> = global.iter().cloned().chain(words).collect();
    let done = sidecar
        .run(program, &args, Some(bytes))
        .map_err(|error| Refusal::NotStarted(error.kind().to_string()))?;
    if done.success() {
        return Ok(());
    }
    // The runner says "nothing was kept: <why>" and never repeats what it was given.
    Err(Refusal::NotKept(done.stderr.lines().last().unwrap_or("").trim().to_owned()))
}

#[cfg(test)]
mod tests {
    use super::zeroise;

    #[test]
    fn zeroise_overwrites_every_byte_in_place() {
        let mut buffer = b"sk-ant-oat01-canary".to_vec();
        zeroise(&mut buffer);
        assert_eq!(buffer.len(), 19);
        assert!(buffer.iter().all(|byte| *byte == 0));
    }
}
