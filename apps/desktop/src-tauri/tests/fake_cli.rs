//! The fake CLI the end-to-end test puts beside the app on Windows (S89-49, ADR 0243 section 10): a real
//! executable named `tranibor` and `tranibor-outpost`, replaying the status fixtures, so that the real window
//! shell can be driven where no container engine and no native runner exist. It must be good enough to carry the
//! supervisor through a whole first launch, or the end-to-end test would prove the fake and not the app.

use std::path::{Path, PathBuf};
use std::sync::Mutex;
use tranibor_desktop::connect_claude::{connect, Refusal};
use tranibor_desktop::sidecar::{CommandSidecar, Program, Sidecar};
use tranibor_desktop::status::{RunnerState, StackState};
use tranibor_desktop::supervisor::{Failure, Supervisor};

const CONSOLE: &str = "http://127.0.0.1:18700/auth/owner";
const CANARY: &str = "sk-ant-oat01-FAKECANARYFAKECANARYFAKECANARY";

/// The fake reads its state directory and its console address from the environment, as the app's children do.
static ENVIRONMENT: Mutex<()> = Mutex::new(());

/// The fake is an example of the crate, not a binary: a binary of the package would be bundled into the app that
/// ships. `cargo test` builds the examples first; they sit beside `deps/`. Only a `cargo test` with NO target
/// filter does: `cargo test --examples --test fake_cli` builds the example as a test harness and leaves the plain
/// binary this looks for stale, so the tests below can pass against an old fake. CI runs plain `cargo test --locked`.
fn fake() -> PathBuf {
    // The test binary sits in `<profile>/deps/` on older cargo and under `<profile>/build/<package>/<hash>/out/`
    // with the newer build directory layout; the example is always in `<profile>/examples/`. Look upwards.
    let test_binary = std::env::current_exe().unwrap();
    let name = format!("tranibor_fake_cli{}", std::env::consts::EXE_SUFFIX);
    let found =
        test_binary.ancestors().skip(1).map(|dir| dir.join("examples").join(&name)).find(|p| p.is_file());
    assert!(
        found.is_some(),
        "the fake CLI was not built (`cargo test` builds it, `--test` alone does not), above {}",
        test_binary.display()
    );
    found.unwrap()
}

fn sidecar() -> CommandSidecar {
    CommandSidecar { tranibor: fake(), outpost: fake() }
}

fn log(state: &Path) -> String {
    std::fs::read_to_string(state.join("calls.log")).unwrap_or_default()
}

fn verbs(state: &Path) -> Vec<String> {
    log(state)
        .lines()
        .filter(|line| line.starts_with("tranibor local "))
        .map(|line| line.split_whitespace().nth(2).unwrap().to_owned())
        .collect()
}

#[test]
fn it_carries_the_supervisor_from_a_bare_machine_to_a_console() {
    let _guard = ENVIRONMENT.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let state = tempfile::tempdir().unwrap();
    std::env::set_var("TRANIBOR_FAKE_STATE", state.path());
    std::env::set_var("TRANIBOR_FAKE_CONSOLE_URL", CONSOLE);
    let supervisor = Supervisor::new(sidecar(), false, None, Some(PathBuf::from("/app/tranibor-outpost")));

    // A bare machine: the owner's address is asked for, nothing is started.
    assert_eq!(supervisor.first_launch(None).unwrap_err(), Failure::NeedsOwnerEmail);
    assert_eq!(verbs(state.path()), ["doctor"]);

    let launch = supervisor.first_launch(Some("owner@fake.invalid")).expect("first launch");
    assert_eq!(launch.console_url, format!("{CONSOLE}#FAKETICKET.1.signature"));
    assert_eq!(launch.status.stack.state, StackState::Running);
    assert_eq!(launch.status.runner.state, RunnerState::Running);
    assert_eq!(verbs(state.path()), ["doctor", "doctor", "init", "status", "up", "open"]);
    assert!(log(state.path()).contains("tranibor local init --email owner@fake.invalid"));
    assert!(log(state.path()).contains("tranibor local up --runner-binary /app/tranibor-outpost"));

    // The next launch finds a running installation and starts nothing.
    let second = supervisor.first_launch(None).expect("second launch");
    assert_eq!(
        second.console_url,
        format!("{CONSOLE}#FAKETICKET.2.signature"),
        "a ticket is never offered twice"
    );
    let again = verbs(state.path());
    assert_eq!(again.iter().filter(|verb| *verb == "init").count(), 1);
    assert_eq!(again.iter().filter(|verb| *verb == "up").count(), 1);

    // The tray's look, then quit stops the stack: the next look says so.
    let mut supervisor = supervisor;
    assert_eq!(supervisor.tick().unwrap().status.stack.state, StackState::Running);
    supervisor.quit(true).expect("down");
    assert_eq!(supervisor.tick().unwrap().status.stack.state, StackState::Stopped);
}

#[test]
fn the_token_reaches_the_fake_runner_on_standard_input_only() {
    let _guard = ENVIRONMENT.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let state = tempfile::tempdir().unwrap();
    std::env::set_var("TRANIBOR_FAKE_STATE", state.path());
    std::env::set_var("TRANIBOR_FAKE_CONSOLE_URL", CONSOLE);

    connect(&sidecar(), false, CANARY.to_owned()).expect("connected");
    let said = log(state.path());
    assert!(
        said.contains(&format!("tranibor-outpost personal login claude stdin_bytes={}", CANARY.len())),
        "{said}"
    );
    assert!(!said.contains("LEAK"), "{said}");
    assert!(!said.contains("CANARY"), "the fake never writes down what it was given: {said}");
    assert!(state.path().join("claude.connected").is_file());

    // A runner that is given nothing keeps nothing and says so, as the real one does.
    let empty = sidecar()
        .run(Program::Outpost, &["personal", "login", "claude"].map(String::from), Some(b""))
        .unwrap();
    assert_eq!(empty.code, Some(1));
    assert!(empty.stderr.contains("nothing was kept"));

    // On Windows the CLI is the one asked, `local runner login claude`.
    connect(&sidecar(), true, CANARY.to_owned()).expect("connected through the CLI");
    assert!(log(state.path()).contains("tranibor local runner login claude"));
    assert_eq!(connect(&sidecar(), false, "  ".into()).unwrap_err(), Refusal::Empty);
}

#[test]
fn a_token_that_is_an_argument_or_in_the_environment_is_called_out() {
    // The fake is how the end-to-end test sees a leak the app would make: it must notice one.
    let _guard = ENVIRONMENT.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    let state = tempfile::tempdir().unwrap();
    let run = |envs: &[(&str, &str)], args: &[&str]| {
        let mut command = std::process::Command::new(fake());
        command.args(args).env("TRANIBOR_FAKE_STATE", state.path());
        command.envs(envs.iter().copied());
        command.stdin(std::process::Stdio::piped()).stdout(std::process::Stdio::null());
        let mut child = command.spawn().unwrap();
        std::io::Write::write_all(&mut child.stdin.take().unwrap(), CANARY.as_bytes()).unwrap();
        child.wait().unwrap();
    };
    run(&[], &["personal", "login", "claude", CANARY]);
    assert!(log(state.path()).contains("LEAK argv"));
    run(&[("SOME_VARIABLE", CANARY)], &["personal", "login", "claude"]);
    assert!(log(state.path()).contains("LEAK environment"));
    assert!(!log(state.path()).contains("CANARY"));
}
