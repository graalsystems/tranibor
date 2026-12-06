//! ADR 0243 section 6, held by a fake CLI sidecar that replays fixtures (each validates against
//! `local-status.schema.json`: `tests/desktop/test_fixtures_match_schema.py`): first launch, a failure, a retry,
//! a runner restarted.

mod common;

use common::{fixture, said, FakeCli};
use std::path::PathBuf;
use tranibor_desktop::sidecar::Program;
use tranibor_desktop::status::{LocalStatus, RunnerState};
use tranibor_desktop::supervisor::{tray_lines, Failure, Restart, Step, Supervisor, RESTARTS_IN_A_ROW};

fn ok(fixture_name: &str) -> tranibor_desktop::sidecar::Output {
    said(0, &fixture(fixture_name), "")
}

fn supervisor(cli: &FakeCli, windows: bool) -> Supervisor<&FakeCli> {
    Supervisor::new(cli, windows, None, Some(PathBuf::from("/app/tranibor-outpost")))
}

#[test]
fn first_launch_runs_doctor_init_up_then_opens_the_console() {
    let cli = FakeCli::default()
        .on("doctor", said(1, &fixture("doctor_not_initialised"), ""))
        .on("init", said(0, "initialised\n", ""))
        .on("status", ok("status_stopped"))
        .on("up", said(0, "running\n", ""))
        .on("open", ok("open_url"));
    let launch = supervisor(&cli, false).first_launch(Some("me@example.org")).expect("first launch");
    assert_eq!(cli.verbs(), ["doctor", "init", "status", "up", "open"]);
    assert_eq!(cli.arguments_of("init")[0], ["local", "init", "--email", "me@example.org"]);
    assert_eq!(
        cli.arguments_of("up")[0],
        ["local", "up", "--runner-binary", "/app/tranibor-outpost"],
        "the app's own sidecar is the runner, checked against the stack's manifest by `up`"
    );
    assert!(launch.console_url.starts_with("http://127.0.0.1:8700/auth/owner#"));
    assert!(cli.arguments_of("open")[0].ends_with(&["open".into(), "--print-url".into(), "--json".into()]));
}

#[test]
fn it_reads_the_installation_only_through_the_sidecar_of_its_own_release() {
    let cli = FakeCli::default()
        .on("doctor", ok("status_running"))
        .on("status", ok("status_running"))
        .on("open", ok("open_url"));
    supervisor(&cli, false).first_launch(None).expect("first launch");
    let calls = cli.calls.borrow();
    assert!(calls.iter().all(|(program, _, stdin)| *program == Program::Tranibor && stdin.is_none()));
    assert!(calls.iter().all(|(_, args, _)| args[0] == "local"), "every call is `tranibor local ...`");
}

#[test]
fn a_running_installation_is_not_started_again() {
    let cli = FakeCli::default()
        .on("doctor", ok("status_running"))
        .on("status", ok("status_running"))
        .on("open", ok("open_url"));
    supervisor(&cli, false).first_launch(None).expect("first launch");
    assert_eq!(cli.verbs(), ["doctor", "status", "open"]);
}

#[test]
fn a_missing_engine_is_explained_and_nothing_is_started() {
    let cli = FakeCli::default().on("doctor", said(1, &fixture("doctor_no_engine"), ""));
    let failure = supervisor(&cli, false).first_launch(Some("me@example.org")).unwrap_err();
    assert!(matches!(failure, Failure::NoEngine(_)));
    assert!(failure.explain().contains("Docker"), "{}", failure.explain());
    assert_eq!(cli.verbs(), ["doctor"], "no init, no up");
}

#[test]
fn an_uninitialised_installation_asks_for_the_owner_before_init() {
    let cli = FakeCli::default().on("doctor", said(1, &fixture("doctor_not_initialised"), ""));
    assert_eq!(supervisor(&cli, false).first_launch(None).unwrap_err(), Failure::NeedsOwnerEmail);
    assert_eq!(cli.verbs(), ["doctor"]);
}

#[test]
fn a_failed_up_is_shown_and_a_second_launch_goes_through() {
    let cli = FakeCli::default()
        .on("doctor", ok("status_stopped"))
        .on("status", ok("status_stopped"))
        .on(
            "up",
            said(1, "", "starting\nerror: the stack is degraded, not healthy after 120s: api (exited)\n"),
        )
        .on("up", said(0, "running\n", ""))
        .on("open", ok("open_url"));
    let supervisor = supervisor(&cli, false);
    let failure = supervisor.first_launch(None).unwrap_err();
    assert_eq!(
        failure,
        Failure::Command {
            step: Step::Up,
            detail: "error: the stack is degraded, not healthy after 120s: api (exited)".into()
        }
    );
    assert!(!cli.verbs().contains(&"open".to_owned()), "no console after a failed up");
    supervisor.first_launch(None).expect("the retry");
    assert_eq!(cli.verbs().iter().filter(|verb| *verb == "up").count(), 2);
}

