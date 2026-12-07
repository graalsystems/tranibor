//! ADR 0243 section 8: the token reaches the runner's standard input and nothing else. A fake runner sidecar
//! records its argument vector, its environment and what it read; the canary appears only in what it read.

mod common;

use common::{said, FakeCli};
use tranibor_desktop::connect_claude::{command, connect, Refusal};
use tranibor_desktop::sidecar::Program;

const CANARY: &str = "sk-ant-oat01-CANARYCANARYCANARYCANARY";

#[test]
fn the_command_is_the_runners_login_with_no_option_for_the_token() {
    assert_eq!(
        command(false),
        (Program::Outpost, ["personal", "login", "claude"].map(String::from).to_vec())
    );
    assert_eq!(
        command(true),
        (Program::Tranibor, ["local", "runner", "login", "claude"].map(String::from).to_vec())
    );
}

#[test]
fn the_token_is_standard_input_and_in_no_argument() {
    for windows in [false, true] {
        // The fake keys its answers by the second word: `personal login claude` has `login` there, `local runner ...` has `runner`.
        let cli = FakeCli::default().on("login", said(0, "", "")).on("runner", said(0, "", ""));
        connect(&&cli, windows, CANARY.to_owned()).expect("connected");
        let calls = cli.calls.borrow();
        assert_eq!(calls.len(), 1);
        let (_, args, stdin) = &calls[0];
        assert_eq!(stdin.as_deref(), Some(CANARY.as_bytes()));
        assert!(args.iter().all(|argument| !argument.contains("CANARY")), "{args:?}");
    }
}

#[test]
fn an_empty_field_starts_nothing() {
    let cli = FakeCli::default();
    assert_eq!(connect(&&cli, false, "  \n".into()), Err(Refusal::Empty));
    assert!(cli.calls.borrow().is_empty());
}

#[test]
fn a_refusal_of_the_runner_is_its_last_line_and_never_the_token() {
    let cli = FakeCli::default().on("login", said(2, "", "reading\nnothing was kept: not a Claude token\n"));
    let refusal = connect(&&cli, false, CANARY.to_owned()).unwrap_err();
    assert_eq!(refusal, Refusal::NotKept("nothing was kept: not a Claude token".into()));
    assert!(!format!("{refusal:?}").contains("CANARY"));
}

#[cfg(unix)]
mod real_process {
    use super::*;
    use std::os::unix::fs::PermissionsExt;
    use tranibor_desktop::sidecar::CommandSidecar;

    #[test]
    fn a_real_child_gets_the_token_on_its_pipe_and_the_app_leaves_no_trace() {
        let directory = tempfile::tempdir().unwrap();
        let record = directory.path().join("record");
        let runner = directory.path().join("tranibor-outpost");
        std::fs::write(
            &runner,
            format!(
                "#!/bin/sh\n{{ echo \"ARGV $*\"; env | sed 's/^/ENV /'; printf 'STDIN '; cat; echo; }} > '{}'\n",
                record.display()
            ),
        )
        .unwrap();
        std::fs::set_permissions(&runner, std::fs::Permissions::from_mode(0o755)).unwrap();
        let sidecar = CommandSidecar { tranibor: directory.path().join("absent"), outpost: runner };
        connect(&sidecar, false, CANARY.to_owned()).expect("connected");
        let recorded = std::fs::read_to_string(&record).unwrap();
        assert!(recorded.contains("ARGV personal login claude\n"), "{recorded}");
        assert!(recorded.contains(&format!("STDIN {CANARY}")), "{recorded}");
        let elsewhere: Vec<_> =
            recorded.lines().filter(|line| !line.starts_with("STDIN ") && line.contains("CANARY")).collect();
        assert!(
            elsewhere.is_empty(),
            "the canary is in the argument vector or the environment: {elsewhere:?}"
        );
        // Nothing but the runner's own record was written under the directory.
        let files: Vec<_> =
            std::fs::read_dir(directory.path()).unwrap().map(|entry| entry.unwrap().file_name()).collect();
        assert_eq!(files.len(), 2, "{files:?}");
    }

    #[test]
    fn a_child_that_exits_before_reading_is_a_refusal_not_a_hang_or_a_panic() {
        let directory = tempfile::tempdir().unwrap();
        let runner = directory.path().join("tranibor-outpost");
        std::fs::write(&runner, "#!/bin/sh\necho 'nothing was kept: no' >&2\nexit 2\n").unwrap();
        std::fs::set_permissions(&runner, std::fs::Permissions::from_mode(0o755)).unwrap();
        let sidecar = CommandSidecar { tranibor: directory.path().join("absent"), outpost: runner };
        let big = "x".repeat(1 << 20);
        assert_eq!(connect(&sidecar, false, big), Err(Refusal::NotKept("nothing was kept: no".into())));
    }
}