#[test]
fn windows_passes_no_runner_binary() {
    let cli = FakeCli::default()
        .on("doctor", ok("status_stopped"))
        .on("status", ok("status_stopped"))
        .on("up", said(0, "", ""))
        .on("open", ok("open_url"));
    supervisor(&cli, true).first_launch(None).expect("first launch");
    assert_eq!(cli.arguments_of("up")[0], ["local", "up"]);
}

#[test]
fn a_console_address_that_is_not_the_loopback_is_refused() {
    let mut document = LocalStatus::parse(&fixture("open_url")).unwrap();
    document.open_url = Some("https://evil.example.org/auth/owner#x".into());
    let text = fixture("open_url").replace(
        "http://127.0.0.1:8700/auth/owner#TICKETCANARY.payload.signature",
        "https://evil.example.org/x",
    );
    let cli = FakeCli::default().on("open", said(0, &text, ""));
    let failure = supervisor(&cli, false).open().unwrap_err();
    assert!(matches!(failure, Failure::Unreadable { step: Step::Open, .. }));
    assert!(!failure.explain().contains("evil.example.org"));
}

#[test]
fn a_document_of_another_release_is_not_guessed_at() {
    let text = fixture("status_running").replace("\"cli_version\"", "\"surprise\": 1,\n  \"cli_version\"");
    let cli = FakeCli::default().on("status", said(0, &text, ""));
    let failure = supervisor(&cli, false).tick().unwrap_err();
    assert!(matches!(failure, Failure::Unreadable { step: Step::Status, .. }), "{failure:?}");
}

#[test]
fn a_runner_that_is_down_is_started_again_with_up() {
    let cli = FakeCli::default()
        .on("status", ok("status_runner_stopped"))
        .on("status", ok("status_running"))
        .on("up", said(0, "", ""));
    let mut supervisor = supervisor(&cli, false);
    let tick = supervisor.tick().expect("tick");
    assert_eq!(tick.restart, Some(Restart::Done));
    assert_eq!(tick.status.runner.state, RunnerState::Running, "the status after `up` is the one shown");
    assert_eq!(cli.verbs(), ["status", "up", "status"]);
    assert_eq!(supervisor.tick().unwrap().restart, None, "a runner that runs is left alone");
    assert_eq!(cli.verbs().iter().filter(|verb| *verb == "up").count(), 1);
}

#[test]
fn a_runner_that_cannot_start_is_not_hammered_until_the_person_retries() {
    let cli = FakeCli::default()
        .on("status", ok("status_runner_stopped"))
        .on("up", said(1, "", "error: no runner binary\n"));
    let mut supervisor = supervisor(&cli, false);
    for _ in 0..RESTARTS_IN_A_ROW {
        assert!(matches!(supervisor.tick().unwrap().restart, Some(Restart::Failed(_))));
    }
    assert_eq!(supervisor.tick().unwrap().restart, Some(Restart::GaveUp));
    assert_eq!(cli.arguments_of("up").len() as u32, RESTARTS_IN_A_ROW);
    supervisor.retry();
    assert!(matches!(supervisor.tick().unwrap().restart, Some(Restart::Failed(_))));
    assert_eq!(cli.arguments_of("up").len() as u32, RESTARTS_IN_A_ROW + 1);
}

#[test]
fn a_healthy_look_starts_the_count_of_failed_restarts_again() {
    // "Three times in a row" means in a row: two failures, a runner that came back by itself, then one more
    // failure must not give up.
    // The queued statuses, in order: a failed tick makes two status calls (one before `up`, one after it), a
    // healthy tick makes one. So: tick 1 = stopped, stopped; tick 2 = stopped, stopped; tick 3 (healthy) =
    // running; ticks 4 and 5 = stopped (the last queued status repeats). If `tick()` changes how many calls it makes, this
    // sequence must be re-counted, or the test stops proving the reset.
    let cli = FakeCli::default()
        .on("status", ok("status_runner_stopped"))
        .on("status", ok("status_runner_stopped"))
        .on("status", ok("status_runner_stopped"))
        .on("status", ok("status_runner_stopped"))
        .on("status", ok("status_running"))
        .on("status", ok("status_runner_stopped"))
        .on("up", said(1, "", "error: no runner binary\n"));
    let mut supervisor = supervisor(&cli, false);
    for _ in 0..RESTARTS_IN_A_ROW - 1 {
        assert!(matches!(supervisor.tick().unwrap().restart, Some(Restart::Failed(_))));
    }
    assert_eq!(supervisor.tick().unwrap().restart, None, "the runner is running again");
    let before = cli.arguments_of("up").len();
    // Two failures before the recovery and two after: four in all, but never three in a row.
    for _ in 0..RESTARTS_IN_A_ROW - 1 {
        assert!(matches!(supervisor.tick().unwrap().restart, Some(Restart::Failed(_))), "not GaveUp");
    }
    assert_eq!(
        cli.arguments_of("up").len() as u32,
        before as u32 + RESTARTS_IN_A_ROW - 1,
        "`up` was called again"
    );
}

#[test]
fn a_runner_that_was_never_enrolled_is_left_to_the_person() {
    let cli = FakeCli::default().on("status", ok("status_runner_not_enrolled"));
    let tick = Supervisor::new(&cli, false, None, None).tick().unwrap();
    assert_eq!(tick.restart, None);
    assert_eq!(cli.verbs(), ["status"]);
}

#[test]
fn quit_stops_the_stack_or_leaves_it_by_the_setting() {
    let cli = FakeCli::default().on("down", said(0, "stopped\n", ""));
    let supervisor = supervisor(&cli, false);
    supervisor.quit(false).unwrap();
    assert!(cli.verbs().is_empty());
    supervisor.quit(true).unwrap();
    assert_eq!(cli.verbs(), ["down"]);
}

#[test]
fn the_data_directory_is_passed_to_every_command() {
    let cli = FakeCli::default().on("status", ok("status_running"));
    let mut supervisor = Supervisor::new(&cli, false, Some(PathBuf::from("/data")), None);
    supervisor.tick().unwrap();
    assert!(cli.arguments_of("status")[0].ends_with(&["--data-dir".into(), "/data".into()]));
}

#[test]
fn the_tray_names_the_stack_the_runner_and_the_relay() {
    let lines = tray_lines(&LocalStatus::parse(&fixture("status_relay_on")).unwrap());
    assert_eq!(lines, ["Stack: Running", "Runner: running", "Relay: abcdefghijkl.relay.example.org"]);
    let lines = tray_lines(&LocalStatus::parse(&fixture("status_runner_stopped")).unwrap());
    assert_eq!(lines, ["Stack: Running", "Runner: stopped", "Relay: off"]);
}

/// A sidecar whose `up` waits until the test lets it finish, as a first launch does for minutes.
struct SlowUp {
    started: std::sync::mpsc::Sender<()>,
    finish: std::sync::Mutex<std::sync::mpsc::Receiver<()>>,
    calls: std::sync::Mutex<Vec<String>>,
}

#[derive(Clone)]
struct Shared(std::sync::Arc<SlowUp>);

impl tranibor_desktop::sidecar::Sidecar for Shared {
    fn run(
        &self,
        _program: Program,
        args: &[String],
        _stdin: Option<&[u8]>,
    ) -> std::io::Result<tranibor_desktop::sidecar::Output> {
        let this = &self.0;
        let verb = args[1].clone();
        this.calls.lock().unwrap().push(verb.clone());
        match verb.as_str() {
            "doctor" | "status" => Ok(said(0, &fixture("status_stopped"), "")),
            "up" => {
                this.started.send(()).unwrap();
                this.finish.lock().unwrap().recv().unwrap();
                Ok(said(0, "running\n", ""))
            }
            "open" => Ok(said(0, &fixture("open_url"), "")),
            _ => Ok(said(0, "ok\n", "")),
        }
    }
}

#[test]
fn quit_does_not_wait_for_an_up_that_is_running() {
    // The shell keeps the supervisor behind a lock for the whole of a first launch (`up` takes minutes);
    // Quit, chosen from the tray meanwhile, must not queue behind it.
    let (started, started_rx) = std::sync::mpsc::channel();
    let (finish_tx, finish) = std::sync::mpsc::channel();
    let cli = Shared(std::sync::Arc::new(SlowUp {
        started,
        finish: std::sync::Mutex::new(finish),
        calls: std::sync::Mutex::new(Vec::new()),
    }));
    let held = std::sync::Arc::new(std::sync::Mutex::new(Supervisor::new(cli.clone(), false, None, None)));
    let launching = {
        let held = held.clone();
        std::thread::spawn(move || held.lock().unwrap().first_launch(None).map(|_| ()))
    };
    started_rx.recv_timeout(std::time::Duration::from_secs(10)).expect("up started");

    let (done_tx, done_rx) = std::sync::mpsc::channel();
    let quitting = {
        let cli = cli.clone();
        std::thread::spawn(move || done_tx.send(tranibor_desktop::supervisor::stop_on_quit(&cli, None, true)))
    };
    let quit = done_rx.recv_timeout(std::time::Duration::from_secs(5));
    finish_tx.send(()).unwrap(); // let the launch end whatever happened, so the test cannot hang
    launching.join().unwrap().unwrap();
    let _ = quitting.join().unwrap();
    assert!(quit.expect("Quit waited for `up`").is_ok());
    assert!(cli.0.calls.lock().unwrap().contains(&"down".to_owned()));
}
